"""Host-only Lab defaults. Never read security settings from a Project."""
import json
import os
from pathlib import Path
import stat

FILE = Path.home() / ".local/state/boxa/t3-host-lab/preferences.json"
DEFAULTS = {
    "boxaRuntimeMode": "full-access",
    "hostRuntimeMode": "approval-required",
    "offerHost": False,
    "protectedCheckouts": [],
    "defaultCodexModel": "gpt-6.3-astra",
    "showBranch": True,
    "showUsageLimits": True,
    "showContextWindow": True,
    "claudeContextDisplayLimit": 400000,
    "showRemaining": True,
    "keepComposerContext": True,
}


def load(*, install=False):
    if FILE.resolve() != FILE:
        raise ValueError("Redirected T3 Lab preferences")
    if not FILE.exists():
        if not install:
            return DEFAULTS.copy()
        with FILE.open("x", encoding="utf-8") as out:
            out.write(json.dumps(DEFAULTS, indent=2) + "\n")
    info = FILE.stat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o022 or info.st_size > 8192):
        raise ValueError("Expected a private T3 Lab preferences file")
    data = json.loads(FILE.read_text())
    if not isinstance(data, dict) or any(
        k not in DEFAULTS or type(v) is not type(DEFAULTS[k]) for k, v in data.items()
    ):
        raise ValueError("Invalid T3 Lab preferences")
    config = {**DEFAULTS, **data}
    for path in config["protectedCheckouts"]:
        if (not isinstance(path, str) or not Path(path).is_absolute() or "\0" in path
                or ".." in Path(path).parts):
            raise ValueError("Expected an absolute protected checkout path")
    if not 0 <= config["claudeContextDisplayLimit"] <= 10000000:
        raise ValueError("Invalid Claude context display limit")
    if (config["boxaRuntimeMode"] not in ("full-access", "approval-required")
            or config["hostRuntimeMode"] != "approval-required"
            or not config["defaultCodexModel"].strip()
            or len(config["defaultCodexModel"]) > 120):
        raise ValueError("Invalid Lab model or runtime mode. HOST must be Supervised.")
    return config
