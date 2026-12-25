"""Runs the whole build for one pack definition (see the package docstring for the steps)."""

from __future__ import annotations

import logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Protocol

from PIL import Image

from packbuilder.candidates import MetadataSource, PhotoCandidate, filter_candidates
from packbuilder.crops import LENS_HEIGHT, LENS_PADDING, LENS_WIDTH, upright
from packbuilder.definition import DEFAULT_PHOTOS_PER_SPECIES, PackDefinition, SpeciesEntry, load_overrides
from packbuilder.descriptions import Description
from packbuilder.detector import Detection
from packbuilder.download import fetch_photo
from packbuilder.geometry import Box
from packbuilder.licenses import PHOTO_LICENSES
from packbuilder.scoring import score_crop
from packbuilder.selection import Overrides, ScoredPhoto, select_photos
from packbuilder.sounds import SoundPicker
from packbuilder.stats import JoinedSpecies
from packbuilder.suitability import unsuitable
from packbuilder.writer import ChosenPhoto, SpeciesResult, WrittenPack, write_pack

if TYPE_CHECKING:
    from packbuilder.factsheet import Fact
    from packbuilder.lore import LoreWriter
    from packbuilder.covers import CoverPainter
    from packbuilder.pack_art import PackArtist
    from packbuilder.patch_art import PatchArtist
    from packbuilder.silhouettes import SilhouetteMaker

log = logging.getLogger("packbuilder")

# Birds smaller than this fraction of the frame make a soft lens crop even from a 2048-pixel original.
MIN_BIRD_AREA = 0.02
# Below this sharpness (see scoring.py) a crop is motion blur or out of focus; area and a dark background would
# otherwise carry it into the top five.
MIN_SHARPNESS = 0.4
# The bird's padded box (1.4 × the bird) must reach the lens crop's height in the original, or the lens JPEG would be
# upscaled: about 263 pixels.
MIN_BIRD_PIXELS = round(LENS_HEIGHT / (1 + 2 * LENS_PADDING))

FULL_FRAME = Box(0.0, 0.0, 1.0, 1.0)

PINNED = "pinned"
"""The photo window of a species whose photos the overrides all chose."""

# Photos of one observation the shortlist may take: the best of two frames is worth a download, the rest of a burst
# crowds out older observations.
PHOTOS_PER_OBSERVATION = 2

MIN_PHOTOS = 3
"""Fewer chosen photos than this is a species' gap: the build's default (`--min-photos`) and the photo sheets' flag."""


class Detector(Protocol):
    def detect(self, image: Image.Image) -> list[Detection]: ...


class DescriptionSource(Protocol):
    def describe(self, entry: SpeciesEntry, trust_article: bool = False) -> Description | None: ...

    def article(self, entry: SpeciesEntry, trust_article: bool = False) -> tuple[str, str] | None:
        """The article the description came from, as (plain-text extract, revision link): the fact sheet's source."""


PhotoFetcher = Callable[[PhotoCandidate, Path, str], Path | None]
"""(candidate, cache_dir, size) -> local path, or None when the photo is gone; `download.fetch_photo` in production."""


@dataclass
class BuildOptions:
    cache_dir: Path
    out_dir: Path
    candidate_limit: int = 60
    """How many license-cleared candidates per species are downloaded and run through the detector."""
    min_photos: int = MIN_PHOTOS
    """Fewer chosen photos than this is a logged gap."""
    max_photos: int | None = None
    """Photos kept per species; None keeps as many as the definition says (`photos_per_species`: five, or three)."""
    archive_path: Path | None = None
    built_at: str | None = None
    fetch: PhotoFetcher = field(default=fetch_photo)
    download_workers: int = 8
    """Concurrent downloads of a species' `large` renditions; the Open Data bucket is the slow step of a big pack."""
    photo_licenses: frozenset[str] = PHOTO_LICENSES
    """The licenses a photo may carry (canonical spellings); the API metadata source must be asked for the same set."""


