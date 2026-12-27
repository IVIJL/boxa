"""Validation of Protected changes to a Shared checkout's Git inputs (issue 04).

A ``git-store`` target names the Protected store of one Project,
``<project>/.git/boxa-protected``. A request selects one *member* of it:

    config                      the repository configuration
    config.worktree             the per-worktree configuration
    hooks/<hook>                a hook Git runs (a known hook name only)
    helpers/<name>              a helper an approved hook or config may call
    modules/<sub>/config        an existing submodule's configuration
    modules/<sub>/config.worktree
    modules/<sub>/hooks/<hook>

Everything here runs on the host against untrusted bytes. Nothing is
executed: configuration is parsed with ``git config --file ... --list``,
which neither follows includes nor runs anything, and scripts are scanned as
text.

The rules make an approval cover a *complete* version. Content that the host
would execute may call host tooling found on ``PATH`` and helpers inside the
Protected store. It may not name a file of the Project's work tree, a
relative path, the work tree root, or a tool that runs Project-defined
commands, because those are mutable from the Container. Configuration may not
move hooks or includes out of the store, and no destination may resolve into
the Project. Destinations are checked on the whole configuration host Git
reads after the change (:func:`check_destinations`), not on one file. The
scan of scripts is a heuristic. It refuses what it recognizes;
the diff remains the review.
"""

from __future__ import annotations

import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
import urllib.parse
from dataclasses import dataclass, field
from typing import Iterable, Optional

from . import fsops

__all__ = [
    "STORE_NAME",
    "HELPERS_DIR",
    "GIT_HOOKS",
    "MemberError",
    "Finding",
    "Check",
    "parse_member",
    "member_mode",
    "parse_config",
    "check_config",
    "check_script",
    "check_member",
    "check_destinations",
    "git_env",
    "host_git_env",
]

STORE_NAME = "boxa-protected"
HELPERS_DIR = "helpers"

GIT_HOOKS = frozenset((
    "applypatch-msg", "pre-applypatch", "post-applypatch", "pre-commit", "pre-merge-commit",
    "prepare-commit-msg", "commit-msg", "post-commit", "pre-rebase", "post-checkout",
    "post-merge", "pre-push", "pre-receive", "update", "proc-receive", "post-receive",
    "post-update", "reference-transaction", "push-to-checkout", "pre-auto-gc", "post-rewrite",
    "sendemail-validate", "fsmonitor-watchman", "p4-changelist", "p4-prepare-changelist",
    "p4-post-changelist", "p4-pre-submit", "post-index-change",
))
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_SUB_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}(/[A-Za-z0-9_][A-Za-z0-9._-]{0,63}){0,7}$")
MAX_CONFIG_ENTRIES = 2000


class MemberError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Finding:
    code: str
    message: str


@dataclass
class Check:
    """Result of validating one proposed member version."""
    findings: list = field(default_factory=list)   # refusals
    helpers: set = field(default_factory=set)      # store members it calls
    notes: list = field(default_factory=list)      # shown on the review page

    @property
    def ok(self) -> bool:
        return not self.findings

    def refuse(self, code: str, message: str) -> None:
        self.findings.append(Finding(code, message))


# --- members ------------------------------------------------------------------

def parse_member(member: str, submodules: Iterable[str]) -> tuple:
    """Return ``(kind, relpath)``; kind is ``config``, ``hook`` or ``helper``.

    ``submodules`` are the submodule names the host layout recorded. Nothing
    outside this grammar can be addressed, so a member never escapes the
    store.
    """
    if not isinstance(member, str) or len(member) > 200 or "\0" in member \
            or member != os.path.normpath(member) or member.startswith("/"):
        raise MemberError("unknown-member", "the member is not a Protected store entry")
    if member in ("config", "config.worktree"):
        return "config", member
    head, _, rest = member.partition("/")
    if head == "hooks" and rest in GIT_HOOKS:
        return "hook", member
    if head == HELPERS_DIR and _NAME_RE.match(rest):
        return "helper", member
    if head == "modules":
        for sub in sorted(submodules, key=len, reverse=True):
            prefix = f"modules/{sub}/"
            if member.startswith(prefix) and _SUB_RE.match(sub):
                tail = member[len(prefix):]
                if tail in ("config", "config.worktree"):
                    return "config", member
                if tail.startswith("hooks/") and tail[6:] in GIT_HOOKS:
                    return "hook", member
    raise MemberError("unknown-member", "the member is not a Protected store entry")


