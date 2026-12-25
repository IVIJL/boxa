"""Host review of Protected changes (ADR 0040, issue 03).

An agent in a Container submits a bounded proposal into its own outbox. The
host service ingests it under the Project key of the channel it arrived in,
notifies the user, and serves a local diff page to a separately authorized
browser session that can approve or reject exactly the displayed version.
Target kinds: synthetic ``file`` targets (issue 03) and ``git-store``, the
Protected store of a Shared checkout's Git directory (issue 04). Python 3
stdlib only.

Modules:
  * ``paths``    — host locations and the refusal to keep state under any
                   Project, profile or Container-visible mount.
  * ``fsops``    — descriptor-relative, no-symlink-following reads and
                   atomic writes.
  * ``policy``   — the host-owned policy: Project key -> targets and scopes.
  * ``request``  — strict parser for the untrusted request bytes.
  * ``classify`` — secret-bearing classification (policy flag + heuristic).
  * ``store``    — proposals, blobs, journals, launch tickets, history, expiry.
  * ``apply``    — journaled atomic activation and crash recovery.
  * ``ingest``   — outbox sweep, coalescing, status files back to the agent.
  * ``render``   — escaped server-side HTML.
  * ``server``   — the loopback HTTP server and its session model.
  * ``platform`` — the one seam for notifications and browser launch.
  * ``cli``      — the host ``boxa review`` command surface.
  * ``submit``   — the Container-side ``boxa-review`` command.
  * ``gitlayout`` — layout L3 of a Shared checkout's .git: convert, revert,
                   check, Container mounts, the root-phase pin, view check.
  * ``gitcheck`` — what an Approved version of a Git input may contain.
  * ``gitops``   — the named safe Git operation applied without review.
  * ``guard``    — the slow path of the host's Git guard: pause, read the
                   rebase state, ask or wait, run Git (issues 17, 18).
  * ``approval`` — a guarded Git command that waits for a decision from the
                   page or from ``boxa review`` (issue 18).
  * ``guardhost`` — install, remove and check that guard.
"""
