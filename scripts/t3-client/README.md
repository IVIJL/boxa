# The T3 Lab's web client

T3 Code's web client, built from its pinned source with Boxa's own modules. ADR 0043 has the reasons.
The Lab uses it only after the owner chose it with `boxa t3 --lab-client PACKAGE` ([docs](../../docs/t3.md)).
Otherwise it runs the client that `scripts/t3-host-lab` makes from the compiled one, which stays installed
as the way back.

In a Boxa with Inner Docker and the default Allowlist, one command builds, checks and tests the package:

```sh
scripts/t3-client/build.sh all RESULTS   # the package is in RESULTS/release
```

`trust.json` here is the record of the one package a Boxa installs. A package never vouches for itself, so
a new one counts only after its record was copied:

```sh
cp RESULTS/release/trust.json scripts/t3-client/trust.json
```

Then the browser run. The product's own commands install that package and start the Lab, with the official
server and both clients in turn:

```sh
scripts/t3-client/e2e.sh all RESULTS/release RESULTS/e2e   # about 45 minutes
```

A shorter run names its steps, in the order of `e2e/steps.sh`. All need `seed` and `install`:

```sh
scripts/t3-client/e2e.sh all RESULTS/release RESULTS/e2e seed install modes host switch wake refused \
  lowered upload outage pending pending_boxa paths opening panel server terminal projects   # 30 minutes
```

The times of both clients are compared separately, because they depend on what else is running. A step
takes 8 minutes, `measured` prints the table and fails if the package is slower than the compiled client:

```sh
scripts/t3-client/e2e.sh all RESULTS/release RESULTS/times seed install measure{1..6} measured
```

All need nothing else running that takes much memory: a step waits for the lock in `guard.sh` and
stops when the Boxa reaches 8 GiB. `build.sh` and `e2e.sh` without arguments list their other uses.

| Path | What |
| --- | --- |
| `pins.env` | T3's version, commit and lockfile, Node, pnpm, build settings, name of the release |
| `modules/` | Our code, copied to `apps/web/src/boxa` |
| `patches/` | The places in T3 that call it, applied strictly in the order of their names |
| `meta.py`, `pack.py` | `release.json` and the deterministic archive |
| `lab_client.py`, `trust.json` | The installer on the host, called by `launch.py`, and the package it accepts |
| `test-install.sh` | Its tests in a container without a compiler or package manager |
| `e2e/` | The browser run. `lib.cjs` has the only two ways a send may end (`outcome`) |

A new module gets a directory in `modules/`, and its own patch if it needs another place in T3.
`release.json` in the archive names every input with its digest, and `clientDigest` is the identity of
the client. The digest of the `.tar.gz` also depends on the zlib that compressed it.
