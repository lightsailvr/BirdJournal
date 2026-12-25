"""`packbuilder build <definition-dir> --out <pack-dir>`: builds one pack from its definition folder.
`packbuilder set <definition-dir>`: builds the pack's set definition into set.json beside pack.json (`sets.py`).
`packbuilder art-review <definition-dir> ...`: records the maintainer's review of the pack art in art.lock.json (`pack_art.py`).
`packbuilder silhouettes <definition-dir>`: derives the silhouettes silhouette.lock.json lacks from the cached isolated birds and draws their contact sheets (`silhouettes.py`).
`packbuilder silhouette-review <definition-dir>`: records the maintainer's review of them, by the sheets' numbers.
`packbuilder hero-sheets <definition-dir>`: draws the review of every species' first photo as a bird's profile shows it, and the proposed replacements (`hero_photos.py`).
`packbuilder hero-candidates <definition-dir> --species <numbers>`: draws the best of the cached wider pool, for choosing a replacement.
`packbuilder hero-review <definition-dir>`: records proposals, and the maintainer's answer to them by the sheets' numbers.
`packbuilder cover <definition-dir>`: paints the set's cover candidates the cover lock lacks and draws their contact sheet (`covers.py`).
`packbuilder cover-review <definition-dir> --approve <n> | --reject`: records the maintainer's choice of cover in cover.lock.json.
`packbuilder bundle-covers`: writes every approved cover into the app's `Pack` target (`covers.py`, issue #150).
`packbuilder mascot`: paints the mascot patches `art/mascot/mascot.lock.json` lacks and draws their contact sheets (`mascot_art.py`).
`packbuilder mascot-review --approve <n> ... | --reject <bird> ...`: records the maintainer's picks of mascot patch.
`packbuilder mascot-assets`: makes the app's icons, thumbnails and perched finch from the approved mascot patches.
`packbuilder art-references <definition-dir> --pack <pack-dir> --out <dir>`: exports the art worker's reference birds (`art_references.py`).
`packbuilder lore <definition-dir>`: writes only the fact sheets and the lore the lore lock lacks, without building the pack.
`packbuilder lore-review <definition-dir> ...`: records the maintainer's review of the lore, and of the story titles on
their own (issue #113), in lore.lock.json (`lore.py`).
`packbuilder thumbnails <pack-dir> --out <dir>`: writes the pack-art thumbnails for the art CDN (`thumbnails.py`).
`packbuilder index --out <file>`: writes the pack index the phone reads, with every pack's set (`index.py`).
`packbuilder draft --place <id> ...`: prints a first species list for a new pack (`species_list.py`).
`packbuilder draft-continental --cities <file> ...`: prints a continent-wide pack's species list from the geomodel (`continental.py`).
`packbuilder calibrate-rarity --version <n>`: writes the rarity label thresholds the app ships (`rarity.py`)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from packbuilder import xenocanto
from packbuilder.definition import PackDefinition
from packbuilder.descriptions import WikipediaDescriptions
from packbuilder.detector import BirdDetector, ensure_model
from packbuilder.licenses import PHOTO_LICENSES, inat_codes, normalize_license
from packbuilder.pipeline import MIN_PHOTOS, BuildOptions, build_pack
from packbuilder.sets import check_set, load_set

COMFY = "http://comfybox:8189"
"""The FLUX.3 ComfyUI on comfybox (art/README.md), reached over the tailnet."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="packbuilder", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="build a pack")
    build.add_argument("definition", type=Path, help="folder holding pack.json and overrides.json")
    build.add_argument("--out", type=Path, required=True, help="pack directory to write (replaced)")
    build.add_argument("--source", choices=["api", "opendata"], default="api", help="iNaturalist API (default) or the Open Data metadata CSVs")
    build.add_argument("--metadata-dir", type=Path, help="folder with the extracted Open Data CSVs (with --source opendata)")
    build.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="download cache (default: packbuilder/cache)")
    build.add_argument("--limit", type=int, default=60, help="cleared candidates per species to download and detect (default 60)")
    build.add_argument("--min-photos", type=int, default=MIN_PHOTOS, help="photos per species below which a gap is logged (default 3)")
    build.add_argument("--max-photos", type=int, default=None, help="photos kept per species (default: the definition's photos_per_species, 5 unless it says otherwise)")
    build.add_argument("--only", action="append", default=[], metavar="SPECIES", help="build only these of the pack's species: their numbers in pack.json (8,9), species ids or common names (repeat). The result is a partial pack for a trial, never one to pin or publish; the other species' lock entries stay")
    build.add_argument("--zip", type=Path, metavar="PATH", help="also write a zip of the pack at PATH")
    build.add_argument("--built-at", help="ISO timestamp to record instead of now (for reproducible output)")
    build.add_argument("--workers", type=int, default=8, help="concurrent photo downloads per species (default 8)")
    build.add_argument("--photo-licenses", type=_license_set, default=PHOTO_LICENSES, metavar="CODES", help=f"iNaturalist license codes a photo may carry, comma-separated (default {','.join(inat_codes(PHOTO_LICENSES))}, ADR-0001)")
    build.add_argument("--no-descriptions", action="store_true", help="skip the Wikipedia descriptions (overrides.json text still applies)")
    build.add_argument("--no-sounds", action="store_true", help="skip the reference sounds (the pack then has none)")
    build.add_argument("--xc-interval", type=float, default=xenocanto.DEFAULT_INTERVAL, help=f"seconds between xeno-canto requests (default {xenocanto.DEFAULT_INTERVAL:g}; {xenocanto.MIN_INTERVAL:g} is the floor)")
    build.add_argument("--xc-max-requests", type=int, default=xenocanto.DEFAULT_MAX_REQUESTS, help=f"xeno-canto requests after which the run stops; rerun to continue from the cache (default {xenocanto.DEFAULT_MAX_REQUESTS})")
    build.add_argument("--sound-tries", type=int, default=3, help="recordings downloaded per species and kind before the kind is a gap (default 3)")
    build.add_argument("--comfy", default=COMFY, help=f"the FLUX.3 ComfyUI that paints the pack art the lock lacks (default {COMFY}, on the tailnet)")
    build.add_argument("--no-art", action="store_true", help="skip the pack art and the set's cover (the pack then has neither)")
    build.add_argument("--no-patches", action="store_true", help="isolate the reference birds but paint no patches (the pack then has none): paint them with `packbuilder patches`, on the box")
    build.add_argument("--export-references", type=Path, metavar="FILE", help="isolate nothing: save the crops of the reference birds still to isolate in the cache and list them in FILE, for `packbuilder isolate` on the box (implies --no-patches)")
    build.add_argument("--no-silhouettes", action="store_true", help="skip only the silhouettes (the pack then has none; --no-art skips them too)")
    build.add_argument("--no-cover", action="store_true", help="skip only the set's cover (the pack then has none)")
    build.add_argument("--art-sheets", type=Path, help="folder for the pack art's contact sheets (default build/pack-art/<pack id>)")
    build.add_argument("--no-lore", action="store_true", help="skip the lore (the pack then has none; the fact sheet still ships)")
    build.add_argument("--regenerate-lore", action="append", default=[], metavar="SPECIES", help="write a species' lore again (species id or common name; repeat; 'all' for every species)")
    build.add_argument("--regenerate-title", action="append", default=[], metavar="SPECIES", help="write a species' story title again, leaving its lore (repeat; 'all' for every species)")
    build.add_argument("--no-titles", action="store_true", help="make no request for a story title alone (lore written new still comes with one)")
    build.add_argument("--lore-interval", type=float, default=None, help="seconds between Anthropic API requests for the lore (default lore.DEFAULT_INTERVAL)")
    build.add_argument("--lore-model", default=None, help="the Claude model that writes the lore (default lore.MODEL)")
    build.add_argument("--lore-budget", type=float, default=None, help="dollars the lore may spend; the build stops once past them")
    build.add_argument("--lore-review", type=Path, help="the lore's review file (default build/lore/<pack id>/review.md)")
    lore_command = commands.add_parser("lore", help="write the lore lore.lock.json lacks, and its review file, without building the pack")
    lore_command.add_argument("definition", type=Path, help="folder holding pack.json, overrides.json and lore.lock.json")
    lore_command.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="download cache (default: packbuilder/cache)")
    lore_command.add_argument("--regenerate-lore", action="append", default=[], metavar="SPECIES", help="write a species' lore again (repeat; 'all' for every species)")
    lore_command.add_argument("--regenerate-title", action="append", default=[], metavar="SPECIES", help="write a species' story title again, leaving its lore (repeat; 'all' for every species)")
    lore_command.add_argument("--no-titles", action="store_true", help="make no request for a story title alone (lore written new still comes with one)")
    lore_command.add_argument("--lore-interval", type=float, default=None, help="seconds between Anthropic API requests (default lore.DEFAULT_INTERVAL)")
    lore_command.add_argument("--lore-model", default=None, help="the Claude model that writes the lore (default lore.MODEL)")
    lore_command.add_argument("--lore-review", type=Path, help="the review file (default build/lore/<pack id>/review.md)")
    lore_command.add_argument("--lore-budget", type=float, default=None, help="dollars the run may spend; it stops once past them")
    lore_command.add_argument("--only", action="append", default=[], metavar="SPECIES", help="only these species (repeat), for a trial")
    lore_review = commands.add_parser("lore-review", help="record the review of the lore in lore.lock.json and rewrite its review file")
    lore_review.add_argument("definition", type=Path, help="folder holding pack.json and lore.lock.json")
    lore_review.add_argument("--approve", action="append", default=[], metavar="SPECIES", help="approve a species' lore (species id or common name; repeat)")
    lore_review.add_argument("--approve-all", action="store_true", help="approve all lore still pending")
    lore_review.add_argument("--reject", action="append", default=[], metavar="SPECIES", help="reject a species' lore: the next build writes it again, with --why in the prompt (repeat)")
    lore_review.add_argument("--approve-title", action="append", default=[], metavar="SPECIES", help="approve a species' story title alone; its lore's review stays (repeat)")
    lore_review.add_argument("--approve-all-titles", action="store_true", help="approve all story titles still pending; the lore's review stays")
    lore_review.add_argument("--reject-title", action="append", default=[], metavar="SPECIES", help="reject a species' story title alone: the next build writes the title again, with --why in the prompt, and leaves the lore (repeat)")
    lore_review.add_argument("--why", help="the reason, kept in the lock and given to the model with --reject or --reject-title")
    lore_review.add_argument("--sheet", type=Path, help="the review file to write (default build/lore/<pack id>/review.md)")
    art_review = commands.add_parser("art-review", help="record the review of the pack art's contact sheets in art.lock.json")
    art_review.add_argument("definition", type=Path, help="folder holding pack.json and art.lock.json")
    art_review.add_argument("--approve", action="append", default=[], metavar="SPECIES", help="approve a painting (species id or common name; repeat)")
    art_review.add_argument("--approve-all", action="store_true", help="approve every painting still pending")
    art_review.add_argument("--reject", action="append", default=[], metavar="SPECIES", help="reject a painting: the next build paints it again with new seeds (repeat)")
    art_review.add_argument("--gap", action="append", default=[], metavar="SPECIES", help="give up on a species' art: its cards fall back to the reference photo (repeat)")
    art_review.add_argument("--why", help="the reason, kept in the lock with --reject or --gap")
    silhouettes = commands.add_parser("silhouettes", help="derive the silhouettes silhouette.lock.json lacks from the cached isolated birds and draw their contact sheets, without building the pack (#150)")
    silhouettes.add_argument("definition", type=Path, help="folder holding pack.json, overrides.json, patch.lock.json or art.lock.json (the reference birds) and silhouette.lock.json")
    silhouettes.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="the build's cache: isolated birds in <cache>/art/isolated, silhouettes written to <cache>/art/silhouettes (default: packbuilder/cache)")
    silhouettes.add_argument("--sheets", type=Path, help="folder for the contact sheets (default build/pack-art/<pack id>/silhouettes)")
    silhouette_review = commands.add_parser("silhouette-review", help="record the maintainer's review of the silhouettes in silhouette.lock.json")
    silhouette_review.add_argument("definition", type=Path, help="folder holding pack.json and silhouette.lock.json")
    silhouette_review.add_argument("--approve", action="append", default=[], metavar="SPECIES", help="approve silhouettes: the sheets' numbers (4,12) or a species id or common name (repeat)")
    silhouette_review.add_argument("--approve-all", action="store_true", help="approve every silhouette still pending once the rest of this answer is recorded")
    silhouette_review.add_argument("--reject", action="append", default=[], metavar="SPECIES", help="reject silhouettes: they stay out until art.silhouette.reference gives another bird (repeat)")
    silhouette_review.add_argument("--gap", action="append", default=[], metavar="SPECIES", help="give up on silhouettes: the app keeps its glyph (repeat)")
    silhouette_review.add_argument("--why", help="the reason, kept in the lock with --reject or --gap")
    hero_sheets = commands.add_parser("hero-sheets", help="draw the review of every species' first photo as a bird's profile shows it, and the proposed replacements (#150)")
    hero_sheets.add_argument("definition", type=Path, help="folder holding pack.json and overrides.json")
    hero_sheets.add_argument("--pack", type=Path, help="the built pack (default packs/<pack id>, else build/packs/<pack id>)")
    hero_sheets.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="the build's cache: the detector and the proposals' photos (default: packbuilder/cache)")
    hero_sheets.add_argument("--sheets", type=Path, help="folder for the sheets (default build/pack-art/<pack id>/hero)")
    photo_sheets = commands.add_parser("photo-sheets", help="draw the review of every species' chosen photos beside the next best of its cached pool, by the pack's numbers (#216)")
    photo_sheets.add_argument("definition", type=Path, help="folder holding pack.json and overrides.json")
    photo_sheets.add_argument("--pack", type=Path, help="the built pack (default packs/<pack id>, else build/packs/<pack id>)")
    photo_sheets.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="the build's cache: the detector and the pool's photos (default: packbuilder/cache)")
    photo_sheets.add_argument("--sheets", type=Path, help="folder for the sheets and sheets.json (default build/pack-art/<pack id>/photos)")
    photo_sheets.add_argument("--only", action="append", default=[], metavar="SPECIES", help="only these species: numbers (8,9), species ids or common names (repeat); the sheets keep the pack's numbers")
    photo_sheets.add_argument("--per-sheet", type=int, default=10, help="birds a sheet (default 10)")
    photo_sheets.add_argument("--others", type=int, default=4, help="photos of the pool shown after a bird's picks (default 4)")
    hero_candidates = commands.add_parser("hero-candidates", help="draw the best of the cached wider pool for the numbered species, for choosing a replacement (#150)")
    hero_candidates.add_argument("definition", type=Path, help="folder holding pack.json and overrides.json")
    hero_candidates.add_argument("--species", action="append", required=True, metavar="NUMBERS", help="the sheets' numbers (4,12; repeat)")
    hero_candidates.add_argument("--top", type=int, default=6, help="photos per species (default 6)")
    hero_candidates.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="the build's cache (default: packbuilder/cache)")
    hero_candidates.add_argument("--out", type=Path, required=True, help="the sheet to write")
    hero_review = commands.add_parser("hero-review", help="record proposed first photos in overrides.json, and the maintainer's answer to them (#150)")
    hero_review.add_argument("definition", type=Path, help="folder holding pack.json, overrides.json and the art locks")
    hero_review.add_argument("--propose", action="append", default=[], metavar="N=PHOTO", help="propose inat photo PHOTO for the sheets' number N; the build ignores it until it's accepted (repeat)")
    hero_review.add_argument("--why", default="", help="the reason, kept with --propose")
    hero_review.add_argument("--accept", action="append", default=[], metavar="NUMBERS", help="pin these proposals: the sheets' numbers (4,12) or species ids (repeat)")
    hero_review.add_argument("--accept-all", action="store_true", help="pin every proposal this answer doesn't decline")
    hero_review.add_argument("--decline", action="append", default=[], metavar="NUMBERS", help="drop these proposals (repeat)")
    cover = commands.add_parser("cover", help="paint the set's cover candidates cover.lock.json lacks and draw their contact sheet, without building the pack")
    cover.add_argument("definition", type=Path, help="folder holding pack.json, set.json and cover.lock.json")
    cover.add_argument("--comfy", default=COMFY, help=f"the FLUX.3 ComfyUI that paints (default {COMFY}, on the tailnet)")
    cover.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="download cache; covers go in <cache>/covers (default: packbuilder/cache)")
    cover.add_argument("--sheets", type=Path, help="folder for the contact sheet (default build/pack-art/<pack id>)")
    cover_review = commands.add_parser("cover-review", help="record the choice of cover in cover.lock.json; approving writes the index's thumbnail")
    cover_review.add_argument("definition", type=Path, help="folder holding pack.json and cover.lock.json")
    cover_review.add_argument("--approve", type=int, metavar="N", help="approve candidate N, numbered as on the contact sheet")
    cover_review.add_argument("--reject", action="store_true", help="reject the round: the next `cover` or build paints a new one")
    cover_review.add_argument("--why", help="the reason, kept in the lock with --reject")
    cover_review.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="download cache holding <cache>/covers (default: packbuilder/cache)")
    cover_review.add_argument("--sheets", type=Path, help="folder for the redrawn contact sheet (default build/pack-art/<pack id>)")
    bundle = commands.add_parser("bundle-covers", help="write every approved cover into the app's Pack target, so the Listen painting works before a pack is on the phone")
    bundle.add_argument("--definitions", type=Path, default=Path(__file__).resolve().parents[2] / "packs", help="the folders holding each set's cover.lock.json (default: packbuilder/packs)")
    bundle.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="download cache holding <cache>/covers (default: packbuilder/cache)")
    bundle.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[3] / "BirdJournal/BirdJournalKit/Sources/Pack/Covers", help="the folder the app bundles (default: the Pack target's Covers)")
    patches = commands.add_parser("patches", help="paint the embroidered patches patch.lock.json lacks and draw their contact sheets, without building the pack (issue #133)")
    patches.add_argument("definition", type=Path, help="folder holding pack.json, art.lock.json (the reference birds) and patch.lock.json")
    patches.add_argument("--comfy", default=COMFY, help=f"the FLUX.3 ComfyUI that paints (default {COMFY}, on the tailnet)")
    patches.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="the art cache: isolated birds in <cache>/art/isolated, patches written to <cache>/art/patches (default: packbuilder/cache)")
    patches.add_argument("--sheets", type=Path, help="folder for the contact sheets (default build/pack-art/<pack id>/patches)")
    patches.add_argument("--only", action="append", default=[], metavar="SPECIES", help="only these species: the sheets' numbers (8,9), species ids or common names (repeat); the sheets keep the pack's numbers")
    patch_border = commands.add_parser("patch-border", help="sample an exact edition's border strip from the cord of one of its patches, as painted (issue #215)")
    patch_border.add_argument("definition", type=Path, help="folder holding pack.json and patch.lock.json")
    patch_border.add_argument("--from", dest="species", required=True, metavar="SPECIES", help="the patch whose cord it is: its number on the sheets, its species id or its common name")
    patch_border.add_argument("--length", type=int, default=344, help="the strip's length in px at the patch's 720 (default 344)")
    patch_border.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="the art cache holding <cache>/art/patches (default: packbuilder/cache)")
    patch_review = commands.add_parser("patch-review", help="record the maintainer's review of the patches in patch.lock.json")
    patch_review.add_argument("definition", type=Path, help="folder holding pack.json and patch.lock.json")
    patch_review.add_argument("--approve", action="append", default=[], metavar="SPECIES", help="approve a patch (species id or common name; repeat)")
    patch_review.add_argument("--approve-all", action="store_true", help="approve every patch still pending")
    patch_review.add_argument("--reject", action="append", default=[], metavar="SPECIES", help="reject a patch: the next `patches` run paints it again with the next seed (repeat)")
    patch_review.add_argument("--gap", action="append", default=[], metavar="SPECIES", help="give up on a species' patch (repeat)")
    patch_review.add_argument("--why", help="the reason, kept in the lock with --reject or --gap")
    isolate = commands.add_parser("isolate", help="isolate the reference birds a build listed with --export-references, from their crops in the cache, into art.lock.json (#58)")
    isolate.add_argument("definition", type=Path, help="folder holding pack.json and art.lock.json")
    isolate.add_argument("--todo", type=Path, required=True, help="the file `packbuilder build --export-references` wrote")
    isolate.add_argument("--comfy", default=COMFY, help=f"the FLUX.3 ComfyUI that isolates (default {COMFY}, on the tailnet; http://127.0.0.1:8189 on the box)")
    isolate.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="the build's cache: the crops in art/reference-crops, the birds to art/isolated (default: packbuilder/cache)")
    references = commands.add_parser("art-references", help="export each species' isolated reference bird for the art worker's scene art (issue #68)")
    references.add_argument("definition", type=Path, help="folder holding pack.json, overrides.json and art.lock.json")
    references.add_argument("--pack", type=Path, required=True, help="the built pack (its pack.sqlite gives each species' size)")
    references.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="the build's download cache (default: packbuilder/cache)")
    references.add_argument("--out", type=Path, required=True, help="folder to write (replaced): references.json and a PNG per species")
    set_command = commands.add_parser("set", help="build the set definition (boundary, taxonomic order, edition) into set.json")
    set_command.add_argument("definition", type=Path, help="folder holding pack.json")
    set_command.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="download cache (default: packbuilder/cache)")
    set_command.add_argument("--tolerance-km", type=float, default=None, help="simplification tolerance in km for counties, parks and hand-drawn parts (default sets.DEFAULT_TOLERANCE_KM); a part bounded by countries has its own in countries.py")
    index_command = commands.add_parser("index", help="write the pack index from packs/manifest.json and every pack's set.json")
    index_command.add_argument("--out", type=Path, required=True, help="index file to write")
    index_command.add_argument("--repo", default="lightsailvr/BirdJournal", help="GitHub repository the pack zips are released on")
    thumbnails = commands.add_parser("thumbnails", help="write a built pack's pack-art thumbnails for the art CDN")
    thumbnails.add_argument("pack", type=Path, help="built pack folder (with pack.sqlite)")
    thumbnails.add_argument("--out", type=Path, required=True, help="folder to write <species id>.jpg into")
    draft = commands.add_parser("draft", help="print a species list for a new pack from iNaturalist observation counts")
    draft.add_argument("--place", type=int, action="append", required=True, help="iNaturalist place id (repeat for several)")
    draft.add_argument("--before", required=True, help="count observations created up to this date (YYYY-MM-DD); goes in the pack as inat_created_before")
    draft.add_argument("--top", type=int, default=150, help="most-observed species of the year (default 150)")
    draft.add_argument("--season", help="months for a second ranking, such as 10,11")
    draft.add_argument("--season-top", type=int, default=0, help="most-observed species of --season also taken")
    draft.add_argument("--add", action="append", default=[], help="a species taken by hand, by scientific name (repeat)")
    draft.add_argument("--exclude", action="append", default=[], help="a species never taken, by scientific name (repeat)")
    draft.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="download cache (default: packbuilder/cache)")
    continental = commands.add_parser("draft-continental", help="print a species list for a continent-wide pack from the geomodel's occurrence at sample cities")
    continental.add_argument("--cities", type=Path, required=True, help="the sample cities file, such as packbuilder/cities/north-america.json")
    continental.add_argument("--count", type=int, default=300, help="how many species (default 300)")
    continental.add_argument("--add", action="append", default=[], help="a species taken by hand, by its BirdNET+ label's scientific name (repeat)")
    continental.add_argument("--exclude", action="append", default=[], help="a species never taken, by its BirdNET+ label's scientific name (repeat)")
    continental.add_argument("--report", type=Path, help="also write the draft as Markdown for review: taxonomic order, each city's coverage, the new birds")
    continental.add_argument("--runners-up", type=int, default=30, help="how many of the next birds in line the report names (default 30)")
    continental.add_argument("--cache", type=Path, default=Path(__file__).resolve().parents[2] / "cache", help="download cache (default: packbuilder/cache)")
    calibrate = commands.add_parser("calibrate-rarity", help="write the rarity label thresholds from the geomodel over every pack definition it pools (all but North America)")
    calibrate.add_argument("--version", type=int, required=True, help="the calibration version; bump it for any new calibration")
    calibrate.add_argument("--out", type=Path, help="file to write (default: the Identification module's RarityCalibration.json)")
    mascot = commands.add_parser("mascot", help="paint the mascot patches art/mascot/mascot.lock.json lacks and draw their contact sheets (issue #150)")
    mascot.add_argument("--comfy", default=COMFY, help=f"the FLUX.3 ComfyUI that paints (default {COMFY}, on the tailnet)")
    mascot.add_argument("--cache", type=Path, default=_mascot_cache(), help="where the references and candidates live (default: packbuilder/cache/mascot)")
    mascot.add_argument("--lock", type=Path, help="the lock (default art/mascot/mascot.lock.json)")
    mascot.add_argument("--sheets", type=Path, help="folder for the contact sheets (default build/mascot)")
    mascot.add_argument("--only", action="append", default=[], metavar="BIRD", help="only these birds (repeat), for a trial")
    mascot_review = commands.add_parser("mascot-review", help="record the maintainer's picks of mascot patch; approving writes art/mascot/approved/<bird>.png")
    mascot_review.add_argument("--approve", action="append", type=int, default=[], metavar="N", help="approve candidate N, numbered as on the contact sheets, one per bird (repeat)")
    mascot_review.add_argument("--reject", action="append", default=[], metavar="BIRD", help="reject a bird's round: the next `mascot` run paints a new one (repeat)")
    mascot_review.add_argument("--why", help="the reason, kept in the lock with --reject")
    mascot_review.add_argument("--cache", type=Path, default=_mascot_cache(), help="where the candidates live (default: packbuilder/cache/mascot)")
    mascot_review.add_argument("--lock", type=Path, help="the lock (default art/mascot/mascot.lock.json)")
    mascot_review.add_argument("--sheets", type=Path, help="folder for the redrawn contact sheets (default build/mascot)")
    mascot_assets = commands.add_parser("mascot-assets", help="make the app's icons, thumbnails and perched finch from art/mascot/approved/")
    mascot_assets.add_argument("--lock", type=Path, help="the lock (default art/mascot/mascot.lock.json)")
    args = parser.parse_args(argv)
    if args.command == "draft":
        return _draft(args)
    if args.command == "draft-continental":
        return _draft_continental(args)
    if args.command == "set":
        return _set(args)
    if args.command == "index":
        return _index(args)
    if args.command == "thumbnails":
        return _thumbnails(args)
    if args.command == "calibrate-rarity":
        return _calibrate_rarity(args)
    if args.command == "isolate":
        return _isolate(args)
    if args.command == "art-references":
        return _art_references(args)
    if args.command == "art-review":
        return _art_review(args)
    if args.command == "patches":
        return _patches(args)
    if args.command == "patch-review":
        return _patch_review(args)
    if args.command == "patch-border":
        return _patch_border(args)
    if args.command == "silhouettes":
        return _silhouettes(args)
    if args.command == "silhouette-review":
        return _silhouette_review(args)
    if args.command == "hero-sheets":
        return _hero_sheets(args)
    if args.command == "photo-sheets":
        return _photo_sheets(args)
    if args.command == "hero-candidates":
        return _hero_candidates(args)
    if args.command == "hero-review":
        return _hero_review(args)
    if args.command == "cover":
        return _cover(args)
    if args.command == "mascot":
        return _mascot(args)
    if args.command == "mascot-review":
        return _mascot_review(args)
    if args.command == "mascot-assets":
        return _mascot_assets(args)
    if args.command == "cover-review":
        return _cover_review(args)
    if args.command == "bundle-covers":
        return _bundle_covers(args)
    if args.command == "lore-review":
        return _lore_review(args)
    if args.command == "lore":
        return _lore(args)

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    definition = PackDefinition.load(args.definition / "pack.json")
    # The pinned set first, so a stale one stops the build before any download (issue #54).
    card_set = load_set(args.definition / "set.json")
    check_set(card_set, definition)
    # Some of the pack's birds (#215): the set stays the whole pack's, and everything below builds only the named ones.
    definition = _only(definition, args.only)
    if definition is None:
        return 1
    if definition.partial:
        logging.getLogger("packbuilder").info("building %d of %s's %d species: a partial pack, never to pin or publish", len(definition.species), definition.id, definition.listed)
    # The stats join next (issue #55): an unmapped species fails here too, not after an hour of photos.
    from packbuilder.stats import Datasets, StatsFixes, TypeLines, join

    joined = join(definition.species, Datasets.load(args.cache), StatsFixes.load(), TypeLines.load())

    if args.source == "opendata":
        if not args.metadata_dir:
            parser.error("--source opendata needs --metadata-dir")
        from packbuilder.metadata_opendata import OpenDataMetadata

        metadata = OpenDataMetadata(args.metadata_dir, definition.bounding_box, [s.inat_taxon_id for s in definition.species])
    else:
        from packbuilder.definition import load_overrides as _raw_overrides

        metadata = api_metadata(definition, args.cache, _raw_overrides(args.definition / "overrides.json"), licenses=args.photo_licenses)

    detector = BirdDetector(ensure_model(args.cache))
    descriptions = None if args.no_descriptions else WikipediaDescriptions(args.cache, lock_path=args.definition / "wikipedia.lock.json")
    options = BuildOptions(
        cache_dir=args.cache, out_dir=args.out, candidate_limit=args.limit, min_photos=args.min_photos, max_photos=args.max_photos,
        archive_path=args.zip, built_at=args.built_at, download_workers=args.workers, photo_licenses=args.photo_licenses,
    )
    sounds = None if args.no_sounds else _sound_picker(args, definition)
    # A pack whose edition has a patch (#133) has no pack art: the pack-art step only picks and isolates its reference
    # birds (#58), into the pack art's lock, and the patches and silhouettes are made from them.
    patched = _has_patch(definition)
    reference_picker = _artist(args, definition) if patched and not args.no_art else None
    patch_artist = None if reference_picker is None or args.no_patches or args.export_references else _make_patch_artist(args, definition, reference_picker.client, art_lock=reference_picker.lock)
    artist = None if args.no_art or patched else _artist(args, definition)
    silhouette_maker = None if args.no_art or args.no_silhouettes else _silhouette_maker(args, definition)
    cover_painter = None if args.no_art or args.no_cover else _cover_painter(args, definition, card_set)
    sheets = args.art_sheets or _art_sheets_path(definition.id)
    lore = None if args.no_lore else _lore_writer(args, definition)
    lore_review = args.lore_review or _lore_review_path(definition.id)
    from packbuilder.lore import InvalidLore, LoreAPIError, LoreBudgetExceeded, MissingAPIKey as MissingLoreKey
    from packbuilder.xenocanto import MissingAPIKey, RateLimited, RequestBudgetExceeded, XenoCantoBusy, XenoCantoError

    try:
        build_pack(
            definition, args.definition / "overrides.json", metadata, detector, options, descriptions, sounds,
            card_set=card_set, joined=joined, artist=artist, art_sheets=sheets, lore=lore, lore_review=lore_review, cover_painter=cover_painter,
            patch_artist=patch_artist, silhouette_maker=silhouette_maker, reference_picker=reference_picker, export_references=args.export_references,
        )
    except (MissingAPIKey, RateLimited, RequestBudgetExceeded, XenoCantoBusy, XenoCantoError) as error:
        logging.getLogger("packbuilder").error("sounds stopped the build: %s", error)
        return 2
    except (MissingLoreKey, LoreAPIError, LoreBudgetExceeded, InvalidLore) as error:
        logging.getLogger("packbuilder").error("lore stopped the build: %s", error)
        return 2
    if descriptions is not None:
        descriptions.write_lock()
    return 0