def member_mode(kind: str) -> int:
    """File mode for a member created by an approval."""
    return 0o755 if kind in ("hook", "helper") else 0o644


# --- running git on untrusted bytes ---------------------------------------------

def git_env(home: Optional[str] = None) -> dict:
    """An environment in which git reads no user or system configuration."""
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C",
            "HOME": home or "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}


def parse_config(data: bytes) -> Optional[list]:
    """``[(key, value)]`` of a config file's own entries, or None if invalid.

    ``git config --file`` lists the file's entries without following
    includes, so an ``include.path`` shows up as an entry and is never read.
    """
    tmp = tempfile.mkdtemp(prefix="boxa-review-cfg-")
    try:
        path = os.path.join(tmp, "config")
        with open(path, "wb") as fh:
            fh.write(data)
        proc = subprocess.run(["git", "config", "--file", path, "--null", "--list"],
                              env=git_env(tmp), capture_output=True, timeout=30)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if proc.returncode != 0:
        return None
    out = []
    for entry in proc.stdout.split(b"\0"):
        if not entry:
            continue
        key, sep, value = entry.partition(b"\n")
        if not sep:
            # A key without "= value" is boolean true to Git. Listing it
            # drops that, and writing it back as an empty value would mean
            # false, so keep the meaning.
            value = b"true"
        try:
            out.append((key.decode("utf-8"), value.decode("utf-8")))
        except UnicodeDecodeError:
            return None
        if len(out) > MAX_CONFIG_ENTRIES:
            return None
    return out


def _split_key(key: str) -> tuple:
    section, _, rest = key.partition(".")
    sub, _, name = rest.rpartition(".")
    return section.lower(), sub, name.lower()


# --- paths in executable text ---------------------------------------------------

class _Paths:
    def __init__(self, project: str, home: str) -> None:
        self.project = os.path.normpath(project)
        self.store = os.path.join(self.project, ".git", STORE_NAME)
        self.home = home

    @staticmethod
    def _within(path: str, root: str) -> bool:
        return path == root or path.startswith(root.rstrip("/") + "/")

    def classify(self, token: str) -> tuple:
        """``(verdict, detail)``: ok, helper (store member) or refuse."""
        tok = token
        if tok.startswith("~/") and self.home:
            tok = os.path.join(self.home, tok[2:])
        if tok.startswith("/"):
            norm = os.path.normpath(tok)
            if self._within(norm, self.store):
                rel = os.path.relpath(norm, self.store)
                if rel.startswith(HELPERS_DIR + "/") or rel.startswith("hooks/"):
                    return "helper", rel
                return "refuse", "a Protected store path that is not a helper or hook"
            if self._within(norm, self.project):
                return "refuse", "a file inside the Project, which the Container can change"
            return "ok", ""
        if tok.startswith("./") or tok.startswith("../"):
            return "refuse", "a relative path, which resolves inside the Project work tree"
        if "/" in tok and not tok.startswith("$") and "://" not in tok:
            first = tok.split("/", 1)[0]
            if first and os.path.lexists(os.path.join(self.project, first)):
                return "refuse", "a relative path into the Project work tree"
        return "ok", ""