def build_pack(
    definition: PackDefinition, overrides_path: Path, metadata: MetadataSource, detector: Detector, options: BuildOptions, descriptions: DescriptionSource | None = None,
    sounds: SoundPicker | None = None, card_set: dict | None = None, joined: dict[str, JoinedSpecies] | None = None, artist: PackArtist | None = None,
    art_sheets: Path | None = None, lore: LoreWriter | None = None, lore_review: Path | None = None, cover_painter: CoverPainter | None = None,
    patch_artist: PatchArtist | None = None, silhouette_maker: SilhouetteMaker | None = None, reference_picker: PackArtist | None = None,
    export_references: Path | None = None,
) -> WrittenPack:
    """`card_set` is the pinned set definition (`sets.py`) the pack carries; None writes an empty set table. `joined` is
    the joined stats, threatened flags and type lines (`stats.join`); None leaves their tables empty. `artist` paints
    the pack art the lock lacks once the photos are chosen (issue #57) and draws its contact sheets into `art_sheets`;
    None builds a pack without art. Every species gets its fact sheet (issue #56), and `lore` writes the lore the lore
    lock lacks from it and its review file into `lore_review`; None builds a pack without lore. `cover_painter` paints
    the set's cover the cover lock lacks (issue #114) and draws its contact sheet into `art_sheets` too; None builds a
    pack without a cover. `patch_artist` paints the patches the patch lock lacks (issue #133) and draws their contact
    sheets into `art_sheets`/patches; a pack with patches has no pack art. `silhouette_maker` derives the silhouettes the
    silhouette lock lacks from the cached isolated birds (#150) and draws their contact sheets into `art_sheets`/silhouettes.
    `reference_picker` first picks and isolates the reference bird of every species the pack-art lock has none for (#58),
    which the patches and the silhouettes are made from; it paints no pack art. With `export_references` it isolates nothing:
    it saves the crops of the birds still to isolate and lists them in that file, for `packbuilder isolate` on the box."""
    raw_overrides = load_overrides(overrides_path)
    if options.max_photos is None:
        options = replace(options, max_photos=definition.photos_per_species)
    shared = shared_photo_ids(definition.species, metadata)
    if shared:
        log.info("%d photos belong to observations of two or more species of the pack; none is chosen", len(shared))
    results = [
        build_species(entry, Overrides.from_mapping(raw_overrides.get(entry.scientific_name, {})), metadata, detector, options, descriptions, shared, sounds)
        for entry in definition.species
    ]
    if sounds is not None:
        sounds.lock.write(keep_others=definition.partial)
    art = None
    if artist is not None:
        art = artist.paint(results)
        if art_sheets is not None:
            sheets = artist.sheets(results, art, art_sheets)
            log.info("pack art contact sheets: %s", ", ".join(str(sheet) for sheet in sheets))
    if reference_picker is not None and export_references is not None:
        import json

        export_references.parent.mkdir(parents=True, exist_ok=True)
        export_references.write_text(json.dumps(reference_picker.export_references(results), indent=1) + "\n")
    elif reference_picker is not None:
        reference_picker.isolate_references(results)
    # The sheets' numbers are places in the whole pack's list, which a build of some of its birds keeps (#215).
    numbers = {entry.id: definition.number(entry.id) for entry in definition.species}
    patches = None
    if patch_artist is not None:
        ids = [r.entry.id for r in results]
        patches = patch_artist.paint(ids)
        if art_sheets is not None:
            sheets = patch_artist.sheets(ids, patches, art_sheets / "patches", numbers=numbers)
            log.info("patch contact sheets: %s", ", ".join(str(sheet) for sheet in sheets))
    silhouettes = None
    if silhouette_maker is not None:
        ids = [r.entry.id for r in results]
        silhouettes = silhouette_maker.make(ids)
        if art_sheets is not None:
            sheets = silhouette_maker.sheets(ids, silhouettes, art_sheets / "silhouettes", numbers=numbers)
            log.info("silhouette contact sheets: %s", ", ".join(str(sheet) for sheet in sheets))
    cover = None
    if cover_painter is not None:
        cover = cover_painter.paint()
        if art_sheets is not None and (sheet := cover_painter.sheet(art_sheets, (card_set or {}).get("edition", {}).get("name", ""))):
            log.info("set cover contact sheet: %s", sheet)
    facts = fact_sheets(results, raw_overrides, joined, descriptions)
    written_lore = None
    if lore is not None:
        written_lore = lore.write([(r.entry.id, r.entry.common_name, r.entry.scientific_name) for r in results], facts)
        # The pack ships the facts the lore was written from, so the two never disagree.
        facts.update({species_id: list(entry.facts) for species_id, entry in written_lore.items()})
        if lore_review is not None:
            from packbuilder.lore import review_sheet

            log.info("lore review: %s", review_sheet(lore.lock, lore_review, definition.name, [r.entry.id for r in results]))
    built_at = options.built_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    written = write_pack(definition, results, options.out_dir, built_at=built_at, archive_path=options.archive_path, card_set=card_set, joined=joined, art=art,
                         facts=facts, lore=written_lore, cover=cover, patches=patches,
                         patch_versions=f"{patch_artist.workflow.tag} patch-prompts@{patch_artist.prompts.version}" if patch_artist else "",
                         silhouettes=silhouettes, silhouette_version=silhouette_maker.version if silhouette_maker else "")
    gaps = [r.entry.common_name for r in results if r.gap]
    undescribed = [r.entry.common_name for r in results if r.description is None]
    silent = [r.entry.common_name for r in results if r.sounds is not None and r.sounds.gap]
    unreviewed = [r.entry.common_name for r in results if art is not None and patches is None and not (r.entry.id in art and art[r.entry.id].settled)]
    unreviewed_patches = [r.entry.common_name for r in results if patches is not None and not (r.entry.id in patches and patches[r.entry.id].settled)]
    unreviewed_silhouettes = [r.entry.common_name for r in results if silhouettes is not None and not (r.entry.id in silhouettes and silhouettes[r.entry.id].settled)]
    unapproved_lore = [r.entry.common_name for r in results if written_lore is not None and not (r.entry.id in written_lore and written_lore[r.entry.id].ships)]
    untitled = [species_id for species_id, entry in (written_lore or {}).items() if entry.ships and not entry.shipped_title]
    log.info(
        "wrote %s (%d species, %d photos, %d sounds%s%s%s%s%s%s%s%s%s)",
        written.directory, len(results), sum(len(r.photos) for r in results), sum(len(r.sounds.sounds) for r in results if r.sounds),
        f", {sum(a.ships for a in art.values())} paintings" if art is not None and patches is None else f", {sum(p.ships for p in patches.values())} patches" if patches is not None else "",
        f"; photo gaps: {', '.join(gaps)}" if gaps else "",
        f"; no description: {', '.join(undescribed)}" if undescribed else "",
        f"; no sound: {', '.join(silent)}" if silent else "",
        f"; art not approved yet: {len(unreviewed)} species" if unreviewed else "",
        f"; patches not approved yet: {len(unreviewed_patches)} species" if unreviewed_patches else "",
        f"; silhouettes not approved yet: {len(unreviewed_silhouettes)} species" if unreviewed_silhouettes else "",
        f"; lore not approved yet: {len(unapproved_lore)} species" if unapproved_lore else "",
        f"; story title not approved yet: {len(untitled)} species" if untitled else "",
    )
    if cover is not None and not cover.ships:
        log.info("the set's cover is %s: the pack has none", cover.review)
    return written


