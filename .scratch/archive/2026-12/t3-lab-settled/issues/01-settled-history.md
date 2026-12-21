# Keep imported history and completed lab tests in Settled

Status: done

## Parent

Host server prototype and native session import.

## What to build

Settle the 23 unused history imports and the 15 demo threads. Keep both
real starter threads and any new user work active. Leave future history
settled and keep the supervised default.

## Acceptance criteria

- [x] Existing demo and imported threads are settled through T3 without deleting content.
- [x] Both real starter threads are unchanged.
- [x] Fresh imports stay settled, and repeated imports preserve user choices.

## Blocked by

None.


## Comments

Reviewed and removed the automatic reopen action and redundant host view
filter. New imports stay in Settled and use Supervised mode. A separate
T3 clone imported ten Signage threads, all settled and supervised. The
import test also checks that a manually reopened thread stays active.

The live server settled 23 unused imports and 15 demo threads over T3 RPC.
All 40 thread IDs, 868 messages, 29 runs, 37 provider thread records and
both real starter threads matched the backup. The original conversation
dates were preserved for ordering the imports. The CLI confirmed 38
settled and two active. Routing, picker, and history tests passed.
