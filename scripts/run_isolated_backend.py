"""Run the backend suite or selected unittest targets without developer settings.

This is a test guard for trusted project code, not a security sandbox for
untrusted code. Python subprocesses inherit it unless they ignore PYTHONPATH.
The normal fake CLI scripts and local ffmpeg/ffprobe remain available.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
GUARD = Path(__file__).resolve().with_name("isolated_tests")
DEFAULT_TESTS = ["discover", "-s", "backend", "-p", "test_*.py", "-v"]
PRIVATE_PREFIXES = (
    "DREAMINA_", "JIMENG_", "OPENAI_", "DEEPSEEK_", "DASHSCOPE_", "ANTHROPIC_",
    "TENCENTCLOUD_", "MINIMAX_", "ARK_", "ZEXI_", "COMFY_", "VITE_", "SMTP_",
)


def main():
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(PRIVATE_PREFIXES)}
    with tempfile.TemporaryDirectory(prefix="dreamina-unittest-") as directory:
        base = Path(directory).resolve()
        home = base / "home"
        home.mkdir()
        env.update(
            ENV="development", CI="true", DREAMINA_DATA_DIR=str(base / "data"),
            HOME=str(home), USERPROFILE=str(home), TOKEN_POOL_FILE=str(home / "token-pool.json"),
            APPDATA=str(home / "AppData" / "Roaming"), LOCALAPPDATA=str(home / "AppData" / "Local"),
            XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local" / "share"),
            PYTHONPATH=str(GUARD), PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8",
        )
        return subprocess.call([sys.executable, __file__, "--isolated-child", *(sys.argv[1:] or DEFAULT_TESTS)],
                               cwd=ROOT, env=env)


if __name__ == "__main__":
    if sys.argv[1:2] != ["--isolated-child"]:
        sys.exit(main())
    # An import failure in sitecustomize would otherwise only be a warning.
    guard = sys.modules.get("sitecustomize")
    if not getattr(guard, "ISOLATION_ACTIVE", False) or Path(guard.__file__).resolve().parent != GUARD:
        sys.exit("Test guard inactive")
    import unittest

    sys.path.insert(0, str(ROOT))
    del sys.argv[1]
    unittest.main(module=None)
