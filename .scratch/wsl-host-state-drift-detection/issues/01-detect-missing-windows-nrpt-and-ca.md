# 01 — Detect missing Windows NRPT rule and mkcert CA after a WSL migration

Status: needs-triage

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

## Acceptance criteria

- [ ] With the Windows `.test` NRPT rule removed, `boxa dns-status` and
      `boxa doctor` no longer print `both-ok`; they name the missing rule and
      the repair command.
- [ ] With the NRPT rule removed, the WSL-side verdict also reflects that
      `getent hosts <probe>.test` fails.
- [ ] With the mkcert root CA removed from the Windows stores, `dns-status` and
      `doctor` report the Windows trust store as missing instead of
      `linux,windows`.
- [ ] With keep-awake enabled and the `Boxa Keep-Awake (WSL)` firewall rule
      absent, `doctor` does not list keep-awake as OK; it names the missing
      rule and the repair command.
- [ ] A healthy host still reports `both-ok` and adds no UAC prompt and no
      noticeable delay to plain `boxa doctor`.
- [ ] Non-WSL platforms are unaffected.
- [ ] Tests cover the four degraded states with stubbed `powershell.exe` /
      `getent`.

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
