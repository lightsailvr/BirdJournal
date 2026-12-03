"""Writes the pack directory: pack.sqlite, lens/ and phone/ JPEGs, sounds/ clips, art/ (the reviewed pack art as AVIF, #57),
silhouette/ (the reviewed silhouettes, #150), cover.avif (the set's approved cover, #114), LICENSE (every photo, sound, art and text credit), report.json (counts, chosen ids, and the photo, description, sound and
art gaps), and optionally a zip of it (the download format for other regions, DECISIONS.md "Species pack")."""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import zipfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image

from packbuilder.candidates import PhotoCandidate, attribution_name
from packbuilder.crops import JPEG_QUALITY, render_lens, render_phone, upright
from packbuilder.definition import PackDefinition, SpeciesEntry
from packbuilder.descriptions import Description
from packbuilder.licenses import CC_BY_SA, INAT_CODES, credit_line, short_credit
from packbuilder.selection import ScoredPhoto
from packbuilder.sounds import SoundResult
from packbuilder.stats import DATASETS, LICENSE as STATS_LICENSE, JoinedSpecies

if TYPE_CHECKING:
    from packbuilder.covers import Cover
    from packbuilder.factsheet import Fact
    from packbuilder.lore import Lore
    from packbuilder.pack_art import Artwork
    from packbuilder.patch_art import Patch
    from packbuilder.silhouettes import Silhouette

log = logging.getLogger("packbuilder.writer")

ART_QUALITY = 60
"""Pack art is 864 x 1152 (3:4) AVIF, which iOS decodes natively: at this quality a painting is about 120 KB, half a
JPEG's at the same look, so 160 of them stay inside the bundled pack's 200 MB budget (#57)."""

COVER_FILE = "cover.avif"
"""The set's cover (#114), 1536 x 864 AVIF at ART_QUALITY."""

PATCH_LAYERS_SCALE = 0.5
"""A patch's layers (height, cord, stitch order) ship at half its size: the light and the stitching read the same, and
at about 38 KB beside the colour's 82 KB the Los Angeles pack's patches stay inside its 200 MB budget (#133)."""
PATCH_LAYERS_QUALITY = 80

SCHEMA_VERSION = 5
"""5 (issue #133) added the `patch` table and the `patch/` folder, one embroidered patch per species: a schema-4 reader
cannot read patches, so the bundled pack moves to schema 5 with the app that draws them (#134). A build with patches
writes no pack art (its table stays, empty, until a later pack schema drops it; the app stopped reading it in #137, and #58 rebuilds the other packs). Before it: """
"""3 (issue #41) added the `sound` table and the `sounds/` folder; a schema-2 reader cannot open the pack. 4 (issue #54)
added every table the collectible cards read at once: the set definition, filled since #54, and the stats, fact sheet,
lore, pack art, threatened flag and family, which stay empty (meaning "not available yet") until the tickets that fill
them, so they need no further schema change. Issue #55 fills the stats, the threatened flag and the family, #57 the pack
art and #56 the fact sheet and the lore. Issue #113 added the nullable `lore.title` (the story title) within schema 4: a
reader that names its columns is untouched by it, and an older pack reads as having no titles. Issue #114 added the
`cover` table to schema 4 without a bump: a reader that doesn't know it never opens it, and a schema-4 pack written
before it has no such table, which a reader takes as no cover."""

