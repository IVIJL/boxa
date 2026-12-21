"""Fixed maintenance operations for the authenticated loopback panel."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess as sp
import tempfile

import t3

HERE = Path(__file__).resolve().parent
CLAUDE = Path.home() / ".local/bin/claude"
SEMVER = r"[0-9]+\.[0-9]+\.[0-9]+"
FAILURES = (OSError, ValueError, KeyError, TypeError, RuntimeError, sp.SubprocessError)


class MaintenanceError(Exception):
    pass


# The release feed is discovery only. New runtime digests require a
# separately reviewed Boxa change before the old web can install them.
REVIEWED_RELEASES = {t3.VERSION:t3.SHA256}


def newer(version, old):
    return tuple(map(int, version.split("."))) > tuple(map(int, old.split(".")))


def containers(all_states=False):
    args = ("-a",) if all_states else ()
    rows = t3.output("docker", "ps", *args, "--no-trunc", "--filter", "name=^/boxa-",
                     "--filter", "volume=/opt/t3", "--format", "{{.ID}} {{.Names}}", timeout=8)
    return [row.split() for row in rows.splitlines()]


def targets():
    result = []
    for cid, name in containers():
        info = t3.inspect_container(name)
        if not info or info[:2] != (cid, True):
            continue
        mounts = info[2]
        npm = mounts.get("/usr/local/share/npm-global", {})
        if (mounts.get("/opt/t3", {}).get("RW") is False
                and mounts.get(t3.HOME, {}).get("Name") == name + "-t3"
                and npm.get("Name") == "boxa-npm-global" and npm.get("RW")):
            result.append((cid, name.removeprefix("boxa-")))
    return result


def inside(cid, file, *args, timeout):
    result = sp.run(["docker", "exec", "-i", "-u", "node", "-w", "/tmp", cid, *args],
                    input=(HERE / file).read_bytes(), capture_output=True, timeout=timeout, check=True)
    return json.loads(result.stdout)


def codex(cid, version=None):
    args = (version,) if version else ()
    return inside(cid, "t3_codex.py", "/usr/bin/python3", "-I", "-", *args,
                  timeout=260 if version else 35)


def claude(update=False):
    # The Linux installation is bind-mounted read-only in each Container.
    # Run only the host's own native executable, outside any checkout.
    binary = CLAUDE.resolve(strict=True)
    if (binary.parent != Path.home() / ".local/share/claude/versions"
            or not binary.is_file() or not re.fullmatch(SEMVER, binary.name)):
        raise ValueError("Unsupported Claude installation")
    if update:
        with tempfile.TemporaryDirectory() as work:
            sp.run([CLAUDE, "update"], cwd=work, stdin=sp.DEVNULL, stdout=sp.DEVNULL,
                   stderr=sp.DEVNULL, timeout=240, check=True)
        return claude()
    return binary.name


def upstream():
    data = json.loads(t3.output("curl", "-qfsS", "--max-time", "12",
                               "https://api.github.com/repos/pingdotgg/t3code/releases/latest",
                               timeout=15))
    version = data["tag_name"].removeprefix("v")
    if data["prerelease"] or data["draft"] or not re.fullmatch(SEMVER, version):
        raise ValueError("Unsupported T3 release")
    for item in data["assets"]:
        if item["name"] == f"t3-{version}-linux-x64.tar.gz":
            digest = item.get("digest") or ""
            if re.fullmatch("sha256:[0-9a-f]{64}", digest):
                return version, digest[7:]
    raise ValueError("Missing verified release")


def versions():
    result = {"t3": {"current": t3.active_release()[0]}, "claude": {}, "codex": {}, "count": 0}
    try:
        result["claude"]["current"] = claude()
    except FAILURES:
        pass
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(upstream)
        try:
            active = targets()
            result["count"] = len(active)
            if active:
                result["codex"] = codex(active[0][0])
        except FAILURES:
            result["codex"]["error"] = True
        try:
            version, digest = future.result()
            if REVIEWED_RELEASES.get(version) == digest:
                result["t3"]["latest"] = version
        except FAILURES:
            pass
    return result


def refresh(active, tool, version=None):
    def one(target):
        cid, name = target
        try:
            info = inside(cid, "t3_refresh.cjs", "/usr/local/bin/node", "-",
                          "codex" if tool == "codex" else "claudeAgent", timeout=70)["after"]
            if (info["status"] == "ready" and info["models"]
                    and (not version or info["version"] == version)):
                return {"name": name, "version": info["version"], "models": info["models"]}
        except FAILURES:
            pass
        return {"name": name, "error": True}

    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(one, active))


def install_t3(expected, client):
    try:
        release = upstream()
        if REVIEWED_RELEASES.get(release[0]) != release[1]:
            raise MaintenanceError("Tato verze T3 zatím nemá ověřený otisk v Boxě.")
        if release[0] != expected or not newer(expected, t3.active_release()[0]):
            raise MaintenanceError("Nabídka verzí se změnila. Obnov seznam.")
        if containers(True):
            raise MaintenanceError("Nejdřív dokonči práci a zastav Boxy s T3 přes boxa stop bez --clean.")
        root = t3.runtime(release) / "client"
        prepared = client.prepare(root, release)
        with t3.lock("t3-release"):
            if containers(True):
                raise MaintenanceError("Mezitím se spustila Boxa s T3. Aktualizaci zopakuj po zastavení.")
            tmp = t3.ACTIVE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": expected, "sha256": release[1]}))
            tmp.replace(t3.ACTIVE)
            client.assets = prepared
        return {"current": expected, "projects": []}
    except FAILURES:
        raise MaintenanceError("Vydání T3 nelze stáhnout, ověřit nebo použít s tímto webem. "
                               "Původní verze zůstala aktivní.") from None


def maintain(body, client):
    tool, action = body.get("tool"), body.get("action")
    if tool not in ("codex", "claude", "t3") or action not in ("refresh", "update"):
        raise ValueError()
    version = body.get("version")
    needs_version = action == "update" and tool != "claude"
    if (set(body) != ({"tool", "action", "version"} if needs_version else {"tool", "action"})
            or (needs_version and (not isinstance(version, str) or not re.fullmatch(SEMVER, version)))):
        raise ValueError()
    if tool == "t3":
        if action != "update":
            raise ValueError()
        return install_t3(version, client)
    active = targets()
    current = None
    if tool == "codex" and not active:
        raise MaintenanceError("Otevři nejdřív alespoň jeden projekt v T3.")
    if action == "update":
        try:
            current = codex(active[0][0], version)["current"] if tool == "codex" else claude(True)
        except FAILURES:
            if tool == "claude":
                raise MaintenanceError("Aktualizace Clauda se nezdařila. Ověř instalaci na hostu.") from None
            raise MaintenanceError("Codex se nepodařilo aktualizovat. Ověř přístup Boxy k npm "
                                   "a znovu načti dostupné verze.") from None
    return {"current": current, "projects": refresh(active, tool, current)}
