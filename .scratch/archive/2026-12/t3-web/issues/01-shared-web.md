# 01 — One local T3 web client for multiple Projects

Status: done

## Parent

Local T3, phase 1. Host the web client independently of any one Container.

## What to build

One local Windows launch target. Choose existing WSL Projects and start or
reopen them from the same web tab. Use T3's environment catalog and native
pairing. Keep the existing single-project CLI and all Docker boundaries.

## Acceptance criteria

- [x] The web client loads at a stable local address without a primary Project.
- [x] List known and available directories without implicitly launching Containers.
- [x] Start a selected Project and provide native T3 pairing within the same tab.
- [x] Check authentication, invalid selections, cross-origin rejection and Project isolation.
- [x] Provide the Windows shortcut and verify the WSL command without browser automation.

## Blocked by

None.

## Comments

2026-12-17. Reviewed the local launcher and the two browser origins. Tested
from Windows via HTTP, with both demo and a disposable second checkout.
Confirmed cold start from selection, preserved IDs on reopen, delivery of the
pinned hosted client, rejection of wrong origins and invalid IDs, ticket replay
protection, direct T3 token exchange, auth and WS upgrade. Tested the JS picker
with a DOM fixture, including filtering, same-frame selection and re-pairing.
Verified the installed CLI after restarting only the launcher, and read back
the .lnk target and arguments. Removed the disposable second project.

All 11 Python tests, help, auto-mode, shellcheck and JS syntax checks passed.
No browser UI was automated. First-use pairing and visual checks of the
combined interface are left to the user per their explicit preference.
