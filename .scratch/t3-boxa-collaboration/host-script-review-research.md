# Reviewing changed scripts before a HOST WSL retest

Design research for [T3 delegation, rounds 2 and 3](issues/01-restrict-thread-cooperation.md#owner-decisions-from-round-2-updated-in-round-3).
The owner permits a reviewed change within the original task and existing HOST
policy without a fresh click. Risk or uncertainty requires an owner decision.
The following design is untested.

## Findings

- [Git status](https://git-scm.com/docs/git-status#_description) distinguishes
  staged, unstaged and untracked paths. Its default report omits ignored files.
  [Proposed ADR 0039](../../docs/adr/0039-t3-host-lab.md) keeps worktree
  inspection inside the verified Container and treats host Git as a separate
  trust decision. A clean report cannot establish which bytes HOST would run.
- [mvdan/sh](https://pkg.go.dev/mvdan.cc/sh/v3/syntax#Parser.Parse) parses
  shell source. [ShellCheck](https://github.com/koalaman/shellcheck)
  flags common mistakes and [can miss files selected at runtime](https://www.shellcheck.net/wiki/SC1090).
  Neither result establishes the complete effects of a script.
- [OpenAI](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals#protect-data-across-workflow-steps)
  treats agent results as untrusted, recommends validating structured fields
  and ties approval to the actual arguments. [OPA](https://www.openpolicyagent.org/docs)
  illustrates the distinction between a policy decision and its enforcement.
  Neither source establishes what T3 can intercept.
- [SLSA Build L3](https://slsa.dev/spec/v1.1/requirements#isolation-strength)
  separates builds from platform secrets and other builds.
  [GitHub Actions](https://docs.github.com/en/actions/reference/security/secure-use#use-secrets-for-sensitive-information)
  warns that automatic log redaction can fail.

## Recommended review and execution boundary

1. **Select the action on HOST.** Allow only a previously authorized test ID
   with bounded arguments, Project, checkout and effects. A Boxa result may
   report status and evidence for the matching request. It cannot supply a
   host command or grant permissions. Keep ordinary Project tests in an
   **Inner container** as [proposed in ADR 0040](../../docs/adr/0040-protected-changes-in-a-shared-checkout.md#git-and-execution).
2. **Compare locally before every run.** Keep a trusted record of the last
   reviewed inputs and their scope. Include the entry point, helpers, config,
   interpreter identity, relevant environment constraints and policy version.
   Compare actual content and resolved targets, including new or missing
   inputs, even when the command is identical. Never rely on a child-provided
   file list. An unresolved dependency makes the review incomplete.
3. **Spend tokens on the change.** For identical inputs reuse the prior
   analysis and recheck authorization. Otherwise give a read-only HOST
   reviewer the intended effects, relevant changed lines with context,
   diagnostics and unknowns. Review new files in full. Expand context on
   demand. If the budget hides relevant evidence, pause. Keep credentials,
   raw logs and unrelated conversations out of the review and the result.
4. **Enforce at launch.** A separate trusted launcher must validate the
   current task, mode, action, arguments and exact reviewed inputs. Run only
   from a protected snapshot with fixed dependencies and minimal privileges.
   If inputs drift, discard the decision and review again. If the launcher
   cannot bind execution to reviewed bytes, stop. A model verdict cannot
   expand authority or control unrelated native HOST shell use.
5. **Escalate only the affected collaboration.** On uncertainty or risk,
   pause it, request interruption, report any unconfirmed stop and alert
   the owner in T3 and through the OS with a reason and thread link. Bind
   any approval to the displayed action and inputs. Recheck before resuming,
   in line with the [round 2 scope](issues/01-restrict-thread-cooperation.md#owner-decisions-from-round-2-updated-in-round-3).

## Cost and reviewer choice for Boxa

[Claude Code Auto](https://code.claude.com/docs/en/permission-modes#default-classifier-model)
already uses a classifier for eligible actions. Anthropic documents Sonnet
as the default with exceptions. [Codex auto-review](https://developers.openai.com/codex/agent-approvals-security)
reviews eligible approval requests. Neither document establishes a full
dependency review of a local test script in this T3 setup. Keep both
providers' native checks. For Windows scripts,
[PSScriptAnalyzer](https://learn.microsoft.com/en-us/powershell/utility-modules/psscriptanalyzer/overview?view=ps-modules)
adds rule-based PowerShell diagnostics with the same need for scope review.

**Proposed experiment, pending owner approval.** Start with local input
comparison and a brief for the existing HOST agent. Compare a separate
read-only reviewer only if the existing path is costly. A separate context
can reduce the parent thread's size while increasing total tokens and
latency. Keep the reviewer tool-free. Use its response to explain effects,
list missing evidence and recommend a pause. It cannot grant permissions.

| Example | Extra analysis |
| --- | --- |
| The same bounded DNS check runs again in the same assignment with identical reviewed inputs. | No fresh model call for code review. Revalidate permission and current inputs. |
| A helper changed. | Show all relevant changes and surrounding logic, the requested action, diagnostics and the known dependencies. Expand on demand. |
| The dependency set is unresolved or the input changed after review. | Invalidate the previous decision. Stop until scope is known and reviewed. |
| A check now requests a firewall change. | Require explicit owner coverage for that exact effect regardless of the model's recommendation. |

Compare the same redacted examples with the parent alone and, if available,
Sonnet, Haiku or Luna as a second reader. Measure additional parent context,
total input and output tokens across all calls, latency, unnecessary pauses
and missed mandatory pauses. No comparison has been run. Never dispatch
real host actions during the comparison. No cost or accuracy ranking is
established for these models on this workload.

**Scope after [round 4](issues/01-restrict-thread-cooperation.md#owner-decisions-from-round-4).**
Apply this review only to verification that requires the host. A check of
Windows DNS state qualifies. Ordinary Project tests stay in the Inner
container and incur no added host review. Keep the experiment in T3 first.
[Round 5](issues/01-restrict-thread-cooperation.md#owner-decisions-from-round-5)
selects the existing HOST agent first, with local preparation of evidence.
Reuse analysis across sessions only while reviewed inputs, dependencies,
environment and policy match. Recheck authority every time. Measure
overhead before considering optional standalone integration.