SCHEMA = """
CREATE TABLE pack (
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    region TEXT NOT NULL,
    version INTEGER NOT NULL,
    schema_version INTEGER NOT NULL,
    built_at TEXT NOT NULL,
    license_text TEXT NOT NULL
);
CREATE TABLE species (
    id TEXT PRIMARY KEY,
    scientific_name TEXT NOT NULL UNIQUE,
    common_name TEXT NOT NULL,
    birdnet_label TEXT NOT NULL,
    inat_taxon_id INTEGER,
    wikipedia_url TEXT,
    summary TEXT,
    field_marks TEXT,
    size TEXT,
    habitat TEXT,
    description_source TEXT,
    sort_order INTEGER NOT NULL
);
CREATE TABLE photo (
    id TEXT PRIMARY KEY,
    species_id TEXT NOT NULL REFERENCES species(id),
    rank INTEGER NOT NULL,
    file_lens TEXT NOT NULL,
    file_phone TEXT NOT NULL,
    observer TEXT NOT NULL,
    observer_login TEXT,
    license TEXT NOT NULL,
    credit_line TEXT NOT NULL,
    short_credit TEXT NOT NULL,
    source_url TEXT NOT NULL,
    photo_url TEXT NOT NULL,
    inat_photo_id INTEGER NOT NULL,
    tags TEXT,
    score REAL NOT NULL
);
CREATE TABLE lookalike (
    species_id TEXT NOT NULL REFERENCES species(id),
    other_species_id TEXT NOT NULL REFERENCES species(id),
    one_line_difference TEXT NOT NULL
);
CREATE TABLE sound (
    id TEXT PRIMARY KEY,
    species_id TEXT NOT NULL REFERENCES species(id),
    rank INTEGER NOT NULL,
    kind TEXT NOT NULL,
    file TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    recordist TEXT NOT NULL,
    license TEXT NOT NULL,
    credit_line TEXT NOT NULL,
    short_credit TEXT NOT NULL,
    source_url TEXT NOT NULL,
    quality TEXT
);
CREATE TABLE set_definition (
    definition TEXT NOT NULL
);
CREATE TABLE stats (
    species_id TEXT PRIMARY KEY REFERENCES species(id),
    avibase_id TEXT,
    wingspan_cm REAL,
    wingspan_predicted INTEGER NOT NULL DEFAULT 0,
    mass_g REAL,
    diet TEXT,
    habitat TEXT,
    migration TEXT,
    nest TEXT,
    clutch_min REAL,
    clutch_max REAL,
    lifestyle TEXT,
    sources TEXT NOT NULL
);
CREATE TABLE fact (
    species_id TEXT NOT NULL REFERENCES species(id),
    rank INTEGER NOT NULL,
    text TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE TABLE lore (
    species_id TEXT PRIMARY KEY REFERENCES species(id),
    text TEXT NOT NULL,
    tagline TEXT NOT NULL,
    sources TEXT NOT NULL,
    title TEXT
);
CREATE TABLE pack_art (
    species_id TEXT PRIMARY KEY REFERENCES species(id),
    file TEXT NOT NULL,
    source_photo_ids TEXT NOT NULL,
    workflow_version TEXT NOT NULL
);
CREATE TABLE threatened (
    species_id TEXT PRIMARY KEY REFERENCES species(id),
    threatened INTEGER NOT NULL,
    iucn_category TEXT,
    source TEXT NOT NULL
);
CREATE TABLE family (
    species_id TEXT PRIMARY KEY REFERENCES species(id),
    order_name TEXT NOT NULL,
    family TEXT NOT NULL,
    group_word TEXT NOT NULL,
    family_word TEXT NOT NULL
);
CREATE TABLE patch (
    species_id TEXT PRIMARY KEY REFERENCES species(id),
    file TEXT NOT NULL,
    layers_file TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    ground TEXT NOT NULL,
    stitch_bounds TEXT NOT NULL,
    source_photo_ids TEXT NOT NULL,
    workflow_version TEXT NOT NULL
);
CREATE TABLE silhouette (
    species_id TEXT PRIMARY KEY REFERENCES species(id),
    file TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    source_photo_ids TEXT NOT NULL,
    workflow_version TEXT NOT NULL
);
CREATE TABLE cover (
    file TEXT NOT NULL,
    workflow_version TEXT NOT NULL,
    seed INTEGER NOT NULL,
    model TEXT NOT NULL
);
CREATE INDEX photo_species ON photo(species_id, rank);
CREATE INDEX sound_species ON sound(species_id, rank);
CREATE INDEX fact_species ON fact(species_id, rank);
"""
"""`set_definition` holds one row, the pack's set (`sets.py`) as the same JSON the index carries, so the two never
disagree. Every other schema-4 table has one row per species once its ticket fills it (several per species for
`fact`); `threatened` then has a row for every species, threatened or not, so an empty table still means "unknown".
`cover` (#114) has at most one row, the set's approved cover; empty means the pack has none. `patch` (#133) has a row
per species with an approved patch: `file` the colour on transparency (AVIF), `layers_file` the height, cord and stitch
order in its red, green and blue at half size (AVIF, 4:4:4), `width` and `height` the colour's, `ground` the bare
twill's "#RRGGBB", `stitch_bounds` the stitch layers' starts on the order's 0..255 as JSON. `silhouette` (#150) has a row
per species with an approved silhouette: `file` an opaque shape on transparency (PNG, luminance and alpha), which the app
tints, `width` and `height` its size. It came within schema 5, like `cover` within 4: a reader that doesn't know it never
opens it, and a pack written before it has no such table, which a reader takes as no silhouettes."""


@dataclass(frozen=True)
class ChosenPhoto:
    scored: ScoredPhoto
    original: Path
    """The downloaded original, which the lens and phone JPEGs are cut from."""

    @property
    def candidate(self) -> PhotoCandidate:
        return self.scored.candidate


