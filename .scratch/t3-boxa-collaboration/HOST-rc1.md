# Trying RC1 of the new Lab client on the WSL host

Package `0.1.18-boxa.rc1`, client digest
`29cafcae78f74ece618a64a2c0b34dc13257a9cb476cfdf3e99193e66c5257fa`.
Run every command in a WSL terminal, outside the Lab. **Stopping the Lab ends every
turn that runs in it.** The database, the T3 server and the settings stay the same with
both clients, so there is nothing to migrate and no backup to restore.

The first three parts take about 20 minutes. Part 4 can wait for a quiet day.

## 1. Before you start

1. Finish or stop the agents in the Lab.
2. The installed Boxa needs this code. **Nothing has to be pushed.** Take it from your checkout
   and note the first line, it is the way back for the code:

   ```sh
   git -C ~/.local/share/boxa rev-parse --short HEAD
   git -C ~/.local/share/boxa status --short
   git -C ~/.local/share/boxa pull --ff-only ~/Projekty/boxa main
   ```

   Expected: `77fd544` or later, no changed files, then `Fast-forward`. This needs no new image.
   If you push first, `boxa update` does the same. After a local pull a later `boxa update` goes on
   as usual, unless the commits were rewritten before the push.
3. Check the package and the room for it (0.6 GB, for a moment 0.8 GB):

   ```sh
   cd ~/Projekty/boxa/.scratch/tmp/t3-client-rc1 && sha256sum -c SHA256SUMS; df -h ~
   ```

   Expected: two times `OK`.
4. Open the Lab once more in the compiled client. Note a long thread, one with a picture, the mode of
   one Boxa thread and of one HOST thread, and roughly how long the first send takes. Close nothing.

## 2. Install

```sh
boxa t3 --lab-client ~/Projekty/boxa/.scratch/tmp/t3-client-rc1/t3-lab-client-0.1.18-boxa.rc1.tar.gz
```

Expected: refused with `The Lab is running`, the Lab goes on. Then for real:

```sh
boxa t3 --stop-lab
boxa t3 --lab-client ~/Projekty/boxa/.scratch/tmp/t3-client-rc1/t3-lab-client-0.1.18-boxa.rc1.tar.gz
boxa t3 --lab
```

Expected: after 10 to 30 seconds `Web client: the new one, 0.1.18-boxa.rc1.`, then the Lab opens in Chrome as
always. A page that was still open loads again by itself or after F5.

If the install fails, send the message. The compiled client is still selected and `boxa t3 --lab` opens it.

## 3. The first 10 minutes

A send here is a paid turn. Use a thread you do not need. Stop and return (part 5) if a message
arrives twice, in another Boxa, or in a higher mode than the one on screen.

1. **Which client:** `boxa t3 --lab-client status` says `the new one`. The texts about a Boxa are Czech.
2. **History:** the threads from step 1.4 are there with messages, picture, agent and mode. Scroll the long one
   up. It is as smooth as before.
3. **Send to a running Boxa:** ask Claude and then Codex to run `hostname`. The answer is the Container's name,
   each message is there once.
4. **Mode:** in the same thread choose Supervised, reload, open it in a second tab. Both show Supervised, and a
   command of the agent asks for approval. Choose Full access again. No approval is asked.
5. **Wake:** stop a Boxa in **Projekty**, open its thread. It says *Boxa spí* and typing starts nothing
   (`docker ps`). The first Enter starts it once and the message arrives once.
6. **Speed:** the first send about 10 seconds after opening a thread is not noticeably slower than in step 1.4.
7. **HOST:** the choice offers only Supervised and Auto, and starts with your configured default. `hostname` gives
   the WSL host. Your logins of Claude and Codex work in both places.
8. **Terminal:** Ctrl+J in a running Boxa opens your real zsh in the Project. Ctrl+Alt+J opens one WezTerm tab there.
9. **Shortcut:** close the window and open the Lab from the Windows shortcut. It is the new client again.
10. **Return and back:** part 5, then `boxa t3 --stop-lab`, `boxa t3 --lab-client new` and `boxa t3 --lab`. The
    messages from this list are in both clients.

