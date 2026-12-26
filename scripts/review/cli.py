"""Host command surface: ``boxa review <command>`` (ADR 0040, issue 03).

Commands (all host-only; nothing here runs inside a Container):

  serve [--port N] [--no-notify] [--until-idle]
                                   Run the review service in the foreground.
                                   With --until-idle (how the launcher starts
                                   it) it ends when no protected Container
                                   runs any more (issue 14).
  status                           Whether the server runs, how many
                                   protected Containers run, pending count.
  list                             List pending proposals and waiting Git
                                   commands.
  open [ID]                        Authorize a fresh browser session and open
                                   the pending list, one proposal, one waiting
                                   Git command or one rebase state.
  show ID                          Print a waiting Git command (issue 18) or a
                                   rebase state that would run a program
                                   (issue 20) in full.
  agree|reject|abort ID            Decide a waiting Git command, after a
                                   confirmation on the terminal. No browser and
                                   no server needed.
  remove|abort|keep ID             The same for a rebase state: take the program
                                   lines out, abort the operation, or keep it.
  channel PROJECT_PATH             Create and print the outbox directory of a
                                   Project (to be mounted into its Container).
  check                            Validate the policy and the state location.
  git-layout ACTION PROJECT_PATH   Protected store layout of a Shared checkout's
                                   Git directory (issue 04): convert, check,
                                   revert, or print the Container mounts.
  git-guard ACTION                 The root-owned wrapper in front of this
                                   machine's Git (issue 17): install, remove,
                                   status.

Nothing is created until one of these runs. State lives only under the
review state directory and the inbox root (see :mod:`review.paths`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import threading
import time
from typing import Optional

from . import approval, danger, gitlayout, guard, guardhost, lifecycle, watch
from .paths import LocationError, default_paths
from .platform import Platform, RealPlatform
from .policy import PolicyError, channel_id
from .server import ReviewServer
from .service import ReviewService
from .store import StoreError

__all__ = ["main", "SWEEP_INTERVAL", "GC_INTERVAL"]

SWEEP_INTERVAL = 1.0
GC_INTERVAL = 3600.0
SEND_WAIT = watch.SEND_WAIT  # the end waits for a notification being sent; Windows gets 30 s
_ROOT_RE = re.compile(r"^/r/[0-9a-f]{16}$")
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _err(msg: str) -> int:
    print(f"boxa review: {msg}", file=sys.stderr)
    return 1


def _default_platform() -> Platform:
    return RealPlatform([os.path.join(_SCRIPTS_DIR, "review.sh"), "open"])


def _server_alive(info: Optional[dict]) -> bool:
    if not info or not isinstance(info.get("pid"), int) or not isinstance(info.get("port"), int) \
            or not isinstance(info.get("root"), str) or not _ROOT_RE.match(info["root"]):
        return False
    try:
        os.kill(info["pid"], 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    return True


class _Ending(Exception):
    """The server ends, so nothing with a link may be sent any more."""


class _Sender:
    """The desktop of the sweep, which can be closed: a link leads nowhere
    without the server. What is not sent is not recorded as sent, so the next
    server announces it."""

    def __init__(self, platform: Platform) -> None:
        self._platform, self._sending, self._closed = platform, threading.Lock(), False

    def notify(self, *args, **kw) -> bool:
        with self._sending:
            if self._closed:
                raise _Ending
            return self._platform.notify(*args, **kw)

    def clear(self, tags: list) -> None:
        self._platform.clear(tags)

    def close(self, wait: float) -> None:
        """Send nothing more, and wait for what is being sent."""
        self._closed = True
        if self._sending.acquire(timeout=wait):
            self._sending.release()


def cmd_serve(svc: ReviewService, args, platform: Platform,
              stop: Optional[threading.Event] = None, ready: Optional[threading.Event] = None,
              query: lifecycle.Query = lifecycle.protected_containers) -> int:
    until_idle = getattr(args, "until_idle", False)
    svc.start()
    # A server may meet one that is still ending, or the process that cleans up
    # after a killed one; it waits for the lock. One started by hand does not
    # wait next to a server that runs.
    limit = time.monotonic() + lifecycle.SERVER_LOCK_WAIT
    while True:
        lock_fd = lifecycle.acquire_server_lock(svc.store.root, 1.0)
        if lock_fd is not None or time.monotonic() >= limit or \
                not (until_idle or lifecycle.running_server(svc.store) is None):
            break
    if lock_fd is None:
        return _err("a review server is already running for this state directory")
    server = ReviewServer(svc, args.port)
    stop = stop or threading.Event()
    svc.store.write_server_info({"instance": server.instance, "port": server.port,
                                 "root": server.root, "pid": os.getpid(),
                                 "started_at": time.time()})
    idle, sender, watcher = None, _Sender(platform), None
    if not args.no_notify:
        try:
            watcher = watch.Watch(svc.paths, server.instance)
        except OSError as exc:
            print(f"boxa review: nothing takes the notifications back if this server is killed "
                  f"({exc})", file=sys.stderr, flush=True)

    def needed() -> Optional[list]:
        """A waiting Git command keeps the server like a Container does."""
        found = query()
        return found or ([d["id"] for d in approval.waiting(svc.guard_dir)] or found)

    if until_idle:
        interval = getattr(args, "idle_interval", None) or lifecycle.IDLE_INTERVAL
        idle = lifecycle.IdleWatch(svc.store, server.instance, needed, interval)

    def loop() -> None:
        if not args.no_notify:
            deadline = time.monotonic() + lifecycle.SENDER_WAIT
            while not stop.is_set():
                sender_fd = lifecycle.acquire_sender_lock(svc.store.root, 0)
                platform.sender_fds = (sender_fd,) if sender_fd is not None else ()
                if sender_fd is not None or time.monotonic() >= deadline:
                    break
                stop.wait(min(0.05, max(0, deadline - time.monotonic())))
        last_gc = 0.0
        while not stop.is_set():
            try:
                svc.sweep()
                if not args.no_notify:
                    svc.notify(sender, server.instance, server.base_url)
                    svc.notify_requests(sender, server.instance, server.base_url,
                                        server.has_session)
                    svc.notify_rebase(sender, server.instance, server.base_url,
                                      server.has_session)
                else:
                    svc.requests_due()  # still logged
                    svc.states.log_new(svc.states.found()[0])
                svc.states.release_left_paused()
                if time.time() - last_gc > GC_INTERVAL:
                    svc.store.gc()
                    last_gc = time.time()
            except _Ending:
                return
            except (PolicyError, LocationError) as exc:
                print(f"boxa review: {exc}", file=sys.stderr, flush=True)
            except Exception as exc:  # noqa: BLE001 - keep serving; report the class only
                print(f"boxa review: sweep failed ({exc.__class__.__name__})",
                      file=sys.stderr, flush=True)
            stop.wait(SWEEP_INTERVAL)

    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
    worker = threading.Thread(target=loop, daemon=True)
    worker.start()
    server.start_thread()
    print(f"boxa review: serving on {server.origin} (open it with: boxa review open)",
          file=sys.stderr, flush=True)
    if ready is not None:
        ready.set()
    try:
        while not stop.is_set():
            stop.wait(min(0.5, idle.interval) if idle else 0.5)
            if idle is not None and not stop.is_set() and idle.due() and idle.ended():
                print(f"boxa review: {idle.reason}; the server ends. Pending proposals stay "
                      "and the next server announces them again.", file=sys.stderr, flush=True)
                stop.set()
    finally:
        server.shutdown()
        svc.store.clear_server_info(server.instance)
        until = time.monotonic() + SEND_WAIT  # for all of it: the next server waits for the lock
        sender.close(SEND_WAIT)  # before the farewell, which takes back what was sent
        worker.join(timeout=5)
        try:
            if not args.no_notify:  # no link may outlive the server it leads to
                svc.farewell(platform, until)
        except Exception as exc:  # noqa: BLE001 - the server ends anyway
            print(f"boxa review: its notifications were not removed ({exc.__class__.__name__})",
                  file=sys.stderr, flush=True)
        for fd in platform.sender_fds:
            os.close(fd)
        platform.sender_fds = ()
        if watcher:
            watcher.end()
        os.close(lock_fd)
    return 0


def cmd_list(svc: ReviewService) -> int:
    svc.load_policy()
    svc.store.ensure()
    commands = approval.waiting(svc.guard_dir)
    if commands:
        print("Git commands that wait for your decision:")
        for doc in commands:
            age = int(max(0, time.time() - doc["created"]) // 60)
            names = ", ".join(os.path.basename(p) for p in doc["projects"])
            print(f"{approval.short(doc['id'])}  {age:>4} min  "
                  f"{gitlayout._printable(names)}  {doc['command']}")
        print("\nShow one with: boxa review show <id>\n")
    states = svc.states.found()[0]
    if states:
        print("Rebase or cherry-pick state that would run a program on this machine:")
        for state in states:
            print(f"{approval.short(state.id)}  {gitlayout._printable(os.path.basename(state.key))}  "
                  f"{state.op} in {gitlayout._printable(state.where)}  {state.programs} program(s)"
                  f"{'  kept' if svc.states.is_kept(state) else ''}")
        print("\nShow one with: boxa review show <id>\n")
    pending = svc.store.pending()
    if not pending:
        print("No pending changes.")
        return 0
    now = time.time()
    for rec in pending:
        age = int((now - rec.get("created_at", now)) // 60)
        print(f"{rec['id']}  {age:>4} min  {os.path.basename(rec['project_key'])}  "
              f"{rec['target_id']}  {rec['effect']}")
    print("\nOpen one with: boxa review open <id>   (or all: boxa review open)")
    return 0


def cmd_status(svc: ReviewService,
               query: lifecycle.Query = lifecycle.protected_containers) -> int:
    svc.load_policy()
    svc.store.ensure()
    info = lifecycle.running_server(svc.store)
    containers = query()
    if info:
        print(f"Review server: running on http://127.0.0.1:{info['port']} (pid {info['pid']})")
    else:
        print("Review server: NOT running. No proposal and no rebase warning is delivered "
              "until it runs.")
    print("Protected Containers running: "
          + ("unknown (docker ps failed)" if containers is None else str(len(containers))))
    print(f"Pending proposals: {len(svc.store.pending())}")
    print(f"Waiting Git commands: {len(approval.waiting(svc.guard_dir))}")
    print(f"Rebase or cherry-pick states that would run a program: {len(svc.states.found()[0])}")
    if info or containers == []:
        return 0
    print(f"Start it: {lifecycle.MANUAL_START}  (the next `boxa` start or attach of any "
          "Project also starts it)")
    return 1


def cmd_open(svc: ReviewService, proposal_id: Optional[str], platform: Platform) -> int:
    svc.load_policy()
    svc.store.ensure()
    info = svc.store.read_server_info()
    if not _server_alive(info):
        return _err("the review server is not running; start it with: boxa review serve")
    nxt = "/"
    if proposal_id:
        rec = svc.store.load(proposal_id)
        if rec is not None and rec.get("kind") == "proposal":
            nxt = f"/p/{rec['id']}"
        else:
            state = _state_named(svc, proposal_id)
            nxt = f"/s/{state.id}" if state else \
                f"/g/{approval.find(svc.guard_dir, proposal_id)['id']}"
    secret = svc.store.create_ticket(info["instance"], nxt)
    url = f"http://127.0.0.1:{info['port']}{info['root']}/auth/{secret}"
    if not platform.open_url(url):
        return _err("could not open a browser on this host")
    print("Opened the review page in your default browser (single-use link, valid 2 minutes).")
    return 0


def _state_named(svc: ReviewService, start: str) -> Optional[danger.State]:
    """The rebase or cherry-pick state whose id begins with ``start``, unless
    a waiting Git command has such an id too."""
    if not re.fullmatch(r"[0-9a-f]{4,32}", start or ""):
        return None
    state = svc.states.find(start)
    if state and any(d["id"].startswith(start) for d in approval.records(svc.guard_dir)):
        return None
    return state


def _print_commits(doc: dict) -> None:
    show = gitlayout._printable
    print(f"\nCommits already made by this {doc['op'] or 'operation'}:")
    for line in doc["commits"].rstrip("\n").split("\n") if doc["commits"] else ["(none yet)"]:
        print("  " + show(line.replace("\t", "        ")))
    if doc["remark"]:
        print(f"  {doc['remark']}")


def _print_programs(doc: dict) -> None:
    print("\n" + _loud("Programs this would run on this machine, from files a Container can write:"
                       if doc["findings"] else approval.NO_PROGRAMS))
    for finding in doc["findings"]:
        for line in finding.split("\n"):
            print("  " + gitlayout._printable(line))
    print()


def _print_request(doc: dict) -> None:
    show = gitlayout._printable
    print(f"Command:     {doc['command']}\nProject:     {show(', '.join(doc['projects']))}\n"
          f"Started in:  {show(doc['directory'])}\n"
          f"Containers:  {show(', '.join(doc['containers'])) or 'none that can write this is running'}")
    if doc["down"]:
        print(f"Docker does not answer ({show(doc['down'])}), so nothing can be paused. A Container "
              "that still runs\ncould change the state while Git reads it.")
    _print_commits(doc)
    _print_programs(doc)


_QUESTIONS = {
    "agree": "Agree: run them and go on? Type yes, anything else decides nothing: ",
    "reject": "Reject: run nothing and leave the {op} in progress? Type yes, anything else decides "
              "nothing: ",
    "abort": "Abort: run `git {op} --abort`, which runs none of them? Type yes, anything else "
             "decides nothing: "}


def cmd_show(svc: ReviewService) -> int:
    """``show`` without an id, as the notifications name it: what waits, when
    it is one thing, or the list. A kept state is not announced, so it does
    not count. Nor does one whose programs a waiting command shows: that
    command decides about it."""
    svc.load_policy()
    svc.store.ensure()
    states, unread = svc.states.found()
    commands = approval.waiting(svc.guard_dir)
    states = [s for s in states if not svc.states.is_kept(s) and not any(
        s.key in d["projects"] and {f["message"] for f in s.findings} <= set(d["findings"])
        for d in commands)]
    for key in unread:
        print(f"boxa review: the rebase state of {gitlayout._printable(key)} cannot be read",
              file=sys.stderr)
    if len(states) + len(commands) != 1:
        if not states and not commands:
            print("No Git command and no new rebase or cherry-pick state waits for you.")
        return cmd_list(svc)
    if states:
        return cmd_state(svc, "show", states[0])
    return cmd_request(svc, "show", commands[0]["id"])


def cmd_request(svc: ReviewService, action: str, req_id: str) -> int:
    """``show``, ``agree``, ``reject`` and ``abort`` of a waiting Git command."""
    svc.load_policy()
    doc = approval.find(svc.guard_dir, req_id)
    good, text = approval.describe(doc)
    if action != "show" and not approval.is_waiting(doc):
        return _err(f"this request has ended. {text}")
    if action == "abort" and not doc["op"]:
        return _err("this is a shell command, so Boxa cannot tell what to abort. Use Git yourself.")
    _print_request(doc)
    short = approval.short(doc["id"])
    if action == "show":
        print(text)
        if approval.is_waiting(doc):
            print(f"  boxa review agree {short}    run them and go on\n"
                  f"  boxa review reject {short}   run nothing, stay in progress")
            if doc["op"]:
                print(f"  boxa review abort {short}    git {doc['op']} --abort, runs none of them")
        return 0
    sys.stdout.flush()
    answer = guard.ask("", _QUESTIONS[action].format(op=doc["op"] or "operation"))
    if answer is None:
        return _err("there is no terminal to confirm on, so nothing was decided")
    if not answer:
        print("Nothing was decided. The command still waits.")
        return 1
    approval.decide(svc.guard_dir, doc["id"], action, doc["digest"])
    doc = approval.follow(svc.guard_dir, doc["id"])
    good, text = approval.describe(doc)
    print(text)
    nxt = (doc["result"] or {}).get("next")
    if nxt:
        print(f"  boxa review show {approval.short(nxt)}")
    return 0 if good else 1


_STATE_QUESTIONS = {
    "remove": "Remove these lines and settings and leave the {op} in progress? Type yes, anything "
              "else changes nothing: ",
    "abort": "Abort: run `git {op} --abort`? Type yes, anything else changes nothing: ",
    "keep": "Keep them: change nothing and announce this state again only when it changes? Type "
            "yes, anything else decides nothing: "}
_NO_PAUSE_QUESTION = "Do it without the pause? Type yes, anything else changes nothing: "


def _print_state(doc: dict) -> None:
    show = gitlayout._printable
    print(f"Operation:   {doc['op']} in {show(doc['where'])}\nProject:     {show(doc['key'])}")
    _print_commits(doc)
    if doc["loss"]:
        print(f"\n`git {doc['op']} --abort` would lose:")
        for line in danger.loss_text(doc):
            print("  " + show(line))
    _print_programs(doc)
    if doc["problem"]:
        print(f"Boxa changes nothing here, because the state cannot be read: {show(doc['problem'])}.\n"
              f"Look at the files in {show(doc['where'])} yourself before you continue the {doc['op']}.")
    if doc["kept"]:
        print("You keep this state. It is not announced until it changes.")


def cmd_state(svc: ReviewService, action: str, state: danger.State) -> int:
    """``show``, ``remove``, ``abort`` and ``keep`` of a state that would run
    a program."""
    doc = svc.states.view(state)
    short, possible = approval.short(state.id), danger.possible(doc)
    _print_state(doc)
    if action == "show":
        for name, text in (("remove", f"take them out, the {state.op} stays in progress"),
                           ("abort", f"git {state.op} --abort, runs none of them"),
                           ("keep", "change nothing, announce it again when it changes")):
            if name in possible:
                print(f"  boxa review {name} {short}".ljust(34) + text)
        if doc["no_abort"]:
            print(f"Boxa offers no Abort here: {gitlayout._printable(doc['no_abort'])}.")
        return 0
    if action not in possible:
        return _err(f"{action} is not possible here. "
                    + (gitlayout._printable(doc["no_abort"]) + ". " if action == "abort" else "")
                    + "Nothing was changed.")
    sys.stdout.flush()
    answer = guard.ask("", _STATE_QUESTIONS[action].format(op=state.op))
    if answer is None:
        return _err("there is no terminal to confirm on, so nothing was decided")
    if not answer:
        print("Nothing was changed.")
        return 1
    result = svc.states.decide(state, action, doc["digest"])
    if result["phase"] == "down":
        if not guard.ask(gitlayout._printable(result["text"]), _NO_PAUSE_QUESTION):
            print("Nothing was changed.")
            return 1
        result = svc.states.decide(state, action, doc["digest"], no_pause=True)
    print(gitlayout._printable(result["text"]))
    if result["phase"] == "changed":
        print(f"  boxa review show {short}")
    return 0 if result["good"] else 1


def cmd_channel(svc: ReviewService, project_path: str) -> int:
    key = os.path.realpath(project_path)
    if not os.path.isdir(key):
        return _err("the Project path is not a directory")
    try:
        policy = svc.load_policy()
    except PolicyError:
        policy = None
    os.makedirs(svc.paths.inbox_root, mode=0o700, exist_ok=True)
    cdir = svc.paths.channel_dir(channel_id(key))
    os.makedirs(cdir, mode=0o700, exist_ok=True)
    print(cdir)
    print(f"Mount it into this Project's Container only: -v {cdir}:/run/boxa-review/outbox",
          file=sys.stderr)
    if policy is None or key not in policy.projects:
        print("Note: the policy has no entry for this Project key yet.", file=sys.stderr)
    return 0


def cmd_check(svc: ReviewService) -> int:
    policy = svc.load_policy()
    for key, project in policy.projects.items():
        print(f"{key}  channel {project.channel}")
        for tid, target in project.targets.items():
            print(f"  {tid}  {target.kind}  {target.path}  scopes={','.join(target.scopes)}"
                  f"{'  secret' if target.secret else ''}")
    print(f"state: {svc.paths.state_dir}\ninbox: {svc.paths.inbox_root}")
    return 0


def _loud(text: str) -> str:
    """Bold red on a terminal, plain text elsewhere."""
    return f"\x1b[1;31m{text}\x1b[0m" if sys.stdout.isatty() else text


def _print_danger(items: list) -> None:
    """Rebase or cherry-pick state that runs a program on the host. Boxa
    cannot block it, so the report must be impossible to read past."""
    bar = "!" * 78
    print(_loud(bar))
    print(_loud("!!! DANGER: `--continue` or `--skip` of the rebase or cherry-pick here would"))
    print(_loud("!!! RUN A PROGRAM on this machine, chosen by a file the Container can write."))
    print(_loud("!!! Boxa could NOT block this. Nothing has run yet."))
    print(_loud(bar))
    for item in items:
        print(f"  {item}")
    print("Do NOT continue or skip until you have read every line above.")
    print("In the browser (the notification or `boxa review open` opens the page) or here. ID is in "
          "`boxa review list`:")
    print("  See everything, with the commits made:    boxa review show ID")
    print("  Take out what is listed above:            boxa review remove ID")
    print("  An operation you did not start:           boxa review abort ID")
    print("  Lines you know, such as your own --exec:  boxa review keep ID")
    print("With Git alone: git rebase --edit-todo, git rebase --abort, git cherry-pick --abort.")
    print("  `git rebase --abort` and `git cherry-pick --abort` run none of these programs.")
    if guardhost.guarded():
        print("The Git guard is installed: plain `git rebase --continue` or `--skip` (and the same "
              "for\ncherry-pick) pauses the Container, shows the lines and asks before anything "
              "runs.\nOn a terminal it asks there. From an editor it waits for you in the browser "
              "(a\nnotification opens the page) or in a terminal: boxa review list")
    else:
        print("The Git guard is NOT installed: plain `git rebase --continue` would run them without "
              f"a question.\n  Install it:  {guardhost.REMEDY}")
    print(_loud(bar) + "\n")


def _policy_snippet(store: str) -> str:
    return json.dumps({"id": "git", "kind": "git-store", "path": store,
                       "effect": "Change the protected Git configuration, hooks or helpers",
                       "scopes": ["project"], "operations": ["set-upstream"]}, indent=2)


def cmd_git_layout(svc: ReviewService, action: str, project_path: str) -> int:
    key = os.path.realpath(project_path)
    home = svc.paths.home
    try:
        if action == "convert":
            plan = gitlayout.convert(key)
            print(f"Converted {key}/.git: {len(plan['items'])} entries now live in "
                  f".git/{gitlayout.STORE_NAME} behind links.")
            for sub in plan["submodules"]:
                print(f"  submodule {sub['name']} (work tree: {sub['worktree'] or 'not checked out'})")
            print("Existing hooks were moved unchanged. Undo with: boxa review git-layout revert "
                  f"{key}")
            print("\nThe protection exists only in a Container started with the mounts from "
                  f"`boxa review git-layout mounts {key}`. Add this target to the review policy:")
            print(_policy_snippet(gitlayout.store_dir(key)))
            result = gitlayout.check(key, home)
            for item in result["unprotected"]:
                print(f"Not protected: {item}")
            return 0
        if action == "revert":
            gitlayout.revert(key)
            print(f"Reverted {key}/.git to its layout before the conversion.")
            return 0
        if action == "mounts":
            plan = gitlayout.mount_plan(key)
            print(json.dumps({"docker_args": gitlayout.docker_args(plan), "pins": plan["pins"]},
                             indent=2))
            return 0
        result = gitlayout.check(key, home)
    except gitlayout.LayoutError as exc:
        return _err(f"git-layout {action}: {exc}")
    danger = result.get("danger", [])
    if danger:
        _print_danger(danger)
    for err in result["errors"]:
        print(f"ERROR: {err}")
    for item in result["unprotected"]:
        print(f"Not protected: {item}")
    print("\nEnvironments:")
    for name, (label, supported, reason) in gitlayout.ENVIRONMENTS.items():
        print(f"  {label}: {'supported' if supported else 'unsupported'}. {reason}")
    if result["errors"]:
        print("\nThe layout is not intact: no protection is claimed for this checkout.")
        return 1
    print("\nThe layout on disk is intact.")
    if danger:
        print(_loud("!!! DANGER above: read it before you continue the rebase or cherry-pick. !!!"))
        return 3
    return 0


def main(argv: Optional[list] = None, platform: Optional[Platform] = None,
         env: Optional[dict] = None) -> int:
    parser = argparse.ArgumentParser(prog="boxa review",
                                     description="Review Protected changes proposed by Containers.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_serve = sub.add_parser("serve", help="run the review service in the foreground")
    p_serve.add_argument("--port", type=int, default=0)
    p_serve.add_argument("--no-notify", action="store_true")
    p_serve.add_argument("--until-idle", action="store_true",
                         help="end when no protected Container runs any more")
    p_serve.add_argument("--idle-interval", type=float, default=None, help=argparse.SUPPRESS)
    sub.add_parser("status", help="show whether the review server runs")
    sub.add_parser("list", help="list pending proposals and waiting Git commands")
    for name, text in (("show", "print a waiting Git command or a dangerous rebase state in full; "
                                "without an id the one that waits, or the list"),
                       ("remove", "take the program lines out of a rebase or cherry-pick state"),
                       ("keep", "do not announce a rebase or cherry-pick state until it changes"),
                       ("agree", "let it run the programs shown and go on"),
                       ("reject", "end it; nothing runs and the rebase stays in progress"),
                       ("abort", "run git rebase --abort or cherry-pick --abort")):
        sub.add_parser(name, help=text).add_argument(
            "request", nargs="?" if name == "show" else None)
    p_open = sub.add_parser("open", help="open a fresh authorized browser session")
    p_open.add_argument("proposal", nargs="?")
    p_channel = sub.add_parser("channel", help="create and print a Project's outbox directory")
    p_channel.add_argument("project_path")
    sub.add_parser("check", help="validate the policy and state location")
    p_gl = sub.add_parser("git-layout", help="convert, check or revert the Protected store "
                                             "layout of a Shared checkout")
    p_gl.add_argument("action", choices=["convert", "check", "revert", "mounts"])
    p_gl.add_argument("project_path")
    p_guard = sub.add_parser("git-guard", help="install, remove or check the root-owned wrapper "
                                               "that guards `git rebase --continue`")
    p_guard.add_argument("action", choices=["install", "remove", "status"])
    args = parser.parse_args(argv)

    if args.cmd == "git-guard":
        return guardhost.main([args.action])
    svc = ReviewService(default_paths(env))
    platform = platform or _default_platform()
    try:
        if args.cmd == "serve":
            if not 0 <= args.port <= 65535:
                return _err("--port must be 0..65535")
            if args.idle_interval is not None and not args.idle_interval > 0:
                return _err("--idle-interval must be positive")
            return cmd_serve(svc, args, platform)
        if args.cmd == "status":
            return cmd_status(svc)
        if args.cmd == "list":
            return cmd_list(svc)
        if args.cmd == "open":
            return cmd_open(svc, args.proposal, platform)
        if args.cmd == "show" and args.request is None:
            return cmd_show(svc)
        if args.cmd in ("show", *danger.ACTIONS):
            svc.load_policy()
            svc.store.ensure()
            state = _state_named(svc, args.request)
            if state is not None:
                return cmd_state(svc, args.cmd, state)
        if args.cmd in ("remove", "keep"):
            return _err("there is no such rebase or cherry-pick state (any more); see: boxa review "
                        "list")
        if args.cmd in ("show", *approval.ACTIONS):
            return cmd_request(svc, args.cmd, args.request)
        if args.cmd == "channel":
            return cmd_channel(svc, args.project_path)
        if args.cmd == "git-layout":
            return cmd_git_layout(svc, args.action, args.project_path)
        return cmd_check(svc)
    except (PolicyError, LocationError, StoreError, approval.RequestError) as exc:
        return _err(str(exc))


if __name__ == "__main__":
    sys.exit(main())
