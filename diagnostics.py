"""Write local, opt-in diagnostics using a fixed vocabulary, never raw log lines."""
from __future__ import annotations

import json
import platform
import re
from tempfile import NamedTemporaryFile

from preferences import ENCODERS


def _recent_errors(folder):
    codes = ("Scan failed", "Request failed", "Export failed", "Encoder probe failed",
             "Unable to save cut preferences")
    try:
        with (folder / "app.log").open("rb") as stream:
            stream.seek(max(0, stream.seek(0, 2) - 65536))
            text = stream.read(65536).decode("utf-8", "replace")
    except OSError:
        return {}
    # Never copy free text, traces, timestamps, paths, exception messages or clip names.
    return {code: len(re.findall(r"^(?:WARNING|ERROR):root:" + re.escape(code) + r"\r?$", text, re.M))
            for code in codes}


def save_diagnostics(folder, status, data_dir):
    def state(source):
        item = source.get("state")
        return item if item in ("idle", "paused", "error", "running", "done", "analyzing",
                               "exporting", "waiting", "watching", "stopped") else "unknown"

    settings = status["settings"]
    available = (settings.get("capabilities") or {}).get("available", [])
    report = dict(
        format=1, app="Clip Archive", version=status["version"],
        system=platform.system(), runtime=platform.python_version(), desktop=bool(status["desktop"]),
        encoders=[k for k in ENCODERS if k in available],
        selectedEncoder=settings["encoder"] if settings["encoder"] in ENCODERS else "unknown",
        scanFailed=bool(status["error"]), checkFailed=bool(settings["updateError"]),
        update=state(settings["download"]), analysis=state(status["analysis"]),
        automatic=state(status["automation"]), export=state(status["job"]),
        recentErrors=_recent_errors(data_dir),
    )
    with NamedTemporaryFile(mode="w", encoding="utf-8", prefix="Clip-Archive-diagnostics-",
                            suffix=".json", dir=folder, delete=False) as out:
        json.dump(report, out, indent=2)
    return dict(report=report)