@dataclass(frozen=True)
class Credit:
    """The attribution a photo record carries; every field is required, so a candidate that lacks one is an error."""

    observer: str
    license: str
    source_url: str

    @classmethod
    def of(cls, candidate: PhotoCandidate) -> "Credit":
        observer = attribution_name(candidate)
        license = candidate.normalized_license
        if observer is None or license is None or candidate.source_url is None:
            raise ValueError(f"photo {candidate.photo_id} lacks attribution; filter_candidates should have rejected it")
        return cls(observer=observer, license=license, source_url=candidate.source_url)

    @property
    def line(self) -> str:
        return credit_line(self.observer, self.license)

    @property
    def short(self) -> str:
        return short_credit(self.observer, self.license)


@dataclass
class SpeciesResult:
    entry: SpeciesEntry
    photos: list[ChosenPhoto]
    """Best first."""
    gap: bool
    candidates: int = 0
    rejected: dict[str, int] | None = None
    """Rejected candidates by `Rejection` value."""
    detected: int = 0
    description: Description | None = None
    sounds: SoundResult | None = None
    """None when the build skipped sounds; an empty result is a sound gap."""
    photo_window: str | None = None
    """For a pack whose photos come from windows of months (#216): the window the species' photos came from, the widest
    among them ("May to July", "April to August", "any month"), or "pinned" when the overrides chose them all."""
    unsuitable: dict[int, list[str]] | None = None
    """Chosen photos the builder found unsuitable, with why, kept because no window gave enough suitable ones."""


@dataclass
class WrittenPack:
    directory: Path
    database: Path
    archive: Path | None


