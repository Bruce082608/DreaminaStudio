"""Small filesystem helpers shared by persistence modules."""
import json
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("dreamina_backend")

def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_file = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    with temp_file.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
        file.flush()
        os.fsync(file.fileno())
    os.chmod(temp_file, 0o600)
    os.replace(temp_file, path)

def quarantine_corrupt_json(path: Path, error: Exception) -> None:
    if not path.exists():
        return
    quarantine_path = path.with_name(f"{path.name}.corrupt-{int(time.time())}-{secrets.token_hex(4)}")
    try:
        os.replace(path, quarantine_path)
        logger.warning("Quarantined corrupt JSON file %s to %s: %s", path, quarantine_path, error)
    except OSError as quarantine_error:
        logger.error("Failed to quarantine corrupt JSON file %s: %s", path, quarantine_error)

