# 01 — Detect missing Windows NRPT rule and mkcert CA after a WSL migration

Status: done

## Parent

ADR 0007 (local DNS with external fallback) and ADR 0008 (HTTPS via mkcert).

## What to build

`boxa doctor` and `boxa dns-status` must report the real Windows-side state on
WSL2, not the state recorded when boxa was installed.

Today a WSL distro moved to a fresh Windows install (export/import) keeps
`dns.conf`, the systemd-resolved drop-in and the recorded HTTPS trust stores,
but the Windows host has neither the `.test` NRPT rule nor the mkcert root CA.
Both commands still print a healthy verdict:

- **DNS path probes** print `WSL side: ok`, `Windows side: ok`,
  `Verdict: both-ok`. Both probes query the resolver container directly at
  `127.0.0.1`, so they prove only that `boxa_dns` answers. They never exercise
  the path a real client uses: the Windows resolver (which needs the NRPT rule)
  and the WSL libc resolver (which, with WSL's generated `resolv.conf`, forwards
  to the Windows resolver and therefore needs the same rule).
- **HTTPS state** prints `trust stores: linux,windows` from persisted state
  without checking that the CA is present in a Windows certificate store.

- **Keep-awake** prints `Windows firewall rule: absent (Boxa Keep-Awake (WSL))`
  yet `doctor` lists keep-awake under "Already OK", because the gateway path
  happens to answer without the rule. The absent rule is the same class of
  drift: installed on the old Windows host, missing on the new one.

Result for the user: `.test` dev URLs fail to resolve from Windows, from the
WSL shell and from Host agent Chrome, and Windows browsers reject the
certificate even on the sslip.io URL, while doctor says "Host provisioning is
healthy." Only the sslip.io URL from inside WSL works.

Wanted behaviour:

- The Windows-side check resolves a probe name through the default Windows
  resolver (no explicit server), or verifies the NRPT rule exists, in addition
  to the direct resolver-container probe.
- The WSL-side check resolves a probe name through libc (`getent hosts`), in
  addition to the direct probe.
- The HTTPS check verifies the mkcert root CA is actually present in a Windows
  certificate store when `windows` is a recorded trust store.
- An absent keep-awake firewall rule on an enabled installation is reported as
  drift with its repair command (`boxa keep-awake enable`), not folded into an
  OK line, even while the daemon is currently reachable.
- A mismatch is reported as a distinct, named problem with the exact repair
  command (`boxa dns-install --local`, `boxa dns-install --enable-https`,
  `boxa keep-awake enable`), and `doctor --fix` offers it. All repairs need UAC, so doctor must not run them
  unconditionally.

**The wanted behaviour above is superseded where it differs from the spec below**
(agreed 2026-12-26 with an independent design review). This issue only reads and
reports. Repairs are issue [02](02-repair-windows-host-state.md).

## Spec

1. **Separate from the path probe.** `_dns::probe_paths` and its verdict stay as
   they are, because `_dns::auto_transition` and `_dns::install` act on it. A
   drift result never changes the advertised domain, never writes anything and
   never opens UAC.
2. **One report:** `scripts/dns-install.sh drift` prints stable `key=value` lines
   (`applicable`, then one state per item, and a detail where useful). Not WSL2:
   `applicable=false` and no other work. `docker-run.sh` and `status` both use it.
3. **One PowerShell call** collects all Windows facts, not elevated, under a
   watchdog like the one of `_dns::probe_windows_path` (its lessons on pipes and
   orphaned `sleep` apply). Inputs are only fixed names and a thumbprint checked
   to be hexadecimal. Nothing comes from the Project.
4. **States:** `ok`, `missing`, `conflict` (NRPT only), `unknown`, `n/a`. A failed
   query, a missing tool or a timeout is `unknown`, never `missing`. "Not found"
   and "query failed" must be told apart in PowerShell.
5. **`windows-dns`** (NRPT rule): checked only when `dns.conf` exists and the
   active domain is `.test`; also with a stopped `boxa_dns`. A `.test` rule that
   contains `127.0.0.1` is `ok`. A `.test` rule only with other name servers is
   `conflict`: name the servers, say it has to be resolved by hand.
6. **`windows-ca`:** checked only when HTTPS is active and `windows` is a recorded
   store. Compare the DER SHA-1 thumbprint of the current mkcert `rootCA.pem` with
   `LocalMachine\Root` and `CurrentUser\Root`. Found in either is `ok`; only in
   CurrentUser gets a remark. Another mkcert root never counts. An unreadable
   `rootCA.pem` is `unknown`.