def write_pack(
    definition: PackDefinition, results: list[SpeciesResult], out_dir: Path, built_at: str, archive_path: Path | None = None, card_set: dict | None = None,
    joined: dict[str, JoinedSpecies] | None = None, art: dict[str, Artwork] | None = None, facts: dict[str, list[Fact]] | None = None,
    lore: dict[str, Lore] | None = None, cover: Cover | None = None, patches: dict[str, Patch] | None = None, patch_versions: str = "",
    silhouettes: dict[str, Silhouette] | None = None, silhouette_version: str = "",
) -> WrittenPack:
    """`joined` is the joined stats, threatened flags and type lines by scientific name (`stats.join`); None leaves
    their tables empty. `art` is each species' pack art by species id (`pack_art.py`); only approved paintings are
    written. None (a build without art) writes an empty `pack_art` table and no art gaps. `facts` is each species' fact
    sheet by species id (`factsheet.py`) and `lore` its lore (`lore.py`), of which only the approved is written; None
    writes empty tables and, for the lore, no lore gaps. `cover` is the set's cover (`covers.py`), written only when
approved; None (a build without art) writes an empty `cover` table. `patches` is each species' patch (`patch_art.py`),
of which only the approved are written, as their colour and layers; `patch_versions` names the workflow and prompts they
were painted with. A build with patches writes no pack art. `silhouettes` is each species' silhouette (`silhouettes.py`),
of which only the approved whose photo is in the pack are written, since its credit names that photo; None writes an
empty `silhouette` table and reports nothing unreviewed."""
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "lens").mkdir(parents=True)
    (out_dir / "phone").mkdir()
    (out_dir / "sounds").mkdir()
    (out_dir / "art").mkdir()

    photo_rows = []
    for result in results:
        for rank, chosen in enumerate(result.photos):
            candidate = chosen.candidate
            credit = Credit.of(candidate)
            file_lens = f"lens/{candidate.photo_id}.jpg"
            file_phone = f"phone/{candidate.photo_id}.jpg"
            with Image.open(chosen.original) as opened:
                image = upright(opened)
                render_lens(image, chosen.scored.box).save(out_dir / file_lens, "JPEG", quality=JPEG_QUALITY, optimize=True)
                render_phone(image, chosen.scored.box).save(out_dir / file_phone, "JPEG", quality=JPEG_QUALITY, optimize=True)
            photo_rows.append(
                (
                    f"inat-{candidate.photo_id}",
                    result.entry.id,
                    rank,
                    file_lens,
                    file_phone,
                    credit.observer,
                    candidate.observer_login,
                    credit.license,
                    credit.line,
                    credit.short,
                    credit.source_url,
                    candidate.photo_url("original"),
                    candidate.photo_id,
                    None,
                    chosen.scored.score.total,
                )
            )

    sound_rows = []
    for result in results:
        for rank, chosen in enumerate(result.sounds.sounds if result.sounds else []):
            candidate = chosen.candidate
            file = f"sounds/{candidate.id}.m4a"
            shutil.copyfile(chosen.clip.path, out_dir / file)
            sound_rows.append(
                (
                    candidate.id, result.entry.id, rank, chosen.kind, file, chosen.clip.duration_ms, candidate.recordist, candidate.license,
                    candidate.credit_line, candidate.short_credit, candidate.source_url, candidate.quality,
                )
            )

    patch_rows = []
    for result in results:
        patch = (patches or {}).get(result.entry.id)
        if patch is None or not patch.ships:
            continue
        patch_rows.append(_write_patch(out_dir, result, patch, patch_versions))
    if patches is not None:
        art = None

    silhouette_rows = []
    shipped_silhouettes = {}
    for result in results:
        silhouette = (silhouettes or {}).get(result.entry.id)
        if silhouette is None or not silhouette.ships:
            continue
        if not set(silhouette.photos) <= {chosen.candidate.photo_id for chosen in result.photos}:
            log.error("the silhouette of %s stays out: its photo %s isn't in the pack, so it couldn't be credited", result.entry.common_name, list(silhouette.photos))
            continue
        silhouette_rows.append(_write_silhouette(out_dir, result, silhouette, silhouette_version))
        shipped_silhouettes[result.entry.id] = silhouette

    art_rows = []
    for result in results:
        artwork = (art or {}).get(result.entry.id)
        if artwork is None or not artwork.ships:
            continue
        file = f"art/{result.entry.id}.avif"
        with Image.open(artwork.file) as painting:
            painting.convert("RGB").save(out_dir / file, "AVIF", quality=ART_QUALITY)
        art_rows.append((result.entry.id, file, json.dumps(list(artwork.photos)), artwork.workflow))

    cover_row = None
    if cover is not None and cover.ships:
        with Image.open(cover.file) as painting:
            painting.convert("RGB").save(out_dir / COVER_FILE, "AVIF", quality=ART_QUALITY)
        cover_row = (COVER_FILE, cover.workflow, cover.seed, cover.model)

    fact_rows = [
        (result.entry.id, rank, fact.text, fact.source)
        for result in results for rank, fact in enumerate((facts or {}).get(result.entry.id, []))
    ]
    lore_rows = [
        (result.entry.id, written.text, written.tagline["text"], json.dumps(written.sources, separators=(",", ":")), written.shipped_title)
        for result in results if (written := (lore or {}).get(result.entry.id)) is not None and written.ships
    ]

    license_text = _license_text(definition, results, built_at, card_set, stats=bool(joined), art=art, facts=bool(fact_rows), lore=lore, cover=cover, patches=patches, silhouettes=shipped_silhouettes)
    (out_dir / "LICENSE").write_text(license_text)

    database = out_dir / "pack.sqlite"
    with closing(sqlite3.connect(database)) as db:
        db.executescript(SCHEMA)
        db.execute(
            "INSERT INTO pack VALUES (?, ?, ?, ?, ?, ?, ?)",
            (definition.id, definition.name, definition.region, definition.version, SCHEMA_VERSION, built_at, license_text),
        )
        db.executemany(
            "INSERT INTO species (id, scientific_name, common_name, birdnet_label, inat_taxon_id, wikipedia_url, summary, field_marks, size, habitat, description_source, sort_order)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (r.entry.id, r.entry.scientific_name, r.entry.common_name, r.entry.birdnet_label, r.entry.inat_taxon_id, r.entry.wikipedia_url, *_description_columns(r.description), order)
                for order, r in enumerate(results)
            ],
        )
        db.executemany("INSERT INTO photo VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", photo_rows)
        db.executemany("INSERT INTO sound VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", sound_rows)
        db.executemany("INSERT INTO pack_art VALUES (?, ?, ?, ?)", art_rows)
        db.executemany("INSERT INTO patch VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", patch_rows)
        db.executemany("INSERT INTO silhouette VALUES (?, ?, ?, ?, ?, ?)", silhouette_rows)
        db.executemany("INSERT INTO fact VALUES (?, ?, ?, ?)", fact_rows)
        db.executemany("INSERT INTO lore VALUES (?, ?, ?, ?, ?)", lore_rows)
        if cover_row is not None:
            db.execute("INSERT INTO cover VALUES (?, ?, ?, ?)", cover_row)
        if card_set is not None:
            db.execute("INSERT INTO set_definition VALUES (?)", (json.dumps(card_set, ensure_ascii=False, separators=(",", ":")),))
        if joined:
            _insert_joined(db, results, joined)
        db.commit()
        db.execute("VACUUM")

    (out_dir / "report.json").write_text(json.dumps(_report(definition, results, built_at, joined, art, lore, cover, patches, silhouettes, shipped_silhouettes), indent=2) + "\n")

    archive = None
    if archive_path is not None:
        archive = Path(archive_path)
        archive.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zipped:
            for path in sorted(out_dir.rglob("*")):
                if path.is_file():
                    zipped.write(path, path.relative_to(out_dir).as_posix())
    return WrittenPack(directory=out_dir, database=database, archive=archive)


