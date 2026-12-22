"""Host-owned review policy: Project key -> targets and allowed scopes.

Format (``schema`` must match exactly; unknown keys are refused)::

    {
      "schema": "boxa.review.policy/1",
      "projects": [
        {
          "key": "/home/me/Projekty/app",
          "targets": [
            {
              "id": "fixture-note",
              "kind": "file",
              "path": "/home/me/review-fixture/note.txt",
              "effect": "Replace the fixture note",
              "scopes": ["project"],
              "secret": false,
              "max_bytes": 65536
            }
          ]
        }
      ]
    }

A request names a target only by ``id``. The destination, the effect text,
the allowed scopes and the secret classification come from here, never from
the request. The Project key is never read from a request either: the
caller's channel (see :func:`channel_id`) selects the Project entry.

Target kinds live in :data:`KINDS`. ``file`` is for synthetic fixtures only
and refuses real protected locations (profiles, Git configuration, ``.git``
directories). ``git-store`` (issue 04) names a Shared checkout's Protected
store; a request then names one member of it (``config``, ``hooks/pre-push``,
``helpers/check``...), and ``operations`` lists the named safe Git
operations the host applies without review (only ``set-upstream``).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, field
from typing import Optional

from . import fsops
from .gitcheck import STORE_NAME
from .paths import Paths, container_visible_dirs, is_within

__all__ = [
    "POLICY_SCHEMA",
    "SCOPES",
    "KINDS",
    "PolicyError",
    "Target",
    "Project",
    "Policy",
    "channel_id",
    "load_policy",
    "parse_policy",
    "GIT_OPERATIONS",
]

POLICY_SCHEMA = "boxa.review.policy/1"
SCOPES = ("project", "all-containers", "all-containers-and-host")
SCOPE_TEXT = {
    "project": "this Project's Container only",
    "all-containers": "all Containers",
    "all-containers-and-host": "all Containers and the host",
}
TARGET_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
MAX_POLICY_BYTES = 256 * 1024
HARD_MAX_CONTENT = 128 * 1024
DEFAULT_MAX_CONTENT = 64 * 1024


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class Target:
    id: str
    kind: str
    path: str
    effect: str
    scopes: tuple
    secret: bool
    max_bytes: int
    operations: tuple = ()

    def destination(self, member: Optional[str]) -> str:
        """The host path a request for ``member`` changes (git-store only)."""
        if self.kind == "git-store":
            return os.path.join(self.path, member or "")
        return self.path


@dataclass(frozen=True)
class Project:
    key: str
    targets: dict = field(default_factory=dict)

    @property
    def channel(self) -> str:
        return channel_id(self.key)


@dataclass(frozen=True)
class Policy:
    projects: dict  # key -> Project

    def by_channel(self, channel: str) -> Optional[Project]:
        for project in self.projects.values():
            if project.channel == channel:
                return project
        return None

    def target(self, project_key: str, target_id: str) -> Optional[Target]:
        project = self.projects.get(project_key)
        return project.targets.get(target_id) if project else None

    @property
    def roots(self) -> list:
        return list(self.projects)


def channel_id(project_key: str) -> str:
    """The outbox directory name for a Project key (host-derived)."""
    return hashlib.sha256(b"boxa-review-channel/1\0" + project_key.encode()).hexdigest()[:32]


# --- Target kinds -------------------------------------------------------------

# Real protected locations a synthetic ``file`` target must never name.
_REAL_HOME_TARGETS = (".claude", ".codex", ".agents", ".ssh", ".gitconfig",
                      ".config/git", ".config/boxa", ".local/share/claude",
                      ".bashrc", ".zshrc", ".profile", ".bash_profile",
                      ".config/autostart", ".config/systemd")


def _validate_file_kind(path: str, paths: Paths, project_key: str) -> None:
    parts = path.split(os.sep)
    if ".git" in parts:
        raise PolicyError("kind 'file' cannot name a path inside a .git directory")
    for rel in _REAL_HOME_TARGETS:
        if is_within(path, os.path.join(paths.home, rel)):
            raise PolicyError("kind 'file' is for synthetic targets; it cannot name a profile, "
                              "shell startup or Git configuration path")
    for root in container_visible_dirs(paths.home):
        if is_within(path, root):
            raise PolicyError("kind 'file' cannot name a path inside a Container mount")
    for root in (paths.state_dir, paths.inbox_root):
        if is_within(path, root):
            raise PolicyError("a target cannot lie inside the review state or inbox")


def _validate_git_store_kind(path: str, paths: Paths, project_key: str) -> None:
    """A Shared checkout's Protected store (issue 04): exactly
    ``<project key>/.git/boxa-protected``. The member a request names is
    resolved below it by :func:`review.gitcheck.parse_member`."""
    if path != os.path.join(project_key, ".git", STORE_NAME):
        raise PolicyError(f"kind 'git-store' must name <project key>/.git/{STORE_NAME}")
    for root in (paths.state_dir, paths.inbox_root):
        if is_within(path, root):
            raise PolicyError("a target cannot lie inside the review state or inbox")


KINDS = {"file": _validate_file_kind, "git-store": _validate_git_store_kind}
GIT_OPERATIONS = ("set-upstream",)


# --- Parsing ------------------------------------------------------------------

def _keys(obj: dict, required: set, optional: set, where: str) -> None:
    if not isinstance(obj, dict):
        raise PolicyError(f"{where}: expected an object")
    missing = required - obj.keys()
    extra = obj.keys() - required - optional
    if missing:
        raise PolicyError(f"{where}: missing {sorted(missing)}")
    if extra:
        raise PolicyError(f"{where}: unknown keys {sorted(extra)}")


def _abs_path(value, where: str) -> str:
    if not isinstance(value, str) or not value or not os.path.isabs(value) \
            or os.path.normpath(value) != value or "\0" in value:
        raise PolicyError(f"{where}: expected a normalized absolute path")
    return value


def _no_dups(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise PolicyError("duplicate key in policy")
        out[k] = v
    return out


def parse_policy(raw: bytes, paths: Paths) -> Policy:
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dups)
    except PolicyError:
        raise
    except (UnicodeDecodeError, ValueError) as exc:
        raise PolicyError(f"policy is not valid JSON: {exc}") from None
    _keys(doc, {"schema", "projects"}, set(), "policy")
    if doc["schema"] != POLICY_SCHEMA:
        raise PolicyError(f"policy schema must be {POLICY_SCHEMA}")
    if not isinstance(doc["projects"], list):
        raise PolicyError("policy.projects must be a list")
    projects: dict = {}
    for i, p in enumerate(doc["projects"]):
        where = f"projects[{i}]"
        _keys(p, {"key", "targets"}, set(), where)
        key = _abs_path(p["key"], f"{where}.key")
        if key in projects:
            raise PolicyError(f"{where}: duplicate Project key")
        if not isinstance(p["targets"], list):
            raise PolicyError(f"{where}.targets must be a list")
        targets: dict = {}
        for j, t in enumerate(p["targets"]):
            tw = f"{where}.targets[{j}]"
            _keys(t, {"id", "kind", "path", "effect", "scopes"},
                  {"secret", "max_bytes", "operations"}, tw)
            tid = t["id"]
            if not isinstance(tid, str) or not TARGET_ID_RE.match(tid):
                raise PolicyError(f"{tw}.id must match {TARGET_ID_RE.pattern}")
            if tid in targets:
                raise PolicyError(f"{tw}: duplicate target id")
            kind = t["kind"]
            if kind not in KINDS:
                raise PolicyError(f"{tw}.kind must be one of {sorted(KINDS)}")
            path = _abs_path(t["path"], f"{tw}.path")
            KINDS[kind](path, paths, key)
            effect = t["effect"]
            if not isinstance(effect, str) or not effect.strip() or len(effect) > 200 \
                    or not effect.isprintable():
                raise PolicyError(f"{tw}.effect must be printable text of at most 200 characters")
            scopes = t["scopes"]
            if not isinstance(scopes, list) or not scopes or len(set(scopes)) != len(scopes) \
                    or any(s not in SCOPES for s in scopes):
                raise PolicyError(f"{tw}.scopes must be a non-empty list from {list(SCOPES)}")
            secret = t.get("secret", False)
            if not isinstance(secret, bool):
                raise PolicyError(f"{tw}.secret must be a boolean")
            max_bytes = t.get("max_bytes", DEFAULT_MAX_CONTENT)
            if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) \
                    or not 1 <= max_bytes <= HARD_MAX_CONTENT:
                raise PolicyError(f"{tw}.max_bytes must be 1..{HARD_MAX_CONTENT}")
            operations = t.get("operations", [])
            if kind != "git-store" and operations:
                raise PolicyError(f"{tw}.operations is only allowed for kind 'git-store'")
            if not isinstance(operations, list) or len(set(operations)) != len(operations) \
                    or any(o not in GIT_OPERATIONS for o in operations):
                raise PolicyError(f"{tw}.operations must be a list from {list(GIT_OPERATIONS)}")
            targets[tid] = Target(tid, kind, path, effect, tuple(scopes), secret, max_bytes,
                                  tuple(operations))
        projects[key] = Project(key, targets)
    return Policy(projects)


def load_policy(paths: Paths) -> Policy:
    """Read the policy file; it must be a private regular file of this user."""
    try:
        parent_fd = fsops.open_dir_nofollow(os.path.dirname(paths.policy_path))
    except FileNotFoundError:
        raise PolicyError(f"no review policy at {paths.policy_path}") from None
    except fsops.FsError as exc:
        raise PolicyError(f"policy directory: {exc}") from None
    try:
        name = os.path.basename(paths.policy_path)
        try:
            st = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            raise PolicyError(f"no review policy at {paths.policy_path}") from None
        if not stat.S_ISREG(st.st_mode):
            raise PolicyError("the review policy must be a regular file, not a symlink")
        if st.st_uid != os.getuid() or st.st_mode & 0o022:
            raise PolicyError("the review policy must be owned by you and not group/world writable")
        try:
            raw = fsops.read_regular_at(parent_fd, name, MAX_POLICY_BYTES)
        except fsops.FsError as exc:
            raise PolicyError(f"policy: {exc}") from None
    finally:
        os.close(parent_fd)
    policy = parse_policy(raw or b"", paths)
    for key in policy.projects:
        if is_within(paths.policy_path, key):
            raise PolicyError("the review policy must not lie inside a Project root")
    return policy
