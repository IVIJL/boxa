# Build this archive again

`release.json` lists the inputs: T3's release, commit and lockfile, Node, pnpm, the local patches in
the order they are applied, the build settings and the recipe, all with digests. The recipe and the
patches are in the Boxa repository, in `.scratch/t3-boxa-collaboration/proof/`.

In a Boxa with Inner Docker and the default Allowlist:

```sh
cd .scratch/t3-boxa-collaboration/proof/client-delivery
./build.sh one RESULTS      # clean build in a disposable container
./build.sh two RESULTS      # again in another container, directory, host name, time zone and locale
./build.sh compare RESULTS  # compares them and writes RESULTS/release with archive and trust.json
./build.sh clean RESULTS
```

`clientDigest` is the identity of the client. `manifest.json` lists every file. The digest of the
`.tar.gz` also depends on the zlib that compressed it, which was 1.2.13 and 1.3.1 for this release.
