# Boxa dashboard in the browser

Date: 2026-12-22. Status: needs grilling (`grill-with-docs`), then a PRD.
Nothing is implemented.

## Why

The owner's words: it is hard to see what runs and what does not, and what
was allowed and what was not. The owner wants a Boxa frontend in the browser
with a dashboard. Approval already happens in the browser (review server of
`protected-changes`), so the dashboard should grow from there.

## Wishes the owner stated

- One overview: what runs (Containers, Jobs, `boxa review serve`), what is
  allowed (Allowlist, Allow-for windows, protected changes) and what waits
  for a decision.
- Rebase state (issue 12 of `protected-changes`) handled in the browser, not
  in a terminal. A click on the DANGER notification opens a page for the
  Project. It shows the rebase to-do with the program lines highlighted, as
  escaped plain text.
- Actions on that page:
  - **Agree:** Boxa runs `git rebase --continue` itself right after the
    click. The owner does NOT want an extra step in a terminal.
  - **Remove the lines** from the to-do.
  - **Abort:** `git rebase --abort`, runs none of the lines.
  - The owner also wants to see the changes the agent made (the commits of
    the rebase), not only the to-do.

## Questions for the grill

- Race on "Agree": between the click and Git reading the to-do the Container
  can write it again. Candidates: pause the Container (`docker pause`) while
  the server checks the to-do against the hash the owner saw and runs
  `--continue`, then unpause; or copy the approved to-do into place and
  compare after. Which Containers write this Project (several, an attached
  editor)?
- `--continue` can stop again (conflict, `edit`, `break`) or run the lines
  for minutes. How does the page show the result and the output?
- Identity of the host Git run: whose global config, which `PATH`, which
  terminal is missing (editor for `reword`/`squash`)?
- Where does the dashboard live: the review server (loopback, session
  bound) extended, or a new service? Auth model stays the one of ADR 0040's
  review server?
- Which existing state sources feed the dashboard (`boxa ls`, Jobs, the
  Allowlist, Allow-for windows, review store) and which are only on the
  host?
- Linux and macOS: same page, notification click opens it there too.

## Related

- `protected-changes/issues/12-rebase-state.md` (reported, not blocked;
  DANGER notification now has a warning icon and no click action until this
  page exists)
- `protected-changes/issues/13-launcher-wiring.md`
- `docs/protected-git.md`, section "Rebase state: reported, not blocked"