def api_metadata(definition: PackDefinition, cache: Path, overrides: dict, licenses: frozenset[str] = PHOTO_LICENSES):
    """The iNaturalist API as a build of this definition asks it: its places, its pinned date, the months it wants its
    photos from first (`photo_months`, #216; a species with a pinned photo the months lack is asked about any month too) and the
    wider places its overrides give a species. The review commands
    use the same, so their sheets show the pool the build picks from."""
    from packbuilder.definition import wider_places
    from packbuilder.metadata_api import APIMetadata

    # A pinned photo may be of another season than the months (the tracer's ten were pinned from November's, #215).
    pinned = {entry.inat_taxon_id: frozenset(int(i) for i in include) for entry in definition.species if (include := (overrides.get(entry.scientific_name) or {}).get("include"))}
    return APIMetadata(
        definition.place_ids, cache, created_before=definition.created_before, licenses=licenses,
        wider=wider_places(definition.species, overrides), months=definition.photo_months, any_month=pinned,
        wider_months=definition.photo_months_wider,
        observations={entry.inat_taxon_id: tuple(int(i) for i in ids) for entry in definition.species if (ids := (overrides.get(entry.scientific_name) or {}).get("include_observations"))},
    )


def _license_set(value: str) -> frozenset[str]:
    """`cc0,cc-by,cc-by-sa` as canonical license names."""
    licenses = {code: normalize_license(code) for code in value.split(",") if code.strip()}
    unknown = [code for code, license in licenses.items() if license is None]
    if unknown or not licenses:
        raise argparse.ArgumentTypeError(f"not iNaturalist license codes: {value}")
    return frozenset(licenses.values())


