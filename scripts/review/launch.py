"""The launcher's side of the Git protection (ADR 0040, issue 13).

``docker-run.sh`` calls this on the host through ``lib/protection.sh``:

  plan --platform P PROJECT   Decide whether PROJECT's Container is protected
                              and print the mounts as JSON. Exit 1 with the
                              reason when the start must stop.
  rebase-warning PROJECT      At Container start: the rebase check of issue 12.
                              With a terminal it prints the DANGER block,
                              without one (T3) it sends the danger
                              notification. It never blocks the start.

The opt-in is a ``git-store`` target for the Project in the host review
policy, which no Container can write. The manifest in
``.git/boxa-protected`` is written by the checkout's own files, so it only
has to agree with the policy; it never turns the protection on by itself.

:func:`protection_mounts` is the one place that assembles the protection
mounts of a Container. The profile mounts of issue 05 belong there too.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Optional

from . import gitlayout
from .cli import _loud, _print_danger
from .paths import LocationError, Paths, check_locations, default_paths
from .platform import Platform, RealPlatform
from .policy import PolicyError, channel_id, load_policy
from .service import rebase_alert

__all__ = ["Refused", "PROTECTION_ENV", "OUTBOX_IN_CONTAINER", "plan", "protection_mounts",
           "rebase_warning", "main"]

# Set on the Container by the launcher. The Container root phase pins the
# layout only when it is set, so the checkout alone never asks for it.
PROTECTION_ENV = "BOXA_GIT_PROTECTION"
OUTBOX_IN_CONTAINER = "/run/boxa-review/outbox"
# Platforms with host evidence for the layout and the pins. Unsupported means
# unmeasured: native Linux is expected to work and macOS is uncertain.
SUPPORTED_PLATFORMS = ("wsl2",)
_PLATFORM_LABELS = {"linux": "native Linux", "macos": "macOS"}


class Refused(Exception):
    """The start must stop; the message says why and how to fix it."""


def _git_store_target(policy, key: str):
    project = policy.projects.get(key)
    if project is None:
        return None
    for target in project.targets.values():
        if target.kind == "git-store":
            return target
    return None


def protection_mounts(key: str, paths: Paths) -> dict:
    """Docker arguments and required mount points of a protected Container.

    The Project itself is mounted by the launcher as before; this adds the
    layout mounts of :func:`gitlayout.mount_plan`, the Project's review
    outbox and the marker that makes the root phase pin the links."""
    layout = gitlayout.mount_plan(key)
    outbox = paths.channel_dir(channel_id(key))
    args, required = [], []
    for bind in layout["binds"]:
        args += ["-v", f"{bind['path']}:{bind['path']}" + (":ro" if bind["readonly"] else "")]
        required.append(bind["path"])
    args += ["-v", f"{outbox}:{OUTBOX_IN_CONTAINER}", "-e", f"{PROTECTION_ENV}=1"]
    required.append(OUTBOX_IN_CONTAINER)
    for path in [outbox] + required:
        if ":" in path:
            raise Refused(f"{path} contains ':', which a Docker volume argument cannot express")
    os.makedirs(paths.inbox_root, mode=0o700, exist_ok=True)
    os.makedirs(outbox, mode=0o700, exist_ok=True)
    return {"docker_args": args, "required_mounts": required,
            "required_env": f"{PROTECTION_ENV}=1"}


def plan(project: str, platform_name: str, paths: Optional[Paths] = None) -> dict:
    """``{"protected": False}`` or the mounts of a protected Container.

    Raises :class:`Refused` when the Project is opted in but cannot start
    protected; nothing is created then."""
    paths = paths or default_paths()
    key = os.path.realpath(project)
    if not os.path.lexists(paths.policy_path):
        return {"protected": False, "project": key}
    try:
        policy = load_policy(paths)
        check_locations(paths, policy.roots)
    except (PolicyError, LocationError) as exc:
        raise Refused(f"the review policy {paths.policy_path} cannot be read ({exc}). It decides "
                      "which Projects are protected, so no Container starts until it is fixed "
                      "or removed.") from None
    target = _git_store_target(policy, key)
    if target is None:
        return {"protected": False, "project": key}
    fix = (f"To start {key} without the protection, remove its git-store target from "
           f"{paths.policy_path}.")
    if platform_name not in SUPPORTED_PLATFORMS:
        label = _PLATFORM_LABELS.get(platform_name, platform_name)
        raise Refused(f"the Git protection is not verified on this platform yet ({label}). "
                      f"Only WSL2 has evidence. {fix}")
    try:
        doc = gitlayout.load_manifest(key)
    except gitlayout.LayoutError as exc:
        raise Refused(f"the policy protects {key}, but its Protected store is broken ({exc}). "
                      f"See: boxa review git-layout check {key}") from None
    if doc is None or doc.get("state") != "complete":
        raise Refused(f"the policy protects {key}, but the checkout has no complete Protected "
                      f"store. Convert it first: boxa review git-layout convert {key}. {fix}")
    if doc.get("project") != key:
        raise Refused(f"the Protected store of {key} was made for {doc.get('project')!r}, not "
                      f"for the path in the policy. Revert and convert it again here: "
                      f"boxa review git-layout revert {key}")
    result = gitlayout.check(key, paths.home)
    if result["errors"]:
        raise Refused(f"the Git layout of {key} is not intact: " + "; ".join(result["errors"])
                      + f". See: boxa review git-layout check {key}")
    mounts = protection_mounts(key, paths)
    return {"protected": True, "project": key, **mounts, "unprotected": result["unprotected"]}


def rebase_warning(project: str, platform: Platform, terminal: bool) -> int:
    """The rebase check of issue 12 at Container start; returns the number
    of findings. It reports and never blocks."""
    key = os.path.realpath(project)
    findings = gitlayout.rebase_findings(key)
    if not findings:
        return 0
    if terminal:
        _print_danger([f["message"] for f in findings])
        print(_loud("!!! The Container starts anyway: Boxa cannot block these lines. !!!"))
        return len(findings)
    title, body = rebase_alert(key, findings)
    delivered = platform.warn(title, body)
    print(f"boxa: DANGER: the rebase to-do of {key} has lines that run a program on this "
          f"machine. Do not continue the rebase before: boxa review git-layout check {key}",
          file=sys.stderr)
    if delivered is False:
        print("boxa: the danger notification was not delivered: no working desktop "
              "notification backend", file=sys.stderr)
    return len(findings)


def _terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def main(argv: Optional[list] = None, platform: Optional[Platform] = None,
         env: Optional[dict] = None, terminal: Optional[bool] = None) -> int:
    parser = argparse.ArgumentParser(prog="boxa-launch-protection")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--platform", required=True)
    p_plan.add_argument("project")
    p_warn = sub.add_parser("rebase-warning")
    p_warn.add_argument("project")
    args = parser.parse_args(argv)
    paths = default_paths(env)
    if args.cmd == "plan":
        try:
            result = plan(args.project, args.platform, paths)
        except (Refused, gitlayout.LayoutError, OSError) as exc:
            print(f"boxa: Git protection: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result))
        return 0
    if platform is None:
        platform = RealPlatform([os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "review.sh"), "open"])
    try:
        rebase_warning(args.project, platform, _terminal() if terminal is None else terminal)
    except (gitlayout.LayoutError, OSError) as exc:
        print(f"boxa: WARNING: the rebase check did not run ({exc})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
