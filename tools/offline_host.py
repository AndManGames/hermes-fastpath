"""Run both SDK smoke modes with an explicit disposable Hermes Python and source root."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

python, source = (Path(arg).resolve(strict=True) for arg in sys.argv[1:])
for mode in ([], ["--host"]):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "COMSPEC") if k in os.environ}
        env.update(
            dict.fromkeys(
                ("HOME", "HERMES_HOME", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA"),
                tmp,
            )
        )
        env.update(
            PATH=os.pathsep.join([str(python.parent), os.defpath]),
            PYTHONDONTWRITEBYTECODE="1",
            NO_PROXY="*",
        )
        subprocess.run(  # noqa: S603 - explicit disposable interpreter
            [python, "-X", "utf8", "-IB", source / "tests/hermes_smoke.py", *mode],
            env=env,
            cwd=tmp,
            timeout=120,
            check=True,
        )
