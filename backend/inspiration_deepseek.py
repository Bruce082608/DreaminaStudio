"""Official DeepSeek services used by video research."""

import asyncio

import httpx

try:
    from .settings_service import effective_studio_agent_config
except ImportError:  # pragma: no cover - flat layout fallback
    from settings_service import effective_studio_agent_config


ORIGIN = "https://api.deepseek.com"
MODEL = "deepseek-flash"


class DeepSeekError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def official_key() -> str:
    config = effective_studio_agent_config()
    if config.base_url.rstrip("/").lower() in {ORIGIN, f"{ORIGIN}/v1"}:
        return config.api_key
    return ""


async def _post(
    client: httpx.AsyncClient, path: str, key: str, action: str, *, origin: str = ORIGIN, **kwargs,
) -> dict:
    try:
        response = await client.post(origin.rstrip("/") + path, headers={"Authorization": f"Bearer {key}"}, **kwargs)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict):
            raise ValueError("expected an object")
        return body
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in {401, 403}:
            raise DeepSeekError(f"DeepSeek{action}权限或密钥有误，请检查后台的 AI 导演配置") from None
        if status == 402:
            raise DeepSeekError("DeepSeek 账户余额不足") from None
        if status == 429:
            raise DeepSeekError(f"DeepSeek{action}暂时限流，请稍后重试", 429) from None
        raise DeepSeekError(f"DeepSeek{action}暂时无法处理该请求（HTTP {status}）") from None
    except (httpx.HTTPError, ValueError) as exc:
        raise DeepSeekError(f"DeepSeek{action}请求失败，请稍后重试") from exc


async def search(client: httpx.AsyncClient, key: str, query: str) -> list[dict]:
    result = await _post(client, "/v1/tools/search", key, "搜索", json={"query": query, "count": 20})
    results = result.get("results")
    if not isinstance(results, list):
        raise DeepSeekError("DeepSeek 搜索返回的结果格式无效")
    return results


async def fetch_page(client: httpx.AsyncClient, key: str, url: str) -> dict:
    return await _post(client, "/v1/tools/fetch", key, "链接读取", json={"url": url})


async def transcribe(key: str, chunks: list[tuple[float, float, bytes]]) -> tuple[list[dict], list[tuple[float, float]]]:
    slots = asyncio.Semaphore(3)
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8)) as client:
        async def recognize(start: float, end: float, audio: bytes) -> dict | None:
            try:
                async with slots:
                    data = await _post(client, "/v1/tools/asr", key, "语音识别", files={"file": ("speech.wav", audio, "audio/wav")})
                speech = data.get("text")
                if not isinstance(speech, str):
                    raise DeepSeekError("DeepSeek 语音识别返回的结果格式无效")
            except DeepSeekError:
                return None
            return {"start": start, "end": end, "text": speech.strip()[:2000]}

        results = await asyncio.gather(*(recognize(*chunk) for chunk in chunks))
    failed = [(start, end) for (start, end, _), item in zip(chunks, results) if item is None]
    return [item for item in results if item and item["text"]], failed


async def complete(
    key: str, prompt: str, content: list[dict] | str, *,
    origin: str = ORIGIN, model: str = MODEL, action: str = "拆解", max_tokens: int = 7000,
) -> str:
    async with httpx.AsyncClient(timeout=httpx.Timeout(100, connect=10)) as client:
        result = await _post(client, "/chat/completions", key, action, origin=origin, json={
            "model": model,
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": content}],
        })
    try:
        choice = result["choices"][0]
        text = choice["message"]["content"]
        if choice.get("finish_reason") == "length" or not isinstance(text, str) or not text.strip():
            raise ValueError("incomplete response")
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        raise DeepSeekError(f"DeepSeek 未返回完整的{action}报告，请重试") from exc
    return text