# Tools whose purpose is to run commands defined by files in the Project.
_PROJECT_RUNNERS = frozenset((
    "make", "gmake", "npm", "npx", "pnpm", "yarn", "bun", "deno", "pre-commit", "husky",
    "lint-staged", "tox", "nox", "poetry", "pipenv", "composer", "rake", "bundle", "gradle",
    "gradlew", "mvn", "mvnw", "just", "task", "docker", "docker-compose", "podman", "lefthook",
))
_WORKTREE_WORDS = ("--show-toplevel", "--show-cdup", "--show-prefix", "GIT_WORK_TREE")
_TOKEN_RE = re.compile(r"[^\s'\"`;|&(){}<>,]+")


def _scan_tokens(tokens: Iterable[str], paths: _Paths, check: Check, where: str) -> None:
    for raw in tokens:
        for tok in [raw] + ([raw.split("=", 1)[1]] if "=" in raw else []):
            if not tok:
                continue
            verdict, detail = paths.classify(tok)
            if verdict == "helper":
                check.helpers.add(detail)
            elif verdict == "refuse":
                check.refuse("project-dependency", f"{where} names {tok!r}: {detail}")
            if tok in _PROJECT_RUNNERS or os.path.basename(tok) in _PROJECT_RUNNERS:
                check.refuse("project-dependency",
                             f"{where} runs {tok!r}, which executes commands defined by Project "
                             "files. Project commands belong in the Inner container.")
            if any(w in tok for w in _WORKTREE_WORDS):
                check.refuse("project-dependency",
                             f"{where} resolves the work tree ({tok!r}) to run files from it")


def check_script(content: bytes, project: str, home: str = "", where: str = "the script") -> Check:
    """Scan a hook or helper for references to mutable Project content."""
    check = Check()
    paths = _Paths(project, home)
    text = content.decode("utf-8", "replace")
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if number == 1 and stripped.startswith("#!"):
            _scan_tokens(_TOKEN_RE.findall(stripped[2:]), paths, check, f"{where} (interpreter line)")
            continue
        if stripped.startswith("#") or not stripped:
            continue
        _scan_tokens(_TOKEN_RE.findall(line), paths, check, f"{where}, line {number}")
    if check.helpers:
        check.notes.append("Calls Protected store content: " + ", ".join(sorted(check.helpers)))
    return check


# --- configuration --------------------------------------------------------------

_BOOL_WORDS = {"true", "false", "yes", "no", "on", "off", "1", "0", ""}

# (section, subsection required?, names) whose value is a command or a program.
_EXEC_EXACT = {
    ("core", "fsmonitor"), ("core", "sshcommand"), ("core", "editor"), ("core", "pager"),
    ("core", "askpass"), ("core", "gitproxy"), ("core", "alternaterefscommand"),
    ("credential", "helper"), ("gpg", "program"), ("sequence", "editor"), ("diff", "external"),
    ("uploadpack", "packobjectshook"), ("sendemail", "smtpserver"), ("web", "browser"),
    ("init", "templatedir"),
}
_EXEC_SUB = {
    "credential": {"helper"}, "gpg": {"program", "defaultkeycommand"},
    "filter": {"clean", "smudge", "process"},
    "diff": {"textconv", "command"}, "merge": {"driver"}, "mergetool": {"cmd", "path"},
    "difftool": {"cmd", "path"}, "browser": {"cmd", "path"}, "man": {"cmd", "path"},
    "remote": {"uploadpack", "receivepack", "vcs"}, "trailer": {"command", "cmd"},
    "sendemail": {"smtpserver"},
}
_REFUSED = {
    ("core", "hookspath"): "moves the hooks out of the Protected store; hooks are proposed "
                           "with `boxa-review git hook`",
    ("core", "worktree"): "redirects the work tree Git uses",
}


