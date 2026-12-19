# Draft releases and downloads

## What happens after a merge?

Every push to `main` runs **Prepare draft release**. Firmware contracts/native
UI acceptance/ESP-IDF build, Windows installer tests/build/self-test, gateway
tests/container checks must all pass before remote release
changes begin.

There is one **rolling draft** for main. Each successful merge refreshes its
assets, generated release notes and version tag to that tested commit. Until
publication, that draft and tag are mutable: identify test results by commit SHA,
not just the draft version. Failed component builds leave the previous candidate
unchanged. Release runs are serialized.

If several older drafts exist, the workflow keeps the highest stable-form draft
newer than the latest published version and removes superseded drafts only after
the replacement has uploaded successfully. Their old tags remain for reference.
Other tag families, such as `gateway-v…`, are left alone.

Publishing freezes the version and assets. The next main build creates the next
RC number for the next patch. For example, an unpublished v0.5.2-rc.1 keeps receiving merges until publication, then the next candidate is v0.5.2-rc.2.

## Review and promote a draft

1. Sign in with repository write access and open [Releases](https://github.com/lewiskingy/music-controller/releases). Drafts are visible to maintainers, not ordinary public download clients.
2. Select the active rolling draft. The Actions run summary links to it and identifies its commit. Wait for the release workflow to finish before promoting it. Check that it contains the assets below and review/edit generated release notes, including compatibility and required deployment order.
3. Test the firmware/gateway as appropriate. Download the draft's merged full-flash image or the workflow's firmware artifact for manual device testing, using the [firmware guide](../firmware/esp32/README.md). Full flashing can overwrite NVS; preserve/restore private settings. You can build the gateway from its tagged source.
4. Publish the tested RC with **Pre-release** selected. Prepare the stable version from the same commit using a stable version tag. Check the gateway digest matches the RC before publishing the stable draft as **Latest**.

Publication exposes the already built files; it does not rebuild them or deploy Atlas. The stable installer then discovers the manifest-bearing published release, and `/releases/latest/download/music-controller-setup.exe` points to its installer. No moving Git tag named `latest` is needed. Keep Atlas pinned to an exact published version.

The downloaded draft installer still discovers **published stable releases**, not the private draft it came from. Draft device testing therefore uses manual firmware assets; do not assume running that executable tests the new draft firmware. Pre-release downloads require installer opt-in. If you publish a draft as a prerelease, it is public but does not become Latest or appear in the stable picker.

## Release assets

| Asset | Use |
| --- | --- |
| `music-controller-setup.exe` | Normal Windows GUI install/update; downloads compatible published firmware |
| `music-controller-cli.exe` | Command-line install/update |
| `release-manifest.json` | Version, hardware profile, component flash offsets/sizes/hashes and matching gateway source tag |
| `waveshare-4.3-*.bin` | Individual bootloader, partition, OTA-data and application binaries; use manifest offsets, not `0x0` for the application |
| `music-controller-full-flash.bin` | Merged firmware for manual full installation/recovery at `0x0`; restore private NVS at `0x9000` afterward |
| `gateway-release.json` | Atlas v1 candidate with source commit, platform-specific digest, producer, attestation digest and readiness contract |
| `gateway-provenance.json` | GitHub attestation bundle for the gateway image |
| `music-controller-gateway-vX.Y.Z.tar.gz` | Gateway source; build on your network host, retain private `.env` and data volume |
| `LICENSE`, `NOTICE`, `THIRD_PARTY.md` | Project licence, attribution and dependency licensing boundaries; also included in source archives |
| `SHA256SUMS` | SHA-256 hashes of all attached payloads and the manifest |

Historical releases may contain browser prototype archives; new releases no longer produce them.
Use **Releases → version → Assets** for durable released downloads. Actions artifacts are useful for testing PRs/commits and can expire. The historical Atlas browser pin is an independent opt-in deployment. Verify its live use on Atlas before retiring it.

## Gateway images

For every push to protected main in lewiskingy/music-controller, the gateway workflow tests and builds one linux/amd64 image. A separate job pushes the smoke-tested image to GHCR and attests its digest. A clean runner verifies provenance, pulls by digest and repeats the health check before publishing a discovery record. Firmware, installer and draft preparation can fail independently. PR checks and manual gateway checks never publish.

The repository must permit Actions package writes, OIDC and GitHub artifact attestations. Configure read access to the package for consumers. Keep the build tags, candidate records and attestation bundles for rollback. No Atlas credentials are used. Source archives remain available. No changes to device provisioning, API, settings or firmware are required.

To consume a candidate, use a trusted checkout of this repository with ORAS 1.2+, a recent GitHub CLI, Docker and read-only registry access. Set COMMIT to the full reviewed main commit. Use a fresh directory for each record.

```bash
image=ghcr.io/lewiskingy/music-controller-gateway
record=$(oras resolve "$image:candidate-$COMMIT")
oras pull "$image@$record" -o candidate
ref=$(python scripts/gateway_candidate.py "$COMMIT" candidate)
docker pull --platform linux/amd64 "$ref"
```

The tag is for discovery only. Store the record digest, descriptor, bundle and verified image reference. Validate against local deployment policy and run deployed acceptance before promotion. The health check alone does not exercise Music Assistant. A published candidate does not update Atlas.

Draft and stable jobs read the same commit record, verify its provenance and checksum both JSON assets. They never rebuild the image. An absent candidate blocks a release for that commit. Inspect the main push run, rerun the failed gateway job and retry draft preparation. Do not substitute an image from another commit. Repeated publication attempts preserve the first record. Historical tags predating the workflow have no such record.

## Manual preparation, retries and safeguards

In **Actions → Prepare draft release → Run workflow**, select `main`.
Leave version blank to refresh the active draft (or start the next patch).
An unused explicit version such as `v0.6.0` starts that candidate instead;
older drafts are removed after successful preparation. Do not rename prepared
drafts manually: manifests and archive names contain the version.

Main may move only a tag belonging to an existing unpublished draft. Published
releases are never changed, and an older workflow retry cannot move a candidate
backward to an ancestor or divergent commit. If the draft was published while a
build was running, preparation fails safely; run main again for the next version.
Do not publish while the workflow is refreshing the candidate.

Manual stable tag pushes retain fixed-commit preparation and reject tag
collisions; they do not refresh or clean up main's rolling draft.

All component builds and local bundle verification finish before tag or asset
writes. Remote tag updates and asset uploads are separate GitHub operations, not
an atomic transaction. An upload/API failure can leave an incomplete draft;
rerun the failed workflow to repair it before publishing. Superseded drafts are
retained until upload and notes refresh succeed.

The workflow uses the repository `GITHUB_TOKEN`, with read access to select
private drafts and write access only in the final draft job. No personal token
or new secret is needed. Repository/organization rules must permit updating
unpublished candidate tags and writing draft releases.

Implementation: [release workflow](../.github/workflows/release-prototype.yml), [release helper](../scripts/prepare_release.py), [tests](../tests/release/test_prepare_release.py). Creating the tag and uploading assets happen in the same workflow, so tag-trigger recursion is not required.

## Pre-release candidate workflow (current policy)

Normal merges refresh a rolling draft tagged `vMAJOR.MINOR.PATCH-rc.N` rather than a stable draft. Publish it with **This is a pre-release** selected, not Latest. Further merges must create `-rc.(N+1)`; published candidates are never overwritten. Installers default to stable; the **Include Pre-release versions** checkbox persists opt-in to candidate firmware and installer self-updates. To promote, create and push the stable `vMAJOR.MINOR.PATCH` Git tag **pointing to the exact tested RC commit** (for example `git tag v0.5.14 v0.5.14-rc.2 && git push origin v0.5.14`). The tag-triggered release workflow checks out that commit and prepares a fresh stable draft. Review its assets, then publish without Pre-release and mark Latest. Do not use a manual dispatch on a moved `main` branch for promotion: that could silently build newer untested changes. Do not assume publishing a candidate as stable merely changes its tag. Existing historical `vX.Y.Z` drafts should not be published as the new candidate model; delete outdated drafts manually after verifying newer candidates.
