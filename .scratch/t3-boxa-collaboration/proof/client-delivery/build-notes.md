# Build notes, part A of issue 12, 2026-12-27

## Result

- Two clean builds give the same 1,118 files and the same archive, byte for byte.
- The unmodified 0.1.18 source gives the official client again: 1,117 of 1,118 files identical, the
  last one is the same JSON with its keys in another order. The 175 of issue 10 are explained.
- So the Lab client can be checked against the official one: besides Boxa's change to `ChatView`, it
  differs from T3's release only in the missing T3 telemetry settings, and in file names and references
  that follow from both.

## Inputs

| Input | Value |
| --- | --- |
| T3 source | `v0.1.18`, commit `54edf6af83e72fefa86c2977afdd762b9075101c`, checked against the tar header |
| `pnpm-lock.yaml` | SHA-256 `dc75af18…efe4`, `pnpm install --frozen-lockfile` |
| Node | 26.15.1, SHA-256 `382e7f8a…41ae` |
| pnpm | 12.26.0 from the npm registry. Digest of the installed files in `results/environment.txt`, not enforced |
| Bundler | vite-plus 1.9.0 with vite-plus-core 8.4.0, from the lockfile |
| Patches | `fork-context` then `fork-send`, 0.1.18, strict. All four `SHA256SUMS` verified first |
| Settings | `release.env` and the T3 steps below |
| Container | `debian:bookworm-slim@sha256:88200866dfff…`, Debian packages of the day, not pinned |
| Environment | `env -i` with a fixed list: 2 CPUs, `GOMAXPROCS=2`, `GOMEMLIMIT=2500MiB`, Node heap 3000 MB |

The full list with digests is in `release.json` of the archive. `meta.py` reads it from the pins.

## Commands

```sh
./build.sh one RESULTS       # 4 min 12 s
./build.sh two RESULTS       # 5 min 35 s, waiting for the memory lock included
./build.sh compare RESULTS
./build.sh checks RESULTS    # container of "two"
./build.sh stock RESULTS     # needs the official archive, see OFFICIAL in the script
./build.sh clean RESULTS
```

`checks` stopped once because another agent held the memory lock longer than the 60 s I had allowed.
Its last four steps then ran one by one through `guard.sh`, in the same container.

## Two clean builds

| | one | two |
| --- | --- | --- |
| Container | own | own |
| Directory | `/w` | `/home/tester/other/checkout-2` |
| Host name, time zone, locale | `builder-one`, UTC, C | `second.example`, Asia/Tokyo (next day), C.UTF-8 |
| Shared between them | nothing, both downloaded everything | |
| Files, bytes | 1,118, 166,224,183 | the same |
| `clientDigest` | `161e9f82…3580` | the same |
| Archive, 80,802,220 bytes | `5673fe09…c153` | the same |

- No file contains the build directory, the user directory or the host name.
- The archive was also packed in the Boxa with Python 3.13.5 and zlib 1.3.1. Same bytes as in the
  containers with Python 3.11.2 and zlib 1.2.13.
- `results/client.sha256` is the manifest of both builds. The SHA-256 of that file is `clientDigest`.

**What varied.** Vite bundles the web workers side by side and writes them into
`.vite/manifest.json` as they finish. T3's official file, the three stock builds and our pair show five
different orders. The two raw files of our pair happened to be equal. There is no Vite setting for it.
`steps.sh` sorts the keys after the build. T3's server reads only the set of file names from this file.

**Tests of the modules.** They are removed before the build. A build with all of them in place gives
the same `clientDigest`, so they would not reach the bundle either (`two-with-tests`).

## Stock source against the official client

Official client: 1,118 files, 166,211,539 bytes, digest over its files `705ca872…2364`.

| Unmodified source built with | Identical to the official client |
| --- | --- |
| Issue 10's settings: no source maps, version left at 0.1.17 | 181. The 6 above 175 are the production icons, which this run already put in |
| Source maps on as T3 does, version still 0.1.17 (an earlier run, not kept) | 756 |
| T3's release workflow as its source tells | 807. Only `main` and `ownerWindow` differ in content, by 222 bytes. The other 306 scripts, both HTML files and the manifest only refer to changed file names |
| The same plus three telemetry values read from the official bundle | 1,117, and `.vite/manifest.json` equal as JSON |

