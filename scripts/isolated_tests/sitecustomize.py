"""Opt-in guard for run_isolated_backend.py and its Python subprocesses."""
from pathlib import Path
import shlex
import sys


def _test_io_guard(event, args):
    if event in {"socket.connect", "socket.getaddrinfo"}:
        address = args[1] if event == "socket.connect" else args[0]
        host = address[0] if isinstance(address, tuple) else address
        if host not in (None, "", "localhost", "127.0.0.1", "::1"):
            raise OSError("Isolated backend tests allow only loopback connections")
    elif event == "subprocess.Popen":
        executable, command = args[:2]
        if not executable:
            # Windows may provide only the quoted command line.
            executable = shlex.split(command, posix=False)[0].strip('"') if isinstance(command, str) else command[0]
        if Path(str(executable)).stem.lower() in {"dreamina", "jimeng", "jimeng-novel", "claude", "codex", "dsh"}:
            raise OSError("Isolated backend tests must use a fake CLI")


sys.addaudithook(_test_io_guard)
ISOLATION_ACTIVE = True
