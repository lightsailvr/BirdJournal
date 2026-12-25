# packs/

Built species packs, as `scripts/build-pack.sh` writes them from `packbuilder/packs/<id>/` (see
`packbuilder/README.md`). Each pack is a folder:

| File | What |
| --- | --- |
| `pack.sqlite` | `pack` (id, name, region, version, schema_version, built_at, license_text), `species` (id, scientific_name, common_name, birdnet_label, inat_taxon_id, wikipedia_url, summary, field_marks, size, habitat, description_source, sort_order), `photo` (id, species_id, rank, file_lens, file_phone, observer, observer_login, license, credit_line, short_credit, source_url, photo_url, inat_photo_id, tags, score), `lookalike` (species_id, other_species_id, one_line_difference; empty in v1, nothing on the lens shows it), since schema 3 `sound` (id, species_id, rank, kind, file, duration_ms, recordist, license, credit_line, short_credit, source_url, quality), and since schema 4 (issue #54) `set_definition` (one row: the pack's `set.json`, the same JSON the index carries) and `stats`, `fact`, `lore`, `pack_art`, `threatened`, `family`, empty until the tickets that fill them (an empty table means "not available yet"). |
| `sounds/<xc-nr or inat-id>.m4a` | Schema 3 (issue #41): an 8 s reference clip of the species' song, call, or (iNaturalist, untyped) sound; AAC-LC, mono, 48 kHz, 64 kbps, about 65 KB. |
| `lens/<inat photo id>.jpg` | 552 × 368 px crop around the bird, the full width of the species card (DECISIONS.md: a bundled image lays out at pixel size on the 600 px canvas). |
| `phone/<inat photo id>.jpg` | Looser crop, at most 1200 px on the long side, for the phone. |
| `LICENSE` | Every photo's credit in iNaturalist's attribution form with the observation and original photo links, then every clip's recordist, catalogue number, recording page and license under "Sound credits", then every species' Wikipedia article revision under "Text credits" (CC BY-SA 4.0). |
| `report.json` | Per-species counts, rejected candidates by reason, chosen photo ids, the description source, and the chosen and rejected sounds, and `gaps` (`photos`: species with fewer than three; `descriptions`: species without text; `sounds`: species without a clip). |

Descriptions (`summary`, `field_marks`, `size`, `habitat`) are cut from each species' English Wikipedia article by
rule (`packbuilder/src/packbuilder/descriptions.py`) or written by hand in the pack's `overrides.json`;
`description_source` is the permanent link to the article revision the text came from, NULL for hand-written text.
Schema version 5 (`SpeciesPack.schemaVersion` in the Swift `Pack` module, which still opens schema 2 without sounds,
schema 3 without a set and schema 4 without patches). `manifest.json` and the published `index.json` carry each pack's `schema_version` /
`schemaVersion`, so a build that cannot open a newer schema lists the pack as needing a newer app instead of
downloading it. Since #54 each index entry also carries the pack's `set` (from `packbuilder/packs/<id>/set.json`), so
the phone knows every set before downloading its pack.

## Where the built packs come from

Built packs are **not committed**: the North America pack is 300 species and about 240 MB. `manifest.json`
pins each pack to a zip on this repository's GitHub Releases (name, release tag, asset name, SHA-256, byte count, and
whether the app bundles it), and `scripts/download-pack.sh` fetches, verifies and unpacks the bundled ones into
`packs/<id>/` (the Xcode Cloud post-clone hook runs it after the models). The other packs are what the phone downloads
(issue #13): `scripts/publish-pack-index.sh` lists every pack of the manifest as `index.json` on the rolling `packs`
release, and the app's `PackLibrary` fetches that index, downloads a zip, checks its SHA-256 and unpacks it under
Application Support/Packs. The repository is public, so no credentials are needed (a logged-in `gh` CLI or a `GITHUB_TOKEN` is used when
present); the script keeps the zips under `build/pack-downloads/`: everything under `packs/` ships in the app's resource bundle, so nothing but the bundled packs may live here. A run without a pack id removes every other folder under `packs/` (#220: the Los Angeles folder left from when the app bundled it), and `scripts/download-pack.sh <id>` for a pack the app doesn't bundle unpacks it under `build/packs/<id>/`. Everything under `packs/` except this file and `manifest.json` is gitignored.

`north-america` is the pack bundled in the app (since #220; Los Angeles, `us-ca-la`, was until then and is now a download like the other regional packs): the `Pack` package target's `Sources/Pack/Packs` folder is a symlink to
this directory and is declared as a package resource, so the pack ships in the package's resource bundle and
`SpeciesPack.bundled()` reads it offline. The `PackTests` bundle reads it too, so run the download before the tests.

Local Xcode builds and `scripts/build-and-test.sh` run `scripts/check-bundled-packs.py` before building. It fails
when a bundled pack's `.unpacked-sha256` differs from the manifest, its SQLite is missing, or the database's id/version
does not match the pin, or when a folder under `packs/` is not a bundled pack's, and names `scripts/download-pack.sh` as
the repair. It reads only local files and never
downloads during a build. Run `python3 -m unittest discover -s scripts/tests -v` to exercise the guard with temporary packs.

On the phone, a downloaded copy replaces the bundled pack only when its installed version is newer. Copies at or
below the bundled version are removed during the launch scan; other regional downloads stay installed.

## Publishing a new build

1. `scripts/build-pack.sh <id>` writes the pack (`packs/<id>/` for the bundled pack, `build/packs/<id>/` for a
   downloadable one) and `build/packs/<id>.zip` (reproducible from the committed `pack.json`, `overrides.json`,
   `set.json`, `wikipedia.lock.json` and `sounds.lock.json` plus the builder's cache: iNaturalist metadata pinned to
   `inat_created_before`, Wikipedia pages cached by title and their revisions pinned in the lock, the chosen
   recordings pinned in the sounds lock). The sounds stage needs `XENO_CANTO_API_KEY` and ffmpeg; see
   `packbuilder/README.md` for how it keeps to xeno-canto's request limits.
2. Bump `version` in `packbuilder/packs/<id>/pack.json` when the contents change for users, and rebuild. The app
   offers a newer version of an installed pack, and of the bundled pack (issue #33), as an update.
3. `scripts/pin-pack.sh <id>` writes the name, the tag (`pack-<id>-v<version>`), asset name, SHA-256 and byte count,
   plus the species, photo and sound counts, the schema and the region read from the pack's `pack.sqlite` (what the phone's Bird packs
   screen shows before a download, issue #28), into `manifest.json` (a new pack is a download; `--bundled` marks the
   one the app ships, and `--download` clears the flag of one it stops shipping).
4. `gh release create pack-<id>-v<version> build/packs/<id>.zip --title "..." --notes "..."`, then
   `scripts/publish-pack-index.sh` to replace `index.json` on the `packs` release, and commit the manifest.
5. `scripts/publish-pack-thumbnails.sh <id>` uploads the patch and pack-art thumbnails (`packbuilder thumbnails`, 320 px PNGs and JPEGs)
   to the art CDN's bucket under `packs/<id>/patch/<species id>.png` and `packs/<id>/<species id>.jpg` (issues #62 and #136),
   so a friend's phone shows the patch or pack art of any find without the pack. Needs the deployed stack (its `ArtBucket` output) and the `lsvr-admin` profile.