def _url_problem(url: str, paths: _Paths) -> Optional[str]:
    low = url.lower()
    if low.startswith("ext::") or low.startswith("fd::"):
        return "uses a transport that runs a command"
    if "::" in url.split("/", 1)[0]:
        return None  # another remote helper, looked up on PATH
    if "://" in url:
        if not low.startswith("file://"):
            return None
        # Git percent-decodes a file URL, then drops any host part
        # (file://localhost/, file://x/ and file://%2F all reach a local path).
        local = urllib.parse.unquote(url[7:], errors="surrogateescape")
        if not local.startswith("/"):
            local = local[local.index("/"):] if "/" in local else ""
        if not local:
            return "is a file URL without a path"
    elif re.match(r"^[^/:]+:", url) and not re.match(r"^[A-Za-z]:[\\/]", url):
        return None  # scp-like ssh address
    else:
        local = url
    if local.startswith("~"):
        if local.startswith("~/") and paths.home:
            local = os.path.join(paths.home, local[2:])
        elif not local.startswith("~/"):
            local = os.path.expanduser(local)
    if not local.startswith("/"):
        return "is a relative local path, which may resolve inside the Project"
    # Git collapses repeated slashes and resolves dot segments and symlinks
    # when it opens the repository; compare the same resolved path.
    # A ".." segment is refused outright: Git resolves symlinks before it
    # steps up, so a link the Container creates later, after the approval,
    # could turn /project/link/../../x into a path inside the Project.
    if ".." in local.split("/"):
        return ("contains a '..' segment, which may resolve inside the Project through "
                "a symlink")
    norm = os.path.normpath(re.sub(r"/+", "/", local))
    project = os.path.realpath(paths.project)
    if paths._within(norm, paths.project) or paths._within(os.path.realpath(norm), project):
        return ("is a repository inside the Project; pushing there would run hooks the "
                "Container can write")
    return None


