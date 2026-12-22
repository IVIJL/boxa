"""Host-only Lab defaults. Never read security settings from a Project."""
import json
import os
import stat
import tempfile
from pathlib import Path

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


def _read(file,defaults,install):
    if file.resolve() != file:
        raise ValueError("Redirected T3 Lab preferences")
    if not file.exists():
        if not install:
            return defaults.copy()
        with file.open("x", encoding="utf-8") as out:
            out.write(json.dumps(defaults, indent=2) + "\n")
    info = file.stat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o022 or info.st_size > 8192):
        raise ValueError("Expected a private T3 Lab preferences file")
    data = json.loads(file.read_text())
    if not isinstance(data, dict) or any(
        k not in defaults or type(v) is not type(defaults[k]) for k, v in data.items()
    ):
        raise ValueError("Invalid T3 Lab preferences")
    return {**defaults, **data}


BROWSERS = ("system", "chrome-app")
DESKTOP_DEFAULTS = {"hostComposerMode":"approval-required", "windowsBrowser":"system", "linuxBrowser":"system"}


def select_browser(key, choice, available):
    """Only a shortcut install may seed a new desktop or change an explicit choice."""
    file = FILE.with_name("desktop.json")
    current = desktop()
    if choice == "auto" and (file.exists() or FILE.exists()):
        return
    if choice != "system":
        if available():
            choice = "chrome-app"
        elif choice == "chrome-app":
            raise RuntimeError("Chrome app mode is unavailable. Install Chrome or choose --browser system.")
        else:
            choice = "system"
    if file.exists() and current[key] == choice:
        return
    options = {name:current[name] for name in DESKTOP_DEFAULTS}
    options[key] = choice
    with tempfile.NamedTemporaryFile(mode="w", dir=file.parent, delete=False) as out:
        json.dump(options, out, indent=2)
        out.write("\n")
    Path(out.name).replace(file)


def desktop(*, install=False):
    """The web composer may opt into Auto. Never change server or import policy."""
    config = load(install=install)
    options = _read(FILE.with_name("desktop.json"), DESKTOP_DEFAULTS, install)
    if (options["hostComposerMode"] not in ("approval-required","auto")
            or options["windowsBrowser"] not in BROWSERS or options["linuxBrowser"] not in BROWSERS):
        raise ValueError("Invalid Lab desktop mode or browser")
    return {**config, **options}


def load(*, install=False):
    config = _read(FILE,DEFAULTS,install)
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