def _insert_joined(db: sqlite3.Connection, results: list[SpeciesResult], joined: dict[str, JoinedSpecies]) -> None:
    """A stats row per species with stats (a known gap has none), a threatened row for every species, and the type line."""
    for result in results:
        species = joined[result.entry.scientific_name]
        if (stats := species.stats) is not None:
            db.execute(
                "INSERT INTO stats VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    result.entry.id, stats.avibase_id, stats.wingspan_cm, int(stats.wingspan_predicted), stats.mass_g, stats.diet, stats.habitat,
                    stats.migration, ",".join(stats.nest) or None, stats.clutch_min, stats.clutch_max, stats.lifestyle,
                    json.dumps(list(stats.sources), separators=(",", ":")),
                ),
            )
        threat = species.threat
        db.execute("INSERT INTO threatened VALUES (?, ?, ?, ?)", (result.entry.id, int(threat.threatened), threat.iucn_category, threat.source))
        if (line := species.type_line) is not None:
            db.execute("INSERT INTO family VALUES (?, ?, ?, ?, ?)", (result.entry.id, line.order, line.family, line.group_word, line.family_word))


def _description_columns(description: Description | None) -> tuple[str | None, str | None, str | None, str | None, str | None]:
    """summary, field_marks, size, habitat, description_source; NULL rather than empty text for what is missing."""
    if description is None:
        return (None, None, None, None, None)
    return tuple(value or None for value in (description.summary, description.field_marks, description.size, description.habitat, description.source))


def _license_text(
    definition: PackDefinition, results: list[SpeciesResult], built_at: str, card_set: dict | None = None, stats: bool = False, art: dict[str, Artwork] | None = None,
    facts: bool = False, lore: dict[str, Lore] | None = None, cover: Cover | None = None, patches: dict[str, Patch] | None = None, silhouettes: dict[str, Silhouette] | None = None,
) -> str:
    carried = {Credit.of(chosen.candidate).license for result in results for chosen in result.photos}
    lines = [
        f"{definition.name} species pack for BirdJournal (pack id {definition.id}, version {definition.version}, built {built_at})",
        "",
        "Photos come from iNaturalist Open Data (https://github.com/inaturalist/inaturalist-open-data). Each photo is",
        f"redistributed under the Creative Commons license its photographer chose on iNaturalist: {_one_of(carried)}",
        "(https://creativecommons.org/licenses/; the observation page below states the exact terms).",
        "Photographers retain copyright unless the photo is CC0. The crops in this pack are derived from the",
        "originals linked below.",
        *(["Crops of CC BY-SA photos are shared under CC BY-SA (https://creativecommons.org/licenses/by-sa/4.0/)."] if CC_BY_SA in carried else []),
        "",
        "Species names and the BirdNET labels are from the BirdNET+ label file (CC BY-SA 4.0, https://birdnet.cornell.edu).",
        "",
        "Species descriptions (summary, field marks, size and habitat) are adapted from the English Wikipedia articles",
        "listed under \"Text credits\", written by Wikipedia contributors and licensed CC BY-SA 4.0",
        "(https://creativecommons.org/licenses/by-sa/4.0/). Each link is the article revision the text was taken from.",
        "",
        "Sounds come from xeno-canto (https://xeno-canto.org) and, where xeno-canto had none, iNaturalist observation",
        "sounds. Each clip is an 8-second excerpt of the recording linked under \"Sound credits\", high-passed,",
        "loudness-normalized, faded and re-encoded, and is redistributed under the Creative Commons license its recordist",
        "chose, as named on its line (https://creativecommons.org/licenses/). Clips under a ShareAlike license are",
        "shared under that same license. Recordists retain copyright unless the recording is CC0.",
        "",
        *(_set_credits(card_set) if card_set else []),
        *(_stats_credits() if stats else []),
        *(_lore_credits(lore) if facts or lore else []),
        "Photo credits",
        "=============",
    ]
    for result in results:
        lines.append("")
        lines.append(f"{result.entry.common_name} ({result.entry.scientific_name})")
        for chosen in result.photos:
            credit = Credit.of(chosen.candidate)
            lines.append(f"  {credit.line} — {credit.source_url} — photo {chosen.candidate.photo_url('original')}")
    lines += ["", "Sound credits", "============="]
    for result in results:
        for chosen in result.sounds.sounds if result.sounds else []:
            lines.append(f"  {result.entry.common_name}, {chosen.kind}: {chosen.candidate.credit_line}")
    lines += _art_credits(results, art) if art else []
    lines += _patch_credits(results, patches) if patches else []
    lines += _silhouette_credits(results, silhouettes) if silhouettes else []
    lines += _cover_credits(cover) if cover is not None and cover.ships else []
    lines += ["", "Text credits", "============"]
    for result in results:
        if result.description and result.description.source:
            lines.append(f"  {result.entry.common_name} — {result.description.source}")
    return "\n".join(lines) + "\n"