def _sound_picker(args: argparse.Namespace, definition: PackDefinition):
    """The sounds stage (issue #41): xeno-canto first, through its paced, capped client, then iNaturalist; the clips
    checked with the app's BirdNET model; `sounds.lock.json` beside the definition pinning what was chosen."""
    from packbuilder.audio import BirdNETCheck, ClipMaker
    from packbuilder.definition import load_overrides
    from packbuilder.sounds import SoundLock, SoundOverrides, SoundPicker
    from packbuilder.sounds_inat import INaturalistSoundSource
    from packbuilder.xenocanto import XenoCantoClient, XenoCantoSoundSource, api_key_from_environment, xeno_canto_pacer

    repo = Path(__file__).resolve().parents[3]
    sound_overrides = {
        name: SoundOverrides.from_mapping(data.get("sounds"))
        for name, data in load_overrides(args.definition / "overrides.json").items() if isinstance(data, dict)
    }
    names = {name: overrides.xeno_canto_name for name, overrides in sound_overrides.items() if overrides.xeno_canto_name}
    cache = args.cache / "sounds"
    client = XenoCantoClient(cache / "xeno-canto", api_key_from_environment(), pacer=xeno_canto_pacer(args.xc_interval), max_requests=args.xc_max_requests)
    xeno_canto = XenoCantoSoundSource(client, countries=definition.sound_countries, names=names)
    inaturalist = INaturalistSoundSource(cache / "inaturalist")
    return SoundPicker(
        sources=[xeno_canto, inaturalist], clips=ClipMaker(), check=BirdNETCheck(repo / "models"),
        clip_dir=cache / "clips", lock=SoundLock(args.definition / "sounds.lock.json"), countries=definition.sound_countries, max_tries=args.sound_tries,
    )


