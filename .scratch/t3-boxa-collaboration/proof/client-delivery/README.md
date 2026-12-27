# Building and delivering the T3 Lab web client, 2026-12-27

Issue: [12](../../issues/12-build-and-deliver-web-client.md). Proposal under
test: [ADR 0043](../../../../docs/adr/0043-t3-lab-web-client.md).

**Result.** Building and delivery work. Two clean builds of the 0.1.18 client
gave the same archive byte for byte. It installed in 18 seconds without a
compiler or Node, ran with the official T3 server, and today's Lab came back
after a rollback with its data unchanged.

**Go** for the delivery path. **No-go** for a trial with this client: a lower
permission choice in a Boxa turns back into Full Access after the switch or in
a new tab. That is a fault of the send module, not of the delivery.

Everything ran in disposable Inner containers with synthetic data. The live Lab,
the product files and the proofs of 10 and 11 were not touched. Nothing is
committed or published.

| Details | |
| --- | --- |
| [build-notes.md](build-notes.md) | Inputs, both builds, comparison with the official client, redistribution |
| [install-notes.md](install-notes.md) | Installer, layout, checks, failure tests, limits |
| [e2e-notes.md](e2e-notes.md) | Real server and browser, differences for the user, defects |
| [FORMAT.md](FORMAT.md) | Package and trust record. [trust.json](trust.json) is the record of this release |

## Results

| Question | Answer |
| --- | --- |
| Is the build repeatable? | Yes. Other container, directory, host name, time zone and locale, no shared downloads: same 1,118 files, same archive. One file needed its keys sorted after the build, Vite writes them in random order. All on one machine |
| Why did only 175 files match the official client in issue 10? | Our settings. With T3's release steps and three telemetry values from its bundle, unmodified source gives 1,117 of 1,118 identical files, the last one has its JSON keys in another order |
| What does Boxa change? | Only `ChatView`, +13 kB. Other changed files refer to new file names. T3's telemetry token is left out, T3 Connect is on |
| Does it install without building? | Yes, with Python only. Package 80.8 MB, 18 s, 545 MB on disk for each installed version |
| Does a bad package or an interruption break the Lab? | No. 36 tests, among them SIGKILL at 264 counted points and 40 random moments. The selection was always the old or the new one, complete |
| Does the switch keep user data? | Threads, the Settled thread, messages, picture, draft, theme and settings stay. The database and the server program do not change. Exception: defect 1 |
| Does the packaged client do its job? | Claude panel at 150k. One wake and one send with a picture. Draft kept after a refusal. HOST offers Supervised and Auto. Permissions lowered during the wait: nothing is sent. Claude and Codex |

Real: T3's server, the package, the installer, the Lab's launcher and picker,
Claude Code, Codex, Chromium. Stand-ins: Docker, the start of a Boxa, both model
APIs, and `start.py`, because today's launcher does not know the installer's
selection.

## Defects

1. **Lower permissions in a Boxa are lost.** Choose Supervised in today's Lab,
   switch, and the thread shows Full Access. The same happens in a new tab of the
   candidate. The module keeps the choice per tab, today's Lab keeps it in T3's
   draft. Fix before any trial.
2. **A text can arrive and stay in the draft.** Claude on HOST waits for an
   approval, the user sends in Auto and lowers to Supervised before the server
   answers. T3 delivers the text as the reason of the refusal, the module keeps
   the draft. Never in a higher mode, but the user may send it twice.
3. **Today's Lab has the fault suspected in issue 11.** With Codex on HOST a turn
   went out in Auto with Supervised on screen. The candidate refuses it. It
   belongs to [t3-lab-permissions 01](../../../t3-lab-permissions/issues/01-honor-lower-mode-on-send.md).
   Not fixed here.

Two sentences in [fork-send](../fork-send/README.md) were wrong: today's Lab does
not forget a lower Boxa choice after one turn, and it also falls to Supervised on
HOST when the picker is gone. That file stays as it was reviewed.

## What a user would notice

