"""Fetch the live site's public pricing and recharge tiers into backend/data/pricing.json.

Uses only Python standard library modules and public read-only endpoints
(``/api/pricing`` and ``/api/billing/packages``) so local development and cost
analysis always match production without committing business prices to Git.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "backend" / "data" / "pricing.json"
DEFAULT_BASE_URL = os.getenv("DREAMINA_LIVE_URL", "https://dreaminastudio.xyz")


def _fetch_json(url: str, timeout: float = 15.0):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "DreaminaStudio-PricingSync/1.0",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def sync_live_pricing(base_url: str, output_path: Path, *, timeout: float = 15.0) -> dict:
    origin = base_url.rstrip("/")
    api_base = origin if origin.endswith("/api") else f"{origin}/api"
    pricing = _fetch_json(f"{api_base}/pricing", timeout=timeout)
    packages = None
    try:
        packages = _fetch_json(f"{api_base}/billing/packages", timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        print(
            "Warning: /api/billing/packages returned 404 (server not updated yet); "
            "saving model pricing only.",
            file=sys.stderr,
        )

    payload = {
        "version": 1,
        "exportedAt": time.time(),
        "sourceUrl": origin,
        "pricing": pricing,
    }
    if isinstance(packages, list) and packages:
        payload["packages"] = packages

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_suffix(".tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp_path.replace(output_path)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync live pricing snapshot into backend/data/pricing.json")
    parser.add_argument("--url", default=DEFAULT_BASE_URL, help=f"Live site URL (default: {DEFAULT_BASE_URL})")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help=f"Output JSON path (default: {DEFAULT_OUTPUT})")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds")
    parser.add_argument("--print", dest="print_summary", action="store_true", help="Print a summary of fetched pricing")
    args = parser.parse_args()

    output_path = Path(args.output).expanduser().resolve()
    payload = sync_live_pricing(args.url, output_path, timeout=args.timeout)
    print(f"Saved live pricing snapshot from {args.url} -> {output_path}")
    if args.print_summary:
        packages = payload.get("packages") or []
        if packages:
            print("\nRecharge packages:")
            for item in packages:
                unit = item["priceCny"] / item["credits"] if item.get("credits") else 0
                status = " [disabled]" if item.get("enabled") is False else ""
                print(
                    f"  - {item['label']:8s} ({item['id']}): "
                    f"{item['credits']:5d} credits / ¥{item['priceCny']:g} (¥{unit:.4f}/credit){status}"
                )
        pricing = payload.get("pricing") or {}
        print(
            f"\nPer-video multipliers: Ark={pricing.get('arkCreditsPerYuan')} cr/¥, "
            f"MiniMax={pricing.get('minimaxCreditsPerYuan')} cr/¥, "
            f"creditYuanHint=¥{pricing.get('creditYuanHint')}"
        )


if __name__ == "__main__":
    main()
