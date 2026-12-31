import asyncio
import random
from typing import Any, Dict, List


async def simulate_mock_video_generation(
    shot_id: str,
    *,
    shots_db: Dict[str, Any],
    mock_videos: List[str],
    step_seconds: float,
    error_rate: float,
    logger: Any,
) -> None:
    try:
        shot = shots_db.get(shot_id)
        if not shot:
            return

        shot.status = "generating"
        shot.progress = 0
        shot.error = None

        delay_per_step = max(step_seconds, 0.01)
        for step in range(1, 11):
            await asyncio.sleep(delay_per_step)
            shot.progress = int((step / 10) * 100)
            logger.info("Mock shot %s progress: %s%%", shot_id, shot.progress)

        if random.random() > min(max(error_rate, 0), 1):
            shot.status = "completed"
            shot.videoUrl = random.choice(mock_videos)
            shot.caption = shot.prompt.split(",")[-1].strip() if shot.prompt else "Mock video"
            return

        shot.status = "failed"
        shot.progress = 0
        errors = {
            "jimeng": "Jimeng mock concurrency limit exceeded",
            "kling": "Mock queue overflow",
            "hunyuan": "Mock GPU memory exhausted",
        }
        shot.error = errors.get(shot.engine, "Unknown mock upstream error")
        logger.error("Mock shot %s failed: %s", shot_id, shot.error)
    except Exception as error:
        logger.error("Unexpected error in mock video generation: %s", error)
        if shot_id in shots_db:
            shots_db[shot_id].status = "failed"
            shots_db[shot_id].error = str(error)
