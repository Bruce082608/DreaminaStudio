"""Authoritative creation capability and pricing contract builder."""

try:
    from . import dreamina_capabilities as c, billing as b
    from . import zexi_catalog, zexi_pricing
except ImportError:  # pragma: no cover - flat layout fallback
    import dreamina_capabilities as c, billing as b
    import zexi_catalog, zexi_pricing


_REFERENCE_FIELDS = {
    'requires_visual': 'requiresVisual', 'media_duration': 'mediaDuration',
    'requires_image': 'requiresImage', 'with_video': 'withVideo',
    'max_total_video_seconds': 'maxTotalVideoSeconds', 'min_output_with_video': 'minOutputWithVideo',
}


def build_creation_contract() -> dict:
    """Build the creation capability and pricing contract payload."""
    return {
        'version': 1,
        'imageRatioOptions': c.IMAGE_RATIOS, 'videoRatioOptions': c.VIDEO_RATIOS,
        'imageModelOptions': [{'value': model, 'label': c.MODEL_LABELS.get(model) or 'Seedream ' + model.replace('Pro',' Pro'), 'resolutions': resolutions} for model,resolutions in c.TEXT2IMAGE_RESOLUTIONS.items()],
        'image2imageModels': list(c.task_models('image2image')),
        'imageModelReferenceLimits': c.IMAGE_MODEL_REFERENCE_LIMITS,
        'modelLabels': c.MODEL_LABELS,
        'imageUpscaleResolutions': c.IMAGE_UPSCALE_RESOLUTIONS,
        'customSizeLimits': {key: {'minSide': value['min_side'], 'maxSide': value['max_side'], 'maxPixels': value['max_pixels']} for key,value in c.CUSTOM_SIZE_LIMITS.items()},
        'videoModelSpecs': c.TEXT2VIDEO_MODELS,
        'videoTaskModels': {key: list(c.task_models(key)) for key in ('text2video','image2video','frames2video','multimodal2video')},
        'multimodalReferenceLimits': {
            key: {_REFERENCE_FIELDS.get(field, field): value for field, value in spec.items()}
            for key, spec in c.MULTIMODAL_REFERENCE_LIMITS.items()
        },
        'multiframeImageRange': c.MULTIFRAME_IMAGE_RANGE, 'multiframeSegmentDurationRange': c.MULTIFRAME_SEGMENT_DURATION_RANGE,
        'multiframeMinTotalDuration': c.MULTIFRAME_MIN_TOTAL_DURATION, 'multiframeDefaultSegmentDuration': c.MULTIFRAME_DEFAULT_SEGMENT_DURATION,
        'generateNumRange': c.GENERATE_NUM_RANGE, 'image2imageInputRange': c.IMAGE2IMAGE_INPUT_RANGE,
        'defaultTaskModels': c.DEFAULT_MODELS,
        'modelProviders': c.MODEL_PROVIDERS,
        'videoModelRatios': c.MODEL_VIDEO_RATIOS,
        'imageModelRatios': c.MODEL_IMAGE_RATIOS,
        'ratioRequiredModels': sorted(c.RATIO_REQUIRED_MODELS),
        'zexiModels': zexi_catalog.ZEXI_MODELS,
        'zexiPricing': zexi_pricing.ZEXI_PRICING,
        'novel': {
            'generateNumRange': c.NOVEL_GENERATE_NUM_RANGE,
            'draftModel': c.NOVEL_DRAFT_MODEL,
            'finalizeModel': c.NOVEL_FINALIZE_MODEL,
            'draftFinalModels': c.NOVEL_DRAFT_FINAL_MODELS,
            'upscaleModel': c.NOVEL_UPSCALE_MODEL,
            'finalizeResolution': c.VIDEO_FINALIZE_RESOLUTION,
            'upscaleResolutions': c.VIDEO_UPSCALE_RESOLUTIONS,
            'upscaleModes': c.VIDEO_UPSCALE_MODES,
            'upscaleModeTargets': c.VIDEO_UPSCALE_MODE_TARGETS,
        },
        'arkPricing': {
            'tokenPricesYuanPerMillion': b.ARK_TOKEN_PRICES_YUAN_PER_MILLION,
            'outputPixels': b.ARK_OUTPUT_PIXELS,
            'fps': b.ARK_FPS,
            'minInputVideoSeconds': b.ARK_MIN_INPUT_VIDEO_SECONDS,
        },
        'minimaxPricing': {
            'pricesFen': b.MINIMAX_PRICES_FEN,
            'freeImages': b.MINIMAX_FREE_IMAGES,
            'defaultFreeImages': b.MINIMAX_DEFAULT_FREE_IMAGES,
        },
    }
