# packbuilder

Builds BirdJournal species packs (issue #8, spec "Pack builder"). One command from a clean checkout:

```sh
scripts/build-pack.sh                      # builds the bundled pack: packs/<id>/ and build/packs/<id>.zip
scripts/build-pack.sh us-ca-sd --limit 60  # a pack by id, to build/packs/; any `packbuilder build` flag passes through
```

Needs [uv](https://docs.astral.sh/uv/) (`brew install uv`); it creates the Python 3.12+ environment from
`pyproject.toml` and `uv.lock` on first run. The sounds step also needs ffmpeg (`brew install ffmpeg`), the BirdNET
models (`scripts/download-models.sh`) and a xeno-canto API key in `XENO_CANTO_API_KEY` (from
https://xeno-canto.org/account; keep it in your shell profile, never in the repo); `--no-sounds` skips the step.
The pack-art step paints on comfybox's FLUX.3 ComfyUI over the tailnet (`--comfy`, default `http://comfybox:8189`;
`art/README.md`) whatever `art.lock.json` lacks; `--no-art` skips it.
Tests: `cd packbuilder && uv run pytest` (they never see the key and make no request).

## What a build does

1. **Definition.** `packs/<id>/pack.json` names the pack, its iNaturalist place and bounding box, the date
   (`inat_created_before`) after which observations are ignored so a rebuild sees the same candidates, and the
   species (scientific name and common name as the BirdNET+ label file spells them, iNaturalist taxon id, Wikipedia
   URL; `tests/test_definition.py` checks every entry against the label file). `overrides.json` beside it forces
   photos in or out per species (an excluded photo drops the rest of its observation too) and replaces description fields by hand:
   `{"Sayornis nigricans": {"include": [id], "exclude": [id], "limit": 200, "trust_article": true, "description": {"field_marks": "...", "size": "...", "habitat": "...", "summary": "..."}}}`
   (`limit` widens that species' candidate shortlist; `trust_article` takes a Wikipedia article the binomial check
   would refuse, for a species BirdNET and Wikipedia name differently after a split).
   `"wider_places": [14]` (iNaturalist place ids) lets one species also take photos from beyond the pack's places,
   for a species the region has no usable open-licensed photo of (#58: a Western Screech Owl between Seattle and
   Portland borrows from Washington and Oregon). The region's candidates come first, then the wider places' newest;
   the photos are credited like any other, and `_wider_why` beside it says who decided.
   The Los Angeles list is the 150 most-observed species of LA County on iNaturalist plus ten heard more than seen
   (the file's `comment` says how it was made). A region made of several places (the counties around Orlando) lists
   them as `inat_place_ids` instead of `inat_place_id`; the photos come from their union.

   Three more keys say how the pack is built where the default would not do (all set for North America):
   `"photos_per_species": 3` keeps three photos a species where every other pack keeps five (`build --max-photos`
   overrides it for one build), and `"rarity_calibration": false` leaves the pack out of the rarity calibration
   ("Rarity calibration" below; both issue #215). `"photo_months": [5, 6, 7]` (issue #216) takes the photo
   candidates from those months, of any year, and `"photo_months_wider": [[4, 5, 6, 7, 8]]` names the window a bird
   is widened to, before any month, when those months can't give it enough suitable photos: see step 4 and
   "Photo windows" below. `"sound_countries"` is under step 3.
   `"inat_place_names"` only says what the place ids are (United States, Canada); nothing reads it.

   A new pack's list starts from `packbuilder draft` (`species_list.py`), which ranks research-grade observations of
   birds in the places, maps each taxon to its BirdNET+ label (reusing the committed packs' entries, then the label
   file's binomial, then its common name, which is logged as a rename to check), skips hybrids and `--exclude`d
   species, and prints the `species` array; the ranking is cached under `cache/api/` like the build's pages:

   ```sh
   uv run packbuilder draft --place 934 --place 839 --before 2026-09-27 --top 150 \
       --season 10,11 --season-top 120 --add "Strix varia" > species.json
   ```

   `--season` takes the most-observed species of those months too (a trip pack wants the wintering ducks and the
   migrants a yearly ranking buries); `--add` takes a species by hand (the ones heard far more than seen). A taxon the
   label file does not name is printed as unresolved for a person to map or drop. A continent-wide pack's list comes
   from `packbuilder draft-continental` instead ("Continental list" below).
2. **Describe.** Each species' English Wikipedia article (plain-text extract, cached under `cache/wikipedia/` by
   title so a rebuild is offline and gives the same text) is cut by rule into a `summary` (the lead's first sentences,
   60 words), `field_marks` (the Description section's plumage sentences, skipping measurements, 20 words: the lens
   details page's budget after name, size and habitat, credit and button), `size` (the first body length in cm,
   "13–15 cm") and `habitat` (the three habitat terms the article uses most, from a fixed vocabulary: "coast, rivers,
   water"). An article whose lead does not name the binomial (a redirect to a family page) is refused and logged; the
   override file fills such species. Every text records its article revision (`description_source`) and the LICENSE
   lists them under CC BY-SA 4.0 (`descriptions.py`). `packs/<id>/wikipedia.lock.json` (committed) records the
   revision each title was cut from: a build from a clean cache fetches the current articles, warns for every revision
   that moved since the lock, and re-pins the lock, so drift in the text is visible in the diff. `--no-descriptions`
   skips the step.
3. **Sounds** (issue #41, `sounds.py`). One **song** and one **call** per species, each an 8 s clip, from
   [xeno-canto](https://xeno-canto.org) (API v3, `xenocanto.py`): one search per species for its recordings in the
   pack's country (`country` in `pack.json`, default United States; a worldwide search only when the country has no
   usable song or call; a pack of several countries lists them as `sound_countries`, searched in order, each only when
   those before it have no usable song or call: North America's are the United States, then Canada, issue #215), ranked A/B grade first, then open licenses (CC0, CC BY, CC BY-SA) before NonCommercial
   (CC BY-NC, CC BY-NC-SA), then grade, MP3 over WAV, 5–60 s long, no background species, the country, the newest.
   No-derivatives recordings are refused (the clip is an adaptation), as are juveniles' calls, subsong and birds
   answering playback. A species xeno-canto leaves without any clip falls back to iNaturalist's research-grade
   observation sounds (`sounds_inat.py`; CC0, CC BY and CC BY-SA only; untyped, so its clip is the `sound` kind). Each recording tried is cut to
   its loudest 8 s, high-passed at 200 Hz, loudness-normalized, faded and encoded mono 48 kHz AAC at 64 kbps
   (`audio.py`, ffmpeg), then run through BirdNET+ V3.0 in the app's 3 s windows; it is kept only when the species
   is the top of the mean scores, else the next is tried (`--sound-tries`, default 3, per kind). `overrides.json`
   takes a `sounds` object per species: `{"song": "xc-123", "call": "xc-456", "exclude": ["xc-789"],
   "xeno_canto_name": "Genus species"}`. `packs/<id>/sounds.lock.json` (committed) records each chosen recording
   with its credit: a rebuild uses it without searching and downloads only the chosen files (none from a warm
   cache), and a locked recording that stops passing is replaced by a search, visible in the diff.

   **Keeping to xeno-canto's limits.** xeno-canto allows downloads but blocks a client that makes too many requests
   per second or per hour, and publishes no figure (third-party clients cite about 1,000 an hour). So every
   xeno-canto request, search or file download, goes one at a time through one pacer at least `--xc-interval`
   seconds apart (default 4, at most 900 an hour; under 2 is refused), and a lock on `cache/sounds/xeno-canto/` refuses
   a second build that tries to request beside a running one; only the first result page (up to 500
   recordings) is read; a run stops after `--xc-max-requests` (default 1500); the first 429, 503 or 403 stops the
   build at once with no retry; and every answer and file is cached under `cache/sounds/`, so a rerun resumes where
   the last stopped. The Los Angeles pack took 537 requests, about 3.4 per species; a rebuild from the cache and the lock takes none. The key is sent only as the API's
   `key` parameter, never cached or logged. iNaturalist sounds are paced at one request a second.
4. **Metadata.** Research-grade observations of each species in the region, with their photos, observers and
   licenses. Two sources describe the same iNaturalist data:
   - `--source api` (default): `api.inaturalist.org/v1/observations`, newest first up to `inat_created_before`
     (the most-faved observations are the oddities), asking only for observations with a photo under the photo
     license set, so the shortlist reaches as far back in time as those licenses need; cached under `cache/api/`
     (the file names carry the license set, so another set is another query) so a rebuild is offline. Photos
     deleted from iNaturalist since the pin drop out of the candidate set; `overrides.json` pins the rest.
     A definition with `photo_months` (North America: May to July, the maintainer's choice on issue #216) asks
     for the newest observations made in those months of any year (`month=5,6,7`): built in late November, the
     newest uploads were winter birds, dull warblers, a black farmyard duck for the Mallard, chickadees fed on a
     glove. The months are part of the cache file's name, and a definition without them asks what it always
     asked. A bird those months can't give enough suitable photos of is widened ("Photo windows" below), and a
     species with a photo pinned in `overrides.json` that those months don't give is asked about any month as
     well, since a pin may be of another season (the tracer's ten were pinned from November's photos, #215); a
     species whose pins the months all gave (a review's "use D", from the bird's own pool) keeps the months'
     candidates, so its unpinned slots are filled by the windows' rule.
   - `--source opendata --metadata-dir DIR`: the [iNaturalist Open Data](https://github.com/inaturalist/inaturalist-open-data)
     metadata dump (`observations.csv`, `photos.csv`, `observers.csv`, tens of gigabytes), scanned with DuckDB inside
     the pack's bounding box, in one scan for every species of the pack.
5. **Filter.** Keeps photos under the photo license set of research-grade observations that have an observer and an
   observation URL; everything else is counted in `report.json` (`candidates.py`, `licenses.py`). The set is
   configuration per asset kind in `licenses.py`: photos take `PHOTO_LICENSES`, CC0, CC BY and CC BY-SA (ADR-0001:
   no NonCommercial photo since the app takes tips; `--photo-licenses cc0,cc-by,cc-by-sa` overrides it for one
   build), and a crop of a CC BY-SA photo is shared under CC BY-SA. Sounds take `SOUND_LICENSE_TIERS`, the rules of step 3.
6. **Download.** The `large` (1024 px) rendition of the first `--limit` cleared candidates, at most two per observation
   (only one photo of an observation is chosen, and a burst of frames from one prolific observer would otherwise fill
   the shortlist), from the Open Data bucket into `cache/photos/`, `--workers` (default 8) at a time, and the
   `original` of the chosen ones.
7. **Detect.** A COCO SSD MobileNet v1 from the ONNX model zoo (Apache-2.0, pinned by SHA-256 in `detector.py`)
   finds the bird; originals smaller than the 552 × 368 lens crop, photos without a bird, with a bird under 2 % of the
   frame, or with a bird that, padded, cannot fill the lens crop's 368-pixel height in the original (about 263 pixels
   of bird), are dropped (`pipeline.py`).
8. **Score.** Each crop gets `0.45 × bird area + 0.35 × background darkness + 0.20 × sharpness`, all in 0…1
   (`scoring.py`): big birds on dark, sharp backgrounds read best on the additive lens display. Crops under 0.4
   sharpness are dropped before ranking. The score cannot tell a hand-held or dead bird from a perched one; that
   is what `overrides.json` is for (see the Los Angeles file for examples).
9. **Select.** Top five per species, or as many as the definition's `photos_per_species` says (at most one photo per
   observation), overrides first; fewer than three is a logged gap (`selection.py`).
10. **Pack art.** One painting per species in the set's edition theme, painted from its best-lit photo (below).
11. **Fact sheet and lore.** Each species' sourced facts, and lore written from them by a Claude model (below).
12. **Write.** `pack.sqlite` (tables `pack`, `species`, `photo`, `sound`, `lookalike`, and since schema 4 `set_definition` with the
   pinned `set.json`, the joined `stats`, `threatened` and `family` (see "Stats and type lines"), `pack_art` with each approved painting's file, source photo ids and workflow versions, `fact` with each species' fact sheet and `lore` with its approved lore and tagline (see "Fact sheet and lore")), `lens/<photo>.jpg` (552 × 368 px, tight card-width crop),
   `phone/<photo>.jpg` (looser crop, 1200 px max), `sounds/<id>.m4a`, `art/<species>.avif` (864 × 1152, 3:4), `LICENSE` with every photo, sound, art and text credit and link, `report.json`
   with counts, chosen ids, description sources, chosen and rejected sounds, each species' art review, the photo, description, sound, stats and art gaps and the art and lore not yet approved (`unreviewed.art`, `unreviewed.lore`), and optionally a zip (`writer.py`).

The Swift `Pack` module (`SpeciesPack`) reads the output; `SCHEMA_VERSION` in `writer.py` and
`SpeciesPack.schemaVersion` move together.

## Sets

A pack's species make a set the birder collects toward (issue #54). The `set` section of `pack.json` names the edition
(`name`, shown on cards that are not Legendary, and `theme`, what pack art is painted in) and the region boundary as
named parts, each one of `census_county` (the five-digit FIPS code; US Census Bureau TIGERweb, public domain),
`nps_park` (the NPS unit code; NPS Land Resources Division boundaries, public domain), `polygon` (a hand-drawn
GeoJSON file beside `pack.json`, for a region that is neither, such as the Coachella Valley in `us-ca-desert/regions/`)
or `natural_earth_countries` (a list of countries merged into one outline, by `ADM0_A3` code: `["USA", "CAN"]`;
Natural Earth 1:10m Admin 0 – Countries, public domain; see "A set bounded by countries" below).

`uv run packbuilder set packs/<id>` fetches the boundaries into `cache/boundaries/`, simplifies each part with
Douglas–Peucker (0.5 km by default, `--tolerance-km`), drops islets and holes under 1 km², orders the species by the
IOC World Bird List (CC BY 3.0; the pinned version and its SHA-256 in `sets.py`, fetched into `cache/taxonomy/`, with
`TAXONOMY_FIXES` for the BirdNET names IOC spells differently; an unmapped species fails), and writes `set.json`
beside the definition (committed). Rerun it after changing a pack's species, names, edition or boundary: `build` and
`index` refuse a `set.json` that no longer matches its definition. The parts stay apart in `set.json` because the
phone gives a sighting to the smallest containing part (Anza-Borrego beats San Diego County).

`uv run packbuilder index --out <file>` writes the pack index from `packs/manifest.json` with each pack's `set.json`;
`scripts/publish-pack-index.sh` runs it before uploading.

### A set bounded by countries

The North America set's boundary is the United States and Canada (issue #210, `countries.py`). Its source is Natural
Earth's 1:10m "Admin 0 – Countries" and "Minor Islands", version 5.1.2, fetched once from Natural Earth's own
repository (`nvkelso/natural-earth-vector` at the `v5.1.2` tag) into `cache/boundaries/` and checked against the
SHA-256s in `countries.py`. Natural Earth is in the public domain ("All versions of Natural Earth raster + vector map data found on
this website are in the public domain", [terms of use](https://www.naturalearthdata.com/about/terms-of-use/), read
2026-11-26), so the outline may ship in the index, the packs and the app; no credit is required, and the part's
`source` line, which the pack's `LICENSE` repeats, names it all the same. Natural Earth draws dependencies as units of
their own (Puerto Rico `PRI`, Guam `GUM`, the US Virgin Islands `VIR`, American Samoa `ASM`, the Northern Marianas
`MNP`, the minor outlying islands `UMI`), so `USA` is the 50 states and DC, and the Great Lakes are inside the two
countries' polygons.

The countries file leaves out islands of a few square kilometres or less; the minor islands file draws many of them
but does not say whose they are. An islet goes to the part when the nearest country's land is one of the part's and
no farther than 200 km (`ISLET_REACH_KM`): Monhegan, the Dry Tortugas, the Farallones, Santa Barbara Island and
French Frigate Shoals are in this way (264 islets in all, none of them a territory's or a neighbour's). What neither
file draws stays outside when it lies beyond the push: Machias Seal Island, Seal Island (Nova Scotia), Funk Island and
Triangle Island as built. A definition can add such a place as a part of its own (a hand-drawn `polygon`, or an
`nps_park`).

A country part is not simplified like a county. The countries and their islets are merged and then:

1. **Pushed 15 km offshore** (`OFFSHORE_KM`), so a pier or a boat counts; sea the push encloses is filled in.
2. **Simplified to 10 km** (`COAST_TOLERANCE_KM`, Douglas–Peucker). The tolerance is less than the push, so the line
   never comes back onto land: it runs between 4 and 25 km off the coast as Natural Earth draws it. The simplifier
   is the builder's own: GEOS's also drops a ring's first point, and then moved the line 12 km.
3. **Cut back at a land border.** Every other country's land is taken out again, so the push goes out to sea and not
   into Mexico. The border keeps a 2 km margin on the neighbour's side (`BORDER_MARGIN_KM`) and is simplified to 1 km
   (`BORDER_TOLERANCE_KM`), so no place in the named countries falls outside (Santa Ana NWR and Border Field State
   Park are on the line) and at most 3 km of the neighbour is inside (about 5,200 km² of Mexico along 3,100 km).
4. **Cut at 180°**, so the western Aleutians are polygons of their own east of the antimeridian and the phone's plain
   longitude test holds. Coordinates are rounded to three decimals (about 110 m).

As built on 2026-11-26 the United States and Canada are 62 polygons of 1,632 points, 28,602 bytes in the index
(about 10.6 KB gzipped), beside 13 to 44 KB for a regional set's whole definition. `--tolerance-km` does not apply to
a country part; change the constants, and the `source` line changes with them, so `build` and `index` refuse the
stale `set.json`. Other settings measured the same day (bytes of the part in the index): 10 km push and 5 km
tolerance 54 KB, 12 and 8 36 KB, 20 and 15 20 KB.

No pack definition has this boundary until the North America list is approved, so it is pinned as a fixture where
the Album package's placement test reads it:
`uv run packbuilder set ../BirdJournal/BirdJournalKit/Tests/AlbumTests/Fixtures/united-states-and-canada` rebuilds it,
and `tests/test_sets.py` checks the sample places against it and, when Natural Earth is in the cache, that the fixture
is what the builder draws.

## Some of a pack's birds

`packbuilder build packs/<id> --only 8,9 --only "Northern Cardinal" ...` builds only the species it names, by their
numbers in `pack.json` (the contact sheets' numbers), their ids or their common names (issue #215: the North America
tracer built ten of the 300 this way, before the full run). It asks iNaturalist, xeno-canto and the stats join about
those species alone, and writes a **partial pack**: the set it carries is still the whole pack's, so a collector number
is the real one, but only the named species have photos, text, sounds and patches, and `report.json` says so
(`"partial": {"species": 10, "listed": 300}`). A partial pack is for a trial on a simulator; it is never pinned or
published (`scripts/pin-pack.sh` refuses one).

- **The locks keep the rest.** Every lock is by species, and a partial build writes only its own species' entries:
  the other species' recordings stay in `sounds.lock.json` (a whole build drops a species that left the pack), and the
  art, patch, silhouette and lore locks never drop anything.
- **The sheets keep the pack's numbers.** A sheet of the tracer's ten shows 002, 006, 008 and so on, the numbers
  `patch-review` and `silhouette-review` take, and the patches and silhouettes each write `sheets.json` beside their
  sheets: every cell's number, species, state and sheet (and a patch's flags), for a review page. `packbuilder patches
  --only` names species the same way.
- **The tracer's ten** (2026-11-26): `--only 2,6,8,9,14,97,190,193,195,283`, the Red-tailed Hawk, Mallard, American
  Robin, American Crow, Downy Woodpecker, American Yellow Warbler, Northern Cardinal, Black-capped Chickadee, Western
  Meadowlark and American White Ibis. Their photos, references, settings and markings are in the pack's
  `overrides.json`, and their locks are the first entries of the full run's.

## Stats and type lines

Every card carries real natural-history numbers (issue #55), joined before any download so an unmapped species fails
the build at once (`stats.py`). Three CC BY 4.0 workbooks, pinned by SHA-256 in `stats.py`, are fetched once into
`cache/datasets/`: AVONET (mass, habitat, migration, trophic niche as the diet, primary lifestyle), BIRDBASE (nest
type, clutch range, flightlessness, the IUCN category, the order and family) and the avian wingspan database (a
measured wingspan, else the predicted midpoint, flagged so the card shows "≈"). AVONET's eBird/Clements sheet is the
anchor: a BirdNET name gives the Avibase ID, which leads to the wingspan database directly or through AVONET's
BirdLife–eBird crosswalk (several BirdLife species: the namesake). BIRDBASE has no Avibase ID and is matched by its
eBird/Clements v2024b name. A flightless species has no wingspan, and nor does a species the wingspan database lacks
(it has no Galliformes); a stat a dataset lacks is left off.

Two committed files steer it, shared by every pack:

- `stats/fixes.json`: BirdNET name → the dataset's name for renames, splits and lumps since a dataset's taxonomy
  (`avonet`, `wingspan`, `birdbase`, each with its reason); `known_gaps`, the species a build may leave without stats
  (listed in `report.json` as `gaps.stats`); and `threatened`, the hand list of species protected where the packs
  are though the IUCN rates them lower (US Endangered Species Act listings). IUCN Vulnerable, Endangered and
  Critically Endangered are threatened anyway.
- `stats/type-lines.json`: a group word per order and a family word per family ("Songbird — Finch"), a family's own
  group where it differs (gulls are Seabirds) and a genus's own word (an Eagle among the Hawks). A family it lacks
  fails the build.

## Pack art

Every card shows painted art the moment it exists (issue #57). After the photos are chosen, `pack_art.py` paints each
species once per pack with the committed `pack-art` workflow and prompts (`art/`), in the set's edition theme
(`set.edition.theme` in `pack.json`):

- **The reference** is the species' best-lit photo among the pack's chosen photos (`lighting`: the light on the
  middle of the bird, less for a bird darker than the frame around it or for blown highlights), not the lens score's
  first, which favours a dark background; the colour fit makes a dim reference a dim bird. `overrides.json` pins one
  with `{"art": {"reference": <photo id>}}`. A species with no photo is painted from text alone (`pack-art-text`,
  which names it) and must be looked at closely.
- **The setting** (prompts v10) is what the reference shows the bird on, set per species in `overrides.json` as
  `{"art": {"setting": ...}}`: `perch` (any perch off the ground, painted as a branch), `trunk`, `flight`, `ground`,
  `rock`, `shore`, `wade` or `water`; without one the model chooses. The bird's length (its description's, or
  `art.length_cm`) sizes the branch and the leaves beside it, so a finch sits on a twig and a hawk on a limb.
- **The painting** isolates the reference bird on white, paints from it and keeps it only through the fidelity gate
  (`painting.py`, `fidelity.py`): an unfaithful painting is painted again with the next seed, three times at most,
  and the closest is kept and flagged NOT FAITHFUL.
- **The lock**, `packs/<id>/art.lock.json` (committed), pins each species' source photo, workflow, isolation and
  prompts versions, theme, seeds, the painting's SHA-256 and its review. Paintings live in `cache/art/paintings/`
  under their SHA-256 (isolated birds in `cache/art/isolated/`). A rebuild whose lock is warm paints nothing; changed
  inputs paint again and go back to review; a painting gone from the cache is repainted from its locked seeds, which
  give the same picture.
- **The review.** The build draws contact sheets into `build/pack-art/<id>/` (`sheet-NN.jpg`: each reference crop
  beside its painting with its state and fidelity; `overview.jpg`: every painting). Record the verdicts, then rebuild:

  ```sh
  uv run packbuilder art-review packs/us-ca-la --approve-all --reject "House Finch" --why "invented a crest"
  uv run packbuilder art-review packs/us-ca-la --gap "Bushtit" --why "three rounds, never the right bird"
  ```

  Only `approved` art goes into the pack. A rejected painting is painted again by the next build with new seeds
  (its rejected seeds and the reason stay in the lock); a gap gets none and is listed under `gaps.art` in
  `report.json`, and its cards show another pack's painting of the species, else the reference photo. `--approve-all`
  approves only faithful paintings from a photo: one from text, or one flagged NOT FAITHFUL, needs `--approve` by
  name. Painting the Los Angeles pack from scratch takes about 3.3 hours from the Mac
  (about 75 s a species); run it under `caffeinate -i`.

### Set covers

Each regional set has one illustrated landscape cover (issue #114), for the Atlas tiles and the Listen tab's ready
state. `covers.py` paints it on comfybox from text alone with the `set-cover` workflow and `art/cover-prompts.json`, in
the set's edition theme (`set.json`'s `edition.theme`): a landscape with no bird in focus, no text, no map and no
location marker. FLUX.3 paints a 1664 × 944 canvas, cropped to the middle 1536 × 864 past the ragged paper edge its
watercolours often end in.

- **A round** is four candidates from consecutive seeds, about 5 s each. `packbuilder build` paints what the lock lacks
  (skipped by `--no-art` or `--no-cover`); `packbuilder cover` does the same without building the pack.
- **The lock**, `packs/<id>/cover.lock.json` (committed), pins the round: the theme, workflow, prompts version and
  model, each candidate's seed and SHA-256 (the painting is `cache/covers/<sha256>.png`), and the review. A warm lock
  paints nothing; a changed theme or template paints a new round for review; a cover gone from the cache is
  repainted from its seed.
- **The review.** The sheet is `build/pack-art/<id>/cover.jpg`, beside the pack art's: the candidates numbered, the
  Atlas (2.4:1) and Listen (3:2) crops drawn faintly. Choose one, or turn the round down:

  ```sh
  uv run packbuilder cover packs/us-ca-sd                         # paint the round (or repaint missing candidates)
  uv run packbuilder cover-review packs/us-ca-sd --approve 2      # writes packs/us-ca-sd/cover-thumbnail.jpg
  uv run packbuilder cover-review packs/us-ca-sd --reject --why "too much sky"   # the next run paints four more
  ```

  Only the approved cover ships: `cover.avif` in the pack (a `cover` row with its workflow, seed and model, and a
  "Set cover" credit in the LICENSE, labelled as an AI illustration), and in the pack index, where
  `packbuilder index` carries the committed `cover-thumbnail.jpg` (480 × 270 JPEG, base64) and refuses one that isn't
  the approved cover's. Commit the lock and the thumbnail together; then rebuild and pin the pack and publish the
  index, so the pack and the index show the same cover.
- **In the app.** Every approved cover also ships in the app itself, so the Listen painting works before a set's pack is
  on the phone and offline (issue #150): `uv run packbuilder bundle-covers` writes them at full size as JPEG, about 4 MB
  together, with each `set.json` (so a phone that has never read the index knows which set it's in) and `covers.json`, into
  the `Pack` target's `Covers` folder, which is committed. Run it after approving a
  cover: `test_covers` fails while a bundled cover isn't the one its lock approved. It reads the cover cache, so the
  chosen paintings have to be there (`packbuilder cover` paints a missing one from its seed).

## Patches

Since design guide 2.0 (#131) the collectible is an embroidered patch, one per species per edition, and the patch is the only painting in the app; the app no longer shows the pack art above (#137), and only the packs not yet rebuilt with patches (#58) still carry it. `packbuilder patches` (issue #133) paints them; `packbuilder build` runs the same step in place of the pack art for a pack whose edition has a patch in `art/patch-prompts.json`. Before it, the build picks and isolates each species' reference bird (below), so a pack needs no pack art first (#58); `--no-patches` stops after the reference birds and the silhouettes, for painting the patches on the box.

```sh
cd packbuilder
uv run packbuilder patches packs/us-ca-la            # paint what patch.lock.json lacks, then the contact sheets
uv run packbuilder patches packs/us-ca-la --only haemorhous-mexicanus --only sayornis-nigricans   # a trial
uv run packbuilder patch-review packs/us-ca-la --approve-all
uv run packbuilder patch-review packs/us-ca-la --reject "Black Phoebe" --why "the face came out white"
uv run packbuilder patch-review packs/us-ca-la --gap "Black Phoebe" --why "thread can't hold it"
```

- **The reference bird** (#58): the species' best-lit photo among the pack's chosen photos, or the one `overrides.json` pins as `art.reference`, picked as pack art picked it (`pack_art.lighting`), with its bird isolated on white through the fidelity gate into `<cache>/art/isolated/`. `PackArtist.isolate_references` does it in a build and pins it in `art.lock.json` as a `reference` entry (the photo, the isolation's first and kept seeds, its fidelity), with no painting. A locked reference is kept while the pack still has its photo and the cache its bird; another pin, or a photo that left the pack, isolates a new one, and its patch and silhouette are then made again and reviewed again. Los Angeles' entries are its old pack art's, which named the same birds. A species with no photo has no reference, and so no patch.
- **What a patch is painted from**: that reference bird (the photo and isolation seed in `art.lock.json`, the bird in `<cache>/art/isolated/`). FLUX.3 Image Klein paints it with the `patch-art` workflow and the `patch-prompts.json` template: a merit-badge-style patch of the set's edition (its shape, the merrowed cord's colour, the twill and a few stitched shapes of its motif), lying flat on white card under even light, so the app does the lighting. The bird stands where it lives, from its `art.setting` in `overrides.json`: ducks on water, shorebirds on sand, woodpeckers on bark (the maintainer's review of the Los Angeles patches; version 1 put every bird on a branch). No prompt names the species.
- **Pinning a patch** (`art.patch` in `overrides.json`): `reference` paints from another of the pack's photos, a well-lit adult (Heermann's Gull's pack art reference is a brown immature), isolated from its original in `<cache>/photos/original/` when the cache lacks it; `box` gives the bird's place in that photo (x0, y0, x1, y1 as fractions) when the detector can't see it, as with a poorwill on bark mulch; `markings` states plumage facts the thread keeps getting wrong ("The head and neck are solid black, the bill is white and the eye is red"), describing the bird and never naming it. A dark bird (median L* of the isolated bird under `dark_lightness`, 22) gets the black-thread clause; for every bird, the clause blackened a House Finch's blue-grey belly. `dark_clause: false` leaves it out for a bird that is black all over (a crow, a cowbird): the clause keeps the reference's contrast, so the sheen on black feathers was stitched as white patches whatever the markings said.
- **Cut and measured**: the patch is cut from its card (`cut_from_card`: the card is what reaches the edge and stays card-coloured; the soft shadow is dropped and the convex hull of the rest is the patch, since every edition's shape is convex; BiRefNet takes the bird as often as the patch). The bird inside it is found by BiRefNet on the patch's interior with everything outside the cord filled with the twill, and measured against the reference (ΔE and IoU, `packbuilder.fidelity`). The measure only ranks and flags: thread colour moved a good House Finch about as far as a failed Black Phoebe, so there are no automatic retries and no colour fit (the interior mask can take in the leaves beside the bird).
- **An edition's canvas and proportions** (#214): an edition in `patch-prompts.json` can name the `canvas` it is painted on, where the card's 864 x 1152 doesn't hold its shape, and the `aspect` its cut patch must have, the least and greatest width over height. The model fits a badge to its picture, so the Continental edition's wide rectangle (`north-america`) came out 1.26 to 1.41 wide to 1 tall on the card's canvas, close to New York's rounded square, and 1.35 to 1.57 on 1152 x 864. `shape_fit` can't see that: it measures in the patch's own bounding box, where a square fills a rectangle's outline as well as a wide one does. A patch outside its edition's `aspect` (1.3 to 1.55 for the Continental edition, which the app draws 1.42 wide) is painted again with the next seed, as one with a peeled corner or the wrong outline is, at most three times, and the nearest is kept; the lock records its `aspect` and the sheet marks it WRONG ASPECT. The canvas is among what the lock compares (`edition.canvas`), so another canvas paints the edition again; the eight regional editions have neither key and nothing of theirs is repainted.
- **An exact shape** (#215, `patch_shape.py`; the maintainer on the first Continental patches: "Patch shape must be exact"): painting can't promise a shape. Those ten came out 1.34 to 1.74 wide, with corners of several radii and cords 13 to 30 px deep, one with a second, silver cord outside the gold and most with a crescent of card along one side. An edition that says `exact` in `patch-prompts.json` is therefore finished with no model in it, and every patch of it has the same outline, corners and border to the pixel:
  - **The outline is drawn**: a rounded rectangle of `aspect` whose corners are `corner` of its height. The Continental edition's is 1.42 and a tenth, 720 x 507 px, the shape the app draws for it (`PatchEdition`'s `.wideRectangle`; the app's `NorthAmericaDownloadTests` holds a built patch against the app's own path).
  - **The border is the edition's**: `packbuilder patch-border packs/north-america --from "American Yellow Warbler"` samples a length of cord from a patch as it was painted into `art/patch-borders/<pack id>.png` (committed; 344 x 22 px), and the fit runs it round the outline `cord` px deep, fading into the picture over `feather` more.
  - **The picture is the painting's**, scaled the same both ways, never stretched, until it fills the space inside the border. The painting's own border is measured side by side as its cord's run of thread (`own_border`; warm ground, dry grass or a trunk beside the cord are weaker in colour and stay picture) and ends under the new border or outside the outline, with any rim of card or second cord. Since the fit's version 3 (the maintainer on round 2's crow: "it has an extra border on the top and bottom") the whole painted cord comes off every side before the picture is scaled, whichever way the painting is trimmed: the cord's sheen counts as cord, where it begins is read side by side (a rim of card lies under one side only) and how deep it is once for the patch. The fitted patch is then looked at (`cord_inside`): a band of cord-coloured thread just inside the drawn border on a side takes more off that side, and a crescent of it in a corner (a painting with rounder corners than the shape's) draws the picture a little larger, as does a corner the picture doesn't reach, so nothing inside the border is a smear of the painting's edge. A patch that still shows cord is marked CORD INSIDE on the sheet. A painting wider or taller than the shape loses cloth at two sides: the lock records `fit` (`scale`, how much larger the picture is drawn; `lost`, the share of its width and height that went), and the sheet marks CUT TO FIT past 6 %. So `aspect` (1.3 to 1.55) still decides which painting is kept, and the painter also tries the next seed when the fit would take more than 6 % of a painting or leave its cord showing (a rim of card under a painting counts in its cut's proportions: the second crow measured 1.51 and was 1.62). The edition's `composition` sentence asks every bird to keep clear of the border.
  - **Patches reviewed before** are fitted from their own paintings (`<sha256>-raw.png` in the cache) the next time `packbuilder patches` runs, and keep their review: the picture is the same, a little larger. The entry records the outline it was fitted to (`exact`, with the fit's own version, so a new fit or border fits everything again) and the cut it was (`fitted_from`). An approved patch from an earlier version of the fit that already wears the edition's outline and border, with no cord showing inside it, is kept pixel for pixel (only its `exact` tag moves on), since its approval was given on those pixels; one that shows cord is fitted again, and its pixels change.
  - **In the pack** the AVIF's alpha is lossy, so a shipped patch's edge is the outline to within that loss (8 pixels of 365,040 across the threshold, on the corners' arcs); it is coded apart from the colour, so two patches' outlines are still each other's exactly.
- **A bird a badge's shape makes small** (#215): `art.patch.crop` paints a patch from part of its isolated reference bird (fractions of the bird's own box: the Continental Red-tailed Hawk, an upright bird in a wide badge, from its head to its feet), and `art.patch.canvas` paints one bird on a picture of its own (a long bird on water pulls the badge wide). Both are recorded in the lock; neither is among what repaints a reviewed patch.
- **Nothing of the bird touches the border** (#217, the maintainer's test for every patch). In an exact edition the painter asks BiRefNet for the bird inside the fitted patch's cord and tries the next seed when it reaches the edge of that picture (`BIRD_CLEARANCE`), as for a cord left showing; the lock records `bird_clear` and the sheet marks BIRD AT BORDER. Words alone ("a bird under 40 % of the badge's width") left warblers' tails under the border: the model paints a wide badge and the fit cuts its sides. Words for a nearly square badge get a painting the fit cuts at the top and bottom (sky and ground) instead, and an `art.patch.crop` past the bird's own box (fractions below 0 or above 1) gives the reference bird white room round it; with the check picking among the seeds, the Black-and-white and Yellow-throated Warblers came out clear on every side.
- **More seeds, or one chosen** (#217): `art.patch.attempts` lets a bird take that many seeds, in place of the painter's three (`PEEL_ATTEMPTS`) when more, before the closest painting is kept; birds whose paintings kept touching the border took six or eight. `art.patch.seed` paints a bird at a seed picked from a trial sweep, through the normal patch step, and the lock records it as `pinned_seed`. Sweep in a copy of the definition (on the box, outside the pack's locks), pick, then pin: the patch step gives the trial's painting to the byte.
- **A bird at a chosen size, from a guide** (#217, `art.patch.guide`): FLUX.3 paints a bird about two thirds of the badge wide (0.64 to 0.71 measured) whatever its reference shows, so a padded crop can't make it smaller. A guide starts the painting from a picture instead of an empty latent: `patch_margin.guide_picture` draws white card, a badge of the edition's proportions about 0.86 of the canvas wide in plain gold cord and lavender twill, and the isolated reference bird pasted on it at `width` of the badge's width (default 0.6; a tall bird is held to 0.8 of the badge's inner height), a little below the middle. The `patch-art-guided` workflow encodes that picture as the latent and denoises it only partly (`denoise`, default 0.7; the committed graph keeps 0.7 and the painter sets the value on a copy), so the layout and the bird's size carry into the painting; the reference bird is still the model's reference, as for `patch-art`. `"perch": true` draws a plain brown branch under the pasted bird's feet (the lowest tenth of its mask), about 1.6 times their width and never shorter than about half the bird, slightly angled with a short fork and clear of the cord, for a bird whose photo has its feet hanging: at denoise 0.9 the model keeps what the guide shows, and words alone never gave the branch. `"perch": "strong"` draws it about twice as thick, at least 0.7 of the bird's width, darker, with two paler stitched lines along the bark, where at 0.85 the model dropped the plain one. The North America birds that needed one used `{"width": 0.32 to 0.5, "denoise": 0.85 to 0.95}`, each with a pinned seed. The lock records `guide`.
- **A margin round a bird the model paints from border to border** (#217, `art.patch.margin`, `patch_margin.py`): for a bird that still reaches the border after its seeds, the kept patch's picture (what lies inside its border) is drawn that much smaller in its badge (0.18 to 0.24 in North America) and FLUX.3 paints only the band round it with the `patch-outpaint` workflow: the picture is encoded, the band is its latent's noise mask and the picture is also the model's reference, so the twill, the sun's rays and the ground, water or branch run on into the band. The band starts plain in the picture's median colour (started from the picture's edges, the model copied them as streaks), is painted at about 2 / (1 − margin) the patch's size and brought back so its weave is no coarser than the picture's, and its plain twill is given the picture's own weave (`match_weave`); the prompt names no ground and no ornaments. The picture's own pixels are kept, fading into the band over 10 px inside its rounded outline (corners 0.12 of its height, so the model is cued by no square corner), and the edition's border is laid again in its exact outline.
  - **Where it stays put**: `art.patch.margin_anchor` is `"bottom"` by default (the maintainer: "Keep the original bottom"): the picture keeps its bottom edge where it was, reaching down under the cord's feather, so its own ground runs to the border; only the top and the sides are painted and only the top corners are rounded. `"centre"` draws the picture smaller about its centre and paints the band all round.
  - **Checked, and painted again**: each try is checked (`band_checks`) for the bird at least 12 px inside the cord (`NEAR_CORD`), the bird not run on into the band on a side further than its cut edge there (a tail drawn on as a line, a mark where no bird was cut), and no cord inside the border; a failing try is painted again with the next seed, three tries at most (`MARGIN_TRIES`, or `art.patch.margin_tries` when more), and the try that passed the most checks is kept. Anchored at the bottom, the bottom is the approved painting's and only advisory: `margin_checks.bottom_advisory` records whether the bird is near it and the lowest bird pixel's distance to the cord, and `bird_clear` is the top and sides; centred, `bird_clear` is the usual check on every side. `art.patch.margin_scenery: true` also fails a try whose band paints a thick element that isn't twill or bird (a branch, where the sun's thin rays are opened away) into the cord at the top or a side. `art.patch.margin_words` adds words to the band's prompt ("keep the head exactly as painted").
  - **On the painting already there**: `art.patch.reuse_painting: true` fits a rejected patch's own painting (`<sha256>-raw.png` in the cache, at its own seed) again instead of painting anew, and lays only the margin on it, for a bird whose painting was right but for the border; the lock records `reused_painting`, the patch it came from.
  - **In the lock**: `margin`, `margin_anchor`, `margin_try` (which seed of the band was kept) and `margin_checks`.
- **None of these repaints a reviewed patch**: like `crop` and `canvas`, `attempts`, `seed`, `guide` and the margin keys take effect when the bird's patch is next painted (a rejected patch, or a bird with none yet), so reject a patch to paint it with them.
- **An edition's defaults** (`defaults` in `patch-prompts.json`, #215 for the 300 of #217): what a whole group of birds is given, by genus, so a full run needs no pin apiece: a `crop`, a `canvas` and `words` after the bird's own markings, `upright` limiting a crop to a reference bird at least that many times as tall as wide. The Continental edition crops raptors (0.72 of the bird's height, head to feet with the tail below them gone, as the approved Red-tailed Hawk), owls (0.9) and herons, egrets and cranes (the whole bird, its feet being its lowest part) in close, and paints long birds on water (ducks, geese, swans, grebes, loons, cormorants, the Anhinga and pelicans) on the Mallard's 960 x 864 card with its words for a taller badge. A bird's own `crop` or `canvas` stands over a default's, and `art.patch.defaults: false` leaves a bird out. The lock records the names of the defaults a patch was painted with (`defaults`); like a pin, a default repaints nothing that was reviewed.
- **Reviewed**: every patch is reviewed on the contact sheets in `build/pack-art/<pack id>/patches/` (the reference bird beside its patch, with its state, measure and whether the dark clause was used). `patch.lock.json` pins each: the reference photo and isolation seed, the workflow and prompts versions, the edition's patch, the seed, the cut patch's SHA-256 (`<cache>/art/patches/<sha256>.png`, with `-raw.png` the painting as it came) and the review, as for pack art. A rejected patch is painted again with the next seed by the next run, with the current templates; a new prompts version alone leaves reviewed patches alone.
- **In the pack (schema 5)**: an approved patch is written, without the pale rim of card its cut can leave along one side (`trim_rim`: that only changes the alpha, so the lock stands), as `patch/<species id>.avif`, its colour on transparency at 720 px on its longest side, and `patch/<species id>-layers.avif` at half size, its height map (thread relief plus the raised cord) in red, the cord's mask (25 px deep at 720 px) in green and the stitch order (one thread colour at a time, the largest first, the cord last) in blue (`patch_art.layers`), with a `patch` row: the files, its size, the bare twill's colour, the stitch layers' starts and its source photo. About 120 KB a species; a build with patches writes no pack art, which keeps Los Angeles inside its 200 MB budget.
- **Running it**: about 20 s a patch on the box itself; from the Mac it waits on the tailnet (about a minute a patch on 2026-11-03). To run it on the box, copy `packbuilder/src`, `art/`, the pack's definition and locks and the isolated birds to a checkout-shaped folder there and run `PYTHONPATH=packbuilder/src ~/comfyui-flux3/.venv/bin/python -m packbuilder.cli patches packbuilder/packs/<id> --comfy http://127.0.0.1:8189 --cache packbuilder/cache`, then copy `patch.lock.json`, `<cache>/art/patches/` and the sheets back.

## Silhouettes

A bird still out there shows its own shape on a set page, so a goose looks like a goose (#150). Nothing is painted: `packbuilder.silhouettes` takes the shape from the species' reference bird, already isolated on white in the art cache for its patch.

```sh
cd packbuilder
uv run packbuilder silhouettes packs/us-ca-la        # derive what silhouette.lock.json lacks, then the contact sheets
uv run packbuilder silhouette-review packs/us-ca-la --reject 22,49 --why "head down, no neck" --approve-all
uv run packbuilder silhouette-review packs/us-ca-la --gap 154 --why "a blob: keep the glyph"
```

- **The recipe** (`derive`): everything that isn't paper (the isolated bird's background is pure white, so the threshold sits at 254: anything laxer eats an egret), specks dropped, holes filled only where they are plumage, cropped tight, the outline smoothed at four times the size, opaque white on transparency at 180 px on its longest side, 16 alpha steps. The app tints it at draw time.
- **Which holes close** (`art.silhouette.fill_holes: true` in `overrides.json` closes them all, for white marks on dark plumage that read as air: a kinglet's eye ring and wing bars, a Gadwall's speculum): a hole in the mask is either plumage blown to pure white (a Bald Eagle's head) or air (the gap between a gull's legs, which must stay open or its legs become a block). A ring of the bird just outside the hole tells them apart: on the 160 Los Angeles birds at least half of it is pale for plumage (the eagle's 56% and 62%) and at most 16% for air, but for one small gap by a Red-winged Blackbird's leg (57%), which closes. Pinholes close whatever is around them.
- **The bird**: `art.silhouette.reference` in `overrides.json` (another of the pack's photos with a cached isolation, for a bird whose pose makes a poor shape), else the patch's reference in `patch.lock.json`, else the pack art's in `art.lock.json`. A species painted from text has none.
- **The lock**: `silhouette.lock.json` pins the photo, isolation seed, recipe version, the picture's SHA-256 (its file in `<cache>/art/silhouettes/`), size, what the recipe noticed and the review. A warm lock derives nothing; a new reference or recipe derives again, and anything that comes out different is pending again.
- **Reviewed by number**: the sheets in `build/pack-art/<pack id>/silhouettes/` show the isolated bird beside its silhouette in the set page's tile and tint, numbered as in `pack.json`, plus an overview; they say when the frame cuts the bird or it was small in its photo. Unlike a painting, a rejected silhouette would come back the same, so it stays rejected, and out of the pack, until `art.silhouette.reference` gives another bird. A gap keeps the app's glyph on purpose.
- **In a build**: `packbuilder build` derives what the lock lacks and draws the sheets after the patches; `--no-silhouettes` skips the step (`--no-art` too), and a pack with no art lock yet has no step.
- **In the pack**: an approved silhouette is written as `silhouette/<species id>.png` with a `silhouette` row (the file, its size, its source photo), about 1.8 KB a species. It came within schema 5, as `cover` did within 4: a reader that doesn't know the table never opens it, and an older pack has no such table, which reads as no silhouettes. Its LICENSE line credits the photo, so one whose photo left the pack stays out and is listed in `report.json`'s `unreviewed.silhouettes`.

## Hero photos

A bird's profile opens with its first photo, drawn filling a 3:2 slot, centred (`AttributedImage`). A portrait phone crop loses its top and bottom there, which is how Black Phoebe's profile came to open on a blurry back (#150). `packbuilder.hero_photos` reviews all of them as the profile shows them.

```sh
cd packbuilder
uv run packbuilder hero-sheets packs/us-ca-la                                  # the first photos, flagged, and the proposals beside them
uv run packbuilder hero-candidates packs/us-ca-la --species 4,12 --out /tmp/candidates.jpg   # the best of the cached pool, with their ids
uv run packbuilder hero-review packs/us-ca-la --propose 4=636417717 --why "the head is cut off"
uv run packbuilder hero-review packs/us-ca-la --accept-all --decline 24,157    # the maintainer's answer, by the sheets' numbers
```

- **The flags**: the detector's box against the slot and the photo's frame ("slot: top", "frame: right", "no bird found"). It is a hint: its box is loose, and it can't tell a head from a tail. On Los Angeles 7 of the 44 it flagged were fine, and it missed 8 of the 45 that needed replacing (a bird behind a branch has an uncut box), so the proposals come from looking at the sheets.
- **The pool**: `hero-candidates` ranks the species' cleared photos already in `<cache>/photos/large`, under the build's own rules (license, excluded observations, size, sharpness), keeping only a whole bird in the slot, by the light on it and its sharpness. Look at them: it can't see a hand or a dead bird.
- **A proposal is not a pin**: `"hero": {"proposed": <photo id>, "_why": ...}` in `overrides.json`, which the build ignores. `--accept` puts the photo first in `include` and leaves `"hero": {"pinned": ...}`, with the species' patch and silhouette photos pinned after it: a pack holds five photos, a sixth would push out the last, and their credits name those photos. `--decline` removes the proposal. Then rebuild the pack.
- **It moves more than the profile**: the first photo's lens crop is also what the glasses, the Atlas rows and the journal show, and the lens score that used to pick it prefers a dark background, since the lens's display is additive. A photo on bright sand or sky reads less well there.

### Photo windows

A pack with `photo_months` picks its photos by window (issue #216; `suitability.py`, `pipeline.build_species`). North
America's are **May to July**, then **April to August** (`photo_months_wider`), then **any month**. The maintainer:
"Prefer May to July photos, then I review" (2026-11-26) and "If a suitable photo is not in may/june, then widen the
search" (2026-11-28).

- **Suitable** is what the builder can tell without a person: a photo is unsuitable when its observation is
  annotated juvenile, when it is identified below the species (a subspecies, or a domestic form: the farmyard
  Mallard is its own taxon), or when the detector's box runs into the photo's edge (a bird the frame cuts, and also
  what the detector makes of a photo with no bird in it: the robin's photo of reeds was one box the size of the
  frame). A female is suitable. Most observations carry no annotation, so a suitable photo is not a checked one.
- **The rule**: within a window the suitable photos are taken first, best score first; an unsuitable one is kept
  only when nothing suitable is left. A bird with fewer than three suitable photos (the pack's `photos_per_species`)
  is asked about the next window, whose candidates are the newest observations of the months it adds (`month=4,8`,
  then `month=1,2,3,9,10,11,12`), up to the same shortlist; then about any month. A bird no window gives three
  suitable photos of keeps the best of the rest, and the report says which and why.
- **Recorded**: `report.json` gives each species its `photo_window` ("May to July", "April to August", "any month":
  the widest its photos came from; "pinned" when the overrides chose them all) and `unsuitable` (a kept photo and
  why). The build log says "widening to April to August" with the count that made it. The photo sheets show the
  window after each bird's name and flag a widened bird.
- **Pins and exclusions**: a photo in `include` is the maintainer's and is never judged. A photo in `exclude` (and
  its observation) leaves the pool, and the rule runs on what is left: that is how a reviewer answers a pick the
  signals can't see (a dull bird, a bird at the nest), and a bird left short by it is widened like any other.
- **A pin older than the pool** (#217): a bird's queries reach only the newest 200 photos of a window, so an `include`
  from another pack's approved patch (the Pacific Northwest's red crossbill, uploaded in 2024) can be out of reach
  and the build says "override includes …, not among the cleared candidates". `include_observations` names its
  observation, and the build asks iNaturalist for it by id with the pack's own places, licenses, research grade and
  `inat_created_before`, only while a pin is still missing; one outside those filters (a bird seen in Mexico) stays
  out.
- **On the ten tracer birds**, without their pins (`build/pack-art/north-america/photos/tracer-windows.jpg`;
  `tracer-months.jpg` is the newest uploads beside May to July with no rule): the robin's photo of reeds and the
  cardinal's fledgling are gone, both replaced from May to July itself (a robin on a branch; a red male and a
  female), so neither needed a wider window; the cardinal keeps one small distant bird no signal sees. April to
  June was compared with May to July before the maintainer chose (`tracer-months-apr-jun.jpg`).
- A pack without `photo_months` has no windows and no suitability: the eight regional packs pick as they always did.

### Photo review

`packbuilder photo-sheets` (issue #216) draws every bird's chosen photos, not only the first: a row a bird, by its
number in `pack.json`, with the photos the built pack holds, as the profile shows them, then the next best of its
cached pool (`--others`, default 4; the same pool and ranking as `hero-candidates`). It was made for North America,
whose 300 birds are too many to pin by one person's eye without a sheet to answer by number.

```sh
uv run packbuilder photo-sheets packs/north-america --pack ../build/packs/north-america   # build/pack-art/north-america/photos/sheet-NN.jpg
uv run packbuilder photo-sheets packs/north-america --only 8,190 --sheets /tmp/two         # some birds, the pack's numbers kept
```

- **Flags**, on the sheet and in `sheets.json` beside it (number, species, picks, the next photos, the window, flags,
  sheet): a pick whose observation is annotated juvenile or female, or identified below the species; a bird the slot
  or the frame cuts and a pick the detector finds no bird in, as on the hero sheets; a bird with fewer than three
  photos, or none; a bird widened past the pack's first window, whose next photos are then that window's. Most
  observations carry no annotation, so an unflagged pick is not a checked one, and "slot" flags only matter for the
  first photo (a heron standing upright is cut by the profile's 3:2 slot in every photo of it).
- **Answering it**: a wrong pick goes in `overrides.json` as `exclude` (its whole observation goes with it) and the
  build's rule finds the next, widening if it must; a wanted photo goes in `include`, the hero first; `"limit"`
  widens a bird's shortlist when its pool has nothing. Then rebuild, which downloads only what the new picks need.

## Mascot patches

The app's six birds in glasses (the app icon choices) and the House Finch on its branch, for the launch screen, the splash, the sign-in page and the empty pages (#150, slice 11). They belong to the app, not a pack, so the prompts (`art/mascot-prompts.json`), the workflow (`art/workflows/mascot-patch.json`) and the lock (`art/mascot/mascot.lock.json`) are under `art/`.

```sh
uv run packbuilder mascot                                   # paint what the lock lacks, then the sheets in build/mascot/
uv run packbuilder mascot --only perched-finch              # a trial
uv run packbuilder mascot-review --approve 3 --approve 9    # the numbers on the sheets, one per bird
uv run packbuilder mascot-review --reject great-egret --why "the bill leaves the badge"
uv run packbuilder mascot-assets                            # the app's art from the approved patches
```

- **What it's painted from**: the app icon it replaces, kept in `art/mascot/icons/`, the bird cut out of the icon's ground by BiRefNet and laid on white. No prompt names the species; the glasses and binoculars are spelled out, and each bird's `markings` hold the colours the thread drifts on. Each round paints the looks in the prompts' `round`: a head-and-shoulders portrait or the whole bird, on the Los Angeles edition's tan twill and olive cord or on the icon's own peach.
- **Cut at 1024 px**, the size of an app icon, from a 1152 px square canvas (`cut_from_card`, retried as a pack's patch is when a corner of the card peels into the cut). There's no measure against the reference: a thread rendering of a 3D cartoon is meant to move from it.
- **Reviewed by number**: numbers are unique across rounds, so a number on an old sheet never means another painting. Approving writes `art/mascot/approved/<bird>.png`, with its pale rim trimmed (`trim_rim`; a thin line can survive), and records its SHA-256; `mascot_art.approved` refuses a file that isn't the one chosen. Commit the lock and the approved file together. A rejected bird paints a new round next run with the current templates; a new prompts version alone leaves pending and approved rounds alone; a new icon or workflow starts a round and takes the approval back.
- **What ships**: `mascot-assets` writes each `.icon`'s picture and document, its Settings thumbnail and the `PerchedFinch` imageset from `mascot_art.approved`, and refuses a bird without an approved patch. `test_mascot_art.py` compares what it makes, pictures and documents, with what's committed. Each patch is first trimmed to its cord (`trimmed_to_cord`), in the app's copy only, since the approved file can keep a little card outside it. An icon is the patch and its shadow on the app's felt in petrol, flattened, with no alpha channel; the primary is 1024 px for the App Store and the alternates 512 px. Run it after approving a new patch, and commit the result with the lock.
- **The cache** is `packbuilder/cache/mascot/` and gitignored; `mascot-review` needs the candidate you pick in it, and `mascot` paints a lost one again from its seed.
- **Running it**: about 12 s a painting, plus a peeled retry now and then. On the box itself: copy `packbuilder/src`, the `art` files and the icons to a checkout-shaped folder (`~/birdjournal-art/mascot-run`), run `PYTHONPATH=packbuilder/src ~/comfyui-flux3/.venv/bin/python -m packbuilder.cli mascot --comfy http://127.0.0.1:8189 --cache packbuilder/cache/mascot`, then copy `art/mascot/mascot.lock.json`, the cache and `build/mascot/` back.

## Continental list

`packbuilder draft-continental` (`continental.py`; issue #211, spec #206) drafts the species list of a pack for a whole
continent, the North America set. Observation counts would be the list of its biggest cities, so it reads the BirdNET
geomodel (the repo's `models/`, as the rarity calibration does) at the cities of a committed sample, for every bird
and all 48 weeks:

```sh
uv run packbuilder draft-continental --cities cities/north-america.json --count 300 \
    --report ../build/north-america-draft.md > species.json
```

It prints the `species` array of a `pack.json`, in the order the birds were taken, and with `--report` writes the
draft as Markdown for the review: the birds in taxonomic order with the collector numbers they would have, every
city's coverage with the birds it most misses, the birds no committed pack lists, the next 30 in line (`--runners-up`)
and the birds without an acoustic class. Nothing is written into `packs/`: the approved list is committed by hand as
the pack's definition. A run takes a few seconds, plus a second for each bird new to the project the first time
(below).

The North America list was approved on issue #212 and is `packs/north-america/pack.json`: the command above with
`--exclude 'Gallus gallus' --add 'Tyto furcata' --add 'Pyrocephalus rubinus'`, as its `comment` records. An exclusion
reorders the last birds taken, so the second addition keeps the draft's last bird in and the list is the approved
draft less the junglefowl plus the barn owl. It is fixed at version 1 of the pack, since a later addition renumbers
the set. A rerun now counts the pack's own birds as already in the project.

- **The sample** is `cities/north-america.json`: 90 cities of the lower 48 states and southern Canada, chosen so the
  Southwest, Texas, Florida, the Northwest, the Plains and the Maritimes are all in it. Alaska and Hawaii are left out
  on purpose. Changing the file changes the draft.
- **Present** means an occurrence at or above the identification floor, 0.03: the reading under which the app does
  not admit a bird it hears at a place. Readings under it count for nothing.
- **Coast-to-coast birds first**: the birds present for two months or more (8 of the 48 weeks, in a row or not) in
  at least 90 % of the cities, in the order of their mean occurrence over every city and week.
- **Coverage** of a city is the share of its occurrence weight that the list's birds hold. A bird's weight there is
  its occurrence summed over the weeks it is present; the city's is that of every bird the geomodel has, with or
  without an acoustic class. The geomodel's insects, frogs and mammals are no part of it.
- **Then one bird at a time**, each the one that most lifts the cities furthest behind: the bird that most reduces
  the sum over the cities of the squared shortfall, (1 − coverage)². A point of coverage so counts in proportion to
  how far its city is behind, twice as much at 60 % as at 80 %. A tie goes to the higher mean occurrence, then to
  the scientific name, so the same inputs give the same list.
- **Names** are the BirdNET+ label file's. A geomodel class is the label of the same binomial (the entry a committed
  pack already has for it is reused whole); failing that, the one label of the same common name, printed as a rename
  to check (the geomodel's *Leuconotopicus* woodpeckers are the label file's *Dryobates*); failing that the bird has
  no acoustic class and is left out. The sample file's `geomodel_names` says which label a class means where its own
  binomial is another bird's label (the geomodel's world-wide whimbrel is the Hudsonian Whimbrel here).
- **By hand**: `--add` takes a bird whatever the geomodel says (it takes one of the places, so the count holds; a bird
  the geomodel has no class for, the American Barn Owl, can only come in this way) and `--exclude` never takes one.
  Both name the label's scientific name, and a name that is not a label stops the command. The pack's `comment`
  records the command, as the regional definitions record theirs.
- **New birds**: a bird in no committed pack gets iNaturalist's taxon of the same name and its Wikipedia link, cached
  under `cache/api/`; one iNaturalist names differently is printed as unresolved and its entry has no taxon.

The coverage figures weigh every bird by the geomodel's occurrence, which reads like a range map more than a count:
common birds are met far more often than their weight says, and a wader the geomodel expects near every city for
two months of passage counts as coast to coast. So the draft is read over by a birder before it becomes a list.

## Rarity calibration

`uv run packbuilder calibrate-rarity --version <n>` reads the BirdNET geomodel (from the repo's `models/`) for every
species of every definition under `packs/` that it pools, over a 6 × 6 grid across each pack's bounding box and all
48 weeks, and writes the label thresholds the app ships to `BirdJournal/BirdJournalKit/Sources/Identification/RarityCalibration.json`
(`rarity.py`; ADR-0006, issue #52). It takes a few seconds. Run it again only for a new calibration, with the next
version: cards keep the version they were labelled under.

A definition with `"rarity_calibration": false` is not pooled, and North America's says so (issue #215, spec #206):
its bounding box is the continent, so its 300 birds read over all of it would outweigh every regional pack and move
the thresholds. The committed calibration is version 1, over the five packs that existed then, and
`tests/test_continental_pack.py` pins its thresholds; nothing in #206 runs a new one.

## Fact sheet and lore

Lore and captions state only true facts (issue #56). `factsheet.py` gives each species a **fact sheet**: its stats
told as short sentences, each credited to the dataset it came from, then up to eight sentences of its Wikipedia
article at the pinned revision that stand alone, taken across the kinds of section (the lead, behaviour and diet,
breeding, voice, people, names, range, status, appearance) so one long section never fills it. The pack ships it in
`fact`; the phone's captions read it.

`lore.py` then has Claude (`claude-opus-5-5` by default, `--lore-model`) write 50 to 80 words of myth-voiced lore and a
tagline of 12 words or fewer from the sheet alone, every sentence citing the fact ids it rests on. A draft that cites
nothing, cites a fact the sheet lacks or misses the counts is sent back with what was wrong, three times at most.

- **The key** is read from `BIRDJOURNAL_ANTHROPIC_API_KEY` in the shell profile, else the login Keychain item
  `birdjournal-anthropic-api-key` (never the repository, and not `ANTHROPIC_API_KEY`, which would switch Claude Code
  itself to API billing). It is needed only when lore is missing from the lock; the build stops with a clear message
  without it, or at once when the API refuses it. `--no-lore` skips the step.
- **Lore alone**: `uv run packbuilder lore packs/us-ca-la` writes the fact sheets and the missing lore from the cache
  without building the pack (`--only "Black Phoebe"` for a trial).
- **Pacing**: one request at a time, `--lore-interval` seconds apart (default 2).
- **The lock**, `packs/<id>/lore.lock.json` (committed), pins each species' fact sheet as the lore used it, the
  sentences with their citations, the tagline, the model, the prompt version and the review. A warm lock makes no
  request, and the pack ships the locked facts, so lore and fact sheet never disagree; a sheet that moved since (a
  new Wikipedia revision) is logged and kept as locked. A hand-edited entry that cites a fact its sheet lacks stops
  the build.
- **Only on request**: `--regenerate-lore "House Finch"` (repeat, or `all`) writes lore again; so does a rejection.
- **Once per species** (#58): a species another pack's lock already holds lore for takes that lore instead of a
  request: the entry is copied with `shared_from: <pack id>` (facts, sentences, tagline, title and their reviews), and
  every later run brings it up to date with that pack's entry, so a verdict or a rewrite there reaches every pack
  that shares it. Shared lore is reviewed and regenerated only in the pack it comes from (`lore-review` refuses it
  here, and `--approve-all` leaves it); the review file marks it and lists what is still pending there. A species is
  first taken only when this pack's article facts are the ones the lore was written from (the same Wikipedia
  revision), so the pack's own text credits cover it; otherwise the pack writes its own. A pack's own lore is never
  replaced, and shared lore whose pack no longer holds it becomes this pack's own. Run the packs one after another
  (`packbuilder lore packs/<id>`), so each takes what the earlier ones wrote.
- **The review.** Every build writes `build/lore/<id>/review.md` (species, state, tagline, lore and the facts each
  sentence cites). Record the verdicts, then rebuild:

  ```sh
  uv run packbuilder lore-review packs/us-ca-la --approve-all --reject "House Finch" --why "too grand; keep to the seeds"
  ```

  Only `approved` lore goes into the pack; a rejected species is written again by the next build with the reason in
  the prompt. The lore is CC BY-SA 4.0 as an adaptation of the Wikipedia text, credited in the LICENSE with the
  article revisions.
- **Story titles** (issue #113): each species' lore has a title of 2 to 5 words that heads it on the card front
  ("The Waterside Mason"), citing the facts it rests on. It never names the bird (its common or scientific name, the
  word for its kind, the person it is named for, a hyphenated marking such as "red-tailed"), holds no number, and a
  set's titles may not begin with the same two words or end on the same word past 15 % of the set. New lore is
  written with its title; lore locked before titles gets one from a title-only request (the locked lore and tagline
  in the prompt), and the lore, its tagline and their review stay byte for byte. The title has its own review:

  ```sh
  uv run packbuilder lore packs/us-ca-la --only "Black Phoebe"          # a trial: one title-only request
  uv run packbuilder lore packs/us-ca-la --lore-budget 6                # every title the lock lacks
  uv run packbuilder lore-review packs/us-ca-la --approve-all-titles --reject-title "House Finch" --why "say what it eats"
  ```

  A rejected title is written again alone by the next run, with the reason; `--regenerate-title <species>|all` asks
  for another, and `--no-titles` makes no title-only request. Only an approved title on approved lore ships (the
  nullable `lore.title` column); the rest is listed under `unreviewed.titles` in `report.json`, and the lore ships
  without one.

## Layout

| Path | What |
| --- | --- |
| `src/packbuilder/` | The package; `cli.py` is the `packbuilder` command, `pipeline.py` the build order. |
| `src/packbuilder/art.py`, `comfy.py`, `fidelity.py`, `painting.py`, `contact_sheets.py`, `bakeoff.py` | Card art (#49): prompts and workflows from the repo's `art/`, the 3:4 card crop and the telephoto crop of a glasses photo, a ComfyUI client for comfybox, the painted bird's fidelity to its photo and the colour fit, painting through the fidelity gate, contact sheets, and the art model bake-off (`python -m packbuilder.bakeoff`; see `art/README.md`). |
| `src/packbuilder/pack_art.py` | The pack-art step (#57): the reference by lighting, the lock, the review and the contact sheets. |
| `src/packbuilder/factsheet.py`, `lore.py` | The fact sheet and the lore step (#56): the Anthropic client, the citation checks, the lock, the review and its file. |
| `packs/<id>/pack.json`, `overrides.json`, `wikipedia.lock.json`, `sounds.lock.json`, `art.lock.json`, `patch.lock.json`, `silhouette.lock.json`, `lore.lock.json` | Pack definitions, manual overrides, the Wikipedia revisions the text came from, the recordings the sounds came from, the pack art's, patches' and silhouettes' sources and review, and the lore with its facts and review (committed). |
| `tests/` | pytest over synthetic fixtures: license filter, scoring order, selection and overrides, crops, Open Data join, Wikipedia text rules, the pipeline through fakes, writer output, the committed definitions against the BirdNET label file, the art prompts, workflows and crops, fidelity and the colour fit, and the ComfyUI client and the bake-off's retries against a stub server. The detector test runs only when the model and some photos are cached; the label test only when the models are downloaded. |
| `packs/<id>/set.json`, `packs/<id>/regions/*.geojson` | The pinned set definition `packbuilder set` builds, and hand-drawn boundary parts (committed). |
| `cities/north-america.json` | The sample cities the North America list is drafted from (committed). |
| `stats/fixes.json`, `stats/type-lines.json` | The stats join's name fixes, known gaps and threatened hand list, and the type-line words (committed). |
| `tests/` | pytest over synthetic fixtures: license filter, scoring order, selection and overrides, crops, Open Data join, Wikipedia text rules, the pipeline through fakes, writer output, and the committed definitions against the BirdNET label file. The detector test runs only when the model and some photos are cached; the label test only when the models are downloaded. |
| `cache/wikipedia/` | Fetched article pages (gitignored with the rest of `cache/`). |
| `cache/` | Downloads (gitignored): `models/`, `api/`, `wikipedia/`, `photos/large/`, `photos/original/`, `sounds/` (xeno-canto and iNaturalist answers and files, and the encoded clips), `boundaries/` (counties, parks and the Natural Earth countries) and `taxonomy/` (the set's sources), `datasets/` (the stats workbooks), `art/` (the paintings by SHA-256 and the isolated reference birds). |

Output goes to the repo's `packs/<id>/`, which is not committed: the built pack is published as a GitHub Release asset
and fetched by `scripts/download-pack.sh` (see `packs/README.md`).
