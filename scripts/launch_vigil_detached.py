from __future__ import annotations

import os
import subprocess
from pathlib import Path

project = Path(__file__).resolve().parents[1]
home = Path.home()
log_path = Path("/tmp/vigil-coder.log")
command = [
    str(project / ".venv" / "bin" / "vigil"),
    "web",
    "--host",
    "127.0.0.1",
    "--port",
    "8791",
    "--lang",
    "ja",
    "--no-browser",
    "--demesne",
    str(home / ".local" / "share" / "vigil"),
]
environment = os.environ.copy()
environment["VIGIL_ACTION_WORKSPACE"] = str(home / "Desktop" / "VIGIL Coder")
with log_path.open("w", encoding="utf-8") as log_file:
    process = subprocess.Popen(
        command,
        cwd=project,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
print(process.pid)