def _write_patch(out_dir: Path, result: SpeciesResult, patch: Patch, versions: str) -> tuple:
    """One approved patch's colour and layers in `patch/`, and its row."""
    from packbuilder.patch_art import layers, trim_rim

    with Image.open(patch.file) as opened:
        made = layers(trim_rim(opened))
    folder = out_dir / "patch"
    folder.mkdir(exist_ok=True)
    colour, layered = f"patch/{result.entry.id}.avif", f"patch/{result.entry.id}-layers.avif"
    made.colour.save(out_dir / colour, "AVIF", quality=ART_QUALITY)
    packed = Image.merge("RGB", [made.height, made.cord, made.order])
    packed = packed.resize((round(packed.width * PATCH_LAYERS_SCALE), round(packed.height * PATCH_LAYERS_SCALE)), Image.LANCZOS)
    packed.save(out_dir / layered, "AVIF", quality=PATCH_LAYERS_QUALITY, subsampling="4:4:4")
    ground = "#{:02X}{:02X}{:02X}".format(*made.ground)
    return (result.entry.id, colour, layered, made.colour.width, made.colour.height, ground, json.dumps(list(made.bounds)),
            json.dumps(list(patch.photos)), versions)


def _write_silhouette(out_dir: Path, result: SpeciesResult, silhouette: Silhouette, version: str) -> tuple:
    """One approved silhouette in `silhouette/`, and its row."""
    folder = out_dir / "silhouette"
    folder.mkdir(exist_ok=True)
    file = f"silhouette/{result.entry.id}.png"
    shutil.copyfile(silhouette.file, out_dir / file)
    with Image.open(silhouette.file) as opened:
        width, height = opened.size
    return (result.entry.id, file, width, height, json.dumps(list(silhouette.photos)), version)


def _silhouette_credits(results: list[SpeciesResult], silhouettes: dict[str, Silhouette]) -> list[str]:
    """Silhouettes (#150): each is a derivative of the pack photo it names, by way of its AI isolated bird."""
    lines = [
        "",
        "Silhouettes",
        "===========",
        "",
        "Each species' silhouette in silhouette/ is the outline of its bird in the photo of that species named below, whose",
        "photographer and license are as in the photo credits, isolated from that photo by FLUX.3 Image Klein (Black Forest Labs,",
        "FLUX Kommunity License; https://bfl.ai/legal) and reviewed by hand; the silhouette is a derivative of the photo, credited",
        "the same way. Silhouettes from CC BY-SA photos are shared under CC BY-SA (https://creativecommons.org/licenses/by-sa/4.0/).",
        "",
    ]
    for result in results:
        silhouette = silhouettes.get(result.entry.id)
        if silhouette is None:
            continue
        photos = {chosen.candidate.photo_id: chosen for chosen in result.photos}
        for chosen in (photos[photo_id] for photo_id in silhouette.photos):
            lines.append(f"  {result.entry.common_name}: shape taken from photo {chosen.candidate.photo_id}, {Credit.of(chosen.candidate).line} — {chosen.candidate.source_url}")
    return lines


def _patch_credits(results: list[SpeciesResult], patches: dict[str, Patch]) -> list[str]:
    """Patch art (issue #133): AI illustrations (ADR-0007), each derived from the pack photo it names."""
    shipped = [(result, patches[result.entry.id]) for result in results if result.entry.id in patches and patches[result.entry.id].ships]
    if not shipped:
        return []
    lines = [
        "",
        "Patch art",
        "=========",
        "",
        "Each species' embroidered patch in patch/ is an AI illustration painted by FLUX.3 Image Klein (Black Forest Labs, FLUX",
        "Kommunity License; https://bfl.ai/legal) and reviewed by hand, its layers (light and stitching) derived from it. Each is",
        "painted from the photo of that species named below, whose photographer and license are as in the photo credits; the",
        "patch is a derivative of it, credited the same way. Patches from CC BY-SA photos are shared under CC BY-SA",
        "(https://creativecommons.org/licenses/by-sa/4.0/).",
        "",
    ]
    for result, patch in shipped:
        photos = {chosen.candidate.photo_id: chosen for chosen in result.photos}
        for chosen in (photos[photo_id] for photo_id in patch.photos if photo_id in photos):
            lines.append(f"  {result.entry.common_name}: painted from photo {chosen.candidate.photo_id}, {Credit.of(chosen.candidate).line} — {chosen.candidate.source_url}")
    return lines


