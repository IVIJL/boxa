# The T3 Lab's web client

T3 Code's web client, built from its pinned source with Boxa's own modules. ADR 0043 has the reasons.
The Lab does not use it yet, `scripts/t3-host-lab` still changes the compiled client.

In a Boxa with Inner Docker and the default Allowlist, one command builds, checks and tests the package:

```sh
scripts/t3-client/build.sh all RESULTS   # the package is in RESULTS/release
```

Then the browser run on that package, with the official server and both clients in turn:

```sh
scripts/t3-client/e2e.sh all RESULTS/release RESULTS/e2e   # about 45 minutes
```

The times of both clients are compared separately, because they depend on what else is running. A step
takes 8 minutes, `measured` prints the table and fails if the package is slower than the compiled client:

```sh
scripts/t3-client/e2e.sh all RESULTS/release RESULTS/times seed measure{1..6} measured
```

All need nothing else running that takes much memory: a step waits for the lock in `guard.sh` and
stops when the Boxa reaches 8 GiB. `build.sh` and `e2e.sh` without arguments list their other uses.

| Path | What |
| --- | --- |
| `pins.env` | T3's version, commit and lockfile, Node, pnpm, build settings, name of the release |
| `modules/` | Our code, copied to `apps/web/src/boxa` |
| `patches/` | The places in T3 that call it, applied strictly in the order of their names |
| `meta.py`, `pack.py` | `release.json` and the deterministic archive |
| `e2e/` | The browser run. `lib.cjs` has the only two ways a send may end (`outcome`) |

A new module gets a directory in `modules/`, and its own patch if it needs another place in T3.
`release.json` in the archive names every input with its digest, and `clientDigest` is the identity of
the client. The digest of the `.tar.gz` also depends on the zlib that compressed it.
