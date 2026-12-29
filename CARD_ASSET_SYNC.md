# Holodori DeckSim card portrait synchronization

Master data and portraits use independent jobs in `sync.yml`. [V2 operation](ACTIONS.md) documents the read-only default and App activation.

- Master data is normalized from one version-aligned holodori-net/android-database commit.
- Portraits are required only for selectable rarity ★4/★5 cards.
- `assets/cards/{card.id}.webp` represents a **landscape card illustration**, not the square card icon.
- Missing portraits never block Master-data publication; the UI falls back to `assets/ui/card-placeholder.svg` until the portrait pipeline succeeds.

## Production flow

Ubuntu decodes retained images before choosing a runner. Missing or damaged pictures are looked up by exact card or member identity in the public holodori-net index. File SHA-256, WebP decoding and shape are checked before transfer. The next job verifies the manifest digest, each normalized hash and every target against the same base. The public lookup only supplies artwork. It cannot attest to an official bundle.

Ubuntu also tries the commit-pinned card illustration snapshot for remaining card IDs, including when the primary endpoint is unreachable. Member icons never use a card snapshot. Only remaining gaps trigger allocation of a macOS runner. The card snapshot and the official fallback keep their original validation, including the Octo bundle size and MD5 checks. A mismatched public hash aborts staging. Both dry and live runs validate an immutable Git bundle before any PR.

The reusable checks run before publication. Every PR must also pass the required `validate` job. The final aggregate reports collection errors even if a valid subset is available.

Master data is deployed independently after its own validation and merge. Portrait failures do not block card selection, calculation, or Master-data publication. Pages injects a new asset revision when imported portraits are deployed, allowing previously missing images to load on the next page load.

## Triggering

`.github/workflows/sync.yml` runs:

- when `main` receives a changed `data/generated/cards.json`;
- when the asset-sync implementation itself is merged;
- on the first scheduled run at least 12 hours after the last successful portrait check, or on the next run after a failed portrait job
- after a successful automated Master merge when its card or member images are missing;
- by manual `workflow_dispatch`.

A manual `dry_run` resolves portraits and validates the exact local candidate through common CI without pushing a branch, creating a PR, or writing a commit status.

Dry runs use the selected workflow ref for testing fixes before merge; publishing runs always start from current `main`.

Manual runs default to dry-run with auto-merge disabled. No-change runs never retry delivery.

## Secondary public card-art snapshot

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

Public snapshot images avoid unnecessary game-server requests. Hosted Ubuntu was denied by the official catalogue in the 2026-12-16 probe; macOS Intel verified all three regions and a chart payload.

The snapshot itself records the public page/image source used for each card; DeckSim copies those provenance fields into `assets/card-portrait-sync.json`.

## Octo fallback

If a current Master card is not yet present in the public snapshot, the pipeline falls back to the game Octo CDN through:

- tool repository: `HolodoriDB/holodori-asset-tools`
- pinned tool commit: `13f150fe9dfbd367be53e5ea1c0a4ceb258b74f2`

The tool is build-time only and is never shipped to the browser or Pages artifact.

The fallback searches the current Octo AssetBundle catalog using Master `asset_id`, downloads bundle dependencies, decrypts them, loads them through UnityPy and ranks `Sprite` / `Texture2D` objects. Image ranking prefers illustration/card/main/still/portrait semantics and penalizes icon/thumbnail resources.

If the Octo catalog itself is unavailable, the sync report records the fallback error and unresolved IDs instead of losing the earlier public-snapshot result.

Public manifest/API failures are also recorded per card, and missing cards can still use Octo. Public-source repair errors remain unresolved until that card is actually repaired. Each unresolved card is classified as `pending` or `error`; confirmed catalogue misses remain pending; transport failures (including HTTP 403), hash failures and format errors remain errors. A reported pending card is unavailable through the checked sources, not proven unpublished in the game.

The CLI returns 0 for a resolved run, 2 for pending cards, and 1 for actual errors. The workflow processes verified imports before reporting actual source errors as a failed run. Errors therefore remain visible without discarding successful images. Optional Octo tooling installation failures also do not block the Pillow-based public snapshot path. Octo tooling is installed only when a local audit finds missing cards or member icons; repairs of existing public illustrations still run with Pillow. Scheduled retries validate downloaded outputs and the anomaly gate without repeating helper unit tests already covered by common CI.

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
