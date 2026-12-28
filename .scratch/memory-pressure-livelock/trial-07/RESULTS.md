# Results of the issue 07 trial

2026-12-28 · WSL 2, Docker Desktop, kernel 6.18 · [Issue 07](../issues/07-trial-live-pressure-warning.md) · [Design](../monitoring.md) · [P0](../P0.md) · [H6](../host-checks.md)

Isolated experiment. Nothing here is shipped, no real Project was sampled, no
memory shortage was caused. Replay and fixtures cannot show how the sampler
behaves under a real stall.

## Decision

| Question | Verdict | What decides it |
| --- | --- | --- |
| Detection | **No-go for activation in PID 1.** The signal logic works. The only sensible next step is a measurement on a disposable host target (H6). | With clean samples a sustained local stall is reported in 2.25–5 s, 0 false warnings, also when the tool never returns and no Job exists. But the sampler lives in the stalled cgroup. At one sample per 2 s the warning takes 6 s, above 3 s it never comes. The December incident had full pressure above 90 %, and the sampling rate in such a state is unknown. A file read that does not return also holds the loop. |
| Delivery | **No-go.** | Standard output held the loop copy and TERM until the reader read again, and a closed one ended the copy. A fixed one-record file never held anything, but nobody outside the Container reads it. That needs a host transport, which does not exist and was not built. |
| Sampling only while a Job runs | Cheap, but no answer to the question. | About 0.007 % of a core without a Job. It does not see an ordinary command, a terminal or a T3 tool, and those are the cases in question. |

The hook of issue 03 stays the independent fallback. It speaks only when a tool
returns. For a tool that never returns that time is "never".

A standing poll, a host transport and any activation each need a separate owner
decision and a review of [ADR 0020](../../../docs/adr/0020-per-project-memory-limits.md).
Nothing here cancels work.

## Repeat

In the Boxa Container of this repo. Each command starts one disposable offline
container `memp0-07-*` without Docker inside and removes it.

```bash
cd .scratch/memory-pressure-livelock/trial-07
./run.sh replay            # 8 s, virtual clock
./run.sh live              # 34 s, signals, failures, delivery
./run.sh cost              # 61 s, cost at 1 Hz
./run.sh pid1 idle TERM    # 4 s each, the loop copy is PID 1
./run.sh pid1 sample TERM
./run.sh pid1 sample INT
```

`classify.sh` is the classifier. It uses the functions of the shipped hook
unchanged for reading, for the interval check and for local / wider / mixed /
unknown, and adds the five-sample window. `loop.sh` is the copied loop,
`replay.sh` the replay, `rt.py` the measurements, `sink.py` the stub receiver.

## Cost (measured, 55 s window, 2 CPUs, all variants at once)

| Loop copy | CPU in 55 s | Of one core | Wakeups per s (1) | Children | Forks, writes |
| --- | ---: | ---: | ---: | ---: | ---: |
| (a) original | 0 ms | 0 % | 0 | 1 | 0 |
| (b) 1 Hz, own cgroup files | 61.3 ms | 0.11 % | 0.99 | 1 | 0 |
| (b) 1 Hz, fake files | 56.1 ms | 0.10 % | 0.99 | 1 | 0 |
| (c) Job only, no Job | 3.7 ms | 0.007 % | 0.20 | 1 | 0 |
| (c) Job only, 50 finished Jobs kept | 31.3 ms | 0.057 % | 0.20 | 1 | 0 |
| (c) Job only, live Job | 56.4 ms | 0.10 % | 0.96 | 1 | 0 |

(1) Substitute: voluntary context switches of the loop process. The number of
scheduled runs was the same. Not CPU wakeups or battery use.

- One sample costs about 1.1 ms CPU at 1 Hz, also inside an incident. Elapsed
  0.92 ms on average, 1.42 ms at most (100 ticks on real files). That is about
  four times the 0.254 ms of the earlier tight loop, which had no classifier
  and warm caches.
- 59 samples per 60 s sleeper. The interval across the change of the sleeper
  can take up to 2 s.
- State: 154 bytes, 5 window characters, 61 variables, the same after 20 and
  3,020 ticks. 5,930 real ticks over 10 sleepers: memory and descriptors
  did not grow.
