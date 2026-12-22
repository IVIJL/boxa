"""Named safe Git operations the host applies without review (issue 04).

The agent has no write to repository configuration. One operation is
automatic because the host can validate it completely:

``set-upstream BRANCH REMOTE/BRANCH``
    Track ``REMOTE/BRANCH`` from the local ``BRANCH``. Allowed only when
    ``REMOTE`` is a remote of the approved configuration, both refs exist,
    the upstream has the same branch name, and the publication destination
    of ``BRANCH`` does not change. The destination is compared as the push
    URLs Git itself resolves (``git remote get-url --push --all``), so
    ``url.<base>.insteadOf`` and ``pushInsteadOf`` rewrites from every
    configuration scope are included. Any ``includeIf "onbranch:..."`` in
    effect refuses the automatic path: Git reads such config for the branch
    that is checked out, not for the branch a later push runs from.

Every Git call here only reads configuration and refs. None runs hooks,
filters or fsmonitor.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Optional

from . import fsops
from .gitcheck import STORE_NAME, host_git_env, parse_config

__all__ = ["OpRefused", "plan_set_upstream", "host_git_env"]


class OpRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _git(gitdir: str, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "--git-dir", gitdir, "-c", "core.fsmonitor=false", *args],
                          env=env, capture_output=True, timeout=30)


def _push_urls(gitdir: str, env: dict, remote: str) -> Optional[list]:
    proc = _git(gitdir, env, "remote", "get-url", "--push", "--all", "--", remote)
    if proc.returncode != 0:
        return None
    urls = [u for u in proc.stdout.decode("utf-8", "replace").splitlines() if u]
    return sorted(urls) or None


def _effective(gitdir: str, env: dict) -> dict:
    proc = _git(gitdir, env, "config", "--null", "--list")
    out = {}
    for entry in proc.stdout.split(b"\0"):
        if entry:
            key, _, value = entry.partition(b"\n")
            out[key.decode("utf-8", "replace")] = value.decode("utf-8", "replace")
    return out


def _get(cfg: dict, section: str, sub: Optional[str], name: str) -> Optional[str]:
    """Last value of a key; section and name match case-insensitively."""
    found = None
    for key, value in cfg.items():
        s, _, rest = key.partition(".")
        ksub, _, kname = rest.rpartition(".")
        if s.lower() == section and kname.lower() == name and (ksub or None) == sub:
            found = value
    return found


def plan_set_upstream(project: str, branch: str, upstream: str, env: dict) -> tuple:
    """Validate and compute the change. Returns ``(base_bytes, new_bytes, detail)``."""
    gitdir = os.path.join(project, ".git")
    store_cfg = os.path.join(gitdir, STORE_NAME, "config")
    remote, _, ubranch = upstream.partition("/")
    for name in (branch, ubranch):
        if subprocess.run(["git", "check-ref-format", "--branch", name], env=env,
                          capture_output=True, timeout=30).returncode != 0:
            raise OpRefused("bad-name", f"{name!r} is not a valid branch name")
    if ubranch != branch:
        raise OpRefused("different-name",
                        f"the upstream branch {ubranch!r} has a different name than {branch!r}. "
                        "Tracking it could change where a plain `git push` publishes; propose "
                        "the change with `boxa-review git config` for review instead.")
    try:
        base = fsops.read_regular(store_cfg, 1024 * 1024)
    except fsops.FsError:
        base = None
    if base is None:
        raise OpRefused("layout-unavailable", "the Protected store has no configuration file")
    local = parse_config(base)
    if local is None:
        raise OpRefused("layout-unavailable", "the protected configuration cannot be parsed")
    if _get(dict(local), "remote", remote, "url") is None:
        raise OpRefused("unknown-remote",
                        f"{remote!r} is not a remote of the approved configuration. A new remote "
                        "needs review: boxa-review git config remote.<name>.url <url>")
    if _git(gitdir, env, "rev-parse", "--verify", "--quiet",
            f"refs/heads/{branch}^{{commit}}").returncode != 0:
        raise OpRefused("no-branch", f"there is no local branch {branch!r}")
    if _git(gitdir, env, "rev-parse", "--verify", "--quiet",
            f"refs/remotes/{remote}/{ubranch}^{{commit}}").returncode != 0:
        raise OpRefused("no-tracking-ref", f"there is no remote-tracking branch {upstream!r}; "
                                           "fetch it first")
    cfg = _effective(gitdir, env)
    conditional = sorted(k for k in cfg if k.lower().startswith("includeif.onbranch:"))
    if conditional:
        # The configuration Git reads here is the one for the checked-out
        # branch; a push from another branch can read different remotes.
        raise OpRefused("branch-conditional-config",
                        f"the host configuration has branch-conditional includes "
                        f"({', '.join(conditional)}), so the destination of a push depends on "
                        "the branch it runs from and cannot be checked here. That needs review: "
                        f"boxa-review git config branch.{branch}.remote {remote}")
    pinned = _get(cfg, "branch", branch, "pushremote") or _get(cfg, "remote", None, "pushdefault")
    current = _get(cfg, "branch", branch, "remote")
    before = pinned or current or "origin"
    after = pinned or remote
    urls_before = _push_urls(gitdir, env, before)
    urls_after = _push_urls(gitdir, env, after)
    if urls_after is None:
        raise OpRefused("unknown-remote", f"{after!r} has no push URL")
    if urls_before is None:
        raise OpRefused("no-destination",
                        f"{branch!r} has no publication destination yet ({before!r} is not a "
                        "remote), so tracking would create one. That needs review.")
    if urls_before != urls_after:
        raise OpRefused("destination-changes",
                        f"tracking {upstream!r} would make a plain `git push` of {branch!r} "
                        f"publish to {after!r} ({', '.join(urls_after)}) instead of {before!r} "
                        f"({', '.join(urls_before)}). That needs review.")
    if _get(cfg, "branch", branch, "remote") == remote and \
            _get(cfg, "branch", branch, "merge") == f"refs/heads/{ubranch}":
        raise OpRefused("no-change", f"{branch!r} already tracks {upstream!r}")
    tmp = tempfile.mkdtemp(prefix="boxa-review-op-")
    try:
        path = os.path.join(tmp, "config")
        with open(path, "wb") as fh:
            fh.write(base)
        clean = {"PATH": env.get("PATH", "/usr/bin:/bin"), "HOME": tmp, "LC_ALL": "C",
                 "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
        for key, value in ((f"branch.{branch}.remote", remote),
                           (f"branch.{branch}.merge", f"refs/heads/{ubranch}")):
            proc = subprocess.run(["git", "config", "--file", path, key, value], env=clean,
                                  capture_output=True, timeout=30)
            if proc.returncode != 0:
                raise OpRefused("bad-name", "the tracking entry could not be written")
        with open(path, "rb") as fh:
            new = fh.read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    detail = (f"{branch} now tracks {upstream}; a plain push still publishes to "
              f"{after} ({', '.join(urls_after)})")
    return base, new, detail