7. **`windows-firewall`:** checked only when keep-awake is enabled. No
   `vEthernet (WSL*` interface (mirrored networking) is `n/a`. The rule name has
   one source, `scripts/ensure-keep-awake.sh`; its own `init_paths` must not cost
   a second PowerShell call here.
8. **`wsl-libc`:** `getent hosts <probe>.test`, bounded in time, under the
   conditions of 5 and only while `boxa_dns` runs. With `windows-dns` not `ok` it
   is shown as a possible consequence, not as a problem of its own. With a healthy
   rule a failure is its own item with its own text and no `--fix`.
9. **Output.** `dns-status` and `doctor` print "Windows host state" with each
   item, and for a missing one the command `boxa doctor --fix <item>`. The
   persisted trust stores are labelled as recorded, not as verified.
10. **Doctor.** With confirmed drift (`missing`, `conflict`, a failing `wsl-libc`
    of its own) doctor does not say "Host provisioning is healthy", exits 1, and
    does not list `keep-awake` under "Already OK" when its rule is missing. The
    rule is not reported twice. `unknown` alone is shown and changes no exit code.

11. **No endless wait.** The PowerShell calls of `ensure-keep-awake.sh` that doctor
    reaches (`init_windows_paths`, `firewall_rule_present`, status) get a time
    limit too. A timeout there is a failed query, not a missing rule.

Until issue 02 lands, the printed repair command does not exist yet; both land in
one batch.

## Acceptance criteria

- [x] NRPT rule missing: `dns-status` and `doctor` name it and the repair command, doctor exits 1; the advertised domain and `dns.conf` stay unchanged and no elevated call happens.
- [x] A `.test` rule for another server is a conflict that names the server.
- [x] Failing `getent` with a missing rule is a consequence; with a healthy rule its own item.
- [x] Current CA missing in both stores is reported; an old mkcert root does not hide it; CurrentUser only is `ok` with a remark.
- [x] Firewall rule missing with keep-awake enabled and reachable: doctor does not list keep-awake as OK, exits 1, reports it once.
- [x] `n/a` for: external mode, degraded domain, no `dns.conf`, HTTPS off, `windows` not recorded, keep-awake disabled, mirrored networking. Stopped `boxa_dns` still checks the rule and skips `getent`.
- [x] Missing or hanging `powershell.exe` and a failed query give `unknown` within the time limit and exit code as before; the whole `doctor` ends with a hanging `powershell.exe` and keep-awake enabled.
- [x] A healthy host: one more PowerShell call, no prompt, "healthy", exit 0. Not WSL2: output and exit code as before, no PowerShell.
- [x] Tests with stubbed `powershell.exe` and `getent`; ADR 0007, 0008 or 0024 and the docs say what is checked.

## Blocked by

None — can start immediately.

## Comments

2026-12-15 — Found on a fresh Windows install with the WSL distro migrated from
the old machine. Evidence before repair: `Get-DnsClientNrptRule` returned 0
rules; `Resolve-DnsName boxa-probe.test` failed on Windows;
`getent hosts 5173.easymusic.test` returned nothing in WSL while
`dig @127.0.0.1` returned `127.0.0.1`; 0 mkcert certificates in
`Cert:\CurrentUser\Root` and `Cert:\LocalMachine\Root`; `boxa doctor` reported
`both-ok` and all components OK. `/etc/resolv.conf` pointed at
`10.255.255.254` and `nsswitch.conf` had `hosts: files dns` (no
`libnss-resolve`), so the resolved drop-in was not on the libc path.

Repair that worked: `boxa dns-install --local` (added the NRPT rule) followed
by `boxa dns-install --enable-https` (installed the CA into Windows). After
that `.test` resolved and returned 200 from Windows, WSL and Host agent Chrome
— the NRPT rule alone fixed the WSL side.

Same migration: `boxa keep-awake status` and `doctor` reported
`Windows firewall rule: absent (Boxa Keep-Awake (WSL))` but still counted
keep-awake as OK; the daemon was reachable through the gateway
(`172.20.64.1:17777`) without the rule. The rule was not repaired in this
session.

2026-12-15 — Maintainer decision: the keep-awake firewall rule is in scope of
this issue.

2026-12-26 — Triage against the code at `adb219f`. Proposed design, waiting for
the owner's go and choice of backend.

**Findings that change the text above**