## 4. The rest

Install and commands:

- `boxa doctor` reports `t3-lab` as before. `boxa t3 install --lab` ends with the new client still selected.
- In `~/.local/state/boxa/t3-host-lab/preferences.json` change `showBranch`. After `boxa t3 --stop-lab` and
  `boxa t3 --lab` a new Chrome profile shows it, without an install. Change it back.

Modes and sends (issues 13 and 15). Compare the mode on screen with what the agent may do:

- Codex asks you a question. Lower the mode, then answer. The new turn runs in the lower mode. Again with the
  Boxa stopped in between: it starts once.
- `/side` and **Send now** of a queued message with the Boxa asleep. It starts, the message arrives once.
- Edit a queued message and lower the mode in its editor. It runs once in the lower mode.
- Queue a message for HOST, stop the turn, move the thread to the Boxa and send there. The send is refused with a
  notice. The HOST message then runs in Auto or lower.
- Turn the network of the browser off right after **Send now** and on again. One delivery.
- Several models with a sleeping Boxa. Each runs once in Supervised.
- Lower the mode while the notice says the Boxa starts. The message stays in the draft with its picture.

Speed (issue 14): with several running Boxas, the first send after 10 seconds, a repeated one and one
that wakes a Boxa, each three times in both clients. The medians do not differ noticeably.

Projekty and look (issue 16):

- The button and Alt+Shift+P open the panel, Escape closes it. Start, stop and Compose of a real Boxa work from it,
  also its WezTerm button.
- In the Chrome profile you use, your limits, branch and context rows look as before.
- Last of all: **Ukončit T3 a Boxy** closes the window, the Lab and the Boxas.

Terminal (issue 17), in a sleeping Boxa, one of them with Compose:

- The drawer asks, starts the Boxa with its Compose choice and opens zsh with your profile. Both agents are ready
  without a reload. After **Cancel** nothing starts and what you type goes nowhere.
- The run arrow of a shell block asks, waits for the prompt and runs the command once, also after a double click.
- Ctrl+Alt+J asks, starts it and opens one WezTerm tab.

Long use: keep it for a few days with a thread of several hours. `tail ~/.local/state/boxa/t3-host-lab/server.log`
shows no repeated errors, and Windows does not sleep while an agent works.

## 5. Return

```sh
boxa t3 --stop-lab
boxa t3 --lab-client compiled
boxa t3 --lab
```

Expected: `Web client: the compiled one`, and every thread including those written in the new client. This works also
when the new client is damaged. If `--stop-lab` reports an error, do not go on, send it back.

The new client stays installed for `--lab-client new`. To remove it after the return:

```sh
rm -r ~/.local/state/boxa/t3-host-lab/web-client
```

Only if the code itself makes trouble, after the return and with the version noted in step 1.2:

```sh
git -C ~/.local/share/boxa reset --keep NOTED_VERSION
```

An older Boxa does not know the choice and opens the compiled client.

One difference is not a fault: the compiled Lab keeps Supervised on HOST per tab. A thread lowered in the
new client can show the configured default in a new tab of the compiled one.

## 6. What was simulated

The run was in a container without a network: the real package, T3 server, launcher, picker, installer, both CLIs
and Chromium. Stand-ins were the Boxas, their start and stop, the `docker` command, Compose and both model APIs. zsh was
Bash under that name. Never run: WSL, Chrome on Windows, the shortcut, WezTerm, real logins and Containers, a real
long history, `boxa update` and `boxa doctor` as whole commands (only the check and the repair they call).

## 7. What prevents the switch

Nothing found so far blocks the trial. For good it still needs parts 3 and 4 on this host, and per ADR 0043 one real
upgrade of T3. Known limits are in the issues [13](issues/13-client-home-modes-send.md) to [18](issues/18-opt-in-install-and-rc1.md).
Not covered by any client: scheduled tasks and T3's own continuations, which the server starts in their own mode.
