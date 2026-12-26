# 02 — Repair missing Windows host state from `boxa doctor --fix`

Status: ready-for-agent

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
   a running daemon; without one say so and exit 1.
10. **Before and after.** One line before each repair says what will be changed and
    that Windows will ask (UAC). After all repairs one new drift report decides:
    repaired items are listed as repaired, the rest as failed, exit 1. Declined UAC
    is a failure of this run and is not remembered.
11. Drift adds no elevation to plain `doctor`, `update` or a Container start. The
    existing prompts there (recovery from degraded DNS, unreachable daemon) stay.

## Acceptance criteria

- [ ] Each item alone: named `--fix` makes exactly one elevated call and changes only that item; the report afterwards is `ok`.
- [ ] Bare `--fix` with all three missing repairs all three, keeps autostart `terminal`, and does not run `enable` because of the rule.
- [ ] Declined UAC: exit 1, clear text, one prompt per item also for the firewall rule in a bare `--fix` and for the NRPT rule when the resolver drop-in is missing too, `https.conf`, `dns.conf` and keep-awake state unchanged, asked again next time.
- [ ] `--fix windows-ca` with a missing resolver drop-in does not start the DNS installer.
- [ ] Foreign `.test` rule: nothing added, exit 1, also for `dns-install --local`.
- [ ] A certificate swapped after staging is not imported. A `%TEMP%` path with an apostrophe works.
- [ ] Unknown id exits 3 before any repair. Mixed Windows and registry ids work.
- [ ] Healthy host and hosts without WSL2: `--fix` behaves as before.
- [ ] Tests with stubs that record elevated calls; docs, help and completions updated.
- [ ] Live on the host: rule, CA and firewall rule removed one at a time, each reported, each repaired. Guide: `.scratch/tmp/handoffs/wsl-drift-host-test.md`.

## Blocked by

- [01 — Detect missing Windows host state](01-detect-missing-windows-nrpt-and-ca.md)

## Comments
