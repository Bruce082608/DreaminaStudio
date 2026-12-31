"""Round-trip built artifacts through the production routes inside TestClient.

This process has no server URL or publication credentials. The router is mounted
on a temporary FastAPI instance with private SQLite, upload and OTA directories.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient


def check(root: Path, apk: Path, exe: Path, dist: Path):
    for key in list(os.environ):
        if key.startswith(("DREAMINA_", "OPENAI_", "DEEPSEEK_", "JIMENG_")):
            del os.environ[key]
    token = secrets.token_hex(24)
    os.environ.update(
        ENV="development", DREAMINA_DATA_DIR=str(root),
        DREAMINA_RELEASE_UPLOAD_TOKEN=token, DREAMINA_WEB_DIST_DIR=str(dist),
    )
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from backend import app_config
    from backend.routes.app_release_routes import router

    assert app_config.DATA_DIR.resolve() == root and not app_config.DATABASE_URL
    assert app_config.APP_RELEASES_DIR.parent.resolve() == app_config.APP_OTA_DIR.parent.resolve() == root
    app = FastAPI()
    app.include_router(router, prefix="/api")
    stats = {}
    with TestClient(app, follow_redirects=False) as client:
        headers = {"X-Release-Token": token}
        for platform, field, package in (("android", "apk", apk), ("desktop", "exe", exe)):
            with package.open("rb") as stream:
                response = client.post(
                    f"/api/admin/app-releases/{platform}", headers=headers,
                    data={"versionCode": "3", "versionName": "local-qa"},
                    files={field: (package.name, stream, "application/octet-stream")},
                )
            response.raise_for_status()
            record = response.json()["current"]
            latest = client.get(f"/api/app/{platform}/latest?currentVersionCode=2").json()
            assert latest["hasUpdate"] and latest["latest"]["downloadUrl"] == record["downloadUrl"]
            url = record["downloadUrl"]
            assert url.startswith("/api/app/")
            download = client.get(url)
            download.raise_for_status()
            assert len(download.content) == record["fileSize"] == package.stat().st_size
            assert download.content == package.read_bytes()
            assert hashlib.sha256(download.content).hexdigest() == record["sha256"]
            stats[field] = {"bytes": len(download.content), "sha256": record["sha256"]}
        response = client.post("/api/admin/app-releases/android/ota/publish-live", headers=headers, json={})
        response.raise_for_status()
        ota = response.json()["otaCurrent"]
        assert not response.json()["webDist"]["hasUnpublishedChanges"]
        for platform in ("android", "desktop"):
            latest = client.get(f"/api/app/{platform}/latest?currentVersionCode=2&currentWebVersion=0").json()
            assert latest["ota"]["hasUpdate"] and latest["ota"]["latest"]["sha256"] == ota["sha256"]
            bundle = client.get(f"/api/app/{platform}/ota/{ota['fileName']}")
            bundle.raise_for_status()
            assert hashlib.sha256(bundle.content).hexdigest() == ota["sha256"]
        with zipfile.ZipFile(io.BytesIO(bundle.content)) as archive:
            assert archive.testzip() is None
            assert "index.html" in archive.namelist() and len(archive.namelist()) == ota["fileCount"]
            for name in archive.namelist():
                local = (dist / name).resolve()
                assert local.is_relative_to(dist) and not name.startswith("downloads/")
                assert archive.read(name) == local.read_bytes()
        stats["ota"] = {"files": ota["fileCount"], "bytes": len(bundle.content), "sha256": ota["sha256"]}
    with app_config.get_state_store().connection() as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--dist", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="dreamina-release-test-") as temp:
        check(Path(temp).resolve(), args.apk, args.exe, args.dist.resolve())
