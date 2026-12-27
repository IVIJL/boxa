# Host verification of the Lab on T3 0.1.18

Run on the WSL host, outside the Lab. Needs a downtime agreed with the owner.
**Stopping the Lab ends every conversation in it, including this one.** The
change must be committed, pushed and approved for installation first.

## 1. Before

1. Finish or stop all agents and Jobs. Note the installed version:
   `git -C ~/.local/share/boxa rev-parse --short HEAD`
2. Check there is room for a full copy of the data:
   `du -sh ~/.local/state/boxa/t3-host-lab/data; df -h ~`
3. Note two thread titles per provider, one of them **Settled**, one with an
   attachment.
4. In T3 **Settings**, note any MCP command servers. Boxa agents keep only
   those started with every session.
5. `boxa t3` histories in Containers are separate. Skip them if unused,
   otherwise back up the `boxa-<project>-t3` volumes. `boxa` never does.

## 2. Move

```sh
boxa update
boxa t3 --lab           # expected: refused, "The previous T3 is still running"
boxa t3 --stop-lab
boxa t3 --lab           # prints "Backing up Lab data to …"
ls -d ~/.local/state/boxa/t3-host-lab/data-before-0.1.18-*
```

If `--stop-lab` reports an error, do not continue. Send it back.

## 3. Check

1. The noted threads, Settled state, attachment, models and modes are there.
2. `python3 -IB ~/.local/share/boxa/scripts/t3-host-lab/smoke.py <project> <project>`
   ends with `reopen OK`. It may start these Boxas and sends no prompt.
3. **Projekty** lists running Boxas. Stop one, open its thread, see
   *Boxa spí*. The first message starts it once and appears once. This and
   the next two steps are paid turns.
4. Boxa Codex and Boxa Claude each run `hostname`: the Container's name.
   HOST Codex and HOST Claude: the WSL host. Boxa agents have no `t3-code`
   tools and keep the Boxa MCP servers.
5. HOST offers only Supervised and Auto.
6. Terminal drawer, the editor button, **Reveal** and the WezTerm button.
7. While an agent works, `tail ~/.local/state/boxa/t3-host-lab/picker.log`
   shows no `retry`, and Windows `powercfg /requests` (as administrator)
   lists PowerShell. After it ends the request disappears.
8. The desktop shortcut opens the Lab in Chrome.
9. `boxa t3 --web`: pair a Project with **Add backend** and **Open app**.
   The Project should appear. This was not proved in isolation.
10. Last: **Ukončit T3 a Boxy** closes the window, the Lab and all Boxas.

## 4. Way back

Only if something fails. Work done after the move stays in `data-0.1.18`.
Replace the two placeholders.

```sh
boxa t3 --stop-lab
cd ~/.local/state/boxa/t3-host-lab
mv data data-0.1.18
cp -a data-before-0.1.18-<time> data
git -C ~/.local/share/boxa checkout --detach <noted version>
boxa t3 --lab
```

Never start 0.1.16 over migrated data. The rehearsal of this restore passed
in isolation. Keep the backup until the new release has proved itself.