def _art_credits(results: list[SpeciesResult], art: dict[str, Artwork]) -> list[str]:
    """Pack art (issue #57): AI illustrations (ADR-0007), each derived from the pack photo it names, under that photo's
    license (ShareAlike passing on), or painted from text alone."""
    shipped = [(result, art[result.entry.id]) for result in results if result.entry.id in art and art[result.entry.id].ships]
    if not shipped:
        return []
    lines = [
        "",
        "Pack art",
        "========",
        "",
        "Each species' card art in art/ is an AI illustration painted by FLUX.3 Image Klein (Black Forest Labs, FLUX Kommunity",
        "License; https://bfl.ai/legal) and reviewed by hand. Each is painted from the photo of that species named below, whose",
        "photographer and license are as in the photo credits; the painting is a derivative of it, credited the same way.",
        "Paintings from CC BY-SA photos are shared under CC BY-SA (https://creativecommons.org/licenses/by-sa/4.0/). A painting",
        "with no photo was painted from a text description alone.",
        "",
    ]
    for result, artwork in shipped:
        photos = {chosen.candidate.photo_id: chosen for chosen in result.photos}
        sources = [photos[photo_id] for photo_id in artwork.photos if photo_id in photos]
        if sources:
            for chosen in sources:
                lines.append(f"  {result.entry.common_name}: painted from photo {chosen.candidate.photo_id}, {Credit.of(chosen.candidate).line} — {chosen.candidate.source_url}")
        else:
            lines.append(f"  {result.entry.common_name}: painted from a text description, no photo")
    return lines


def _cover_credits(cover: Cover) -> list[str]:
    """The set's cover (issue #114): an AI illustration of the edition theme, painted from text with no photo."""
    return [
        "",
        "Set cover",
        "=========",
        "",
        f"The set's cover ({COVER_FILE}) is an AI illustration, not a photograph: a landscape painted from the edition theme",
        f"\"{cover.theme}\" alone, with no photo, by {cover.model} (Black Forest Labs, FLUX Kommunity License;",
        f"https://bfl.ai/legal), workflow {cover.workflow}, seed {cover.seed}, and reviewed by hand. It is illustrative, not",
        "a map, and not a record of where any bird was seen.",
    ]


def _set_credits(card_set: dict) -> list[str]:
    """Where the set's order and boundary come from (issue #54)."""
    return [
        f"The set's taxonomic order (the collector numbers) follows the {card_set['taxonomy']} by Gill, Donsker and",
        "Rasmussen (https://www.worldbirdnames.org, CC BY 3.0, https://creativecommons.org/licenses/by/3.0/). The region",
        "boundary is simplified from:",
        *(f"  {region['name']}: {region['source']}" for region in card_set["regions"]),
        "",
    ]


def _stats_credits() -> list[str]:
    """Where the card stats come from (issue #55)."""
    return [
        "The card stats (wingspan, weight, diet, habitat, migration, nest, clutch and lifestyle), the threatened flag and",
        f"the type line's family come from these datasets, each licensed {STATS_LICENSE}:",
        *(f"  {dataset.title}: {dataset.citation}. {dataset.url}" for dataset in DATASETS),
        "Wingspans marked as predicted are the wingspan database's estimate from wing length. Habitat, migration, diet",
        "and lifestyle are AVONET's categories; nest, clutch, flightlessness and the IUCN Red List category are BIRDBASE's.",
        "",
    ]


def _lore_credits(lore: dict[str, Lore] | None) -> list[str]:
    """The fact sheet and the lore (issue #56); the lore's paragraph only when the pack ships some."""
    models = sorted({written.model for written in (lore or {}).values() if written.ships})
    titled = any(written.shipped_title for written in (lore or {}).values())
    facts = [
        "Each species' fact sheet is its stats (above) told as short sentences, and sentences taken from its English",
        "Wikipedia article at the revision listed under \"Text credits\" (Wikipedia contributors, CC BY-SA 4.0,",
        "https://creativecommons.org/licenses/by-sa/4.0/).",
        "",
    ]
    if not models:
        return facts
    return facts[:-1] + [
        f"The lore and its tagline were written from the fact sheet alone by Claude ({', '.join(models)}, Anthropic), each",
        "sentence citing the facts it rests on, and reviewed by hand. As an adaptation of the Wikipedia text, the lore is",
        "shared under CC BY-SA 4.0, credited to the article revisions listed under \"Text credits\".",
        *([
            "Each story title was written the same way, from the facts it cites, reviewed by hand and shared under the same",
            "license.",
        ] if titled else []),
        "",
    ]


