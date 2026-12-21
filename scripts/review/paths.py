"""Host locations of the review service and where they must not be.

Three host locations:

* **policy** — ``$XDG_CONFIG_HOME/boxa/review/policy.json``, written by the
  user. Host-owned input; never mounted into a Container.
* **state** — ``$XDG_STATE_HOME/boxa/review``. Proposals, content snapshots,
  decision history, apply journals and launch tickets. Mode 0700. It must lie
  under no Project root, no profile directory and no other directory Boxa
  mounts into a Container, or the service refuses to start.
* **inbox root** — ``$XDG_STATE_HOME/boxa/review-inbox``. One subdirectory per
  Project channel (``<channel-id>/``). That subdirectory is the only part
  meant to be mounted into the Project's Container as its outbox; the
  channel it arrives in is what names the Project key.

The ``BOXA_REVIEW_*`` overrides exist for tests and throwaway host trials.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional

__all__ = [
    "Paths",
    "LocationError",
    "default_paths",
    "container_visible_dirs",
    "check_locations",
    "is_within",
]

# Host directories (relative to $HOME) that Boxa mounts into Containers or
# that hold agent profiles. State kept below any of them could be read or
# changed from a Container, so the service refuses such a layout.
_HOME_MOUNTS = (
    ".claude",
    ".codex",
    ".agents",
    ".ssh",
    ".gitconfig",
    ".config/git",
    ".config/boxa/mcp",
    ".config/boxa/allowlist",
    ".config/boxa/ssh-agents",
    ".clipboard-images",
    ".local/share/claude",
)
_ABS_MOUNTS = ("/var/log/boxa", "/var/lib/boxa-agent")


class LocationError(Exception):
    """A configured location would be visible to or writable by a Container."""


@dataclass(frozen=True)
class Paths:
    home: str
    state_dir: str
    inbox_root: str
    policy_path: str

    def channel_dir(self, channel_id: str) -> str:
        return os.path.join(self.inbox_root, channel_id)


def default_paths(env: Optional[Mapping[str, str]] = None) -> Paths:
    env = os.environ if env is None else env
    home = env.get("HOME") or os.path.expanduser("~")
    state_home = env.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state")
    config_home = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return Paths(
        home=os.path.abspath(home),
        state_dir=os.path.abspath(env.get("BOXA_REVIEW_STATE_DIR")
                                  or os.path.join(state_home, "boxa", "review")),
        inbox_root=os.path.abspath(env.get("BOXA_REVIEW_INBOX_DIR")
                                   or os.path.join(state_home, "boxa", "review-inbox")),
        policy_path=os.path.abspath(env.get("BOXA_REVIEW_POLICY")
                                    or os.path.join(config_home, "boxa", "review", "policy.json")),
    )


def container_visible_dirs(home: str) -> list[str]:
    return [os.path.join(home, rel) for rel in _HOME_MOUNTS] + list(_ABS_MOUNTS)


def _real(path: str) -> str:
    return os.path.realpath(path)


def is_within(path: str, root: str) -> bool:
    """True when ``path`` is ``root`` or below it, after resolving symlinks."""
    p, r = _real(path), _real(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def check_locations(paths: Paths, project_roots: Iterable[str]) -> None:
    """Refuse a state, inbox or policy location a Container could reach.

    Checked both ways: state inside a mount, and a mount inside state (a
    Project root below the state directory would expose it as well).
    """
    forbidden = [("Project root", r) for r in project_roots]
    forbidden += [("profile or Container mount", d) for d in container_visible_dirs(paths.home)]
    for label, root in forbidden:
        for what, loc in (("state directory", paths.state_dir),
                          ("inbox root", paths.inbox_root),
                          ("policy file", paths.policy_path)):
            if is_within(loc, root) or (what != "policy file" and is_within(root, loc)):
                raise LocationError(f"refusing: the review {what} {loc} overlaps the {label} {root}")
    if is_within(paths.state_dir, paths.inbox_root) or is_within(paths.inbox_root, paths.state_dir):
        raise LocationError("refusing: the review state directory and the inbox root overlap")
    if is_within(paths.policy_path, paths.inbox_root):
        raise LocationError("refusing: the review policy lies inside the inbox root")