def fact_sheets(results: list[SpeciesResult], raw_overrides: dict, joined: dict[str, JoinedSpecies] | None, descriptions: DescriptionSource | None) -> dict[str, list[Fact]]:
    """Each species' fact sheet by id: its stats, and its article's facts when its description came from the article
    (a fully hand-written description, or none, means the article was not to be trusted)."""
    from packbuilder.factsheet import fact_sheet

    sheets = {}
    for result in results:
        article = None
        if descriptions is not None and result.description is not None and result.description.source:
            trust = Overrides.from_mapping(raw_overrides.get(result.entry.scientific_name, {})).trust_article
            article = descriptions.article(result.entry, trust_article=trust)
        sheets[result.entry.id] = fact_sheet((joined or {}).get(result.entry.scientific_name), article)
    return sheets


def shared_photo_ids(species: list[SpeciesEntry], metadata: MetadataSource) -> frozenset[int]:
    """Photos attached to observations of more than one species of the pack: one picture of an avocet among pintails
    serves both observations. The detector's box may be either bird, so the photo is a card for neither (and the pack
    keys its photos by iNaturalist id, so it could not be both). The metadata is cached, so this pass costs no
    downloads beyond the ones the build makes anyway."""
    owners: dict[int, set[int]] = {}
    for entry in species:
        for candidate in metadata.candidates_for(entry.inat_taxon_id):
            owners.setdefault(candidate.photo_id, set()).add(entry.inat_taxon_id)
    return frozenset(photo_id for photo_id, taxa in owners.items() if len(taxa) > 1)