- The path probe must keep its meaning. `_dns::auto_transition` and
  `_dns::install` act on its verdict: a "broken" side switches the advertised
  URLs to sslip.io, and `dns-install --local` then refuses to write the NRPT
  rule. If a missing rule made the probe "broken", the repair command could
  never repair it, and the user would get the advice about mirrored networking.
  So drift is a separate check with its own result; `both-ok` stays the verdict
  about the loopback path, and is no longer the last word of either command.
- `boxa keep-awake enable` without `--autostart` sets the mode to `system`. On
  a host with `terminal` the repair would change the autostart. The repair is
  `ensure-keep-awake.sh heal-firewall`, which touches only the rule (used on the
  live host on 2026-12-26).
- `heal-firewall` needs a running daemon; with a stopped one doctor already
  reports keep-awake as missing.
- Mirrored networking has no `vEthernet (WSL*` interface, so the rule cannot
  be created there and its absence is not drift.
- The CA has to be compared by the thumbprint of the current `rootCA.pem`. A
  search by name would accept the CA of an earlier mkcert installation.

**Design**

1. One read-only `dns-install.sh drift` report (key=value, like `probe`), one
   PowerShell call for all Windows facts, under the existing watchdog. No UAC.
   Each check gives `ok`, `missing`, `unknown` or `n/a`; `unknown` (tool missing,
   timeout) is shown and is never reported as drift.
2. NRPT rule: only when `.test` is the active domain. CA: only when HTTPS is
   active and `windows` is a recorded store. Firewall rule: only when keep-awake
   is enabled and the network is not mirrored.
3. `getent hosts <probe>.test`: only while `boxa_dns` runs. When the NRPT rule is
   missing too, it is shown as its consequence, not as a second problem.
4. `dns-status` and `doctor` print a section "Windows host state" with each
   missing item and its repair command. Doctor then does not list keep-awake
   under "Already OK", does not say "Host provisioning is healthy" and exits 1,
   as it does today for a broken DNS path.
5. `boxa doctor --fix` repairs only what is missing, says before each repair that
   UAC will appear, and checks again afterwards. One step can be named:
   `--fix windows-dns`, `--fix windows-ca`, `--fix windows-firewall`. Plain
   `doctor`, `update` and a Container start never open UAC because of drift.

**Host proof:** remove the NRPT rule, the CA and the firewall rule one at a time,
see each reported, repair with `--fix`, and check that a healthy host adds no
prompt and at most about one PowerShell call of time.

2026-12-26 — Design review by Codex `gpt-6.3-astra`, medium (thread
`01a2b386-dd6f-73d2-8749-c1cd63cb1a72`): AGREE WITH CHANGES. Taken over: no resolver
self-heal before a named repair, NRPT writer called directly and honest about its
result, foreign `.test` rule is a conflict, CA by the DER thumbprint, a safe
elevated CA import, firewall before the elective steps, the item names stay out of
the provisioning registry, two slices. Different: a CA that is only in
CurrentUser\Root counts as `ok` with a remark, because browsers of that user trust
it and exit 1 would complain about a working host. The spec above and issue 02
replace the design in the previous comment.

2026-12-26 — Second round of the same review: secure, four additions. Taken over:
no second firewall prompt after a failed repair, a distinct result for an NRPT
conflict, a time limit for the older keep-awake calls. The Firefox policy is
restored by the CA repair on purpose (issue 02, spec 7).

2026-12-26 — Third round: secure, one last item (no second NRPT prompt after the
resolver self-heal), taken over into issue 02, spec 3. AFK batch 01 → 02 started,
coding: native Opus 5.6, no fallback. Base of the feature: `adb219f`.

2026-12-26 — Implemented. `dns-install.sh drift` reports the four items, one
unelevated PowerShell call for all Windows facts; `lib/windows-host-state.sh`
reads and prints the report for `dns-status` and `doctor`. Tests:
`tests/windows-host-state.sh` (new), `tests/keep-awake.sh`.
Deviations: (1) the time limits use `timeout` instead of a hand-written
watchdog; it kills the whole process group, so nothing keeps a pipe open.
(2) The toast registration in `ensure-allow-for-host-state.sh` got a limit too,
because `doctor` runs it and would hang there. (3) An unknown firewall rule no
longer leads to a UAC prompt in `keep-awake enable`, only to a warning.
(4) "recorded, not verified" is printed only on WSL2, so that the output
elsewhere stays the same.
Not exercised: a real Windows. The PowerShell text ran nowhere; the tests stub
its answers. To check on the host: "missing" for a removed firewall rule (error
id `CmdletizationQuery_NotFound*`), the time of the call, mirrored networking.