def _artist(args: argparse.Namespace, definition: PackDefinition):
    """The pack-art step (issue #57): paints in the set's edition theme on comfybox what `art.lock.json` lacks, into
    the art cache, with the reference photos `overrides.json` pins as `art.reference` and each species' setting
    (`art.setting`, `art.length_cm`)."""
    from packbuilder.art import ArtSetting
    from packbuilder.comfy import ComfyClient
    from packbuilder.definition import load_overrides
    from packbuilder.pack_art import LOCK_FILE, ArtLock, PackArtist

    if definition.set is None:
        raise SystemExit(f"{definition.id}: pack art is painted in the set's edition theme, and pack.json has no set (or pass --no-art)")
    overrides = load_overrides(args.definition / "overrides.json")
    art = {
        entry.id: data["art"]
        for entry in definition.species
        if isinstance(data := overrides.get(entry.scientific_name), dict) and isinstance(data.get("art"), dict)
    }
    references = {species_id: int(pins["reference"]) for species_id, pins in art.items() if pins.get("reference") is not None}
    settings = {}
    for species_id, pins in art.items():
        try:
            settings[species_id] = ArtSetting(pins.get("setting"), pins.get("length_cm"))
        except ValueError as error:
            raise SystemExit(f"{definition.id}: overrides.json, {species_id}: {error}")
    return PackArtist(
        ComfyClient(args.comfy), pack_id=definition.id, theme=definition.set.edition.theme, lock=ArtLock.load(args.definition / LOCK_FILE),
        cache_dir=args.cache / "art", references=references, settings=settings,
    )


