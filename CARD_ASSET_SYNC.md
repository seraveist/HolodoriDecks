# Holodori DeckSim card portrait synchronization

Card Master data and card portrait binaries are intentionally synchronized by separate pipelines.

- Master data is normalized from one version-aligned holodori-net/android-database commit.
- Portraits are required only for selectable rarity ★4/★5 cards.
- `assets/cards/{card.id}.webp` represents a **landscape card illustration**, not the square card icon.
- Missing portraits never block Master-data publication; the UI falls back to `assets/ui/card-placeholder.svg` until the portrait pipeline succeeds.

## Production flow

```text
Master-data PR merged to main
        ↓
main/data/generated/cards.json changes
        ↓
Sync Holodori card assets workflow
        ↓
audit assets/cards/{card.id}.webp for ★4/★5
        ↓
missing cards + legacy wrong-class snapshot portraits
        ↓
resolve current asciisyaez/yagoo-dori public card-art commit
        ↓
validate card-art-manifest.json + per-file SHA-256
        ↓
fetch /game/illustrations/{card.id}.webp
        ↓
normalize verified landscape illustration to WebP (max 768px, quality 90)
        ↓ snapshot lacks current card only
Octo catalog fallback
        ↓
assetId-based AssetBundle candidate search / decrypt / UnityPy extraction
        ↓
validate successful images + generated-data validation + staged path checks
        ↓
automation/card-asset-sync
        ↓
automated review PR
        ↓
automatic merge of verified images (remaining cards are retried)
        ↓
GitHub Pages deployment
```

The image workflow uses the standard macos-15-intel collector and automatically merges safe changes, including partial batches. PR descriptions and publication use the same scripts/sync-pr.py as Master sync. Before writing the success status or merging, it checks the validated HEAD and requires that main still equals the candidate parent. A card still pending publication or failing to download does not block verified images for other cards. Anomalous output changes remain open for manual review.

Master data is deployed independently after its own validation and merge. Portrait failures do not block card selection, calculation, or Master-data publication. Pages injects a new asset revision when imported portraits are deployed, allowing previously missing images to load on the next page load.

## Triggering

`.github/workflows/sync-card-assets.yml` runs:

- when `main` receives a changed `data/generated/cards.json`;
- when the asset-sync implementation itself is merged;
- twice per day at **11:23 and 23:23 KST** to retry upstream image publication;
- after a successful automated Master merge when its card or member images are missing;
- by manual `workflow_dispatch`.

A manual `dry_run` resolves portraits but does not push the automation branch or create a PR.

Dry runs use the selected workflow ref for testing fixes before merge; publishing runs always start from current `main`.

The manual `auto_merge` input defaults to `true`; set it to `false` to leave a generated PR open. After a successful image merge or a no-change audit, Pages is requested if the live revision differs from current `main` and no deployment for that SHA is active.

## Primary public card-art snapshot

The first source is the published card-art snapshot maintained by `asciisyaez/yagoo-dori`.

At each run the synchronizer resolves the repository's current `main` commit through the GitHub API, then pins every manifest and image request to that exact commit. It reads:

```text
data/generated/card-art-manifest.json
apps/web/public/game/illustrations/{card.id}.webp
```

The manifest also contains 300×300 `/game/cards/` icons. Those are intentionally **not** used as DeckSim portraits because the established DeckSim assets are landscape illustrations. Importing the square icon causes the browser's landscape crop to zoom into the character and produces inconsistent framing.

A public-snapshot illustration is accepted only when:

- the manifest contains the exact current Master `card.id`;
- its illustration path is exactly `/game/illustrations/{card.id}.webp`;
- the downloaded bytes are WebP;
- SHA-256 matches the manifest when supplied;
- decoded width/height match the manifest when supplied;
- the source is a usable landscape image;
- the normalized result remains landscape and fits the DeckSim 768px output bound.

The synchronizer also inspects `assets/card-portrait-sync.json`. An existing public-snapshot portrait is automatically repaired when its provenance shows the obsolete square `/game/cards/` icon class or a square output. This repair rule exists so a bad automated asset selection does not become permanent merely because the file now exists.

The current published snapshot contains the five 2026-08 additions and their landscape illustrations, so those cards do not require the game catalog request that currently returns HTTP 403 from GitHub-hosted runners.

