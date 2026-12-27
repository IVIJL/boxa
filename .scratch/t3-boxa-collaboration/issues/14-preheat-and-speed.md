# 14 — Prepare models in the background and match the speed of today's Lab

Status: ready-for-agent

## Parent

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) · [Issue 13](13-client-home-modes-send.md)

## Common rules

[ADR 0043](../../../docs/adr/0043-t3-lab-web-client.md) and the
[batch rules](../RC1.md) apply. Read both first.

## What to build

The first `/wake` to a running Boxa took 104 ms in today's Lab and 1,660 ms in
the package of issue 12, because the module never sends the `preheat` flag.
`bridge.js`, `picker.py`, `wake.py` and `ready.cjs` already understand it.

- Send the flag with the state request as `scripts/t3-host-lab/wake.js` does:
  limited in frequency, only for a visible and used page, no input or target in it.
  Rendering never waits for it. It never starts a Boxa.
- Keep the check at the time of sending unchanged, including a replaced container.
- A short A/B of the compiled client, the new one without and with preparation,
  under equal conditions and with the caches brought to a known state between variants.

## Acceptance criteria

- [ ] Opening and typing in a sleeping Boxa cause no start and no text or model request. Several tabs and a hidden tab do not multiply the requests. The test counts them.
- [ ] A container replaced after the preparation is checked again before the message leaves.
- [ ] Measured separately for each variant: first send right after opening, first send after 8 s, repeated send, send that wakes a Boxa. For each: `/wake`, Enter to a visible reaction, Enter to the CLI's receipt. With count, median and worst time.
- [ ] After preparation the new client is not slower than the compiled one beyond the spread of the measurement. Otherwise the reason is found and fixed.
- [ ] The report says that times are from isolation and which ones need the host.

## Blocked by

[Issue 13](13-client-home-modes-send.md)

## Comments