def build_species(entry: SpeciesEntry, overrides: Overrides, metadata: MetadataSource, detector: Detector, options: BuildOptions, descriptions: DescriptionSource | None = None, shared: frozenset[int] = frozenset(), sounds: SoundPicker | None = None) -> SpeciesResult:
    log.info("%s (%s)", entry.common_name, entry.scientific_name)
    description = describe(entry, overrides, descriptions)
    sound_result = sounds.pick(entry, overrides.sounds) if sounds is not None else None
    if sound_result is not None and sound_result.gap:
        log.warning("  SOUND GAP: no clip for %s", entry.common_name)
    # A source with photo windows (#216: North America's May to July, then April to August, then any month) picks by
    # suitability and widens a bird its window can't give enough suitable photos of; any other source picks as before.
    labels = metadata.window_labels
    windowed = len(labels) > 1
    maximum = options.max_photos or DEFAULT_PHOTOS_PER_SPECIES
    limit = overrides.candidate_limit or options.candidate_limit
    scored: list[ScoredPhoto] = []
    came_from: dict[int, int] = {}
    notes: dict[int, list[str]] = {}
    seen: set[int] = set()
    total = Counter()
    rejected: Counter = Counter()

    def take(pool: list[PhotoCandidate], window: int) -> None:
        """Filters, shortlists, detects and scores a window's candidates into `scored`."""
        pool = [c for c in pool if c.photo_id not in seen]
        seen.update(c.photo_id for c in pool)
        filtered = filter_candidates(pool, options.photo_licenses)
        rejected.update({reason.value: count for reason, count in filtered.rejected.items()})
        total["candidates"] += len(pool)
        log.info("  %d candidates, %d cleared, rejected %s", len(pool), len(filtered.kept), {reason.value: count for reason, count in filtered.rejected.items()} or "none")
        # An excluded photo takes its observation with it: the other pictures of a dead or hand-held bird are no better.
        excluded_observations = {c.source_url for c in filtered.kept if c.photo_id in overrides.exclude}
        shortlist = per_observation([
            c for c in filtered.kept
            if c.photo_id not in overrides.exclude and c.source_url not in excluded_observations and c.photo_id not in shared
        ])[:limit]
        shortlist += [c for c in filtered.kept if overrides.forces(c.photo_id) and c not in shortlist]
        if window == 0:
            missing = set(overrides.include) - {c.photo_id for c in filtered.kept}
            if missing:
                log.warning("  override includes %s, not among the cleared candidates", sorted(missing))
        detected = blurred = small = 0
        before = len(scored)
        for candidate, path in zip(shortlist, prefetch(shortlist, options)):
            if path is None:
                continue
            if too_small_for_lens(candidate) and not overrides.forces(candidate.photo_id):
                small += 1
                continue
            with Image.open(path) as opened:
                image = upright(opened)
                detections = detector.detect(image)
                if detections:
                    detected += 1
                    box = detections[0].box
                    too_small = box.area < MIN_BIRD_AREA or bird_pixels(candidate, image.size, box) < MIN_BIRD_PIXELS
                    if too_small and not overrides.forces(candidate.photo_id):
                        continue
                elif overrides.forces(candidate.photo_id):
                    box = FULL_FRAME  # forced in without a detection: keep the whole frame
                else:
                    continue
                score = score_crop(image, box)
                if score.sharpness < MIN_SHARPNESS and not overrides.forces(candidate.photo_id):
                    blurred += 1
                    continue
                scored.append(ScoredPhoto(candidate=candidate, box=box, score=score))
                came_from[candidate.photo_id] = window
                if windowed and not overrides.forces(candidate.photo_id):
                    notes[candidate.photo_id] = unsuitable(candidate, box, entry.inat_taxon_id)
        total["detected"] += detected
        log.info("  %d originals under the card size, %d with a bird, %d too blurred, %d scored", small, detected, blurred, len(scored) - before)

    def select():
        return select_photos(scored, overrides, minimum=options.min_photos, maximum=maximum, last=frozenset(photo_id for photo_id, why in notes.items() if why))

    def suitable(selection) -> int:
        return sum(1 for photo in selection.chosen if not notes.get(photo.candidate.photo_id))

    take(metadata.candidates_for(entry.inat_taxon_id), 0)
    selection = select()
    window = 0
    while windowed and suitable(selection) < maximum and window + 1 < len(labels):
        log.info("  %d suitable photos of %d scored through %s; widening to %s", suitable(selection), len(scored), labels[window], labels[window + 1])
        window += 1
        take(metadata.candidates_in_window(entry.inat_taxon_id, window), window)
        selection = select()
    photo_window = None
    kept_unsuitable: dict[int, list[str]] = {}
    if windowed:
        free = [came_from[photo.candidate.photo_id] for photo in selection.chosen if not overrides.forces(photo.candidate.photo_id)]
        photo_window = labels[max(free)] if free else PINNED if selection.chosen else labels[window]
        kept_unsuitable = {photo.candidate.photo_id: notes[photo.candidate.photo_id] for photo in selection.chosen if notes.get(photo.candidate.photo_id)}
        log.info("  photos from: %s%s", photo_window, "".join(f"; {photo_id} kept though {', '.join(why)}" for photo_id, why in kept_unsuitable.items()))
    photos: list[ChosenPhoto] = []
    for photo in selection.chosen:
        original = options.fetch(photo.candidate, options.cache_dir, "original")
        if original is None:
            log.warning("  original of %s unavailable; skipped", photo.candidate.photo_id)
            continue
        photos.append(ChosenPhoto(scored=photo, original=original))
    for chosen in photos:
        s = chosen.scored.score
        log.info("  chose %d  total %.2f (area %.2f, dark %.2f, sharp %.2f)  %s", chosen.candidate.photo_id, s.total, s.bird_area, s.background_darkness, s.sharpness, chosen.candidate.source_url)
    gap = len(photos) < options.min_photos
    if gap:
        log.warning("  GAP: only %d photos for %s", len(photos), entry.common_name)
    return SpeciesResult(entry=entry, photos=photos, gap=gap, candidates=total["candidates"], rejected=dict(rejected), detected=total["detected"], description=description, sounds=sound_result,
                         photo_window=photo_window, unsuitable=kept_unsuitable or None)