The snapshot itself records the public page/image source used for each card; DeckSim copies those provenance fields into `assets/card-portrait-sync.json`.

## Octo fallback

If a current Master card is not yet present in the public snapshot, the pipeline falls back to the game Octo CDN through:

- tool repository: `HolodoriDB/holodori-asset-tools`
- pinned tool commit: `13f150fe9dfbd367be53e5ea1c0a4ceb258b74f2`

The tool is build-time only and is never shipped to the browser or Pages artifact.

The fallback searches the current Octo AssetBundle catalog using Master `asset_id`, downloads bundle dependencies, decrypts them, loads them through UnityPy and ranks `Sprite` / `Texture2D` objects. Image ranking prefers illustration/card/main/still/portrait semantics and penalizes icon/thumbnail resources.

If the Octo catalog itself is unavailable, the sync report records the fallback error and unresolved IDs instead of losing the earlier public-snapshot result.

Public manifest/API failures are also recorded per card, and missing cards can still use Octo. Public-source repair errors remain unresolved until that card is actually repaired. Each unresolved card is classified as `pending` or `error`; a public-manifest miss combined with the known Octo catalog 403 is pending, while hash/format errors remain errors. A reported pending card is unavailable through the checked sources, not proven unpublished in the game.

The CLI returns 0 for a resolved run, 2 for pending cards, and 1 for actual errors. The workflow processes verified imports before reporting actual source errors as a failed run. Errors therefore remain visible without discarding successful images. Optional Octo tooling installation failures also do not block the Pillow-based public snapshot path. Octo tooling is installed only when a local audit finds missing cards or member icons; repairs of existing public illustrations still run with Pillow. Scheduled retries validate downloaded outputs and the anomaly gate without repeating helper unit tests already covered by CI and implementation push/manual runs.

## Safety properties

- ★3 cards are excluded by policy.
- Original bootstrap portraits are not overwritten by routine sync.
- A public-snapshot portrait previously imported with the wrong square asset class may be explicitly repaired.
- Only cards currently present in `data/generated/cards.json` are targets.
- Verified partial image PRs are allowed; unresolved IDs must not overlap imported IDs.
- The staged WebP path set must exactly match the successful imports, including new files and repairs.
- `--require-complete` requires zero missing ★4/★5 portraits; routine partial synchronization records remaining cards for retry.
- Each accepted automated output is WebP and landscape.
- The normal generated-data validator runs after portrait import.
- Pages/runtime retains its placeholder fallback for unexpected missing files.

## Provenance

Automated imports create/update:

```text
assets/card-portrait-sync.json
```

Public-snapshot records include:

- Master `asset_id`;
- asset class (`card-illustration`);
- resolved source repository commit;
- source manifest/path/page/URL;
- source width/height and SHA-256;
- normalized output width/height and SHA-256;
- whether an existing wrong-class snapshot file was repaired.

Octo fallback records include its catalog revision, bundle/object names, Unity object/type, dimensions and output SHA-256.

The original bootstrap portrait set predates this automation and is not retroactively rewritten or re-downloaded.

## Local audit

No external asset dependency is required just to audit the repository:

```bash
python -m pip install -e '.[test]'
python scripts/sync-card-assets.py
```

To fail when any ★4/★5 portrait is missing:

```bash
python scripts/sync-card-assets.py --require-complete
```

## Local live synchronization

The primary GitHub-hosted source uses standard HTTP plus Pillow validation/normalization. Install the pinned Octo tool as well if fallback extraction may be required:

```bash
python -m pip install -e '.[test]'
python -m pip install \
  'git+https://github.com/HolodoriDB/holodori-asset-tools.git@13f150fe9dfbd367be53e5ea1c0a4ceb258b74f2'
```

Then run:

```bash
python scripts/sync-card-assets.py \
  --sync \
  --catalog-cache /tmp/holodori-octo-list.json \
  --provenance assets/card-portrait-sync.json \
  --report /tmp/card-asset-sync.json
```

## Failure handling

Master-data updates remain independent of portrait availability. If both the public snapshot and Octo fallback lack a new card, the site can publish its card data with the placeholder while the image workflow reports unresolved IDs and retries at the next scheduled run.
