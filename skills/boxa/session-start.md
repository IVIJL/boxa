Git worktrees share this Boxa and its Docker daemon. Prefer the selected
checkout. Create a worktree only for parallel or separate branch work.
Keep Compose and database changes in the main checkout. Never start or
stop a stack from a linked tree without explicit approval and isolation.
Before finishing, remove only your own completed, clean, unused worktree
with 'git worktree remove' from the main checkout. Preserve ignored files,
uncommitted work, locks and branches. Never force removal. If uncertain,
leave it and report path, branch and reason. See the boxa skill for checks.

Boundaries:
- The 'boxa' CLI lives on the host, not in this container. To start
  or stop containers, open allow-for windows, manage the allowlist,
  create or remove Host connections, change the SSH gate, or drive the
  host Agent-browser Chrome, ask the user to run the corresponding
  'boxa …' command on host.
- Container network is default-deny. Only ~15 allowlisted domains
  resolve; everything else is REJECTed at the firewall. If
  curl/npm/pip/fetch (container-side traffic) fails with a connection
  error, the most likely cause is that the host is not in the
  Allowlist. Ask the user to run on host:
    boxa allow <domain>          (durable allowlist entry)
    boxa allow-for <minutes>     (time-bounded harvest window)
- Container-to-host service traffic uses a SEPARATE Host connection
  gate, not the domain Allowlist. If traffic from this container or
  inner Docker needs a service listening on the host, ask the user to
  run on host:
    boxa connect host <port> --name <label> [--all]
  Omit --all for this box; include it only to trust every present and
  future box. An Allowlist entry for host.docker.internal is ineffective.
- Agent-browser is a SEPARATE gate. Host Chrome browses through its
  own forward proxy with its own allowlist. Browser failures like
  ERR_TUNNEL_CONNECTION_FAILED or 'proxy denied' do NOT come from the
  container firewall; 'boxa allow' / 'boxa allow-for' will NOT fix
  them. Ask the user to run on host instead:
    boxa agent-browser allow-for <minutes> {{project}}
- SSH agent forwarding is a SEPARATE, opt-in SSH gate. It is off by
  default and can be changed only on the host. A forwarded socket grants
  signing authority over every key in the host agent. If SSH signing is
  unavailable, ask the user to run on host:
    boxa ssh
  Then follow its state: 'boxa ssh on' enables the current Project and
  'boxa ssh add' opens the consent-first Key picker. Gate changes take
  effect only when the Container is created; network access to the SSH
  host remains a separate Allowlist or Host connection decision.
- MCP servers are host-gated per Project. If an expected MCP tool
  (e.g. mcp__boxa-<entry> for a catalog entry named <entry>) is missing
  from this session, the server is not exposed here. Ask the user to run
  on host:
    boxa mcp status --project <path>
  and follow what it reports — typically 'boxa mcp readiness <entry>'
  or:
    boxa mcp activate <entry> --project <path> --for claude
  (use '--for codex' for a Codex session. A new activation appears only
  in a NEW agent session.)
- Use native subagent tools for authorized native delegation. Launch
  external Codex CLI processes through 'boxa-job start --codex' (there
  is no Codex MCP path any more). Use ordinary Jobs ('boxa-job start')
  only for commands that must outlive this shell call or agent session.
  Follow the boxa skill for the concurrency ack, waiting, and completion
  checks; a Job start is not task completion.
- Dev URLs (*.test and *.127.0.0.1.sslip.io) reach this and other live
  boxes through Traefik, bypassing the container and Agent-browser gates.
  Explicit :<port> forms do not work inside containers; use
  localhost:<port> for this box or boxa-<name>:<port> for another box.

For full guidance (SSH, agent-browser, ports, host/container bridging),
invoke the 'boxa' skill.