def host_git_env(home: str) -> dict:
    """The host user's Git environment: their global and system config count."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home or "/nonexistent",
           "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0"}
    for key in ("GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_GLOBAL"):
        if key in os.environ:
            env[key] = os.environ[key]
    if os.environ.get("XDG_CONFIG_HOME") and os.environ.get("HOME") == home:
        env["XDG_CONFIG_HOME"] = os.environ["XDG_CONFIG_HOME"]
    return env


def _cfg_quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") \
        .replace("\t", "\\t") + '"'


def _cfg_text(entries: Iterable[tuple]) -> str:
    """Configuration text with ``entries`` in order (one section line each)."""
    lines = []
    for key, value in entries:
        section, _, rest = key.partition(".")
        sub, _, name = rest.rpartition(".")
        head = f"[{section}]" if not sub else \
            f"[{section} " + '"' + sub.replace("\\", "\\\\").replace('"', '\\"') + '"]'
        lines += [head, f"\t{name} = {_cfg_quote(value)}"]
    return "\n".join(lines) + "\n"


def _names_url(key: str, value: str) -> bool:
    section, sub, name = _split_key(key)
    return ((section == "branch" and bool(sub) and name in ("remote", "pushremote"))
            or (section == "remote" and not sub and name == "pushdefault")) and "/" in value


# Sections that decide where Git fetches from and publishes to.
_DEST_SECTIONS = ("remote", "url", "branch", "submodule")
_TRUE_WORDS = ("true", "yes", "on", "1")


def _is_dest(key: str) -> bool:
    return _split_key(key)[0] in _DEST_SECTIONS


def _run_git(args: list, env: dict, cwd: str) -> Optional[bytes]:
    proc = subprocess.run(["git", *args], env=env, cwd=cwd, capture_output=True, timeout=30)
    return proc.stdout if proc.returncode == 0 else None


def _host_entries(gitdir: str, home: str, cwd: str, check: Check, where: str) -> Optional[list]:
    """The host user's configuration outside the repository (system, global
    and what they include), evaluated by Git for this repository, so that an
    ``includeIf "gitdir:..."`` counts. Includes whose condition depends on
    the checked-out branch or on the repository's own configuration, and
    that change remotes or URLs, are refused: their effect cannot be
    checked here."""
    env = host_git_env(home) if home else git_env(cwd)
    args = (["--git-dir", gitdir] if os.path.isdir(gitdir) else []) + \
        ["config", "--list", "--show-scope", "--show-origin", "--null"]
    out = _run_git(args, env, cwd)
    if out is None:
        check.refuse("project-remote", f"{where}: Git cannot read the host configuration, so "
                                       "the destinations cannot be checked")
        return None
    parts = out.split(b"\0")
    entries = []
    for i in range(0, len(parts) - 2, 3):
        scope = parts[i].decode("utf-8", "replace")
        origin = parts[i + 1].decode("utf-8", "replace")
        key, sep, value = parts[i + 2].decode("utf-8", "surrogateescape").partition("\n")
        if not sep:
            value = "true"  # a valueless key is boolean true
        if scope in ("local", "worktree"):
            continue
        entries.append((key, value))
        low = key.lower()
        if low.startswith("includeif.") and low.endswith(".path") and \
                low[10:].startswith(("onbranch:", "hasconfig:")):
            path = value
            if path.startswith("~/"):
                path = os.path.join(home or "/nonexistent", path[2:])
            elif not path.startswith("/") and origin.startswith("file:"):
                path = os.path.join(os.path.dirname(origin[5:]), path)
            data = _run_git(["config", "--file", path, "--includes", "--null", "--list"],
                            env, cwd) if os.path.isfile(path) else b""
            keys = [e.partition(b"\n")[0].decode("utf-8", "replace")
                    for e in (data or b"").split(b"\0") if e]
            if data is None or any(_is_dest(k) for k in keys):
                check.refuse("conditional-config",
                             f"{where}: the host configuration has {key} = {value!r}, which "
                             "changes remotes or URLs depending on the branch or on the "
                             "configuration itself, so the destinations cannot be checked")
    return entries


def check_destinations(project: str, home: str = "", repo: str = "",
                       member: Optional[str] = None, content: Optional[bytes] = None) -> Check:
    """Check where host Git fetches from and publishes to, as it will read
    the whole configuration of one repository after a change.

    ``repo`` is ``""`` for the main repository or ``modules/<name>``.
    ``member`` and ``content`` replace that store file, so a proposal to one
    file is checked together with what the other files already hold:
    ``config`` and ``config.worktree`` (as Git reads it), the legacy
    ``remotes/`` and ``branches/`` files, and the host user's system and
    global configuration with their includes. Git itself resolves the
    result in a scratch repository: remote names, ``insteadOf`` and
    ``pushInsteadOf`` rewrites, and push remote names that are not a remote
    and so name a path. Nothing is executed.
    """
    check = Check()
    paths = _Paths(project, home)
    where = member or ("the configuration" + (f" of {repo}" if repo else ""))
    base = os.path.join(paths.store, repo) if repo else paths.store
    gitdir = os.path.join(paths.project, ".git", repo) if repo else \
        os.path.join(paths.project, ".git")
    tmp = tempfile.mkdtemp(prefix="boxa-review-dest-")
    try:
        host = _host_entries(gitdir, home, tmp, check, where)
        if host is None:
            return check
        local = {}
        for name in ("config", "config.worktree"):
            rel = f"{repo}/{name}" if repo else name
            if member == rel:
                data = content or b""
            else:
                try:
                    data = fsops.read_regular(os.path.join(base, name), 1024 * 1024) or b""
                except fsops.FsError:
                    data = b""
            entries = parse_config(data)
            if entries is None:
                return check  # reported by the per-file check
            local[name] = entries
        keep = [(k, v) for k, v in local["config"]
                if k.lower() in ("core.repositoryformatversion", "extensions.worktreeconfig")]
        scratch = os.path.join(tmp, "repo")
        for d in ("", "objects", "refs", "remotes", "branches"):
            os.mkdir(os.path.join(scratch, d))
        with open(os.path.join(scratch, "HEAD"), "w") as fh:
            fh.write("ref: refs/heads/main\n")
        with open(os.path.join(scratch, "config"), "w") as fh:
            fh.write(_cfg_text([("core.bare", "true")] + keep
                               + [e for e in host if _is_dest(e[0])]
                               + [e for e in local["config"] if _is_dest(e[0])]))
        with open(os.path.join(scratch, "config.worktree"), "w") as fh:
            fh.write(_cfg_text([e for e in local["config.worktree"] if _is_dest(e[0])]))
        legacy = set()
        for d in ("remotes", "branches"):
            src = os.path.join(base, d)
            if not os.path.isdir(src):
                continue
            for name in os.listdir(src):
                try:
                    data = fsops.read_regular(os.path.join(src, name), 1024 * 1024)
                except fsops.FsError:
                    continue
                if data is not None and _NAME_RE.match(name.lower()):
                    with open(os.path.join(scratch, d, name), "wb") as fh:
                        fh.write(data)
                    legacy.add(name)
        env = git_env(tmp)
        git = ["--git-dir", scratch]
        raw = _run_git(git + ["config", "--null", "--list"], env, tmp)
        if raw is None:
            check.refuse("project-remote", f"{where}: Git cannot read the combined "
                                           "configuration, so the destinations cannot be checked")
            return check
        seen = []
        for entry in raw.split(b"\0"):
            if entry:
                key, _, value = entry.decode("utf-8", "surrogateescape").partition("\n")
                seen.append((key, value))
        remotes = {}
        for key, value in seen:
            section, sub, name = _split_key(key)
            if section == "remote" and sub:
                remotes.setdefault(sub, set()).add(name)
        targets = []  # (what, args)
        urls = []  # each as a remote of its own: arguments are visible to every process
        for remote, names in sorted(remotes.items()):
            targets.append((f"the push URL of remote {remote!r}",
                            ["remote", "get-url", "--push", "--all", "--", remote]))
            if "url" in names:
                targets.append((f"the URL of remote {remote!r}",
                                ["remote", "get-url", "--all", "--", remote]))
        for name in sorted(legacy - set(remotes)):
            targets.append((f"the legacy remote {name!r}",
                            ["remote", "get-url", "--push", "--all", "--", name]))
        for key, value in seen:
            section, sub, name = _split_key(key)
            picks = (section == "branch" and sub and name in ("remote", "pushremote")) or \
                (section == "remote" and not sub and name == "pushdefault")
            if picks and value != "." and (value in remotes or value in legacy):
                continue
            if picks or (section == "submodule" and sub and name == "url"):
                # A push remote that is no remote is a URL or path to Git.
                if value == ".":
                    continue  # the repository itself
                if not value:
                    check.refuse("project-remote", f"{where}: Git cannot resolve {key} = ''")
                    continue
                name = value
                if value not in remotes and value not in legacy:
                    name = f"boxa-review-{secrets.token_hex(8)}"
                    urls.append((f"remote.{name}.url", value))
                targets.append((f"{key} = {value!r}", ["remote", "get-url", "--all", "--", name]))
        with open(os.path.join(scratch, "config"), "ab") as fh:
            fh.write(_cfg_text(urls).encode("utf-8", "surrogateescape"))
        for what, args in targets:
            if args[-1] == ".":
                continue  # the repository itself
            out = _run_git(git + args, env, tmp)
            if out is None:
                check.refuse("project-remote", f"{where}: Git cannot resolve {what}")
                continue
            for url in out.decode("utf-8", "surrogateescape").splitlines():
                problem = _url_problem(url, paths) if url else None
                if problem:
                    check.refuse("project-remote", f"{where}: with this configuration Git "
                                                   f"resolves {what} to {url!r}, which {problem}")
        return check
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _repo_of(member: str) -> str:
    return os.path.dirname(member)


def check_config(content: bytes, project: str, home: str = "",
                 where: str = "the configuration", keep_worktree: Optional[str] = None) -> Check:
    """``keep_worktree``: a submodule's ``core.worktree``, which must stay as
    Git wrote it; any other value or key that redirects is refused."""
    check = Check()
    entries = parse_config(content)
    if entries is None:
        check.refuse("invalid-config", f"{where} is not valid Git configuration")
        return check
    paths = _Paths(project, home)
    execs = []
    for key, value in entries:
        section, sub, name = _split_key(key)
        if section in ("include", "includeif"):
            check.refuse("include", f"{where} has {key}: an include reads a file outside the "
                                    "Protected store, so the approval would not cover it")
            continue
        reason = _REFUSED.get((section, name)) if not sub else None
        if reason and (section, name) == ("core", "worktree") and keep_worktree is not None \
                and value == keep_worktree:
            reason = None
        if reason:
            check.refuse("refused-key", f"{where} sets {key}, which {reason}")
            continue
        if section == "protocol" and name == "allow" and value.strip().lower() == "always" \
                and sub.lower() in ("", "ext", "fd"):
            check.refuse("refused-key", f"{where} sets {key} = always, which allows a transport "
                                        "that runs commands")
            continue
        is_exec = (not sub and (section, name) in _EXEC_EXACT) or \
                  (bool(sub) and name in _EXEC_SUB.get(section, ()))
        if section == "alias" and value.startswith("!"):
            is_exec = True
            value = value[1:]
        if section == "pager":
            is_exec = True
        if is_exec:
            if section == "core" and name == "fsmonitor" and value.strip().lower() in _BOOL_WORDS:
                continue
            if value.startswith("!"):
                value = value[1:]
            try:
                tokens = shlex.split(value, comments=False, posix=True)
            except ValueError:
                check.refuse("unparsable-command", f"{where} has {key} with a command that "
                                                   "cannot be parsed")
                continue
            nested = []
            for tok in tokens:
                if any(c.isspace() for c in tok):
                    try:
                        nested.extend(shlex.split(tok, posix=True))
                    except ValueError:
                        check.refuse("unparsable-command",
                                     f"{where} has {key} with a command that cannot be parsed")
            _scan_tokens(tokens + nested, paths, check, f"{where} ({key})")
            execs.append(key)
            continue
        if (section == "remote" and name in ("url", "pushurl")) or \
                (section == "submodule" and name == "url") or _names_url(key, value):
            problem = _url_problem(value, paths)
            if problem:
                check.refuse("project-remote", f"{where} sets {key}: the URL {problem}")
            continue
        if section == "url" and name in ("insteadof", "pushinsteadof") and sub:
            problem = _url_problem(sub, paths)
            if problem:
                check.refuse("project-remote", f"{where} rewrites URLs to {sub!r}, which {problem}")
    if execs:
        check.notes.append("Sets commands the host runs: " + ", ".join(sorted(set(execs))))
    if check.helpers:
        check.notes.append("Calls Protected store content: " + ", ".join(sorted(check.helpers)))
    return check


def check_member(kind: str, member: str, content: bytes, project: str, home: str = "",
                 keep_worktree: Optional[str] = None) -> Check:
    """Validate a proposed version of ``member`` (see :func:`parse_member`)."""
    if kind == "config":
        check = check_config(content, project, home, where=member, keep_worktree=keep_worktree)
        if not any(f.code in ("include", "invalid-config") for f in check.findings):
            dest = check_destinations(project, home, _repo_of(member), member, content)
            known = {f.message for f in check.findings}
            check.findings.extend(f for f in dest.findings if f.message not in known)
        return check
    check = check_script(content, project, home, where=member)
    if kind == "hook":
        check.notes.insert(0, f"Runs on the host as your user whenever Git calls the "
                              f"{os.path.basename(member)} hook.")
    else:
        check.notes.insert(0, "Runs on the host as your user when an approved hook or "
                              "configuration calls it.")
    return check