def _cover_painter(args: argparse.Namespace, definition: PackDefinition, card_set: dict):
    """The cover step (issue #114): paints on comfybox, in the set's edition theme, the cover candidates
    `cover.lock.json` lacks, into the cover cache."""
    from packbuilder.comfy import ComfyClient
    from packbuilder.covers import LOCK_FILE, CoverLock, CoverPainter

    theme = (card_set.get("edition") or {}).get("theme")
    if not theme:
        raise SystemExit(f"{definition.id}: a cover is painted in the set's edition theme, and set.json has none (or pass --no-cover)")
    return CoverPainter(ComfyClient(args.comfy), pack_id=definition.id, theme=theme, lock=CoverLock.load(args.definition / LOCK_FILE), cache_dir=args.cache / "covers")


def _isolate(args: argparse.Namespace) -> int:
    """The reference birds a build exported (#58), isolated where ComfyUI is."""
    import json

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    definition = PackDefinition.load(args.definition / "pack.json")
    todo = json.loads(args.todo.read_text())
    isolated = _artist(args, definition).isolate_exported(todo)
    print(f"{definition.id} reference birds: {isolated} isolated of {len(todo)} listed", file=sys.stderr)
    return 0


def _has_patch(definition: PackDefinition) -> bool:
    """Whether the pack's edition has a patch in art/patch-prompts.json: its patch is then its only painting."""
    from packbuilder.patch_art import PatchPrompts

    return definition.id in PatchPrompts.load().editions


def _make_patch_artist(args: argparse.Namespace, definition: PackDefinition, client, art_lock=None):
    """The patch step over the pack's locks, with each species' setting, pinned reference and markings from overrides.json,
    and the detector found only if a pinned reference has to be isolated. `art_lock` is the build's own pack-art lock,
    which its reference step has just written; None reads the committed one."""
    from packbuilder.definition import load_overrides
    from packbuilder.detector import BirdDetector, ensure_model
    from packbuilder.pack_art import LOCK_FILE as ART_LOCK, ArtLock
    from packbuilder.patch_art import LOCK_FILE, PatchArtist, PatchLock, PatchPin

    overrides = load_overrides(args.definition / "overrides.json")
    pins = {
        entry.id: PatchPin.from_art(data["art"])
        for entry in definition.species
        if isinstance(data := overrides.get(entry.scientific_name), dict) and isinstance(data.get("art"), dict)
    }

    def find_bird(image):
        detections = BirdDetector(ensure_model(args.cache)).detect(image)
        if not detections:
            raise ValueError("no bird detected in the pinned reference photo")
        return max(detections, key=lambda d: d.score).box

    return PatchArtist(client, pack_id=definition.id, lock=PatchLock.load(args.definition / LOCK_FILE), art_lock=art_lock or ArtLock.load(args.definition / ART_LOCK),
                       cache_dir=args.cache / "art", pins=pins, originals=args.cache / "photos" / "original", find_bird=find_bird)


def _silhouette_maker(args: argparse.Namespace, definition: PackDefinition):
    """The silhouette step (#150) over the pack's locks; None for a pack whose art has no lock yet, so no reference birds."""
    from packbuilder.definition import load_overrides
    from packbuilder.pack_art import LOCK_FILE as ART_LOCK, ArtLock
    from packbuilder.patch_art import LOCK_FILE as PATCH_LOCK, PatchLock
    from packbuilder.silhouettes import LOCK_FILE, SilhouetteLock, SilhouetteMaker, fills_in, pins_in, sources

    if not (args.definition / PATCH_LOCK).exists() and not (args.definition / ART_LOCK).exists() and not _has_patch(definition):
        return None
    overrides = load_overrides(args.definition / "overrides.json")
    pins = pins_in(definition, overrides)

    def birds():  # read when the step starts: the same build may have isolated the birds and painted the patches
        return sources(PatchLock.load(args.definition / PATCH_LOCK), ArtLock.load(args.definition / ART_LOCK), pins)

    return SilhouetteMaker(pack_id=definition.id, lock=SilhouetteLock.load(args.definition / LOCK_FILE), sources=birds, cache_dir=args.cache / "art",
                           fill_holes=fills_in(definition, overrides))


