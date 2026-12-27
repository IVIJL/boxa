# ADR 0043 — Build the T3 Lab web client from pinned T3 source

- **Status** proposed. The owner approved an isolated delivery experiment.
  Deployment and publication need separate decisions.
- **Date** 2026-12-27
- **Related** [ADR 0039](0039-t3-host-lab.md),
  [ADR 0042](0042-t3-boxa-collaboration.md),
  [ADR 0017](0017-shared-host-provisioning-registry-and-doctor.md)
  and [ADR 0020](0020-per-project-memory-limits.md)

## Context

The installed Lab serves a private copy of the official web client.
`scripts/t3-host-lab/web_hooks.py` checks the release and rewrites compiled
JavaScript. A compiler change can move a check or change its inputs even
when the upstream source still exposes the same operation.

The [context experiment](../../.scratch/t3-boxa-collaboration/proof/fork-context/README.md)
and [send experiment](../../.scratch/t3-boxa-collaboration/proof/fork-send/README.md)
ported two optional modules from T3 0.1.16 to 0.1.18. Together they changed
four upstream files (+70, −12 on 0.1.18). Each frozen patch had one import
conflict in a three-way merge. The send adapter changed imports. Both modules
worked in the same rendered app. This measures one upgrade by the original
authors. It leaves installation, other Lab features and live use unproven.

## Proposed decision

Keep the official, pinned T3 server and CLI. Build the web client separately
from the matching upstream commit. Keep Boxa-owned TypeScript modules,
tests, a small ordered source patch series and release metadata in the Boxa
repository. A user installs a prebuilt client without a compiler or package
manager. The existing `boxa t3` and `boxa t3 --web` remain independent.

### Ownership and upgrades

- Give each module a narrow typed entry point and isolate imports from T3
  in an adapter. Use static imports. T3 owns its composer, dispatch, approvals
  and state. The Project picker and host launchers keep their existing jobs.
- Keep upstream sources in disposable build environments. For an upgrade,
  try the frozen series on the new tag, use the previous clean base for a
  three-way merge, resolve changes and review behavior. Freeze a new patch
  set that applies strictly to the pinned source. A release build rejects an
  unexpected base, a conflict or an unreviewed patch adjustment.
- Test stock, each changed feature and the combined client. Check the
  packaged output with its matching server. Track repair time, fixture
  changes, build resources and regressions separately. Reconsider the approach
  if T3's send flow needs replacing or successive ports take over a day each.
  Those are review triggers, not an automatic switch.
- Start under the [issue 12 proof](../../.scratch/t3-boxa-collaboration/issues/12-build-and-deliver-web-client.md).
  Promote reusable code to a maintained integration directory only after
  review. Keep large archives and upstream trees out of Git.

### Build and distribution

Pin the upstream commit, server release digest, toolchain, lockfile,
build settings and ordered local inputs. Record these with the resulting
client digest, asset manifest, notices and test results. Compare two clean
builds of the same inputs. Explain differing assets and identify any changed
features, including T3 Connect. Matching the official unmodified bundle
byte for byte is not the goal of a customized build.

For distribution, pin the expected client digest and exact compatible
server in a trusted Boxa release. An archive cannot supply its own trust
decision. Build once in a clean environment with sufficient memory. Keep
the launcher, verified assets and private configuration outside writable
Projects. Choose CI, publication channel and branding separately before
distributing anything. Preserve upstream attribution and review the terms
for redistribution and naming at that point.

Stage and verify a complete version before activating it. Keep one previous
working selection. Do not mix assets, mutate a running installation or apply
the old compiled patches on top of a source-built client. Keep per-install
preferences separate from the shared archive. Verify the expected Lab
configuration and capabilities before selection. If unavailable, keep the
last working selection or report an actionable failure. Never silently serve
a plain T3 client in place of an enabled Lab.

Switching web clients for the same server leaves the data directory intact.
Changing the server or database schema is a separate upgrade with the
stopped-data backup and restore procedure of [port 02](../../.scratch/t3-boxa-collaboration/proof/port-0.1.18/HOST.md).
Never point an older server at migrated data.

### Compatibility and rollout

This proposal would replace only the compiled-client integration mechanism
in ADR 0039 after approval. Its installed behavior and remaining rules still
apply today. ADR 0042's preference for upstream authorization and its stop
on delegation remain in force. A web client cannot grant server authority.

- Preserve HOST WSL at Supervised or explicitly supported Auto, Full Access
  only for a verified Boxa provider in its own Project, and no fallback to
  HOST. Keep provider filters, Git, browser access, history, login and other
  user choices unchanged.
- Track every send path, including Resume, standalone `/compact`, side chat,
  queue edits and promotion, and reconnect. Verify the effective target,
  mode, draft and attachments at dispatch. Resolve the [existing Lab mode
  report](../../.scratch/t3-lab-permissions/issues/01-honor-lower-mode-on-send.md)
  independently.
- Get explicit consent before changing how long a lower Boxa mode persists,
  preheating, the sleep notice or HOST behavior when the picker is offline.
  Demonstrate the existing behavior alongside the candidate.
- Move the remaining features one at a time, leaving terminal and command
  handling until last. Require a separate opt-in trial, browser and host
  checks, demonstrated rollback and one real upstream upgrade before
  considering removal of the current Lab implementation.

## Alternatives and consequences

Continuing compiled edits avoids a build pipeline and keeps today's fallback
available, at the cost of rediscovering generated names and cache slots.
A public source fork adds a second repository and release process. A
runtime plugin loader adds a compatibility API while the same T3 integration
points still need maintenance. Neither is needed for this experiment.

The proposed approach gives us typed integration points and focused tests.
We take on build provenance, packaging, version compatibility and ongoing
maintenance. [Memory constraints](../../.scratch/memory-pressure-livelock/issues/01-bound-inner-workloads.md)
also affect development. Run expensive checks sequentially, with bounded
resources. A successful build alone cannot authorize rollout.
