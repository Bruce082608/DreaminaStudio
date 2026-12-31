"""Print the hash of every application file in the running container."""
import hashlib
import os

SKIP = {"data", "outputs", "logs", "runtime-home", "web-dist", "__pycache__"}
for folder, names, files in os.walk("/app"):
    names[:] = [name for name in names if name not in SKIP]
    for name in files:
        if name.endswith((".py", ".json")) and not name.startswith(("test_", "._")):
            path = os.path.join(folder, name)
            with open(path, "rb") as handle:
                digest = hashlib.sha256(handle.read().replace(b"\r", b"")).hexdigest()
            print(f"{digest}  {os.path.relpath(path, '/app')}")
