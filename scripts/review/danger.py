"""Rebase or cherry-pick state that would run a program: announce it, show it
and resolve it (ADR 0040, issue 20).

A Container can write that state into a Shared checkout, and nothing blocks it
(:func:`review.gitlayout.rebase_findings`). The review server and the launcher
find it by looking at the files, before anybody continues the operation. One
**state** here is one operation in one gitdir of one Project. The owner has
three answers, on its page or with ``boxa review``:

``remove``
    take the program lines out of the to-do and a merge strategy that is not
    Git's own out of the settings; the operation stays in progress,
``abort``
    ``git rebase --abort`` or ``git cherry-pick --abort``,
``keep``
    change nothing and do not announce exactly this state again.

Continuing is not one of them. That is a Git command, and the Git guard asks
about it (:mod:`review.guard`). The guard itself is not needed here.

**A decision** binds what was shown: the fingerprint of the whole state
(:func:`review.guard.fingerprint`) and what Abort would lose. ``remove`` and
``abort`` run in a process of their own (:func:`worker`). It holds the claim on
the Project, pauses the Containers with the guard's keeper, compares, acts,
looks again and releases them. So killing the server, the command or that
process leaves no Container paused, and nothing half done goes unnoticed: the
next look at the files finds what is left.

**The record** of what was announced and kept is ``danger.json`` in the review
state directory, which no Container can reach. ``danger.lock`` is held while a
state is announced, so the server and a launcher at the same moment send one
notification. What was sent is written after it was sent: a notification that
failed is due again.
"""

from __future__ import annotations

import dataclasses
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

from . import approval, fsops, gitlayout, guard, guardhost
from .gitcheck import git_env, host_git_env, parse_config

__all__ = ["ACTIONS", "SUMMARY_TAG", "SUMMARY_THRESHOLD", "RETRY", "State", "States", "alert",
           "engine_config", "worker"]

ACTIONS = ("remove", "abort", "keep")
SUMMARY_TAG = "danger-summary"
SUMMARY_THRESHOLD = 3
RETRY = 60.0      # seconds until a notification that failed is tried again
LOCK_WAIT = 40.0  # a decision waits for a notification that is being sent
ACT_WAIT = 300.0  # how long an answer waits for the process that acts
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WORKER = ("import sys; sys.path.insert(0, sys.argv[1]); from review.danger import worker; "
           "sys.exit(worker())")
_LOST_SHOWN = 50


