# 02 — Repair missing Windows host state from `boxa doctor --fix`

Status: done

## Parent

ADR 0007, ADR 0008, ADR 0017 and ADR 0023. The checks come from issue
[01](01-detect-missing-windows-nrpt-and-ca.md).

## What to build

`boxa doctor --fix` puts back the Windows side that issue 01 reports as missing.
Each repair changes only its own item.

## Spec

1. **Names:** `windows-dns`, `windows-ca`, `windows-firewall`. They live in
   doctor, not in `BOXA_PROVISIONING_STEPS`, whose elective steps have other
   meanings for a declined or an unknown state. They can be mixed with registry
   steps in one `--fix`. All names are checked before anything runs; an unknown one
   exits 3 as today and the list of valid ids includes the three. Completions and
   help know them.
2. **When:** bare `--fix` repairs every item that is `missing`. A named one repairs
   only that item. `ok` and `n/a` say so and open no UAC. `unknown` and `conflict`
   are not repaired: say why, and a named request exits 1.
3. **No side effects from the preamble.** `_boxa::self_heal_resolver_drop_in` can
   run the whole DNS installer, with UAC. It does not run when all named steps are
   Windows items. When it does run and already tried to add the NRPT rule, the
   same `doctor` run does not ask for that rule again; it is reported as failed.
4. **Order.** Windows items are repaired before the registry steps. A missing
   firewall rule makes the daemon unreachable, keep-awake then counts as missing
   and a bare `--fix` would run `enable`. When the firewall repair failed or was
   declined, the automatic keep-awake repair is skipped in that run, with a line
   that says so: `enable` would ask for the same rule again.
5. **Autostart.** The keep-awake repair of the registry keeps the recorded
   autostart mode; today `enable` without an option turns `terminal` into `system`.
6. **`windows-dns`** calls `_dns::install_wsl2_nrpt` alone: no resolver drop-in, no
   change of `dns.conf`. The writer checks again inside the elevated process, never
   adds a rule next to a `.test` rule for another server, passes the exit code of
   the elevated process on and reads the rule afterwards. Its other callers get
   the same honest result. A conflict has its own return value through
   `_dns::install_wsl2` and `_dns::install`, so that `dns-install --local` exits 1
   and keeps `dns.conf`; other partial results stay a success as today
   (`tests/dns-install.sh`, resolved-only and NRPT-only).
7. **`windows-ca`** calls `_dns::install_windows_ca` alone: no route migration, no
   Traefik restart, `https.conf` stays unchanged also when UAC is declined, and no
   message about an opt-out in that case. It restores the Firefox policy
   (`ImportEnterpriseRoots`, merged as today) on purpose: on a fresh Windows it is
   missing together with the CA, and the line before the prompt names both.
8. **Safe elevated import**, for every caller of `_dns::install_windows_ca`. Today
   the elevated `certutil` imports a file from the user's `%TEMP%`, which can be
   swapped before the import, and the path goes unescaped into a PowerShell
   literal (a user name may contain an apostrophe). The elevated part reads the
   bytes once, compares the SHA-256 of the DER certificate with the value computed
   in WSL, and adds that very certificate to `LocalMachine\Root` from memory. A
   mismatch imports nothing. The path is escaped. Older roots are left alone.
9. **`windows-firewall`** goes through `ensure-keep-awake.sh heal-firewall`. It needs
   a running daemon. Without one nobody is asked; a run that includes the
   `keep-awake` step leaves the rule to it, any other says so and exits 1.
10. **Before and after.** One line before each repair says what will be changed and
    that Windows will ask (UAC). After all repairs one new drift report decides:
    repaired items are listed as repaired, the rest as failed, exit 1. Declined UAC
    is a failure of this run and is not remembered.
11. Drift adds no elevation to plain `doctor`, `update` or a Container start. The
    existing prompts there (recovery from degraded DNS, unreachable daemon) stay.

## Acceptance criteria

- [x] Each item alone: named `--fix` makes exactly one elevated call and changes only that item; the report afterwards is `ok`.
- [x] Bare `--fix` with all three missing repairs all three, keeps autostart `terminal`, and does not run `enable` because of the rule.
- [x] Declined UAC: exit 1, clear text, one prompt per item also for the firewall rule in a bare `--fix` and for the NRPT rule when the resolver drop-in is missing too, `https.conf`, `dns.conf` and keep-awake state unchanged, asked again next time.
- [x] `--fix windows-ca` with a missing resolver drop-in does not start the DNS installer.
- [x] Foreign `.test` rule: nothing added, exit 1, also for `dns-install --local`.
- [ ] A certificate swapped after staging is not imported. A `%TEMP%` path with an apostrophe works. **Accepted exception:** proven only with the stub Windows of `tests/windows-host-repair.sh`, not on a real one.
- [x] Unknown id exits 3 before any repair. Mixed Windows and registry ids work.
- [x] Healthy host and hosts without WSL2: `--fix` behaves as before.
- [x] Tests with stubs that record elevated calls; docs, help and completions updated.
- [x] Live on the host: rule, CA and firewall rule removed one at a time, each reported, each repaired (2026-12-26, see Comments).

