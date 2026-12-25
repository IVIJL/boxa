"""The launcher's side of the Git protection (ADR 0040, issue 13).

``docker-run.sh`` calls this on the host through ``lib/protection.sh``:

  plan --platform P PROJECT   Decide whether PROJECT's Container is protected
                              and print the mounts as JSON. Exit 1 with the
                              reason when the start must stop.
  rebase-warning PROJECT      At Container start: the rebase check of issue 12.
                              With a terminal it prints the DANGER block,
                              without one (T3) it sends the danger
                              notification, unless the review server did. It
                              is silent about a state the owner keeps
                              (issue 20) and never blocks the start.
  ensure-server               After a Container starts or is attached: start
                              ``boxa review serve --until-idle`` detached when
                              a protected Container runs and no server does
                              (issue 14, :mod:`review.lifecycle`). It never
                              blocks the start; a failure is reported with
                              the command to start the server by hand.
                              With --for-request (the Git guard, issue 18) a
                              waiting Git command is the reason instead, and
                              a failure is exit code 1 with one line.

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

from . import approval, danger, gitlayout, guardhost, lifecycle
from .cli import _loud, _print_danger
from .paths import LocationError, Paths, check_locations, default_paths
from .platform import Platform, RealPlatform
from .policy import PolicyError, channel_id, load_policy
from .service import ReviewService
from .store import StoreError

__all__ = ["Refused", "PROTECTION_ENV", "OUTBOX_IN_CONTAINER", "plan", "protection_mounts",
           "rebase_warning", "ensure_server", "main"]

# Set on the Container by the launcher. The Container root phase pins the
# layout only when it is set, so the checkout alone never asks for it.
PROTECTION_ENV = "BOXA_GIT_PROTECTION"
OUTBOX_IN_CONTAINER = "/run/boxa-review/outbox"
# Platforms with host evidence for the layout and the pins. Unsupported means
# unmeasured: native Linux is expected to work and macOS is uncertain.
SUPPORTED_PLATFORMS = ("wsl2",)
_PLATFORM_LABELS = {"linux": "native Linux", "macos": "macOS"}
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
    outbox, the marker that makes the root phase pin the links, and the
    label by which the review server finds the protected Containers that
    still run (:mod:`review.lifecycle`)."""
    layout = gitlayout.mount_plan(key)
    outbox = paths.channel_dir(channel_id(key))
    args, required = [], []
    for bind in layout["binds"]:
        args += ["-v", f"{bind['path']}:{bind['path']}" + (":ro" if bind["readonly"] else "")]
        required.append(bind["path"])
    label = f"{lifecycle.PROTECTION_LABEL}=1"
    args += ["-v", f"{outbox}:{OUTBOX_IN_CONTAINER}", "-e", f"{PROTECTION_ENV}=1",
             "--label", label]
    required.append(OUTBOX_IN_CONTAINER)
    for path in [outbox] + required:
        if ":" in path:
            raise Refused(f"{path} contains ':', which a Docker volume argument cannot express")
    os.makedirs(paths.inbox_root, mode=0o700, exist_ok=True)
    os.makedirs(outbox, mode=0o700, exist_ok=True)
    return {"docker_args": args, "required_mounts": required,
            "required_env": f"{PROTECTION_ENV}=1", "required_label": label}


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


def rebase_warning(project: str, platform: Platform, terminal: bool,
                   paths: Optional[Paths] = None) -> int:
    """The rebase check of issue 12 at Container start; returns the number
    of states. It reports and never blocks. The notification is the one the
    review server sends: same record, same page (:mod:`review.danger`)."""
    key = os.path.realpath(project)
    svc = ReviewService(paths or default_paths(), log=lambda _: None)
    svc.store.ensure()
    states = [s for s in danger.states_of(key) if not svc.states.is_kept(s)]
    if not states:
        return 0
    if terminal:
        _print_danger([f["message"] for s in states for f in s.findings])
        print(_loud("!!! The Container starts anyway: Boxa cannot block these programs. !!!"))
        return len(states)
    for state in states:
        print(f"boxa: DANGER: the {state.op} state of {key} would run a program on this machine. "
              f"Do not continue the {state.op} before: boxa review show "
              f"{approval.short(state.id)}", file=sys.stderr)
    print("boxa: The Git guard is installed: plain git shows them and asks first, on the terminal "
          "or, from an editor, in the browser and in `boxa review list`."
          if guardhost.guarded() else
          f"boxa: The Git guard is NOT installed, so plain git would run it without a question. "
          f"Install it: {guardhost.REMEDY}", file=sys.stderr)
    info = lifecycle.running_server(svc.store)
    link = (info["instance"], f"http://127.0.0.1:{info['port']}{info['root']}") if info else ("", "")
    if not all(delivered for _, delivered in svc.states.announce(platform, *link)):
        print("boxa: the danger notification was not delivered: no working desktop "
              "notification backend", file=sys.stderr)
    return len(states)


def ensure_server(paths: Paths, query: lifecycle.Query = lifecycle.protected_containers,
                  serve_argv: Optional[list] = None) -> str:
    """Start the review server when a protected Container runs and none
    does; report a start or a failure. Returns the state of
    :func:`lifecycle.ensure_server` and never raises."""
    if serve_argv is None:
        serve_argv = [os.path.join(_SCRIPTS_DIR, "review.sh"), "serve", "--until-idle"]
    try:
        state, detail = lifecycle.ensure_server(paths, serve_argv, query)
    except Exception as exc:  # noqa: BLE001 - a failed start never stops the launcher
        state, detail = "failed", f"{exc.__class__.__name__}: {exc}"
    if state == "started":
        print(f"boxa: Review server started on http://127.0.0.1:{detail['port']} "
              f"(pid {detail['pid']}); it ends when no protected Container runs any more.")
    elif state == "failed":
        print(f"boxa: WARNING: the review server did not start ({detail}).", file=sys.stderr)
        print("      Proposed changes and rebase warnings are NOT delivered until it runs. "
              f"Start it by hand: {lifecycle.MANUAL_START}", file=sys.stderr)
    return state


def ensure_server_for_request(paths: Paths) -> int:
    """Start the server because a Git command waits, with or without a
    running Container."""
    state, detail = lifecycle.ensure_server(
        paths, [os.path.join(_SCRIPTS_DIR, "review.sh"), "serve", "--until-idle"],
        lambda: ["a waiting Git command"])
    if state in ("started", "running"):
        return 0
    print(detail or "the review policy is gone", file=sys.stderr)
    return 1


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
    p_server = sub.add_parser("ensure-server")
    p_server.add_argument("--for-request", action="store_true")
    args = parser.parse_args(argv)
    paths = default_paths(env)
    if args.cmd == "ensure-server" and args.for_request:
        return ensure_server_for_request(paths)
    if args.cmd == "ensure-server":
        ensure_server(paths)
        return 0
    if args.cmd == "plan":
        try:
            result = plan(args.project, args.platform, paths)
        except (Refused, gitlayout.LayoutError, OSError) as exc:
            print(f"boxa: Git protection: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result))
        return 0
    if platform is None:
        platform = RealPlatform([os.path.join(_SCRIPTS_DIR, "review.sh"), "open"])
    try:
        rebase_warning(args.project, platform, _terminal() if terminal is None else terminal, paths)
    except (gitlayout.LayoutError, PolicyError, LocationError, StoreError, OSError) as exc:
        print(f"boxa: WARNING: the rebase check did not run ({exc})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