- The Job check reads one heartbeat file per kept Job every 5 s, about 2.8 ms
  for 50 Jobs. The key index cannot be used, because finished Jobs stay in it.
- **Estimate**, not measured: N running Projects cost N × 0.11 % of a core and N
  wakeups per second. Ten Projects: about 1.1 % and 10 per second.

## Signals and other duties (measured)

- 12 phases over 1.1 s, including ticks and the end of the sleeper, each for TERM and
  INT: every copy ended with exit 0. Maximum 1.4 ms original, 1.5 ms sampling,
  1.0 ms with a live Job, 1.8 ms after a timer failure.
- In the second run I added copies that tick without a pause, which kept both CPUs busy.
  There the maximum was 87 ms for the original and 78 ms for a signal in the
  middle of ticks. All ended with exit 0.
- As real PID 1, signal to handler: 0.29 ms original (TERM), 0.23 ms (TERM)
  and 0.46 ms (INT) sampling. Adopted orphans were reaped, no zombies.
- Setup notice: relayed at 59.99 s by the original and at 60.01 s by the sampling copy.
- Job heartbeat, real `scripts/jobs` worker and store: largest gap 2.01 s while
  the loop copy was stopped, and it went on after the copy was killed. The copy
  went on ticking while the worker was stopped for 5.5 s.

## Replay (simulated, virtual clock)

Seconds since the start of the trace. The stub receiver looks every 2 s. "Hook"
is the time when the tool returns and the class that the shipped limits give.
A missed alarm is a real stall in the trace without its own warning.

