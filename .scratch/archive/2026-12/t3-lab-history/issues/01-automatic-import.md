# Import recent native history on Boxa Lab project open

Status: done

## Parent

Host server prototype and project picker.

## What to build

Automatically load available native Codex and Claude history for the selected checkout
through the T3 session importer. Keep existing projects and provider routing intact.

## Acceptance criteria

- [x] Import on project selection using the selected Boxa pair and the exact workspace.
- [x] Verify on futureplayer and signage, with repeat opens producing no duplicate threads.
- [x] Preserve the prior threads and project settings, and leave the original web alone.
- [x] Test errors and document the scope and limits of the importer.

## Blocked by

None.


## Comments

Used the native T3 scanner and importer, serialized provider selection, a
recovery journal, and a per-project metadata cache. Reviewed provider routing,
failure cleanup, mode normalization, and protection of user-closed threads.
The isolated trial found that stock import creates settled full-access
threads. The integration sets Supervised before revealing new threads.

Live picker import created 13 Futureplayer threads (5 Codex, 8 Claude) and
10 Signage threads (4 Codex, 6 Claude), 806 messages. All 23 native references
matched their resume cursors and project roots. Both projects reported zero
new imports on the next visit. The original 17 lab thread records matched the
backup, there were no new runs, global flags were restored, effective project
providers were unchanged and the original web still responded. Three additional
conversations in the legacy Futureplayer server belong to a different project,
matrixplayer. No model turns or browser actions were used.

The five routing tests, picker DOM test, import rollback and repeat tests and
the existing A/B live routing check passed. Scope and T3 limits are documented
in scripts/t3-host-lab/README.md.