def _short_hash(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


@dataclasses.dataclass(frozen=True)
class State:
    """One operation of one gitdir whose state would run a program."""
    key: str      # the Project
    where: str    # the gitdir as it is shown: ".git", ".git/modules/x", ".git/worktrees/x"
    gitdir: str
    op: str       # "rebase" or "cherry-pick"
    findings: list

    @property
    def id(self) -> str:
        return _short_hash("state", self.key, self.where, self.op)[:32]

    @property
    def lines(self) -> str:
        """What makes it dangerous, as one value."""
        return _short_hash(*(json.dumps([f["where"], f["lines"]]) for f in self.findings))

    @property
    def programs(self) -> int:
        return sum(len(f["lines"]) or 1 for f in self.findings)


def states_of(key: str) -> list:
    found = []
    for where, gitdir in gitlayout._rebase_gitdirs(os.path.join(os.path.normpath(key), ".git")):
        findings = gitlayout.gitdir_findings([(where, gitdir)])
        found += [State(key, where, gitdir, op, [f for f in findings if f["op"] == op])
                  for op in gitlayout.CONTINUE_COMMANDS if any(f["op"] == op for f in findings)]
    return found


def engine_config(paths, env: Optional[dict] = None) -> guard.Config:
    """What the guard's code needs to pause and to run Git, from this process:
    the guard need not be installed. The Git is the one the guard runs."""
    env = dict(os.environ if env is None else env)
    git = guardhost.REAL_GIT
    return guard.Config(
        real_git=git if os.access(git, os.X_OK) else shutil.which("git") or git,
        policy=paths.policy_path, home=paths.home, uid=os.geteuid(),
        docker=shutil.which("docker", path=env.get("PATH")) or "docker",
        **guardhost._docker_values(env), state_dir=approval.state_dir_for(paths),
        projects=guardhost._projects_file(env), inbox=paths.inbox_root,
        review_state=paths.state_dir, scripts=_SCRIPTS_DIR)


def alert(state: State, page: bool = True) -> tuple:
    """``(title, body)`` of the notification. It names the Project and the
    count only: the lines and strategy names are the agent's text."""
    op = state.op
    return (f"DANGER: do NOT continue the {op} yet",
            f"Project {os.path.basename(state.key)}: the {op} in progress has {state.programs} "
            "line(s) or setting(s) that run a program on this machine. The Container can write "
            "them and Boxa cannot block it.\n"
            + (f"The Git guard is installed: plain {gitlayout.CONTINUE_COMMANDS[op]} asks first. "
               if guardhost.guarded() else
               f"Do not run {gitlayout.CONTINUE_COMMANDS[op]}: the Git guard is not installed. ")
            + ("The page shows them. There you can" if page else "You can")
            + f" remove them, abort the {op} or keep them.")


def _hint(state: State, page: bool = True) -> str:
    return ("If no page opens, or in a terminal: " if page else "In a terminal on this machine: ") \
        + f"boxa review show {approval.short(state.id)}"


# --- what is shown -----------------------------------------------------------------------

def _loss(cfg: guard.Config, state: State) -> dict:
    """Where Abort goes back to, and the commits no other branch or tag has
    then. Both come from the state, so a planted one can name anything. The
    rest is for a view and may be cut; ``binds`` stands for all of it: where
    the branch is and every commit that is lost."""
    def read(name: str) -> str:
        data = fsops.read_regular(os.path.join(state.gitdir, name), 1024) or b""
        if b"\0" in data:  # Git ends the name there; as an argument it is an error
            raise guard.GuardError(f"{name} contains a NUL byte")
        return os.fsdecode(data.strip())

    def git(*args: str) -> tuple:
        code, out = guard._query(cfg, state.gitdir, *args)
        return code, os.fsdecode(out.strip())

    def shown(text: str) -> str:
        return os.fsencode(text).decode("utf-8", "replace")

    if state.op == "rebase":
        start, branch = read("rebase-merge/orig-head"), read("rebase-merge/head-name")
    else:
        start, branch = read("sequencer/head"), git("symbolic-ref", "--quiet", "HEAD")[1]
    code, tip = git("rev-parse", "--verify", "--quiet", branch) \
        if branch.startswith("refs/heads/") else (1, "")
    if code != 0:
        branch = tip = ""
    code, target = 1, ""
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", start):
        code, target = git("log", "-1", "--no-show-signature", "--no-color", "--abbrev=12",
                           "--format=%h %s", start, "--")
    if code != 0:
        return {"branch": shown(branch), "target": "", "commits": "", "remark": "",
                "binds": _short_hash(tip)}
    # One command for the view and for `binds`, from the commit that `binds`
    # names: without a pause the branch can move in between.
    code, commits = git(
        "log", "--no-show-signature", "--no-color", "--abbrev=12", "--format=%H %h %s",
        "HEAD", *([tip] if branch else []), "--not", start,
        *([f"--exclude={branch[len('refs/heads/'):]}"] if branch else []), "--branches",
        "--remotes", "--tags", "--")
    if code != 0:
        raise guard.GuardError("git log failed, so it is not known what Abort would lose")
    rows = [row.partition(" ") for row in commits.split("\n")] if commits else []
    return {"branch": shown(branch), "target": shown(target),
            "commits": shown("\n".join(row for _, _, row in rows[:_LOST_SHOWN])),
            "remark": f"Only the last {_LOST_SHOWN} are listed." if len(rows) > _LOST_SHOWN
            else "", "binds": _short_hash(tip, *(commit for commit, _, _ in rows))}


def loss_text(doc: dict) -> list:
    """Rows that say what Abort does and what is lost, for a view."""
    loss, op = doc["loss"], doc["op"]
    if not loss["target"]:
        return [f"The state does not say where the {op} started, so Git goes back only as far as "
                "it knows.", "Changes in tracked files that are not committed are lost."]
    branch = loss["branch"][len("refs/heads/"):]
    rows = [f"It goes back to {loss['target']}" + (f", and the branch {branch} with it."
                                                   if branch else ".")]
    rows.append("Changes in tracked files that are not committed are lost, also resolved conflicts "
                "and staged files.")
    if loss["commits"]:
        rows += ["These commits are then in no branch and no tag. Git keeps them in its reflog:"]
        rows += ["  " + row for row in loss["commits"].split("\n")]
        rows += [loss["remark"]] if loss["remark"] else []
    else:
        rows.append("Every commit stays in some branch or tag.")
    return rows


def _abort_place(cfg: guard.Config, state: State) -> tuple:
    """``(directory, reason)``: where Git may run for Abort, or why Boxa does
    not run it. Git reads its configuration and hooks there, so they have to
    be the protected ones."""
    try:
        if state.key not in guard.load_keys(cfg):
            return "", "the policy does not protect the Git configuration of this Project"
        errors = gitlayout.check(state.key, cfg.home)["errors"]
        if errors:
            return "", f"the Git protection of this Project is not intact ({errors[0]})"
        if state.where == ".git":
            return state.key, ""
        for sub in (gitlayout.load_manifest(state.key) or {}).get("submodules", []):
            if state.where == f".git/{sub['gitdir']}" and sub.get("worktree"):
                return os.path.join(state.key, sub["worktree"]), ""
    except (guard.GuardError, gitlayout.LayoutError, fsops.FsError, OSError) as exc:
        return "", str(exc)
    return "", f"a Container can write the Git pointers or configuration of {state.where}"


def view(cfg: guard.Config, state: State) -> dict:
    """Everything a page or a terminal shows of a state, and the ``digest`` a
    decision binds. A state that cannot be read in full has a ``problem`` and
    nothing can be decided about it here."""
    doc = {"id": state.id, "key": state.key, "where": state.where, "op": state.op,
           "findings": [f["message"] for f in state.findings], "programs": state.programs,
           "complete": all(f["complete"] for f in state.findings), "commits": "", "remark": "",
           "loss": None, "fingerprint": "", "digest": "", "problem": "", "kept": False,
           "no_abort": ""}
    try:
        snap = guard.snapshot(cfg, [(state.where, state.gitdir)],
                              guard.Place(state.key, state.gitdir, state.gitdir), state.op)
        now = dataclasses.replace(state, findings=[f for f in snap["findings"]
                                                   if f["op"] == state.op])
        doc.update(findings=[f["message"] for f in now.findings], programs=now.programs,
                   complete=all(f["complete"] for f in now.findings), commits=snap["commits"],
                   remark=snap["remark"], loss=_loss(cfg, state),
                   fingerprint=snap["fingerprint"])
        if not all(f["lines"] for f in now.findings):
            doc["problem"] = "a file of the state cannot be read"
    except (guard.GuardError, gitlayout.LayoutError, fsops.FsError, OSError) as exc:
        doc["problem"] = str(exc) or exc.__class__.__name__
    if not doc["problem"]:
        doc["digest"] = _short_hash(doc["fingerprint"], json.dumps(doc["loss"], sort_keys=True))
        doc["no_abort"] = _abort_place(cfg, state)[1]
    return doc


def possible(doc: dict) -> list:
    """The actions a view offers. Whoever keeps lines has to have seen them."""
    return [] if doc["problem"] else \
        ["remove"] + ([] if doc["no_abort"] else ["abort"]) + (["keep"] if doc["complete"] else [])


# --- the process that acts ------------------------------------------------------------------

# Commands that never change what a decision is about. Any other Git that runs
# in the Project counts, because an alias looks like any word.
_HARMLESS = frozenset((
    "blame", "cat-file", "config", "credential", "credential-cache--daemon", "describe", "diff",
    "fetch", "for-each-ref", "fsmonitor--daemon", "gc", "grep", "help", "log", "ls-files",
    "ls-remote", "ls-tree", "maintenance", "push", "reflog", "remote", "rev-list", "rev-parse",
    "shortlog", "show", "status", "symbolic-ref", "upload-pack", "version"))


def _running_git(state: State) -> str:
    """A Git process of this machine that may work with the state now, or the
    lock file of one; "" when there is none. Its files must not change under
    it, and a rebase that runs writes its own list again anyway."""
    for name in ("index.lock", "HEAD.lock"):
        if os.path.lexists(os.path.join(state.gitdir, name)):
            return (f"{state.where}/{name} exists, so a Git command works there. If none does, it "
                    "is left over and you can delete it")
    places = [os.path.realpath(state.key)]
    pointer = fsops.read_regular(os.path.join(state.gitdir, "gitdir"), 4096)
    if pointer:  # a linked worktree can lie outside the Project
        places.append(os.path.realpath(os.path.dirname(os.fsdecode(pointer.rstrip(b"\n")))))
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/comm", encoding="utf-8", errors="replace") as fh:
                if fh.read().strip() != "git":
                    continue
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                args = os.fsdecode(fh.read()).split("\0")[1:-1]
            cwd = os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            continue  # it ended, or belongs to someone else
        command = guard.split_globals(args)[1]
        if command and command not in _HARMLESS and any(
                guard._within(cwd, place) or any(place in arg for arg in args)
                for place in places):
            return (f"`git {gitlayout._printable(command)}` (process {pid}) is running in this "
                    "Project. Finish or end it first")
    return ""


def _new_opts(cfg: guard.Config, data: bytes) -> bytes:
    """``sequencer/opts`` without the strategies that are not Git's own."""
    def foreign(raw: bytes) -> list:
        entries = parse_config(raw)
        if entries is None:
            raise guard.GuardError("sequencer/opts cannot be read as Git configuration")
        return [v for k, v in entries
                if k.lower() == "options.strategy" and not gitlayout.git_carries_out(v)]

    with tempfile.TemporaryDirectory(prefix="boxa-review-opts-") as folder:
        path = os.path.join(folder, "opts")
        with open(path, "wb") as fh:
            fh.write(data)
        for name in dict.fromkeys(foreign(data)):
            subprocess.run([cfg.real_git, "config", "--file", path, "--fixed-value",
                            "--unset-all", "options.strategy", name], env=git_env(folder),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        with open(path, "rb") as fh:
            new = fh.read()
    if foreign(new):
        raise guard.GuardError("Git cannot take the strategy out of sequencer/opts")
    return new


def _remove(cfg: guard.Config, state: State) -> None:
    """Take out what the finder names. Everything is read and computed before
    the first write, through directories that are opened without following a
    link."""
    folder = os.path.join(state.gitdir, "rebase-merge" if state.op == "rebase" else "sequencer")
    dfd = fsops.open_dir_nofollow(folder)
    try:
        if state.op == "cherry-pick":
            data = fsops.read_regular_at(dfd, "opts", gitlayout._OPTS_LIMIT)
            if data is not None:
                fsops.replace_regular_at(dfd, "opts", _new_opts(cfg, data))
            return
        todo = fsops.read_regular_at(dfd, "git-rebase-todo", gitlayout._TODO_LIMIT)
        name = fsops.read_regular_at(dfd, "strategy", gitlayout._SHOWN_CHARS)
        if todo is not None:
            new = gitlayout.without_program_lines(todo)
            # Before its first command Git refuses a list without any; `noop`
            # is what it writes itself then.
            if not re.search(rb"^[ \t]*[^#\s]", new, re.M) \
                    and fsops.read_regular_at(dfd, "done", gitlayout._TODO_LIMIT) is None:
                new += b"noop\n"
            if new != todo:
                fsops.replace_regular_at(dfd, "git-rebase-todo", new)
        # `strategy_opts` stays: without a strategy Git takes the options for
        # its own one and passes over those it does not know.
        if name is not None and not gitlayout.git_carries_out(
                re.sub("\n$", "", name.decode("utf-8", "replace"))):
            fsops.unlink_at(dfd, "strategy")
            fsops.fsync_dir(dfd)
    finally:
        os.close(dfd)


def _git_env(cfg: guard.Config) -> dict:
    """The owner's Git environment. Git runs in a directory the Container
    writes, so no entry of ``PATH`` may lead there."""
    env = host_git_env(cfg.home)
    roots = guard.known_roots(cfg.home, cfg.policy, cfg.inbox, cfg.projects)
    env["PATH"] = ":".join(p for p in env["PATH"].split(":")
                           if os.path.isabs(p) and not guard.reachable(p, roots)) or "/usr/bin:/bin"
    return env


def _abort(cfg: guard.Config, state: State, keeper) -> tuple:
    """``(exit code, what Git said)``."""
    where, reason = _abort_place(cfg, state)
    if reason:
        raise guard.GuardError(f"Boxa does not run Git here: {reason}")
    os.chdir(where)
    with tempfile.TemporaryFile() as fh:
        kept = os.dup(1)
        os.dup2(fh.fileno(), 1)
        try:
            code = guard._run_git(cfg, [state.op, "--abort"], _git_env(cfg), keeper, stderr=fh)
        finally:
            os.dup2(kept, 1)
            os.close(kept)
        fh.seek(0)
        return code, fh.read(4000).decode("utf-8", "replace").strip()


def _find(key: str, where: str, op: str) -> Optional[State]:
    return next((s for s in states_of(key) if (s.where, s.op) == (where, op)), None)


def _answer(phase: str, text: str) -> dict:
    return {"phase": phase, "good": phase == "done", "text": text}


def _act(cfg: guard.Config, hold, key: str, where: str, op: str, action: str, digest: str,
         no_pause: bool) -> dict:
    down = ""
    try:
        held = hold.take()
    except guard.EngineDown as exc:
        down, held = str(exc), {"paused": [], "already": []}
        if not no_pause:
            return _answer("down", "Docker does not answer, so no Container can be paused "
                           f"({down}). Nothing was changed. A Container that still runs could "
                           "write the state in the same moment.")
    guard.check_inputs(cfg)
    guard.check_channel(cfg, not down)
    state = _find(key, where, op)
    if state is None:
        return _answer("gone", f"The {op} state does not run a program any more. Nothing was "
                               "changed.")
    busy = _running_git(state)
    if busy:
        raise guard.GuardError(busy)
    now = view(cfg, state)
    if now["problem"]:
        raise guard.GuardError(now["problem"])
    if now["digest"] != digest:
        return _answer("changed", "The state changed after it was shown, so nothing was changed. "
                                  "This is the new state.")
    names = ", ".join(held["paused"] + held["already"])
    held_text = f" Paused meanwhile: {names}." if names else ""
    if action == "abort":
        code, said = _abort(cfg, state, hold.keeper)
        if code == 0:
            return _answer("done", f"Aborted: `git {op} --abort` ran and none of the programs "
                                   f"did.{held_text}")
        return _answer("failed", f"`git {op} --abort` failed with exit code {code}. None of the "
                                 f"programs ran. Git said: {said or 'nothing'}")
    try:
        _remove(cfg, state)
    finally:
        left = _find(key, where, op)
    if left is None:
        return _answer("done", f"Removed: {state.programs} line(s) or setting(s) that would run a "
                               f"program. The {op} is still in progress, with everything else as "
                               f"it was.{held_text}")
    return _answer("failed", "Not everything could be removed. This would still run: "
                   + "; ".join(gitlayout._printable(f["message"]) for f in left.findings))


def worker() -> int:
    """Carry out one decision: the order on standard input, the answer on
    standard output. It lives apart from the server and from the terminal, so
    their end does not interrupt it, and its own end releases the pause."""
    order = json.load(sys.stdin)
    cfg = guard.Config(**order["config"])
    notes: list = []
    hold = guard._Hold(cfg, [order["key"]], notes.append, alone=True)
    try:
        answer = _act(cfg, hold, order["key"], order["where"], order["op"], order["action"],
                      order["digest"], order["no_pause"])
    except (guard.GuardError, gitlayout.LayoutError, fsops.FsError, OSError,
            subprocess.SubprocessError) as exc:
        answer = _answer("refused", f"This could not be carried out: {exc}. Look at the state "
                                    "again.")
    finally:
        hold.drop(notes.append)
    print(json.dumps(dict(answer, text=" ".join([answer["text"], *notes]))), flush=True)
    return 0


# --- the side of the owner: server, launcher and command line ---------------------------------

class States:
    def __init__(self, paths, store, keys: Callable[[], list], log: Callable[[str], None]) -> None:
        self.paths, self.store, self.keys, self.log = paths, store, keys, log
        self._logged: dict = {}    # id -> the lines this process wrote into the log
        self._retry_at: dict = {}  # id -> when a notification that failed is due again
        self._look_at: dict = {}   # id -> when a kept state is compared again
        self._release_at = 0.0

    @property
    def config(self) -> guard.Config:
        return engine_config(self.paths)

    def found(self) -> tuple:
        """``(states, Projects that could not be read)``."""
        states, unread = [], []
        for key in self.keys():
            try:
                states += states_of(key)
            except (gitlayout.LayoutError, OSError):
                unread.append(key)
        return states, unread

    def find(self, start: str) -> Optional[State]:
        found = [s for s in self.found()[0] if s.id.startswith(start)]
        return found[0] if len(found) == 1 else None

    def view(self, state: State) -> dict:
        doc = view(self.config, state)
        doc["kept"] = bool(doc["fingerprint"]) and \
            self._load().get(state.id, {}).get("kept") == doc["fingerprint"]
        return doc

    # --- the record ------------------------------------------------------------------------

    def _load(self) -> dict:
        doc = self.store._read_json(self.store._p("danger.json")) or {}
        return {k: v for k, v in doc.items() if isinstance(v, dict)}

    def _save(self, doc: dict) -> None:
        self.store._write_json(self.store._p("danger.json"), doc)

    @contextmanager
    def _lock(self, wait: float) -> Iterator[bool]:
        fd = os.open(self.store._p("danger.lock"),
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            end = time.monotonic() + wait
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= end:
                        yield False
                        return
                    time.sleep(0.05)
            yield True
        finally:
            os.close(fd)

    def _fingerprint(self, state: State) -> str:
        try:
            return guard.fingerprint(self.config, [(state.where, state.gitdir)])
        except (guard.GuardError, fsops.FsError, OSError):
            return ""

    def is_kept(self, state: State) -> bool:
        kept = self._load().get(state.id, {}).get("kept")
        return bool(kept) and self._fingerprint(state) == kept

    # --- notifications ----------------------------------------------------------------------

    def log_new(self, states: list) -> None:
        for state in states:
            if self._logged.get(state.id) != state.lines:
                self._logged[state.id] = state.lines
                self.log(f"DANGER: {state.op} state that runs a program in {state.key}; do not "
                         f"continue the {state.op} before: boxa review show "
                         f"{approval.short(state.id)}")

    def _due(self, doc: dict, states: list, instance: str,
             has_session: Callable[[], bool]) -> tuple:
        """``(loud, quiet)``: states to announce, and those whose notification
        needs a link that works. A kept state is compared as a whole."""
        loud, quiet, now = [], [], time.monotonic()
        for state in states:
            rec = doc.get(state.id, {})
            if rec.get("kept"):
                if now < self._look_at.get(state.id, 0.0):
                    continue
                same = self._fingerprint(state) == rec["kept"]
                # Never more than 5% of the time, also with a large index.
                self._look_at[state.id] = time.monotonic() + 20 * (time.monotonic() - now)
                if same:
                    continue
                rec.update(kept="", announced="")
            if now < self._retry_at.get(state.id, 0.0):
                continue
            if rec.get("announced") != state.lines:
                loud.append(state)
            elif instance and (rec.get("instance") != instance or (
                    not self.store.has_ticket(rec.get("ticket", "")) and not has_session())):
                quiet.append(state)
        return loud, quiet

    def _withdraw(self, doc: dict, rec: dict, platform) -> None:
        """Take back the notification and the link of a record, unless they
        are those of a summary that another state still needs."""
        others = [r for r in doc.values() if r is not rec]
        ticket, tag = rec.get("ticket"), rec.get("tag")
        rec.update(ticket="", tag="")
        if ticket and all(r.get("ticket") != ticket for r in others):
            self.store.drop_ticket(ticket)
        if tag and all(r.get("tag") != tag for r in others):
            platform.clear([tag])

    def announce(self, platform, instance: str = "", base_url: str = "",
                 has_session: Callable[[], bool] = lambda: True, wait: float = 0.0) -> list:
        """Send what is due; ``[(state, delivered)]``. ``instance`` and
        ``base_url`` are those of the running review server: its page is what a
        click opens, and the link starts a session once. Without a server the
        notification has no click and names the terminal command.

        A state is announced once, whoever is first. After a restart of the
        server, or when the link was used and no browser session is left, the
        notification is replaced without a new alert."""
        with self._lock(wait) as held:
            if not held:
                return []  # another process looks at the same states now
            states, unread = self.found()
            doc = self._load()
            before = json.dumps(doc, sort_keys=True)
            alive = {s.id for s in states}
            for uid in [u for u, rec in doc.items()
                        if u not in alive and rec.get("key") not in unread]:
                self._withdraw(doc, doc[uid], platform)
                del doc[uid]
            for rec in doc.values():
                if rec.get("kept") and (rec.get("tag") or rec.get("ticket")):
                    self._withdraw(doc, rec, platform)
            loud, quiet = self._due(doc, states, instance, has_session)
            self.log_new(loud)
            for uid in set(self._logged) - alive:
                del self._logged[uid]
            if json.dumps(doc, sort_keys=True) != before:
                self._save(doc)
            sent = []
            for batch, is_quiet in ((loud, False), (quiet, True)):
                groups = [batch] if len(batch) >= SUMMARY_THRESHOLD else [[s] for s in batch]
                for group in groups if batch else []:
                    done = self._send(platform, doc, group, instance, base_url, is_quiet)
                    sent += [(s, done) for s in group if not is_quiet or not done]
            return sent

    def _send(self, platform, doc: dict, group: list, instance: str, base_url: str,
              quiet: bool) -> bool:
        if len(group) == 1:
            title, body = alert(group[0], bool(instance))
            tag, page, hint = group[0].id, f"/s/{group[0].id}", _hint(group[0], bool(instance))
        else:
            names = ", ".join(sorted({os.path.basename(s.key) for s in group}))
            title = "DANGER: do NOT continue a rebase or cherry-pick yet"
            body = f"{len(group)} states in {names} would run a program on this machine."
            tag, page, hint = SUMMARY_TAG, "/", "Or in a terminal: boxa review list"
        ticket = ""
        if instance:
            secret = self.store.create_ticket(instance, page, None)
            ticket = hashlib.sha256(secret.encode()).hexdigest()
            done = platform.notify(title, body, f"{base_url}/auth/{secret}", tag, hint=hint,
                                   danger=True, quiet=quiet)
        else:
            done = platform.warn(title, f"{body}\n{hint}", tag, quiet=quiet)
        if done is False:
            if ticket:
                self.store.drop_ticket(ticket)
            for state in group:
                self._retry_at[state.id] = time.monotonic() + RETRY
            return False
        for state in group:
            rec = doc.setdefault(state.id, {})
            if rec.get("tag") == tag:
                rec["tag"] = ""  # the new notification took its place
            self._withdraw(doc, rec, platform)
            rec.update(key=state.key, announced=state.lines, instance=instance, ticket=ticket,
                       tag=tag, kept="")
            self._retry_at.pop(state.id, None)
        self._save(doc)
        return True

    def farewell(self, platform, until: float) -> None:
        """The server ends, and with it every link. A state that is still there
        keeps a notification, now without a click. After ``until`` none is
        sent any more: the next server waits, and announces it."""
        with self._lock(max(5.0, until - time.monotonic())) as held:
            if not held:
                return
            platform.clear([])
            doc = self._load()
            left = [s for s in self.found()[0]
                    if doc.get(s.id, {}).get("announced") == s.lines and not doc[s.id].get("kept")]
            groups = [left] if len(left) >= SUMMARY_THRESHOLD else [[s] for s in left]
            for group in groups if left else []:
                if time.monotonic() >= until:
                    return
                self._send(platform, doc, group, "", "", quiet=True)

    def release_left_paused(self) -> None:
        """Containers stay paused when the process that acts and its keeper are
        killed at once. The record says so."""
        if time.monotonic() < self._release_at:
            return
        self._release_at = time.monotonic() + 30.0
        for name in guard.orphans(self.config, release=True):
            self.log(f"{name} is still paused. Unpause it: docker unpause {name}")

    # --- decisions -----------------------------------------------------------------------------

    def decide(self, state: State, action: str, digest: str, no_pause: bool = False) -> dict:
        """Carry out one decision about what was shown as ``digest``. Returns
        ``{"phase", "good", "text"}``. The notification goes away with the next
        look of the server."""
        if action not in ACTIONS:
            return _answer("refused", "Unknown action. Nothing was changed.")
        if action == "keep":
            return self._keep(state, digest)
        order = {"config": dataclasses.asdict(self.config), "key": state.key,
                 "where": state.where, "op": state.op, "action": action, "digest": digest,
                 "no_pause": no_pause}
        proc = subprocess.Popen([sys.executable, "-I", "-B", "-c", _WORKER, _SCRIPTS_DIR],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, cwd="/", start_new_session=True)
        try:
            out, _ = proc.communicate(json.dumps(order).encode(), timeout=ACT_WAIT)
        except subprocess.TimeoutExpired:
            return _answer("running", "It still works on it. Look at the state again later.")
        try:
            answer = json.loads(out)
        except ValueError:
            return _answer("refused", "The process that carries this out was killed. Look at the "
                                      "state again.")
        self.log(f"{action} of the {state.op} state {approval.short(state.id)}: {answer['phase']}")
        return answer

    def _keep(self, state: State, digest: str) -> dict:
        with self._lock(LOCK_WAIT) as held:
            if not held:
                return _answer("refused", "A notification is being sent. Try again.")
            now = view(self.config, state)
            if now["problem"] or not now["complete"]:
                return _answer("refused", "This state cannot be shown in full, so it cannot be "
                                          "kept.")
            if now["digest"] != digest:
                return _answer("changed", "The state changed after it was shown, so it is not "
                                          "kept. This is the new state.")
            doc = self._load()
            doc.setdefault(state.id, {}).update(key=state.key, announced=state.lines,
                                                kept=now["fingerprint"])
            self._save(doc)
        self.log(f"keep of the {state.op} state {approval.short(state.id)}: done")
        return _answer("done", f"Kept. Nothing was changed, and this state is not announced again "
                               f"until it changes. `git {state.op} --continue` still runs these "
                               "programs.")