## Blocked by

- [01 — Detect missing Windows host state](01-detect-missing-windows-nrpt-and-ca.md)

## Comments

2026-12-26 — Implemented. `doctor --fix` knows the three items, repairs them
before the registry steps and lets one new drift report decide. The writers are
`dns-install.sh repair-windows-dns` and `repair-windows-ca`, and `heal-firewall`.
The CA is staged as DER, hashed and imported from the same bytes. Tests:
`tests/windows-host-repair.sh` (new; a small stub Windows that counts UAC prompts),
`tests/keep-awake.sh`, `tests/dns-install.sh`, `tests/test_provisioning.sh`,
`tests/help.sh`.
Deviations: (1) A declined UAC is recognised by the message of Win32 error 1223,
also in `ensure-keep-awake.sh`: `Start-Process` wraps the `Win32Exception`, so
the old typed `catch` would have reported a plain failure. As a result a decline in
`--enable-https` now really records the opt-out, as ADR 0008 says. (2) keep-awake is
skipped after a failed firewall repair also when both are named in one `--fix`:
one prompt per item. (3) `_dns::install_wsl2` looks at the rules without elevation
first; otherwise a foreign `.test` rule would open UAC on every Container start.
An existing rule therefore opens no UAC in `dns-install` any more.
Not exercised: a real Windows. The stub does not run PowerShell, it only
recognises the scripts, so the hash check, the import and the recognition of a
decline still need the host test
(`.scratch/tmp/handoffs/wsl-drift-host-test.md`). That is why the criterion
about the swapped certificate stays open.

2026-12-26 — Final review of the feature (Codex `gpt-6.1-sol`, high, thread
`01a2b3a5-ce5b-7e13-a596-d47751c1c937`, `adb219f..31e3351`): clean in round 3. Round 1
was clean on `fd37b2c`. Then `fa8d132` let a run on a new Windows, where the
keep-awake daemon is stopped, reach the keep-awake step. Round 2 found a second
prompt after a declined one there, fixed in `31e3351`. Open: the host test.

2026-12-26 — Host test on the owner's machine: installed clone on `ddb172d`, Ubuntu
24.04 in WSL2, NAT, Windows PowerShell 5.1. Passed: the NRPT rule, the root CA and
the firewall rule were removed one at a time, each was reported as `missing` with
exit 1 and repaired alone with one UAC prompt and exit 0. A decline was recognised
for DNS and firewall, exit 1, nothing changed, asked again. Bare `--fix` repaired
two items with two prompts and did not install keep-awake again. A healthy host said
"nothing to repair" three times. Without rule and daemon, `--fix windows-firewall`
exits 1 and `--fix windows-firewall keep-awake` repairs both. `dns.conf`,
`https.conf`, `keep-awake.conf`, the firewall filters and the list of mkcert roots
were the same as before. The last `boxa doctor` exits 0.

Confirmed from the list of open assumptions: the error id
`CmdletizationQuery_NotFound*`, a drift query in 2.5 to 2.7 s (limit 15 s), the
decline text, `X509Store.Add` in PowerShell 5.1, the command lines that ran.
`boxa doctor` takes 14.0 s instead of 11.4 s (median of three).

Not proven on a real Windows, closed by the owner with these open:
- the swapped certificate and a `%TEMP%` path with an apostrophe (the exception
  above); the good import was read back with the expected SHA-256;
- mirrored networking (`windows-firewall: n/a`), tests only;
- the Firefox policy: no Firefox was found on the host;
- a declined UAC for the root CA; only DNS and firewall were declined.

Known limitation, repaired below: when the calling Windows process puts modules of
PowerShell 7 into `PSModulePath` (seen with the Codex app), Windows PowerShell 5.1 has
no `Cert:` drive and `windows-ca` is `unknown`. That changes no exit code of plain
`doctor`, but `--fix windows-ca` refuses to run there.
The owner was surprised by two prompts in one `--fix`. One prompt per item is the
spec; saying the number of prompts first would be a new issue.

2026-12-26 — The limitation above is repaired: the drift query reads the root stores
with the .NET class `X509Store`, as the import does, and needs no `Cert:` drive. The
stub Windows of the tests now has no such drive, and the old query fails there. The
owner ran `BOXA_DIR="$PWD" scripts/dns-install.sh drift` on the host from the
repository: `windows-ca=ok`, all four items `ok`. The output does not show whether the
shell came from the Codex app; the query itself is proven on a real Windows.
