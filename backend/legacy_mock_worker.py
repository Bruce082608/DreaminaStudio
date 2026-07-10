import asyncio
import random
from typing import Any, Dict, List, Optional


async def simulate_mock_video_generation(
    shot_id: str,
    *,
    shots_db: Dict[str, Any],
    mock_videos: List[str],
    step_seconds: float,
    error_rate: float,
    logger: Any,
    cookie_pool: Optional[Dict[str, Any]] = None,
    cookie_id: Optional[str] = None,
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
            if cookie_pool and cookie_id and cookie_id in cookie_pool:
                cookie_pool[cookie_id].failCount = 0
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

        if cookie_pool and cookie_id and cookie_id in cookie_pool:
            cookie = cookie_pool[cookie_id]
            cookie.failCount += 1
            if cookie.failCount >= 3:
                cookie.status = "expired"
                logger.warning("Legacy mock cookie [%s] expired after repeated failures.", cookie.alias)
    except Exception as error:
        logger.error("Unexpected error in mock video generation: %s", error)
        if shot_id in shots_db:
            shots_db[shot_id].status = "failed"
            shots_db[shot_id].error = str(error)
    finally:
        if cookie_pool and cookie_id and cookie_id in cookie_pool:
            cookie_pool[cookie_id].activeTasks = max(0, cookie_pool[cookie_id].activeTasks - 1)


async def legacy_queue_worker(
    *,
    task_queue: asyncio.Queue,
    shots_db: Dict[str, Any],
    cookie_pool: Dict[str, Any],
    mock_videos: List[str],
    step_seconds: float,
    error_rate: float,
    logger: Any,
) -> None:
    logger.warning("Legacy mock queue worker started. Use DREAMINA_ENABLE_LEGACY_MOCK_WORKER only for dev/testing.")
    while True:
        try:
            shot_id = await task_queue.get()
            shot = shots_db.get(shot_id)
            if not shot:
                task_queue.task_done()
                continue

            assigned_cookie_id = None
            if shot.engine == "jimeng":
                available_cookies = []
                while not available_cookies:
                    active_cookies = [cookie for cookie in cookie_pool.values() if cookie.status == "active"]
                    available_cookies = [cookie for cookie in active_cookies if cookie.activeTasks < 2]

                    if not active_cookies:
                        shot.status = "failed"
                        shot.error = "No healthy legacy mock cookies available"
                        logger.warning("Failed to schedule legacy mock shot %s: no healthy cookies.", shot_id)
                        task_queue.task_done()
                        break

                    if not available_cookies:
                        await asyncio.sleep(1)

                if shot.status == "failed":
                    continue

                chosen_cookie = min(available_cookies, key=lambda cookie: cookie.activeTasks)
                chosen_cookie.activeTasks += 1
                assigned_cookie_id = chosen_cookie.id

            asyncio.create_task(
                simulate_mock_video_generation(
                    shot_id,
                    shots_db=shots_db,
                    mock_videos=mock_videos,
                    step_seconds=step_seconds,
                    error_rate=error_rate,
                    logger=logger,
                    cookie_pool=cookie_pool,
                    cookie_id=assigned_cookie_id,
                )
            )
            task_queue.task_done()
        except asyncio.CancelledError:
            break
        except Exception as error:
            logger.error("Error in legacy mock queue worker: %s", error)
            await asyncio.sleep(1)
