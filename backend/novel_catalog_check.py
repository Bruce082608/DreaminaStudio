"""Compare the site's jimeng-novel model table with the live official catalog.

Run it on the server after a CLI upgrade or before listing a new model:

    docker compose exec backend python novel_catalog_check.py            # all models
    docker compose exec backend python novel_catalog_check.py novel_kling4.5

It signs in as the first pool account that finished「短剧 CLI 授权」and only
uses free, read-only commands (``model list``, ``model describe``, ``credit
estimate``). For every model it prints the official parameters next to the
site's table, and the official quote for five seconds next to the site price.
The same check with buttons to add or update models is in 后台「积分与充值 →
模型定价 → 官方模型」. Nothing is changed here: edit ``dreamina_capabilities.py`` when a limit differs and
set prices in 后台「积分与充值」.
"""
import argparse
import asyncio
import json
from pathlib import Path
from typing import Iterable, List, Tuple

try:
    from . import dreamina_capabilities as capabilities, novel_provider
    from .app_config import get_state_store
    from .billing_service import load_generation_pricing
    from .novel_model_catalog import (
        QUOTE_SECONDS, SUGGESTED_MARGIN, catalog_models, load_registered_models, quote, ready_account, suggested_price,
    )
except ImportError:  # pragma: no cover - flat layout fallback
    import dreamina_capabilities as capabilities
    import novel_provider
    from app_config import get_state_store
    from billing_service import load_generation_pricing
    from novel_model_catalog import (
        QUOTE_SECONDS, SUGGESTED_MARGIN, catalog_models, load_registered_models, quote, ready_account, suggested_price,
    )


async def check_models(models: Iterable[str]) -> Tuple[List[str], bool]:
    """Report lines, and whether every model exists in the official catalog."""
    account = ready_account()
    if not account:
        return ["没有已完成「短剧 CLI 授权」的即梦账号，请先在后台「即梦账号」页授权。"], False
    home = Path(account["homeDir"]).expanduser().resolve()
    context = {"env": novel_provider.novel_account_env(home), "cwd": novel_provider.novel_work_directory(home)}
    catalog = await novel_provider.run_novel(["model", "list", "--type", "video"], **context)
    if catalog.status != "success":
        return [f"读取官方模型目录失败：{catalog.raw_detail()[:500]}"], False
    official = {entry["modelId"] for entry in catalog_models(catalog.data)}
    prices = load_generation_pricing().novelVideoModels
    lines: List[str] = []
    complete = True
    for model in models:
        key = capabilities.novel_model_key(model)
        spec = capabilities.TEXT2VIDEO_MODELS[model]
        lines.append(f"\n=== {model} -> {key}")
        if key not in official:
            complete = False
            lines.append("  官方目录里没有这个模型，请保持下架。")
            continue
        described = await novel_provider.run_novel(["model", "describe", "--model-id", key], **context)
        detail = described.data if described.status == "success" else described.raw_detail()[:500]
        lines.append(f"  官方参数：{json.dumps(detail, ensure_ascii=False)}")
        lines.append(
            f"  站内参数：分辨率 {'/'.join(spec['resolutions'])}，时长 {spec['duration'][0]}-{spec['duration'][1]} 秒，"
            f"比例 {'/'.join(capabilities.task_ratios('text2video', model))}，"
            f"参考素材 {json.dumps(capabilities.MULTIMODAL_REFERENCE_LIMITS.get(model), ensure_ascii=False)}"
        )
        for resolution in spec["resolutions"]:
            official_quote = await quote(
                context, key, "video", resolution, draft=model in capabilities.NOVEL_DRAFT_FINAL_MODELS,
            )
            site = prices.get(model, {}).get(resolution)
            lines.append(
                f"  {resolution}: 官方报价 {'未知' if official_quote is None else official_quote} 即梦积分 / {QUOTE_SECONDS} 秒，站内 {site} 积分"
                + ("" if official_quote is None else f"，按 {SUGGESTED_MARGIN} 倍建议 {suggested_price(official_quote)}")
            )
    pool = official - set(capabilities.NOVEL_VIDEO_MODEL_KEYS.values())
    if pool:
        lines.append(f"\n官方目录里站内尚未接入的视频模型：{'、'.join(sorted(pool))}")
    return lines, complete


def main() -> int:
    parser = argparse.ArgumentParser(description="核对 jimeng-novel 官方模型目录、参数与报价")
    parser.add_argument("models", nargs="*", help="站内模型 ID，留空检查全部")
    load_registered_models()
    models = parser.parse_args().models or list(capabilities.NOVEL_VIDEO_MODELS)
    unknown = [model for model in models if model not in capabilities.NOVEL_VIDEO_MODELS]
    if unknown:
        parser.error(f"未知模型：{'、'.join(unknown)}")
    lines, complete = asyncio.run(check_models(models))
    print("\n".join(lines))
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