| scenario | stall start | detected | delay | escalated | stub took over | hook returns : says | warnings | recovered | unknown ticks | false | missed |
| --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: |
| warm cache, raw 99 %, max rises | - | - | - | - | - | 60.00:none | - | 0 | 0 | 0 | 0 |
| raw 99 % alone | - | - | - | - | - | 60.00:none | - | 0 | 0 | 0 | 0 |
| max alone, 5000 hits/s | - | - | - | - | - | 60.00:none | - | 0 | 0 | 0 | 0 |
| short spike, 2 s at 80 % | 10.00 | - | - | - | - | 40.00:none | - | 0 | 0 | 0 | 0 |
| spike of 2 s every 10 s | 8.00 | - | - | - | - | 60.00:none | - | 0 | 0 | 0 | 0 |
| steady 15 % stall, below the threshold by design | 10.00 | - | - | - | - | 70.00:none | - | 0 | 0 | 0 | 0 |
| local 80 %, starts 0 % into a tick | 20.00 | 23.00 | 3.00 | 30.00 | 24.00 | never | local | 0 | 0 | 0 | 0 |
| local 80 %, starts 25 % into a tick | 20.25 | 23.00 | 2.75 | 30.00 | 24.00 | never | local | 0 | 0 | 0 | 0 |
| local 80 %, starts 50 % into a tick | 20.50 | 23.00 | 2.50 | 30.00 | 24.00 | never | local | 0 | 0 | 0 | 0 |
| local 80 %, starts 75 % into a tick | 20.75 | 23.00 | 2.25 | 30.00 | 24.00 | never | local | 0 | 0 | 0 | 0 |
| local 80 %, starts 90 % into a tick | 20.90 | 24.00 | 3.10 | 31.00 | 24.00 | never | local | 0 | 0 | 0 | 0 |
| local 25 %, just above the threshold | 20.00 | 23.00 | 3.00 | 30.00 | 24.00 | never | local | 0 | 0 | 0 | 0 |
| local, slow rise by 3 % per second | 26.00 | 29.00 | 3.00 | 36.00 | 30.00 | never | local | 0 | 0 | 0 | 0 |
| local, stall only in every second tick | 20.00 | 25.00 | 5.00 | 31.00 | 26.00 | never | local | 0 | 0 | 0 | 0 |
| local, PSI totals published only every 2 s | 20.00 | 26.00 | 6.00 | 32.00 | 26.00 | never | local | 0 | 0 | 0 | 0 |
| system-wide | 20.00 | 23.00 | 3.00 | 30.00 | 24.00 | never | wider | 0 | 0 | 0 | 0 |
| mixed: local and strong pressure elsewhere | 20.00 | 23.00 | 3.00 | 30.00 | 24.00 | never | mixed | 0 | 0 | 0 | 0 |
| severe stall without a max hit | 20.00 | 23.00 | 3.00 | 30.00 | 24.00 | never | wider | 0 | 0 | 0 | 0 |
| stall and max hits, no finite limit | 20.00 | 23.00 | 3.00 | 30.00 | 24.00 | never | pressure | 0 | 0 | 0 | 0 |
| uncertain: stall, max counter missing | 20.00 | - | - | - | - | 50.00:unknown | - | 0 | 30 | 0 | 1 |
| PSI outage of 10 s during a stall | 10.00 | 26.00 | 16.00 | - | 26.00 | never | local | 0 | 11 | 0 | 0 |
| reader lost for good during a stall | 10.00 | - | - | - | - | never | - | 0 | 40 | 0 | 1 |
| counter reset while healthy | - | - | - | - | - | 30.00:none | - | 0 | 1 | 0 | 0 |
| counter reset in an incident, new cgroup healthy | 10.00 | 13.00 | 3.00 | - | 14.00 | never | local | 0 | 1 | 0 | 0 |
| sleep/wake 1 h, healthy, PSI total jumps 2 s | - | - | - | - | - | 3620.00:none | - | 0 | 1 | 0 | 0 |
| sleep/wake between hits | 10.00 | - | - | - | - | never | - | 0 | 1 | 0 | 0 |
| sleep/wake in an open incident, stall goes on | 10.00 | 13.00 | 3.00 | - | 14.00 | never | local | 0 | 1 | 0 | 0 |
| timer read interrupted, reads 10 ms apart | - | - | - | - | - | never | - | 0 | 0 | 0 | 0 |
| recovery after 15 s, second incident | 10.00 | 13.00 | 3.00 | 20.00 | 14.00 | never | local,local | 1 | 0 | 0 | 0 |
| only 10 healthy seconds between two stalls | 10.00 | 13.00 | 3.00 | - | 14.00 | never | local | 0 | 0 | 0 | 0 |
| second incident, warm cache raises max between (P0 rearm) | 10.00 | 13.00 | 3.00 | 20.00 | 14.00 | never | local | 0 | 0 | 0 | 1 |
| the same trace, rearm rule of the shipped hook | 10.00 | 13.00 | 3.00 | 20.00 | 14.00 | never | local,local | 1 | 0 | 0 | 0 |
| local 90 %, sampler runs every 1500 ms | 20.00 | 24.50 | 4.50 | 30.50 | 24.50 | never | local | 0 | 0 | 0 | 0 |
| local 90 %, sampler runs every 2000 ms | 20.00 | 26.00 | 6.00 | 30.00 | 26.00 | never | local | 0 | 0 | 0 | 0 |
| local 90 %, sampler runs every 2500 ms | 20.00 | 27.50 | 7.50 | 30.00 | 30.00 | never | local | 0 | 0 | 0 | 0 |
| local 90 %, sampler runs every 3000 ms | 20.00 | 29.00 | 9.00 | 32.00 | 32.00 | never | local | 0 | 0 | 0 | 0 |
| local 90 %, sampler runs every 3500 ms | 20.00 | - | - | - | - | 62.00:local | - | 0 | 12 | 0 | 1 |

False warnings: 0. Missed: 4, all visible above:

1. **P0 rearm rule.** "No new max hits" keeps the incident open as long as a
   warm cache raises `max`, so the second incident stays silent. The rule of the
   shipped hook, which ignores `max` here, reports it. Do not adopt the P0 rule.
2. **Slow sampler.** Above 3 s between samples every interval looks like a clock
   gap, so the result is unknown. A higher limit would weaken the protection
   after sleep/wake.
3. and 4. **Lost reader, missing max counter.** Unknown by design, no warning.

Also: after an outage the count starts again. If the kernel published PSI
totals only every 2 s, detection would take 6 s. The probe for that saw no
change of the counter it read, so it is **inconclusive**. All 240 malformed
ticks gave unknown, no warning, and the loop did not end.

## Failures (measured, sleeper 2 s, 9 s each)

