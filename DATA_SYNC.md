# Holodori DeckSim data synchronization

`HolodoriDecks` keeps game data as committed static JSON so the GitHub Pages app has no runtime backend dependency. Upstream updates are therefore normalized, validated, and reviewed through a generated pull request.

## Source alignment

Core data, boards, memory bonuses, score rules and KO/EN/JA translations come from one immutable commit of `holodori-net/android-database`. Resolve the latest published stable `master-<64-hex-version>` tag to its commit, including annotated tags. Reject drafts, prereleases, unfinished or missing assets and any mismatch between tag and manifest. Never follow a moving `target_commitish`. The original publisher requires a completed matching report, including output counts, SQLite size and SHA-256, and a pinned `holodori-net/android-protos` contract.

### Signed mirror

The [upstream S3 mirror](https://github.com/holodori-net/platform/blob/033b2cd997d8276487bf7d78a1a44c6feb11a1df/docs/architecture.md#L367-L375) inherited the retired publisher's December 10 report. Only that exact file, identified by its SHA-256 in `master_mirror.py`, can select the separate `signed-mirror-sqlite-v1` protocol on a version mismatch. Never patch the report or take a contract revision from it.

1. Require GitHub verification of the release commit, the version-specific publish message and the known bot ID for the commit author, release author and SQLite uploader.
2. Resolve the app version and code tag in `android-protos`. Match the app and descriptor SHA-256 against its pinned report and the database.
3. Download the release SQLite, check its uploaded byte count and SHA-256, open read-only, and check integrity, foreign keys, schema and master version. Check the pinned archive's manifest and legacy report against the raw commit.
4. Compare every declared JSON file against the corresponding SQLite rows, including language partitions, protobuf defaults and duplicate multiplicities. Verify all path sets and row counts. The normalizer consumes the verified bytes with the usual field, enum, primary key and foreign key checks.
5. Store the exact release and asset IDs, digests, publisher, commit, contract and verification method in `data/upstream.json`. Pinned rebuilds verify those bytes and input hashes without resolving latest. They require the pinned content to remain downloadable. A changed publication for an already retained SHA requires investigation.

An unrecognized mismatch remains on hold. The matching-report path resumes automatically when upstream restores it. Never add a new report fingerprint or publisher ID solely to clear a hold. Verify the upstream publishing process first.

Chart hashes and normal-note counts are no longer master fields. Every unpinned sync fetches the current game catalogue with `HolodoriDB/holodori-asset-tools`, checks each encrypted resource's catalogue MD5 and size, decrypts its SUS, and verifies music ID, combo count and per-category counts. The official US, JP and AS services expose the same Android catalogue (all 844 hashes matched at revision 93); a transport failure tries the next official region. Corrupt catalogues and asset verification failures remain fatal. No stale catalogue substitutes for a fresh response. `data/generated/chart-assets.json` records the master commit, catalogue revision, asset hash and decrypted SHA-256. This also detects asset-only updates when the master commit is unchanged. Failure to verify an asset prevents publication.

The asset tool, `holodori-scores` parser and Sonolus converter are pinned to Git commits. Unchanged compatible Runtime Exact entries retain their existing fixed corpus. New or changed assets produce local timelines only if every note category, note order, all five SP slots and fever window pass validation. Unsupported timelines are recorded and remain in Master fallback; hash checks are never bypassed.

### Content changes versus catalogue observations

After every chart has passed the existing resource and SUS checks, the sync compares the complete new `chart-assets.json` payload with the committed payload, excluding **only** its top-level `catalogRevision`. A revision-only difference is ignored only when every other field is equal and no local timeline needs to be created or repaired. The committed file and its revision then remain the provenance of the last published content snapshot. No normalization, i18n timestamp refresh, sync-state rewrite or generated PR follows this observation alone.

Master/source commits, master version, schema/tool versions, chart membership, asset IDs, MD5, decrypted SHA-256, note counts and timeline availability remain change triggers. Changed SUS bytes, including note timing, SP or Fever changes with the same combo count, still update hashes and rebuild supported timelines. New/removed or unknown payload fields are not ignored. Independent master/locale/input-hash changes, missing generated files and explicit `--force` retain their existing rebuild behavior.

Every successful live check logs the latest verified revision, previous verified revision, committed revision and decision (`metadata-only`, `unchanged` or `content-changed`). It also writes `.local/chart-assets/catalog-observation.json`; publishing Actions runs cache only this small observation and include it in the job summary. Revision rollback is rejected against the greater of the committed revision and the restored verified high-water mark, even after a revision-only run. Cache eviction/miss falls back to the committed revision; the cache never supplies catalogue contents, skips verification or changes content equality. Dry runs do not save this cache. Failed asset verification does not advance the observation.

For example, an unchanged chart set at r103 followed by r105 and r108 now reports `changed=false` twice while retaining the published r103 snapshot and recording r108 as the latest observation. A real chart or master change publishes the current verified revision with the changed content through all existing structural, anomaly, full-validation and exact-PR-head gates. The existing Pages deployment check still repairs missed deployments and avoids duplicate active deployments and retries failed smoke/release stages even when current `main` is already served.

A reproducible `holodori-sync --force --pinned` rebuild uses committed asset provenance and the pinned master; it does not query the live catalogue. Use Python 3.12 for live asset synchronization:

```bash
python -m pip install -e '.[test,sync]'
python -m pip install --no-deps 'git+https://github.com/HolodoriDB/holodori-scores@292549eaf4ac7b82bd239fcacb719bae6dfa7ad9'
holodori-sync
```

### GitHub-hosted execution

The collection job runs on GitHub's standard `macos-15-intel` runner. The [2026-09-30 network comparison](https://github.com/seraveist/HolodoriDecks/actions/runs/36667631871) verified all three official catalogues (revision 94, 845 SUS resources) and a chart download on hosted macOS. Standard Ubuntu, Ubuntu ARM and Windows runners returned HTTP 403 for the same requests. The rejection is environment-dependent; it does not require moving automation outside GitHub Actions.

Ubuntu preflight verifies the release before queuing the collector. It passes the immutable upstream SHA and a SHA-256 of the complete publication receipt. The collector rechecks the exact release and fails on any drift, including movement of a tag or replacement of an asset. A deferred plan requires a coherent retained snapshot. The summary and `master-publication` artifact include the status and reason. The separate `report_hold` job fails the workflow while current main can still reconcile Pages. No collector or candidate is started on a hold. The existing validation, anomaly, PR and merge checks apply to both publishers.

Changes to scoring support or the chart parser on main immediately request a fresh sync. The collector validates the installed chart parser fixtures on the macOS runner. An unsupported snapshot reports every affected card and skill before publication. Production smoke checks the content hashes and card/music IDs actually served by the public manifest.

A previously rejected chart can qualify for Local Exact when removing every visual-guide token preserves all scoring notes, skill markers and fever timing, or when a shared endpoint has one matching flick marker and the repaired stream passes every Master category count and timing check. Damage notes and unverified SP layouts remain in Master fallback.

For a short count on a 24-lane SUS grid, `double-grid-v1` accepts only even coordinates and widths that map exactly to the converter's 12 lanes. A second parse swaps the left and right halves while retaining the original widths. Every single in the scaled parse must be present in those two halves with identical type, critical status, multiplicity and time. Hold events, bar lengths, SP slot times and Fever must agree. All original header, visual-guide and timeline checks still apply. Store the original digest and recovered count in `parserAdapter`. Any remaining parser rejection emits a workflow warning with the affected chart IDs.

## Generated data flow

```text
android-database snapshot + current verified game chart assets
        ↓
holodori-sync (descriptor adapter + chart verification)
        ↓
chart-assets.json / supported charts/*.json
        ↓
cards.json / characters.json / music.json
master_refs.json / manifest.json
        ↓
build-i18n.mjs
        ↓
i18n/ko.json / en.json / ja.json
        ↓
build-chart-index.mjs
        ↓
chart-index.json / live-score-rules.json
        ↓
validate-generated-data.py
+ pytest
+ chart scoring regression
+ JavaScript syntax checks
        ↓
Validate Static App (workflow_call on the exact generated commit)
        ↓
automation/master-data-sync branch
        ↓
automated review PR (when repository permission allows)
        ↓
automatic merge for validated, non-anomalous updates
        ↓
GitHub Pages deployment
```

Validated, non-anomalous updates are automatically merged. The validation workflow is called directly with the generated commit SHA, so bot-created PR workflow approval is not required for this path. GitHub may still show a separate approval-required PR run for GITHUB_TOKEN-created PRs; this is not the validation dependency. Removing that platform-generated approval prompt requires separately configured GitHub App credentials, not skipped validation or broader GITHUB_TOKEN permissions. The shared `scripts/sync-pr.py` checks the validated PR head and its original main parent again before merging. If main advanced, the candidate must be regenerated and validated; the merge is rejected even if that candidate passed CI earlier. Anomalous updates remain open for manual review.

After a Master merge, the workflow reconciles Pages with current `main` and dispatches portrait collection independently if the candidate has missing images. Lightweight and full no-change runs also check the actual live revision and request Pages when the revision differs and no deployment for `main` is active.

## Workflow

`.github/workflows/sync-master-data.yml` schedules full Master and official catalogue checks at **00:15 and 12:15 KST**. It additionally validates the latest release every two hours at **:37** and runs full validation when its resolved Master SHA changes. Manual invocation runs the full sync path.

Manual inputs:

- `force`: rebuild the currently resolved snapshot even if source references are unchanged.
- `dry_run`: normalize the selected ref and, when there is a generated diff, run the full reusable validation (including source and public browser checks). The exact candidate is transferred as a short-lived Git bundle artifact, not pushed to a branch. No PR, merge, or deployment is performed.
- `auto_merge` (default `true`): call full validation, merge a safe update, and ensure Pages deployment. Set `false` to leave a generated PR for manual handling.

Dry runs check out the selected workflow ref so a fix branch can be tested before merge. Publishing runs always generate updates from current `main`.

The automation branch is fixed as:

```text
automation/master-data-sync
```

If a sync PR is already open, the branch is regenerated from the current `main` and the existing PR is refreshed instead of opening duplicates.

### Repository permission for automatic PR creation

GitHub has a repository-level switch separate from workflow YAML permissions. For fully automatic PR creation, enable:

**Settings → Actions → General → Workflow permissions → Allow GitHub Actions to create and approve pull requests**

The workflow requests repository-scoped `contents: write`, `pull-requests: write`, `statuses: write`, and `actions: write` permissions. Reusable validation reads candidate contents and successful proofs; only its final gate writes the candidate's validation status. It does not publish or merge PRs. Missing proof or API access falls back to the actual checks. See [CI execution and reuse](LOCAL_TEST.md#13-ci-실행과-무거운-검사-재사용) for the input rules and full-validation option.

If this repository switch is disabled, PR creation fails. The generated branch remains available, but automatic merge and publication do not proceed. Enable the switch and rerun synchronization to resume the normal path.

## Core normalization

The Python package under `src/holodori_decksim/` rebuilds the same app-facing schema used by the score engine:

- cards and playable characters
- music metadata
- card level growth and limit-break metadata
- potential/awakening metadata
- leader skills and conditions
- active/passive/special skill levels
- skill triggers and effect groups

The sync source file list is intentionally explicit in `sources.py` so an upstream schema dependency is visible in review.

## Safety validation

`scripts/validate-generated-data.py` rejects or flags dangerous output before a PR is created.

Validation includes:

- non-empty and unique card/character/music IDs
- manifest count consistency
- valid 40-character source/locale commit SHAs
- valid 64-character master revision
- KO/EN/JA locale set and version alignment
- card → character reference integrity
- active/passive/special skill level references
- leader-count consistency and Raden leader regression
- required master reference groups
- catastrophic card/character/music count drops compared with the previous manifest
- chart-index and score-rule source commit consistency
- exact SUS metadata music/difficulty/hash/note-count consistency
- locale pack commit alignment and minimum pack size

Missing local card artwork is reported but does not fail the sync because the web UI can fall back while artwork is prepared separately.

## Exact chart metadata

Files under `data/generated/charts/` are preserved across master synchronization. `build-chart-index.mjs` only enables an exact chart file when it still matches the current Master:

- `musicId`
- difficulty
- `chartHash` when present
- full-combo note count
- exact note array length

If any of these no longer match after an upstream chart revision, the file remains in the repository for provenance but its `metadataPath` is removed from the generated chart index. The stale file therefore cannot silently affect live-score or SP-order calculations.

The top-level chart index records both enabled exact metadata count and stale metadata count.

## Local commands

Install the sync tool and tests:

```bash
python -m pip install -e '.[test]'
```

Resolve and rebuild only when upstream references changed:

```bash
holodori-sync
```

Force the current aligned snapshot to be normalized:

```bash
holodori-sync --force
```

Then rebuild derived data and validate:

```bash
node scripts/build-i18n.mjs
node scripts/build-chart-index.mjs
python scripts/validate-generated-data.py
python -m pytest -q
node scripts/test-chart-scoring.mjs
```

## State files

A successful synchronization writes deterministic provenance files:

- `data/upstream.json`: resolved core/locale snapshot and SHA-256 hashes of normalization inputs. New live synchronizations also record the release tag, commit and SQLite digest/size under `publication`; `ref` records that release tag. Historical snapshots without this receipt remain reproducible.
- `data/sync_state.json`: master revision, locale commits, change triggers, and normalized record counts.

No run timestamp is stored in these files, so forcing an unchanged snapshot does not manufacture a content diff.

## Member board foundation

The Master inputs now include the explicit `BOARD_FILES` list from
`src/holodori_decksim/board_data.py`. Normalizer 3 emits `boards.json` and
`memory-bonuses.json`, with member board, card Connect and music singer references
preserved in the existing core datasets. Missing member board mappings remain
unavailable rather than being synthesized. Board dependencies, variants,
coordinates, effects, conditions, Connect levels and ranges are validated before
core files are replaced. Full board rules and limitations are in `BOARD_UI.md`.

`build-i18n.mjs` also runs `build-board-i18n.mjs`, producing the three separate
board locale packs with required-LangId checks, source versions and input hashes.
Public asset compilation includes these lazy data resources in its immutable map.

For controlled reconstruction, `holodori-sync --pinned --force` reads the committed
core and locale SHAs from `data/upstream.json` and checks their Master revisions.
Pinned reproduction does not query mutable releases; normal scheduled synchronization verifies the latest completed release.
The auto-merge safety gate now compares board semantics and memory rows, not only
record counts. First introduction, existing semantic changes/deletions and unknown
effect types need manual review. New memory counts may auto-merge when every existing row is unchanged and each new count continues the verified per-count rate. Rate changes and gaps require review. Saved boards and memory now feed unit scores,
song expectation/maximum scores, candidate search and order optimization through
the compiled profile described in `BOARD_UI.md`.

## Member face icons

The portrait workflow also runs `scripts/sync-character-assets.py` twice daily
(11:23 and 23:23 KST). It maps each board-enabled character's Master `asset_id`
to the exact `img_chr_icon_normal_{asset_id}` Octo bundle. Source byte size and
MD5, texture identity and 256×256 dimensions are checked before an atomic,
lossless WebP write to `assets/characters/{character_id}.webp`. Source/output
hashes are recorded in `assets/character-portrait-sync.json`.

Valid existing icons are preserved, missing or corrupt icons are retried, and
an unavailable icon does not prevent another verified icon from being published.
Card and member imports each undergo report/path/deletion checks before automatic
merge. Master-data publication remains independent of the portrait workflow.
The Pages artifact includes the member icons; the board roster falls back to the
member's initial if an icon cannot be loaded.


## Publication contract and recovery (v1.3.2)

Ubuntu preflight checks manifest/report schema, completion, master version, app code, languages, unique file paths and row totals. Collection verifies the pinned descriptor digest and app code, JSON scalar/container types, declared composite keys, and consumed foreign keys against their direct target tables. Protobuf default numeric zero and legitimate optional empty references remain valid. Target tables are fetched concurrently; unrelated reference graphs are not recursively crawled.

`LiveSkillEffectTarget` is included in `master_refs.targets`. Production scoring and support audits use these definitions through `js/skill-target.js`; ID parsing remains only for archived snapshots without this table. Scoring support audits cover selectable 4/5-star cards. All source cards remain available for data/board relationships.

Only the final common CI gate records `validate=success` on a generated candidate SHA. Both Master and image publication depend on that reusable workflow. The merge helper verifies the PR head and current main parent but never manufactures a validation result.

`ensure-pages-deployment.py` checks the live SHA and Pages/release runs. Failed post-deploy smoke or release jobs are rerun without rebuilding healthy site bytes. A missing release trigger gets a five-minute delivery grace period, then the successful smoke job is rerun to retrigger the existing release workflow. A successful release check may retain an existing version tag; it does not move old tags.

`check-chart-integrity.yml` runs manually and on parser/input-contract PR changes. It calls the production collector in diagnostic mode, reparses every committed chart and uploads only its report. Generated data and catalogue observation state are not changed. Source failures, retained Runtime Exact fallback, normal Master fallback and local Exact regressions are reported separately. Earlier PR93 parser research remains a standalone historical tool.

## Upstream publication repair and handoff (v1.3.3)

The 2026-12-15 upstream commit `2c9db3f475f92db07b9d2279b865679e2c17ac11` changed the manifest/data to Master `c5d099...` (556,294 rows), but retained the report for `f3183e...` (553,029 rows). The release asset's digest/size also differs from that report. This is a committed publication mismatch, not a transient download race. The consumer retains approved commit `940f977...`; it must not rewrite or ignore the upstream report to accept the new cards.

The upstream `android-database/.github/workflows/update.yml` delegates generation and publication to the private `holodori-net/fetch-database` action. The current project connection can read `android-database` but cannot push to it or read that private tool. The producer repair below is therefore a maintainer handoff, not a change already deployed to that repository.

1. Build into a clean staging directory from one captured Master revision and one pinned descriptor. If the remote revision changes while fetching, retry the entire snapshot. Do not reuse an old `report.json`.
2. Generate all table/language JSON and `master.sqlite` before writing the report. Derive actual per-file row counts, aggregate counts, SQLite byte size and SHA-256 from those completed files; record the tool and contract commit SHAs actually used.
3. Before any push, require manifest/report version, app code, languages and counts to agree. Parse every listed JSON, check keys/references against the descriptor, verify the SQLite integrity and aggregate rows, and hash the exact SQLite bytes. Any failure must leave public refs/releases unchanged.
4. Commit JSON, manifest and report together. Bind the data tag to that exact commit; prepare a draft release, upload the verified SQLite, and compare GitHub's uploaded digest/size with the report before making the release public. Set `published=true` and notify consumers only after this final check. Publication in Git and release assets is not a single atomic operation, so consumers still validate both.
5. After fixing the private publisher, run its existing `workflow_dispatch` with `force=true` and explicit source/contract refs. A version-only edit to the old report or a force run of the unchanged faulty publisher is not a repair. If correcting an already published tag is necessary, document that correction; an in-flight consumer rejects movement and the next preflight validates the corrected commit afresh.
6. Confirm the consumer's read-only check, then run Master sync with `dry_run=true`. Review the exact candidate CI and anomaly gate before the normal publishing run. `force` never bypasses publication or data validation.

Read-only consumer diagnosis (Python standard library only):

```bash
PYTHONPATH=src python -m holodori_decksim.master_publication
PYTHONPATH=src python -m holodori_decksim.master_publication --tag master-<version>
PYTHONPATH=src python scripts/plan-master-sync.py
```

The lightweight check compares GitHub's server-reported asset digest, not a locally downloaded SQLite. The app consumes JSON, so it does not download a roughly 100 MB unused database every two hours. Full SQLite byte verification belongs in the producer's staging/upload checks. The consumer independently validates every consumed JSON and its direct references during collection.

Recovery tests cover valid lightweight/annotated tags, draft/prerelease and partial uploads, duplicate/missing assets, report/version/hash/size mismatches, cyclic or moved tags, fixed-commit collector rechecks, diagnostic failure without runnable outputs, and offline pinned reconstruction.

## Deferred upstream publication (v1.3.4)

The source repeated the mismatch on 2026-12-16: `8e030539...` / 556,372 rows was published while the report remained `f3183ebf...` / 553,029 rows. The exception category is based on two valid but different revision hashes, not these particular IDs, dates or an error-message substring.

| Observation | Workflow result | Data and deployment behavior |
|---|---|---|
| Valid new release | ready | Collect the verified commit and run normal candidate CI/publication |
| Valid unchanged release | unchanged on lightweight checks | Skip collection; check current Pages/release state |
| Unrecognized report mismatch, coherent retained snapshot | deferred, failed workflow | Skip collection, candidate CI and merge. Check current Pages state. |
| Malformed revision, unsupported schema, asset hash/size/state failure, network error | failure | Preserve data and publish no runnable collector outputs |
| Revision mismatch but retained metadata/manifest is missing, malformed or inconsistent | failure | No fallback or deployment reconciliation through this run |

Every preflight resolves the upstream release afresh. Dry runs cannot deploy. The warning, summary and diagnostic artifact distinguish holds from unchanged releases.

The low-level report reader still rejects all version mismatches. Only the publication resolver can select the signed mirror verification path. Neither `--force` nor a manual dispatch skips verification.