def per_observation(candidates: list[PhotoCandidate]) -> list[PhotoCandidate]:
    """The first `PHOTOS_PER_OBSERVATION` photos of each observation, in candidate order. Only one photo per
    observation is chosen, and a prolific observer's burst of near-identical frames would otherwise fill the shortlist
    (issue #50: 48 of the first 60 open-license Red-tailed Hawk photos were 12 observations by one observer)."""
    taken: dict[str | None, int] = {}
    kept = []
    for candidate in candidates:
        count = taken.get(candidate.source_url, 0)
        if count < PHOTOS_PER_OBSERVATION:
            kept.append(candidate)
            taken[candidate.source_url] = count + 1
    return kept


def describe(entry: SpeciesEntry, overrides: Overrides, descriptions: DescriptionSource | None) -> Description | None:
    """The species' description: the source's text with the override fields written over it, the override fields
    alone when the source has nothing, None when neither has anything."""
    derived = descriptions.describe(entry, trust_article=overrides.trust_article) if descriptions is not None else None
    if overrides.description:
        base = derived or Description.empty()
        return base.replaced(overrides.description)
    return derived


def prefetch(candidates: list[PhotoCandidate], options: BuildOptions) -> list[Path | None]:
    """The `large` rendition of every candidate, downloaded `download_workers` at a time, in candidate order."""
    with ThreadPoolExecutor(max_workers=max(1, options.download_workers)) as pool:
        return list(pool.map(lambda candidate: options.fetch(candidate, options.cache_dir, "large"), candidates))


def too_small_for_lens(candidate: PhotoCandidate) -> bool:
    """Whether the original (by the metadata's dimensions) is narrower or shorter than the lens crop, so any crop of it
    would be upscaled into the card; unknown dimensions are checked later against the bird box."""
    return bool(candidate.width and candidate.height) and (candidate.width < LENS_WIDTH or candidate.height < LENS_HEIGHT)


def bird_pixels(candidate: PhotoCandidate, large_size: tuple[int, int], box: Box) -> float:
    """The bird box's longer side in pixels of the original photo (the metadata's dimensions, or twice the `large`
    rendition when they are unknown)."""
    width, height = (candidate.width, candidate.height) if candidate.width and candidate.height else (large_size[0] * 2, large_size[1] * 2)
    return max((box.x1 - box.x0) * width, (box.y1 - box.y0) * height)