| Failure | CPU ms per s | Runs per s | What happened |
| --- | ---: | ---: | --- |
| none, original / sampling | 0.5 / 1.3 | 0.5 / 1.3 | reference |
| timer ends at once, every time | 0.7 | 0.9 | after 3 failures the ordinary loop for good |
| timer command missing | 0.7 | 0.8 | the same |
| timer fails once, sleeper killed once | 1.6, 1.3 | 1.3, 1.5 | rest of the cycle ordinary, then sampling again |
| unexpected data from the timer | 0.7 | 1.1 | ordinary wait, state unknown |
| read interrupted about 300 times | 1.8 | 10.4 | Bash resumed the read, no extra samples. A read that does return early is covered only by the replay |
| loop copy stopped for 4 s | 0.9 | 0.9 | gap, unknown, then normal |
| files missing, PSI missing, directory, garbage, no permission, vanished | 1.0–1.7 | 1.1–1.2 | unknown, sampling goes on |
| **file read that never returns** | 0 | 0 | **the loop copy is held: no samples, no notice relay.** TERM still ended it in 1–4 ms |

No busy loop, at most one child, notice cadence 2.0–2.1 s, no false warning,
TERM below 4 ms in every case.

The last row used a FIFO in place of the pressure file. That wait can be
interrupted. A read stuck inside the kernel under memory pressure may not be, and
that was not tested. The original loop reads no such file, so this is a
new risk for PID 1 and by the issue's own criterion a reason to reject the
design until H6 shows that the reads stay short.

## Delivery (measured, stub only)

Real 1 Hz ticks, fake stall files, a tool that never returns, no Job. The
warning was in the file 2.7 s after the stall began, the stub had it at 2.9 s.

| Route | Reader | Loop copy goes on | TERM |
| --- | --- | --- | --- |
| standard output (the way to Docker logs) | does not read, pipe full | **no** | **no end in 2 s**, ends when the reader reads |
| standard output | gone | **ended by SIGPIPE** (2) | – |
| FIFO held open | absent | yes, until its buffer is full | below 1 ms |
| FIFO held open | does not read, full | **no** | below 1 ms |
| one helper process per event | absent | yes, one more child stays | below 1 ms |
| one-record file | absent | yes | below 1 ms |
| one-record file | path replaced by a FIFO, FIFO there at start | yes, warning lost | about 1 ms |
| one-record file | reading, repeated reads | yes | not measured |

(2) Not as PID 1. For PID 1 the kernel ignores this signal by default.

- The original loop has the same weakness with a full standard output: its
  shutdown handler prints first, so TERM waits too. Existing behaviour, not
  changed here. Warnings on standard output would only add to it.
- Duplicates: dropped by (generation, sequence). A reader that reconnects and
  kept its position repeats nothing, one that lost it repeats the warning once.
- New Container generation: the sequence starts again. The receiver has to take the
  generation from the host side. With the old label the new warning is dropped
  as a duplicate.
- The file keeps only the newest record. Older ones are lost.
- Record: 64 bytes, fixed words. The stub refused 12 kinds of bad input
  (command, path, URL, extra text, escape codes, wrong length and others),
  a link and a FIFO, and showed at most 10 fixed lines for 2,000 records. Any process
  in the Container can still forge a valid record, so it is only a hint.
- A system-wide stall would give one warning per Project. Nothing merges them.
- A working stub proves no notification in Windows, T3 or anywhere else.

## Not tested

Real memory pressure, and with it the sampling rate, the length of reads and the
write of the record in a stall. A wait in the kernel that cannot be interrupted.
A real Docker log driver. Real sleep/wake. Battery, several
Projects at once, native Linux, macOS. The real image and entrypoint, the user
`node`, a desktop notification. Traces are made up, not recorded from an incident.

## Runs

| Run | Result | Wall |
| --- | --- | ---: |
| replay, first | failed at the last block: `SIZE + ${#v} + ${#!v} : bad substitution`, error in the test script | 2.6 s |
| replay, corrected | 85 passed, 0 failed | 5.8 s |
| live | 60 passed, 0 failed | 32.4 s |
| cost | 16 passed, 0 failed | 60.6 s |
| pid1, three runs | exit 0 each | 10.8 s |
| live, with added signal, soak and blocked-read measurements | 63 passed, 0 failed | 34.1 s |
| replay, with the time of a tick added | 85 passed, 0 failed, same table | 7.8 s |
| **Total** | | **154.1 s** |

After the last runs only two output labels were reworded.