What T3's release does that a plain `vp build` of the tag does not:

| Step in T3's release | Effect if left out | Lab client |
| --- | --- | --- |
| `update-release-package-versions.ts 0.1.18` | The tag still says 0.1.17. The client reports 0.1.17, and T3 compares it with the server's version to show a mismatch | done |
| Source maps on, then `.map` files dropped | 930 files lack their last comment line, and scripts get other names | done |
| `apply-web-brand-assets.ts production` | The development (blueprint) icons | done |
| Clerk key, JWT template, OAuth client ID, relay URL | T3 Connect is off | on, from the `.env.example` of the source. The official bundle has the same four values |
| `T3CODE_RELAY_CLIENT_OTLP_TRACES_*`: URL, dataset, ingest token | No traces of T3 Connect calls to T3's own account | **left out**. The token is not in the source and T3 masks it in its logs |
| `GITHUB_REPOSITORY` | Nothing visible, the default is the same repository | done |
| Hidden files skipped by the artifact upload | Two `.well-known` files of T3's hosted domain | dropped |

Not set by T3 either: hosted app channel, release channel, fixed server URL. No unexplained difference
is left. This is no release blocker. The builds of issues 10 and 11 were 0.1.17 by name and had
development icons. Their tests ran from source, not from those builds.

The Lab client against the stock build with the same settings: 1,008 files identical. Apart from file
names inside the scripts only `ChatView` differs (+13,088 bytes). `third-party-licenses.json` is the
official one. No hashed file name exists in both the Lab and the official client with other content,
which matters because browsers keep those files for a year by name.

## Checks on the packaged tree

Types passed (3,027 files). Module tests: 91 with the send module and both together, 28 of the
context module, all passed. One run, after the tests were put back into the tree of build two.

## Time and memory

`before` and `peak` are the memory of the whole Boxa that the kernel cannot drop. Full list in
`results/summary.txt`.

| Step | Seconds | Peak MiB |
| --- | --- | --- |
| Download and install, one / two / stock | 100 / 83 / 79 | 2056 / 2047 / 2093 |
| Build, one / two | 52 / 42 | 4456 / 4526 |
| Build with the tests in place | 41 | 4414 |
| Pack | 10 | 324 |
| Stock builds, three | 37 to 42 | 3634 to 4413 |
| Types | 12 | 1695 |
| Module tests, send / context | 115 / 40 | 2831 / 2116 |

**Builder.** The build itself takes about 4.3 GiB on two CPUs. Estimate: 8 GB of memory and 15 GB of
free disk for one build with tests. Source with dependencies is 5.6 GB, caches 1.2 GB. T3's own lint of
`ChatView.tsx` needs up to 8.1 GiB (issue 11) and was not run here, so a builder that lints
needs 12 to 16 GB. T3 itself builds on 32 CPUs. Linux x64 only was tested.

## Gaps in reproducibility

- Same machine, kernel and CPU for all builds. The match with T3's CI output is the only evidence from
  another machine.
- A rebuild needs GitHub, nodejs.org, npm and Debian to still serve these versions. Nothing is mirrored.
- Debian packages and pnpm are fixed by version or day, not by an enforced digest.
- The archive digest depends on the zlib version. `clientDigest` does not.
- `steps.sh` is part of `release.json`, so editing it changes the archive but not `clientDigest`.

## Redistribution

In the package: T3's MIT `LICENSE`, `NOTICE.md`, and T3's own `client/third-party-licenses.json` with
511 entries, 369 of them for the web client. Open, for the owner before anything is published:

1. **T3's `TRADEMARK.md`** says a published custom build must replace the T3 Code name, logos and icons
   and say clearly that it is unofficial. This package keeps the name and the production icons so that
   it looks like today's Lab. That is fine for a local experiment and a blocker for publishing.
2. **Apple device models.** T3's `sources.json` says of the five `.glb` files: "No open-source or
   redistribution license has been established."
3. **LGPL 3.0** for `heic-to`: the notice is included. Whether it is enough for a bundled script, and
   the logos of other products in the client, were not reviewed.
4. T3's list names the proprietary `@cursor/sdk` for the web client. The bundle has no text of it
   outside that list, but the search was only for its name.
5. **T3 Connect** uses T3's public client identifiers and relay. Whether an unofficial distributed
   client may use them is a question for T3.