def _silhouettes(args: argparse.Namespace) -> int:
    """The silhouettes alone (#150), in the pack's order, and their contact sheets."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    definition = PackDefinition.load(args.definition / "pack.json")
    species = [entry.id for entry in definition.species]
    maker = _silhouette_maker(args, definition)
    if maker is None:
        print(f"{definition.id} has no patch.lock.json or art.lock.json, so no reference birds", file=sys.stderr)
        return 1
    made = maker.make(species)
    sheets = maker.sheets(species, made, args.sheets or _art_sheets_path(definition.id) / "silhouettes")
    kilobytes = sum(entry["bytes"] for entry in maker.lock.species.values()) / 1024
    print(f"{definition.id} silhouettes: {maker.derived} derived, {kilobytes:.0f} KB in all; contact sheets {', '.join(map(str, sheets))}", file=sys.stderr)
    return 0


def _named_species(definition: PackDefinition, values: list[str]) -> list[str]:
    """What a review names, as species ids: the contact sheets' numbers (`4`, `004`, `4,12`, the Nth species in pack.json),
    or a species id or common name. Raises KeyError on anything else."""
    by_name = {key: entry.id for entry in definition.species for key in (entry.id, entry.common_name.lower())}
    found = []
    for value in values:
        for token in filter(None, (part.strip() for part in value.split(","))):
            if token.isdigit() and 1 <= int(token) <= len(definition.species):
                found.append(definition.species[int(token) - 1].id)
            elif token.lower() in by_name:
                found.append(by_name[token.lower()])
            else:
                raise KeyError(f"{token!r} isn't on the sheets: {definition.id} has {len(definition.species)} species, numbered as in pack.json")
    return found


def _only(definition: PackDefinition, named: list[str]) -> PackDefinition | None:
    """The definition cut down to the species `--only` names (the sheets' numbers, ids or common names), or whole when
    it names none; None for a name the pack lacks, having said which, for the command to return 1."""
    try:
        return definition.only(_named_species(definition, named)) if named else definition
    except KeyError as error:
        print(error.args[0], file=sys.stderr)
        return None


def _silhouette_review(args: argparse.Namespace) -> int:
    from packbuilder.silhouettes import APPROVED, GAP, LOCK_FILE, PENDING, REJECTED, SilhouetteLock, review

    definition = PackDefinition.load(args.definition / "pack.json")
    lock = SilhouetteLock.load(args.definition / LOCK_FILE)
    try:
        review(lock, approve=_named_species(definition, args.approve), reject=_named_species(definition, args.reject),
               gap=_named_species(definition, args.gap), approve_all=args.approve_all, why=args.why)
    except KeyError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    counts = {state: sum(entry["review"] == state for entry in lock.species.values()) for state in (APPROVED, PENDING, REJECTED, GAP)}
    print(f"{lock.path}: " + ", ".join(f"{count} {state}" for state, count in counts.items()), file=sys.stderr)
    return 0


def _hero_sheets(args: argparse.Namespace) -> int:
    from packbuilder.definition import load_overrides
    from packbuilder.hero_photos import first_photos, sheets

    definition = PackDefinition.load(args.definition / "pack.json")
    repo = Path(__file__).resolve().parents[3]
    pack = args.pack or next((folder for folder in (repo / "packs" / definition.id, repo / "build" / "packs" / definition.id) if (folder / "pack.sqlite").exists()), None)
    if pack is None:
        print(f"no built pack for {definition.id}: run scripts/build-pack.sh or scripts/download-pack.sh", file=sys.stderr)
        return 1
    made, flags = sheets(definition, load_overrides(args.definition / "overrides.json"), first_photos(pack), BirdDetector(ensure_model(args.cache)), args.cache,
                         args.sheets or _art_sheets_path(definition.id) / "hero")
    print(f"{definition.id}: {len(flags)} first photos flagged: {', '.join(map(str, flags))}; sheets {', '.join(map(str, made))}", file=sys.stderr)
    return 0


def _built_pack(definition: PackDefinition, given: Path | None) -> Path | None:
    """The built pack a review reads: the one given, else packs/<id>, else build/packs/<id>."""
    repo = Path(__file__).resolve().parents[3]
    return given or next((folder for folder in (repo / "packs" / definition.id, repo / "build" / "packs" / definition.id) if (folder / "pack.sqlite").exists()), None)


def _photo_sheets(args: argparse.Namespace) -> int:
    """The photo review's sheets (#216): every bird's picks and the next of its pool, and what was flagged."""
    import json

    from packbuilder.definition import load_overrides
    from packbuilder.hero_photos import pick_sheets

    whole = PackDefinition.load(args.definition / "pack.json")
    definition = _only(whole, args.only)
    if definition is None:
        return 1
    pack = _built_pack(definition, args.pack)
    if pack is None:
        print(f"no built pack for {definition.id}: build it first", file=sys.stderr)
        return 1
    overrides = load_overrides(args.definition / "overrides.json")
    made, listing = pick_sheets(definition, overrides, pack, api_metadata(whole, args.cache, overrides), BirdDetector(ensure_model(args.cache)), args.cache,
                                args.sheets or _art_sheets_path(definition.id) / "photos", per_sheet=args.per_sheet, others=args.others)
    flagged = [row for row in json.loads(listing.read_text()) if row["flags"]]
    print(f"{definition.id}: {len(flagged)} of {len(definition.species)} birds flagged: {', '.join(str(row['number']) for row in flagged)}; {listing}; sheets {', '.join(map(str, made))}", file=sys.stderr)
    return 0


def _hero_candidates(args: argparse.Namespace) -> int:
    from packbuilder.definition import load_overrides
    from packbuilder.hero_photos import candidate_sheet

    definition = PackDefinition.load(args.definition / "pack.json")
    try:
        species = _named_species(definition, args.species)
    except KeyError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    overrides = load_overrides(args.definition / "overrides.json")
    metadata = api_metadata(definition, args.cache, overrides)
    print(candidate_sheet(definition, overrides, species, metadata, BirdDetector(ensure_model(args.cache)), args.cache, args.out, args.top), file=sys.stderr)
    return 0


def _hero_review(args: argparse.Namespace) -> int:
    from packbuilder.definition import load_overrides
    from packbuilder.hero_photos import propose, review, write_overrides

    definition = PackDefinition.load(args.definition / "pack.json")
    path = args.definition / "overrides.json"
    overrides = load_overrides(path)
    try:
        for proposal in args.propose:
            number, _, photo = proposal.partition("=")
            species_id, = _named_species(definition, [number])
            propose(definition, overrides, species_id, int(photo), args.why)
        accepted, declined = review(definition, overrides, args.definition, accept=_named_species(definition, args.accept),
                                    decline=_named_species(definition, args.decline), accept_all=args.accept_all)
    except (KeyError, ValueError) as error:
        print(error.args[0], file=sys.stderr)
        return 1
    write_overrides(path, overrides)
    print(f"{path}: {len(args.propose)} proposed, {len(accepted)} pinned, {len(declined)} declined", file=sys.stderr)
    return 0


def _art_sheets_path(pack_id: str) -> Path:
    return Path(__file__).resolve().parents[3] / "build" / "pack-art" / pack_id


def _patches(args: argparse.Namespace) -> int:
    """The patches alone (issue #133): each species painted from the reference bird its pack art was painted from."""
    from packbuilder.comfy import ComfyClient

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    definition = PackDefinition.load(args.definition / "pack.json")
    definition = _only(definition, args.only)
    if definition is None:
        return 1
    species = [entry.id for entry in definition.species]
    artist = _make_patch_artist(args, definition, ComfyClient(args.comfy))
    patches = artist.paint(species)
    sheets = artist.sheets(species, patches, args.sheets or _art_sheets_path(definition.id) / "patches", numbers={species_id: definition.number(species_id) for species_id in species})
    print(f"{definition.id} patches: {artist.painted} painted; contact sheets {', '.join(map(str, sheets))}", file=sys.stderr)
    return 0


def _patch_border(args: argparse.Namespace) -> int:
    """The border every patch of an exact edition wears (`patch_shape`), from one patch's cord as it was painted."""
    from PIL import Image

    from packbuilder.art import ART_DIR
    from packbuilder.patch_art import LOCK_FILE, PatchLock, PatchPrompts
    from packbuilder.patch_shape import border_strip

    definition = PackDefinition.load(args.definition / "pack.json")
    exact = PatchPrompts.load().editions[definition.id].exact
    if exact is None:
        print(f"{definition.id}'s edition has no exact shape in art/patch-prompts.json", file=sys.stderr)
        return 1
    try:
        species_id, = _named_species(definition, [args.species])
        entry = PatchLock.load(args.definition / LOCK_FILE).species[species_id]
    except (KeyError, ValueError) as error:
        print(f"no patch to take a border from: {error.args[0]}", file=sys.stderr)
        return 1
    # The cut as it was painted: a fitted patch already wears the border.
    painted = args.cache / "art" / "patches" / f"{entry.get('fitted_from') or entry['sha256']}.png"
    with Image.open(painted) as opened:
        strip = border_strip(opened, depth=exact.cord, length=args.length)
    target = ART_DIR / exact.border
    target.parent.mkdir(parents=True, exist_ok=True)
    strip.save(target)
    print(f"{target}: {strip.width} x {strip.height} px of {entry.get('common_name', species_id)}'s cord ({painted.name})", file=sys.stderr)
    return 0


def _patch_review(args: argparse.Namespace) -> int:
    from packbuilder.patch_art import LOCK_FILE, PatchLock, review

    lock = PatchLock.load(args.definition / LOCK_FILE)
    try:
        review(lock, approve=args.approve, reject=args.reject, gap=args.gap, approve_all=args.approve_all, why=args.why)
    except KeyError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    counts = {state: sum(entry["review"] == state for entry in lock.species.values()) for state in ("approved", "pending", "rejected", "gap")}
    print(f"{lock.path}: " + ", ".join(f"{count} {state}" for state, count in counts.items()), file=sys.stderr)
    return 0


def _cover(args: argparse.Namespace) -> int:
    """The cover alone: the set checked against its definition, then the cover step and its sheet, as `build` runs them."""
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    definition = PackDefinition.load(args.definition / "pack.json")
    card_set = load_set(args.definition / "set.json")
    check_set(card_set, definition)
    painter = _cover_painter(args, definition, card_set)
    cover = painter.paint()
    sheet = painter.sheet(args.sheets or _art_sheets_path(definition.id), card_set["edition"].get("name", ""))
    print(f"{definition.id} cover: {cover.review}, {painter.painted} painted; contact sheet {sheet}", file=sys.stderr)
    return 0 if sheet is not None else 1


def _bundle_covers(args: argparse.Namespace) -> int:
    from packbuilder.covers import bundle_covers

    covers = bundle_covers(args.definitions, args.cache / "covers", args.out)
    total = sum((args.out / cover["file"]).stat().st_size for cover in covers.values())
    print(f"{args.out}: {len(covers)} covers, {total / 1_000_000:.1f} MB", file=sys.stderr)
    return 0


def _cover_review(args: argparse.Namespace) -> int:
    from packbuilder.comfy import ComfyClient
    from packbuilder.covers import LOCK_FILE, CoverLock, CoverPainter, review

    definition = PackDefinition.load(args.definition / "pack.json")
    lock = CoverLock.load(args.definition / LOCK_FILE)
    try:
        review(lock, args.cache / "covers", approve=args.approve, reject=args.reject, why=args.why)
    except ValueError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    # Redraw the sheet so it shows the choice; nothing is painted (the client is never called).
    painter = CoverPainter(ComfyClient(COMFY), pack_id=definition.id, theme=lock.cover["theme"], lock=lock, cache_dir=args.cache / "covers")
    sheet = painter.sheet(args.sheets or _art_sheets_path(definition.id), definition.set.edition.name if definition.set else "")
    chosen = f", candidate {lock.cover['chosen']}; thumbnail {lock.thumbnail_path}" if lock.cover["review"] == "approved" else ""
    print(f"{lock.path}: {lock.cover['review']}{chosen}; contact sheet {sheet}", file=sys.stderr)
    return 0


def _mascot_cache() -> Path:
    return Path(__file__).resolve().parents[2] / "cache" / "mascot"


def _mascot_sheets() -> Path:
    return Path(__file__).resolve().parents[3] / "build" / "mascot"


def _mascot(args: argparse.Namespace) -> int:
    from packbuilder.comfy import ComfyClient
    from packbuilder.mascot_art import LOCK_PATH, MascotArtist, MascotLock

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    artist = MascotArtist(ComfyClient(args.comfy), MascotLock.load(args.lock or LOCK_PATH), args.cache)
    artist.paint(args.only)
    sheets = artist.sheets(args.sheets or _mascot_sheets())
    print(f"mascot: {artist.painted} painted; contact sheets {', '.join(map(str, sheets))}", file=sys.stderr)
    return 0


def _mascot_review(args: argparse.Namespace) -> int:
    from packbuilder.mascot_art import LOCK_PATH, MascotLock, draw_sheets, review

    lock = MascotLock.load(args.lock or LOCK_PATH)
    try:
        review(lock, args.cache, approve=args.approve, reject=args.reject, why=args.why)
    except ValueError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    sheets = draw_sheets(lock, args.cache, args.sheets or _mascot_sheets())
    states = ", ".join(f"{bird}: {entry['review']}" + (f" ({entry['chosen']})" if entry.get("chosen") else "") for bird, entry in lock.birds.items())
    print(f"{lock.path}: {states}; contact sheets {', '.join(map(str, sheets))}", file=sys.stderr)
    return 0


def _mascot_assets(args: argparse.Namespace) -> int:
    from packbuilder.mascot_art import LOCK_PATH, MascotLock, StaleApproval, write_app_assets

    try:
        written = write_app_assets(MascotLock.load(args.lock or LOCK_PATH))
    except StaleApproval as error:
        print(error.args[0], file=sys.stderr)
        return 1
    print(f"mascot-assets: {len(written)} files written under BirdJournal/", file=sys.stderr)
    return 0


def _lore_writer(args: argparse.Namespace, definition: PackDefinition):
    """The lore step (issue #56): writes what `lore.lock.json` lacks, or what --regenerate-lore names, through the
    Anthropic API; the key is read only when a request is needed."""
    from packbuilder.lore import ALL, DEFAULT_INTERVAL, LOCK_FILE, MODEL, AnthropicLoreClient, LoreLock, LoreWriter, api_key_from_environment, shared_lore

    model = args.lore_model or MODEL
    lock = LoreLock.load(args.definition / LOCK_FILE)
    by_name = {entry.common_name.lower(): entry.id for entry in definition.species}
    ids = {entry.id for entry in definition.species}

    def species_ids(names: list[str], option: str) -> frozenset[str]:
        found = set()
        for name in names:
            if name == ALL or name in ids:
                found.add(name)
            elif name.lower() in by_name:
                found.add(by_name[name.lower()])
            else:
                raise SystemExit(f"{option} {name!r}: no such species in {definition.id}")
        return frozenset(found)

    return LoreWriter(
        lock=lock, client_factory=lambda: AnthropicLoreClient(api_key_from_environment(), model), model=model,
        regenerate=species_ids(args.regenerate_lore, "--regenerate-lore"), regenerate_titles=species_ids(args.regenerate_title, "--regenerate-title"),
        titles=not args.no_titles, interval=args.lore_interval if args.lore_interval is not None else DEFAULT_INTERVAL, budget=args.lore_budget,
        shared=shared_lore(args.definition.resolve().parent, args.definition.resolve().name),
    )


def _lore(args: argparse.Namespace) -> int:
    """The fact sheets and lore alone: the descriptions and stats from the cache, then the lore step, as `build` runs
    them, so the lore can be written and reviewed before a pack build."""
    from packbuilder.definition import load_overrides
    from packbuilder.lore import InvalidLore, LoreAPIError, LoreBudgetExceeded, MissingAPIKey, review_sheet
    from packbuilder.pipeline import describe, fact_sheets
    from packbuilder.selection import Overrides
    from packbuilder.stats import Datasets, StatsFixes, TypeLines, join
    from packbuilder.writer import SpeciesResult

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    definition = PackDefinition.load(args.definition / "pack.json")
    species = [entry for entry in definition.species if not args.only or entry.id in args.only or entry.common_name.lower() in {name.lower() for name in args.only}]
    joined = join(species, Datasets.load(args.cache), StatsFixes.load(), TypeLines.load())
    descriptions = WikipediaDescriptions(args.cache, lock_path=args.definition / "wikipedia.lock.json")
    overrides = load_overrides(args.definition / "overrides.json")
    results = [
        SpeciesResult(entry=entry, photos=[], gap=False, description=describe(entry, Overrides.from_mapping(overrides.get(entry.scientific_name, {})), descriptions))
        for entry in species
    ]
    sheets = fact_sheets(results, overrides, joined, descriptions)
    writer = _lore_writer(args, definition)
    try:
        written = writer.write([(r.entry.id, r.entry.common_name, r.entry.scientific_name) for r in results], sheets)
    except (MissingAPIKey, LoreAPIError, LoreBudgetExceeded, InvalidLore) as error:
        logging.getLogger("packbuilder").error("lore stopped: %s", error)
        return 2
    sheet = review_sheet(writer.lock, args.lore_review or _lore_review_path(definition.id), definition.name, [entry.id for entry in definition.species])
    titled = sum(bool(lore.title) for lore in written.values())
    print(
        f"{len(written)} of {len(species)} species have lore and {titled} a story title ({writer.requests} requests, "
        f"{writer.title_requests} of them for a title alone); review file {sheet}", file=sys.stderr,
    )
    return 0


def _lore_review_path(pack_id: str) -> Path:
    return Path(__file__).resolve().parents[3] / "build" / "lore" / pack_id / "review.md"


def _lore_review(args: argparse.Namespace) -> int:
    from collections import Counter

    from packbuilder.lore import APPROVED, LOCK_FILE, PENDING, REJECTED, LoreLock, review, review_sheet

    definition = PackDefinition.load(args.definition / "pack.json")
    lock = LoreLock.load(args.definition / LOCK_FILE)
    if not lock.species:
        print(f"{lock.path} has no lore yet: build the pack first", file=sys.stderr)
        return 1
    try:
        review(
            lock, approve=args.approve, reject=args.reject, approve_all=args.approve_all, why=args.why,
            approve_titles=args.approve_title, reject_titles=args.reject_title, approve_all_titles=args.approve_all_titles,
        )
    except KeyError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    sheet = review_sheet(lock, args.sheet or _lore_review_path(definition.id), definition.name, [entry.id for entry in definition.species])
    counts = Counter(entry["review"] for entry in lock.species.values())
    titles = Counter(entry["title"]["review"] if entry.get("title") else "not written" for entry in lock.species.values())
    print(
        f"{lock.path}: lore " + ", ".join(f"{counts[state]} {state}" for state in (APPROVED, PENDING, REJECTED))
        + "; titles " + ", ".join(f"{titles[state]} {state}" for state in (APPROVED, PENDING, REJECTED, "not written")) + f"; review file {sheet}",
        file=sys.stderr,
    )
    return 0


def _art_references(args: argparse.Namespace) -> int:
    from packbuilder.art_references import export
    from packbuilder.definition import load_overrides
    from packbuilder.pack_art import LOCK_FILE, ArtLock

    definition = PackDefinition.load(args.definition / "pack.json")
    references = export(
        definition.id, ArtLock.load(args.definition / LOCK_FILE), load_overrides(args.definition / "overrides.json"),
        args.pack / "pack.sqlite", args.cache / "art", args.out,
    )
    print(f"{args.out}: {len(references['species'])} reference birds", file=sys.stderr)
    if references["missing"]:
        print(f"not in the cache (build the pack art first): {', '.join(references['missing'])}", file=sys.stderr)
    if references["no_reference"]:
        print(f"painted from text, so no scene art: {', '.join(references['no_reference'])}", file=sys.stderr)
    return 0


def _art_review(args: argparse.Namespace) -> int:
    from collections import Counter

    from packbuilder.pack_art import APPROVED, GAP, LOCK_FILE, PENDING, REJECTED, ArtLock, review

    lock = ArtLock.load(args.definition / LOCK_FILE)
    if not lock.species:
        print(f"{lock.path} has no pack art yet: build the pack first", file=sys.stderr)
        return 1
    try:
        review(lock, approve=args.approve, reject=args.reject, gap=args.gap, approve_all=args.approve_all, why=args.why)
    except KeyError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    counts = Counter(entry["review"] for entry in lock.species.values())
    print(f"{lock.path}: " + ", ".join(f"{counts[state]} {state}" for state in (APPROVED, PENDING, REJECTED, GAP)), file=sys.stderr)
    unchecked = [entry["common_name"] for entry in lock.species.values() if entry["review"] == PENDING]
    if unchecked:
        print(f"still pending (from text or not faithful, approve by name): {', '.join(unchecked)}", file=sys.stderr)
    return 0


def _thumbnails(args: argparse.Namespace) -> int:
    from packbuilder.thumbnails import write_thumbnails

    written = write_thumbnails(args.pack, args.out)
    print(f"{len(written)} thumbnails in {args.out}")
    return 0


def _set(args: argparse.Namespace) -> int:
    import json

    from packbuilder.sets import DEFAULT_TOLERANCE_KM, PublicBoundaries, Taxonomy, build_set, dump_set, polygon_area_km2

    definition = PackDefinition.load(args.definition / "pack.json")
    tolerance = args.tolerance_km if args.tolerance_km is not None else DEFAULT_TOLERANCE_KM
    document = build_set(definition, args.definition, PublicBoundaries(args.cache), Taxonomy.load(args.cache), tolerance_km=tolerance)
    text = dump_set(document)
    (args.definition / "set.json").write_text(text, encoding="utf-8")
    for region in document["regions"]:
        points = sum(len(ring) for polygon in region["polygons"] for ring in polygon)
        area = sum(polygon_area_km2(polygon) for polygon in region["polygons"])
        size = len(json.dumps(region, ensure_ascii=False, separators=(",", ":")))
        print(f"{region['name']}: {len(region['polygons'])} polygons, {points} points, {area:,.0f} km², {size:,} bytes in the index", file=sys.stderr)
    print(f"wrote {args.definition / 'set.json'}: {len(document['species'])} species, {len(text):,} bytes", file=sys.stderr)
    return 0


def _index(args: argparse.Namespace) -> int:
    from packbuilder.covers import StaleThumbnail
    from packbuilder.index import write_index

    repo_root = Path(__file__).resolve().parents[3]
    try:
        index = write_index(repo_root / "packs" / "manifest.json", repo_root / "packbuilder" / "packs", args.out, args.repo)
    except StaleThumbnail as error:
        print(error.args[0], file=sys.stderr)
        return 1
    covers = sum("cover" in entry for entry in index["packs"])
    print(f"wrote {args.out} with {len(index['packs'])} packs, {covers} with a cover", file=sys.stderr)
    return 0


def _draft(args: argparse.Namespace) -> int:
    import json

    from packbuilder.species_list import SpeciesCounts, birdnet_labels, draft, known_entries

    repo = Path(__file__).resolve().parents[3]
    counts = SpeciesCounts(tuple(args.place), args.cache, args.before)
    months = tuple(int(m) for m in args.season.split(",")) if args.season else ()
    result = draft(
        counts, birdnet_labels(repo / "models" / "BirdNET+_V3.0-preview3.1_Global_11K_Labels.csv"),
        known_entries(sorted((repo / "packbuilder" / "packs").iterdir())), args.top,
        season_months=months, season_top=args.season_top, add=args.add, exclude=set(args.exclude),
    )
    for ranked, why in result.skipped:
        print(f"skipped   {ranked.name} ({ranked.common_name}), {why}", file=sys.stderr)
    for ranked, name in result.renamed:
        print(f"renamed   {ranked.name} ({ranked.common_name}) as BirdNET's {name}: check", file=sys.stderr)
    for ranked in result.unresolved:
        print(f"UNRESOLVED {ranked.name} ({ranked.common_name}, taxon {ranked.taxon_id}, {ranked.count} obs): not a BirdNET label", file=sys.stderr)
    print(f"{len(result.species)} species", file=sys.stderr)
    json.dump(result.species, sys.stdout, indent=2, ensure_ascii=False)
    print()
    return 0


def _draft_continental(args: argparse.Namespace) -> int:
    import json
    import statistics

    from packbuilder import species_list
    from packbuilder.continental import draft, load_sample, read_geomodel, report, species_entries
    from packbuilder.sets import Taxonomy

    repo = Path(__file__).resolve().parents[3]
    sample = load_sample(args.cities)
    occurrence, geomodel = read_geomodel(repo / "models")
    labels = species_list.birdnet_labels(repo / "models" / "BirdNET+_V3.0-preview3.1_Global_11K_Labels.csv")
    try:
        result = draft(
            occurrence, geomodel, labels, sample.cities, args.count, add=args.add, exclude=set(args.exclude),
            geomodel_names=sample.geomodel_names, runners_up=args.runners_up if args.report else 0,
        )
    except ValueError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    known: dict[str, dict] = {}
    for entry in species_list.known_entries(sorted((repo / "packbuilder" / "packs").iterdir())).values():
        known.setdefault(entry["scientific_name"], entry)
    entries = species_entries(result.picks, known, lambda name: species_list.named_taxon(name, args.cache))
    for geomodel_name, label_name in result.renamed:
        print(f"renamed   the geomodel's {geomodel_name} as BirdNET's {label_name}: check", file=sys.stderr)
    for name in entries.unresolved:
        print(f"UNRESOLVED {name} ({labels[name]}): iNaturalist has no species of that name, so its entry has no taxon", file=sys.stderr)
    weakest = min(range(len(sample.cities)), key=lambda c: result.coverage[c])
    print(
        f"{len(result.picks)} species, {len(entries.new)} new to the project; coverage median {100 * statistics.median(result.coverage):.1f} %, "
        f"weakest {sample.cities[weakest].name} at {100 * result.coverage[weakest]:.1f} %", file=sys.stderr,
    )
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report(result, sample.cities, entries, Taxonomy.load(args.cache)), encoding="utf-8")
        print(f"wrote {args.report}", file=sys.stderr)
    json.dump(entries.species, sys.stdout, indent=2, ensure_ascii=False)
    print()
    return 0


def _calibrate_rarity(args: argparse.Namespace) -> int:
    import json

    import onnxruntime

    from packbuilder.rarity import GRID_SIZE, Region, calibration, pooled, readings

    repo = Path(__file__).resolve().parents[3]
    model = "BirdNET+_Geomodel_V3.0.4_Global_14K_FP16.onnx"
    session = onnxruntime.InferenceSession(str(repo / "models" / model))
    labels_file = repo / "models" / "BirdNET+_Geomodel_V3.0.4_Global_14K_Labels.txt"
    labels = [line.split("\t")[1] for line in labels_file.read_text(encoding="utf-8").splitlines() if line]
    definitions = pooled([PackDefinition.load(folder / "pack.json") for folder in sorted((repo / "packbuilder" / "packs").iterdir())])
    regions = [Region(d.bounding_box, [s.scientific_name for s in d.species]) for d in definitions]
    values, unknown = readings(lambda inputs: session.run(["probabilities"], {"input": inputs})[0], labels, regions)
    document = calibration(values, version=args.version, geomodel=model, packs=[d.id for d in definitions], grid_size=GRID_SIZE, unknown=unknown)
    out = args.out or repo / "BirdJournal" / "BirdJournalKit" / "Sources" / "Identification" / "RarityCalibration.json"
    out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"calibration {args.version}: {document['thresholds']} from {document['readings']} readings; geomodel lacks {document['unknown_species']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