def _one_of(licenses: set[str]) -> str:
    """The licenses in iNaturalist's order, as "CC0, CC BY or CC BY-SA"."""
    ordered = [license for license in INAT_CODES if license in licenses] or ["none"]
    return ordered[0] if len(ordered) == 1 else ", ".join(ordered[:-1]) + f" or {ordered[-1]}"


def _report(
    definition: PackDefinition, results: list[SpeciesResult], built_at: str, joined: dict[str, JoinedSpecies] | None = None, art: dict[str, Artwork] | None = None,
    lore: dict[str, Lore] | None = None, cover: Cover | None = None, patches: dict[str, Patch] | None = None,
    silhouettes: dict[str, Silhouette] | None = None, shipped_silhouettes: dict[str, Silhouette] | None = None,
) -> dict:
    report = {
        "pack": definition.id,
        "version": definition.version,
        "built_at": built_at,
        # A build of some of the pack's birds (`packbuilder build --only`, #215) is not the pack: never pinned or published.
        **({"partial": {"species": len(results), "listed": definition.listed}} if definition.partial else {}),
        "species": {
            r.entry.id: {
                "common_name": r.entry.common_name,
                "candidates": r.candidates,
                "rejected": r.rejected or {},
                "detected": r.detected,
                "photos": len(r.photos),
                "gap": r.gap,
                "chosen": [chosen.candidate.photo_id for chosen in r.photos],
                **({"photo_window": r.photo_window} if r.photo_window else {}),
                **({"unsuitable": {str(photo_id): why for photo_id, why in r.unsuitable.items()}} if r.unsuitable else {}),
                "description": r.description.source if r.description and r.description.source else None,
                **({"sounds": {"chosen": {s.kind: s.id for s in r.sounds.sounds}, "rejected": r.sounds.rejections}} if r.sounds is not None else {}),
                **({"art": {"review": art[r.entry.id].review, "photos": list(art[r.entry.id].photos)}} if art and r.entry.id in art else {}),
            }
            for r in results
        },
        "gaps": {
            "photos": [r.entry.id for r in results if r.gap],
            "descriptions": [r.entry.id for r in results if r.description is None],
            # Only species whose sounds were looked for: a --no-sounds build has no sound gaps, it has no sounds.
            "sounds": [r.entry.id for r in results if r.sounds is not None and r.sounds.gap],
            # Known gaps of the stats join (stats/fixes.json); a build without the join has none.
            "stats": [r.entry.id for r in results if joined and joined[r.entry.scientific_name].stats is None],
        },
    }
    if art is not None:
        # Gaps are the reviewed ones (no art, on purpose); unreviewed art, or art that failed to paint, is not shipped
        # and is no gap: a pack with any is not ready to publish.
        report["gaps"]["art"] = [r.entry.id for r in results if r.entry.id in art and art[r.entry.id].is_gap]
        report["unreviewed"] = {"art": [r.entry.id for r in results if r.entry.id not in art or not art[r.entry.id].settled]}
    if patches is not None:
        # Patches (#133): a reviewed gap is no patch on purpose; one not approved, or that failed, isn't shipped, and a
        # pack with any is not ready to publish.
        report["gaps"]["patches"] = [r.entry.id for r in results if r.entry.id in patches and patches[r.entry.id].review == "gap"]
        report.setdefault("unreviewed", {})["patches"] = [r.entry.id for r in results if r.entry.id not in patches or not patches[r.entry.id].settled]
    if silhouettes is not None:
        # Silhouettes (#150): a reviewed gap keeps the glyph on purpose; one not approved, or whose photo left the pack,
        # isn't shipped either, and a pack with any is not ready to publish.
        report["gaps"]["silhouettes"] = [r.entry.id for r in results if r.entry.id in silhouettes and silhouettes[r.entry.id].review == "gap"]
        report.setdefault("unreviewed", {})["silhouettes"] = [
            r.entry.id for r in results
            if r.entry.id not in (shipped_silhouettes or {}) and not (r.entry.id in silhouettes and silhouettes[r.entry.id].review == "gap")
        ]
    if cover is not None:
        # The set's cover (#114): a pack whose cover isn't approved ships without one, and isn't ready to publish.
        report["cover"] = {"review": cover.review, "ships": cover.ships, "seed": cover.seed}
    if lore is not None:
        # Lore not approved yet, or not written (no fact sheet, or every draft failed its checks): not shipped, and a
        # pack with any is not ready to publish.
        report.setdefault("unreviewed", {})["lore"] = [r.entry.id for r in results if r.entry.id not in lore or not lore[r.entry.id].ships]
        # Shipped lore whose story title is not approved yet, or not written (#113): the lore ships without one.
        report["unreviewed"]["titles"] = [r.entry.id for r in results if r.entry.id in lore and lore[r.entry.id].ships and not lore[r.entry.id].shipped_title]
    return report
