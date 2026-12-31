"""Zexi price snapshot (CNY, 2026-12-14). Site quotes are fixed at submission.

/v1/models describes entitlement, not the account's settlement prices. Keep
these estimates separate from the usage receipt and from official Ark prices.
"""
import math

try:
    from . import billing
except ImportError:  # pragma: no cover
    import billing


def _rates(unit, **prices):
    return {"unit": unit, "rates": {
        resolution: value if isinstance(value, tuple) else (value, value)
        for resolution, value in prices.items()
    }}


def _token(tiers, *resolutions):
    return _rates("token", **dict.fromkeys(resolutions, tiers))


# Each pair is (without video reference, with video reference). Token rates
# are per million. The two standard aliases only publish a base estimate
# without authenticated tiers. Do not infer a discount for video references.
ZEXI_PRICING = {
    "zexi_seedance-select-2.0": _rates("second", **{
        "480p": (.231, .253), "720p": (.497, .544), "1080p": (1.239, 1.356), "4k": (2.527, 2.799)}),
    "zexi_seedance-select-2.5": _rates("second", **{
        "480p": (.336, .363), "720p": (.756, .816), "1080p": (1.871, 2.012), "4k": (3.013, 4.2)}),
    "zexi_seedance-select-fast": _rates("second", **{"480p": (.186, .199), "720p": (.4, .428)}),
    "zexi_seedance-select-flash": _rates("second", **{"480p": (.221, .242), "720p": (.497, .544)}),
    "zexi_seedance-select-mini": _rates("second", **{"480p": (.116, .127), "720p": (.248, .272)}),
    "zexi_doubao-seedance-2-0-fast-260128": _token((14.8, 8.8), "480p", "720p"),
    "zexi_doubao-seedance-2-0-mini-260615": _token((6.9, 4.2), "480p", "720p"),
    "zexi_doubao-seedance-2-5-flash-261115": _token((32.87018, 20.191682), "720p", "1080p"),
    "zexi_doubao-seedance-2.0": _token(32.87018, "480p", "720p"),
    "zexi_doubao-seedance-2.5": _token(50.244418, "480p", "720p", "1080p"),
    "zexi_magi-2": _rates("second", **{"1080p": .49}),
    "zexi_minimax-h3": _rates("request", **{"720p": 1}),
    "zexi_doubao-seedance-2.0-mini": _token((6.9, 4.2), "480p", "720p"),
    "zexi_minimax-h3-fast-480p": _rates("request", **{"480p": .21}),
    "zexi_minimax-h3-fast-608p": _rates("request", **{"608p": .315}),
    "zexi_minimax-h3-quick-768p": _rates("request", **{"720p": 1.26}),
    "zexi_minimax-h3-quick-economy-1088p": _rates("request", **{"1080p": 1.26}),
    "zexi_minimax-h3-high-768p": _rates("request", **{"720p": 2.94}),
    "zexi_minimax-h3-high-economy-1440p": _rates("request", **{"2k": 3.36}),
    "zexi_sd2.5-速抛": _rates("second", **{"720p": .92232}),
    "zexi_wan3.0-video": _rates("combined", **{"480p": .12, "720p": .24, "1080p": .48}),
    "zexi_wan3.0-video-prime": _rates("combined", **{"480p": .2565, "720p": .513, "1080p": 1.026}),
    "zexi_happywan": _rates("combined", **{"480p": .15, "720p": .3, "1080p": .6}),
    "zexi_happywan-prime": _rates("combined", **{"480p": .257142, "720p": .514286, "1080p": 1.028571}),
}


def zexi_cost_yuan(model, resolution, ratio, duration, input_video_seconds=0.0, usage=None):
    """Quote from request parameters, or value actual usage when provided."""
    usage = usage or {}
    if model == "zexi_wan3.0-video-prime" and usage.get("served_model") == "wan3.0-video":
        model = "zexi_wan3.0-video"
    spec = ZEXI_PRICING[model]
    seconds = float(input_video_seconds or 0)
    rate = spec["rates"][resolution.lower()][int(seconds > 0)]
    if spec["unit"] == "request":
        return rate
    if spec["unit"] == "token":
        tokens = usage.get("completion_tokens") or usage.get("total_tokens")
        if not tokens:
            tokens = billing.ark_estimated_tokens(resolution, ratio, int(duration), seconds)
        return float(tokens) * rate / 1_000_000
    billed = usage.get("billing_seconds")
    if billed is None:
        billed = float(usage.get("output_video_duration") or duration)
        if spec["unit"] == "combined":
            seconds = float(usage.get("input_video_duration", seconds))
            if model.startswith("zexi_happywan"):
                billed += math.floor(seconds + .5)
            else:
                billed += math.ceil(seconds)
    return float(billed) * rate


def zexi_credit_cost(request, input_video_seconds, pricing):
    cost = zexi_cost_yuan(request.model, request.resolution, request.ratio,
                          request.duration, input_video_seconds)
    return max(pricing.zexiMinimumCredits, math.ceil(cost * pricing.zexiCreditsPerYuan - 1e-9))
