"""Measure the additional local I/O of verified delivery and upscales using a synthetic file.

Run from the repository root. No media decoder, CLI or network services run.
This is a warm filesystem benchmark, not a provider latency measurement.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import statistics
import sys
import tempfile
import time
import tracemalloc


async def measure(root: Path, mib: int, samples: int) -> dict:
    from backend import agent_service, app_config, upload_service
    from backend.schemas import AgentRun, Shot

    assert app_config.DATA_DIR.resolve() == root
    run = AgentRun(id="benchmark", userId="local", userEmail="test@example.test", idea="synthetic",
                   duration=5, style="", ratio="16:9", createdAt=1, updatedAt=1)
    shot = Shot(id="local-benchmark", prompt="synthetic")
    source = app_config.OUTPUTS_DIR / run.id / shot.id / "synthetic.mp4"
    source.parent.mkdir(parents=True, exist_ok=True)
    chunk = bytes(range(256)) * 4096
    with source.open("wb") as stream:
        for _ in range(mib):
            stream.write(chunk)
    saved = None
    fingerprint = []
    snapshot = []
    urls = [agent_service.local_path_to_output_url(source)]
    shot.videoUrl = urls[0]
    shot.mediaUrls = urls
    paths_only = []
    checked = []
    for index in range(samples + 2):
        traced = index == samples + 1
        if traced:
            tracemalloc.start()
        start = time.perf_counter()
        digest, _ = await asyncio.to_thread(upload_service.fingerprint_video, source)
        shot.sourceMediaDigest = digest
        hashed = time.perf_counter()
        async with agent_service._verified_upscale_source(shot, source) as staged:
            assert staged.parent == upload_service.staging_directory()
            assert staged.stat().st_size == mib * 1024**2
            assert saved is None or staged == saved
            saved = staged
        end = time.perf_counter()
        assert not staged.exists()
        paths_start = time.perf_counter()
        assert await asyncio.to_thread(agent_service._checkpoint_paths_valid, run, shot, source.parent, "video", urls)
        accepted_at = time.perf_counter()
        shot.receivedMediaDigests = await asyncio.to_thread(agent_service._local_media_digests, urls)
        assert shot.receivedMediaDigests == [digest]
        assert await asyncio.to_thread(agent_service._checkpoint_files_available, run, shot, source.parent, "video", urls)
        verified_at = time.perf_counter()
        if traced:
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
        elif index:
            fingerprint.append((hashed - start) * 1000)
            snapshot.append((end - hashed) * 1000)
            paths_only.append((accepted_at - paths_start) * 1000)
            checked.append((verified_at - accepted_at) * 1000)
    leftovers = list(upload_service.staging_directory().iterdir())
    assert not leftovers
    return {
        "sourceMiB": mib,
        "samples": samples,
        "fingerprintMedianMs": round(statistics.median(fingerprint), 3),
        "snapshotWithCleanupMedianMs": round(statistics.median(snapshot), 3),
        "pathCheckOnlyMedianMs": round(statistics.median(paths_only), 3),
        "recordAndVerifyDeliveryMedianMs": round(statistics.median(checked), 3),
        "temporaryMiB": mib,
        "peakPythonKiB": round(peak / 1024, 1),
        "remainingFiles": len(leftovers),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mib", type=int, default=64)
    parser.add_argument("--samples", type=int, default=7)
    args = parser.parse_args()
    if min(args.mib, args.samples) < 1 or not Path("backend/upload_service.py").is_file():
        parser.error("run from the repository root with positive --mib and --samples")
    sys.path.insert(0, str(Path.cwd()))
    with tempfile.TemporaryDirectory(prefix="dreamina-upscale-benchmark-") as tmp:
        root = Path(tmp).resolve()
        for key in tuple(os.environ):
            if key.startswith(("DREAMINA_", "OPENAI_", "JIMENG_", "DEEPSEEK_")):
                del os.environ[key]
        os.environ.update(ENV="development", DREAMINA_DATA_DIR=str(root))
        print(json.dumps(asyncio.run(measure(root, args.mib, args.samples)), indent=2))


if __name__ == "__main__":
    main()