The full table is in [e2e-notes.md](e2e-notes.md#differences-for-the-user).

- No **Projekty** button and no Alt+Shift+P. The panel works at its own address.
- The terminal of a sleeping Boxa closes without a reason. No offer to start it,
  also not from a shell block. A command typed next lands in the message field.
- No Ctrl+Alt+J.
- The first send to a running Boxa waits 1.5 to 1.8 s instead of 0.11 s, because
  the module has no preheat.
- The sleep notice is T3's yellow banner with buttons, not a green line.
- Texts of the modules are English, those of the picker stay Czech.
- New browser profiles start with T3's defaults for limits, context and branch.

Each of them needs the owner's word or a port before the candidate replaces the
Lab.

## My view of the architecture

ADR 0043 is right about the main thing: the official server, an own web client
from pinned source, patches in this repository, no public fork and no plugin
loader. The comparison with the official client makes it safer than expected,
because every difference can be listed and explained. I would change four things.

**1. Ship only what differs from the official client.** The ADR ships a whole
client. Of its 1,118 files, 807 are identical in the official archive, which the
user downloads anyway for the server. The other 311 are 19.5 MB, 6.4 MB packed,
instead of 80.8 MB. They hold no icons and none of the Apple models without a
clear license. The installer would build the full client from both parts and
check the same `clientDigest`. I measured the size, the installer does not do it
yet. It does not settle the T3 name, which is part of the changed scripts.

**2. Keep settings out of the installed version.** Now they are written into its
`index.html`, so a changed preference means another 545 MB and takes the only
rollback slot from today's Lab. Server, client and settings should be three
separately checked parts, the first two shared by digest. Whether T3's server
accepts a client outside its own directory was not examined. Until then, keep the
compiled Lab as a fixed fallback beside the one previous version.

**3. User choices belong in T3's state.** Both defects of the candidate come from
the module's own copy of something T3 already has: the mode, and whether a text
was delivered. The ADR says T3 owns its state. Make it a review rule: a module
stores no user choice of its own.

**4. Test the package, not only the source.** 90 module tests and two clean
reviews did not find defect 1. A second tab and a real switch did. The browser
run belongs into every release.

The ongoing cost is still unproven. One upgrade was easy. The largest and most
fragile hook, the terminal, is not ported.

## Automation, once the owner agrees

1. **Watch.** A weekly job looks for a new T3 release, applies the frozen patches
   strictly and with a three-way merge, and reports. It never releases.
2. **Port.** A person or agent resolves conflicts, reviews behavior and freezes
   the new patch set in a normal reviewed change.
3. **Build.** Two separate CI jobs build from that commit. Their client digests
   must be equal. A third job compares with the official client and fails on any
   changed file that is not explained. Then types, module tests and the browser
   run. Estimated need: 8 GB of memory and 15 GB of disk per job, 12 to 16 GB with T3's lint of
   `ChatView.tsx`. The jobs need no secrets, T3's telemetry token stays out.
4. **Publish.** A release asset of the Boxa repository with a build attestation,
   if the CI service offers one. The attestation shows where it was built. Trust
   comes from step 5.
5. **Pin.** A reviewed commit writes the archive and client digest next to
   `VERSION` and `SHA256` in `scripts/t3.py`. Server and client move together.
6. **Update.** `boxa update` brings the new pin. The client is downloaded and
   prepared while the old Lab runs. It is selected at the next start after a stop,
   never under a running Lab. The user sees what changes and how to go back.
7. **Return.** Same server version: switch back, under two seconds. Other server
   version: only with the data backup of [port 02](../port-0.1.18/HOST.md).

Building on the user's machine is no alternative. It needs several GB of memory,
5.6 GB of sources and four minutes, and loses the common digest.

**Before publishing:** T3's `TRADEMARK.md` asks published custom builds to replace
its name, logos and icons. Open are also the LGPL notice for `heic-to` and the use
of T3 Connect's identifiers by an unofficial client. Ask T3 or a lawyer. I would not guess.

## Next step

The smallest useful one: keep the mode in T3's draft, and fix defect 2 with it.
Then run `switch1`, `page` and `pending` of the browser run again. After that,
port Projekty, the terminal of a sleeping Boxa and preheat one at a time. The
installer goes into the product only when an opt-in trial makes sense.

Still to check on WSL and native Linux: real Boxas and their start time, Windows
Chrome, WezTerm, editors, keep-awake, real logins and long histories. Not tried
anywhere: power loss, a full disk, Resume, `/compact`, side chats, queued messages.

## Review

Codex, `gpt-6.1-sol` at high effort. The first round had four findings, all fixed:

- The installer accepted a client that had lost a file before it was packed, since no
  digest knew about it. It now checks the build's own file list, with a new test.
  The real package was complete.
- `e2e.sh all` would have ended with success without running a step. Earlier results
  came from steps started by name. It now ran completely as one command.
- `e2e.sh all` could remove an existing test container of an earlier run.
- The test did not insist on the picture for Claude. The log showed that it arrived.

The next rounds found nothing. The complete browser run then showed two unreliable
tests, described in [e2e-notes.md](e2e-notes.md#replay). Neither was a fault of the client.

## Memory

One heavy step at a time under [guard.sh](guard.sh), two CPUs, limit 8 GiB for the
whole Boxa. The guard stopped nothing.

| Step | Highest use of the whole Boxa |
| --- | --- |
| Install of dependencies | 2.1 GiB |
| Build, 42 to 52 s | 4.5 GiB |
| Types, module tests | 2.8 GiB |
| Server, both providers and browser | 1.8 GiB |

T3's lint of `ChatView.tsx` was not repeated. Issue 11 ran it on the same patches.

## Run it again

```sh
./build.sh one R && ./build.sh two R && ./build.sh compare R   # 10 min
./build.sh checks R; ./build.sh stock R; ./build.sh clean R
./test-install.sh                                             # 2 min
./test-install.sh real OFFICIAL.tar.gz PACKAGE.tar.gz trust.json
./e2e.sh all RELEASE_DIR R                                    # 25 min
```

`RELEASE_DIR` holds the package, `trust.json` and T3's official archive. `e2e.sh`
also copies Claude Code and Codex from the Boxa it runs in, without their logins.
