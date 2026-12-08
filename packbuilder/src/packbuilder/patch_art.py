"""Patch art (issue #133, of #131, design guide 2.0): one embroidered patch per species per edition, the only painting
in the app. Each set's patch has its own shape, cord, twill and stitched motif (`art/patch-prompts.json`).

A patch is painted on comfybox with the committed `patch-art` workflow from the species' reference bird isolated on
white, the same bird its pack art was painted from: the pack-art lock (`art.lock.json`) names its photo and isolation
seed, and the isolated bird is in the art cache (`packbuilder.pack_art`). `overrides.json` can pin another of the pack's
photos (`art.patch.reference`, isolated here when the cache lacks it) and give the plumage facts the thread keeps getting
wrong (`art.patch.markings`); the bird stands where it lives (`art.setting`). The painting lies flat on white card under
even light, so the app does the lighting; the step cuts the patch from the card (`cut_from_card`: every edition's shape
is convex) and measures the bird inside it against its reference (`measure`). The measure ranks and flags, it doesn't
decide: in the samples thread colour moved a good House Finch about as far from its photo (ΔE ~20) as a failed Black
Phoebe (~23), so every patch is reviewed by the maintainer on the contact sheets, and a rejected one is painted again
with the next seed. There is no colour fit: the bird's mask inside a patch can take in the leaves beside it, and a fit
would recolour them.

`patch.lock.json` beside the pack definition pins each species' patch: its reference photo, isolation seed, workflow,
prompts version, setting, markings and edition, its seed, the cut patch's SHA-256 (its file in `<cache>/patches/`), the measure and the
review (pending, approved, rejected or gap, as for pack art). A new reference, workflow or edition paints a patch again;
new prompts don't, since the review is the costly part: a rejected patch takes the current templates. `layers` turns an approved patch into what the app lights
and animates: the colour on transparency, a height map, the cord's mask and the stitch order.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import zlib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from scipy.spatial import ConvexHull

from packbuilder.art import ART_DIR, Workflow, reference_crop
from packbuilder.comfy import ComfyClient, PaintingFailed
from packbuilder.contact_sheets import grid, write_listing
from packbuilder.crops import upright
from packbuilder.fidelity import lab, measure as measure_bird
from packbuilder.geometry import Box
from packbuilder.painting import ISOLATE_SEED, Painter, png
from packbuilder.pack_art import APPROVED, GAP, PENDING, REJECTED, UNPAINTED, ArtLock
from packbuilder.patch_shape import CUT_TO_FIT, ExactShape, cord_inside, fit_to

log = logging.getLogger("packbuilder.patch_art")

LOCK_FILE = "patch.lock.json"
SIZE = 720
"""The cut patch's longest side."""
PEEL_LIMIT = 0.015
"""The share of the patch's cord (its outer `CORD_DEPTH` at `SIZE`) that may be bare card: above it, a corner of the card has peeled up
into the cut (FLUX.3 sometimes paints a lifted corner, about one patch in fifteen on the Los Angeles run), and the patch
is painted again with the next seed."""
PEEL_ATTEMPTS = 3
MARGIN_TRIES = 3
"""Seeds the band of a bird with a margin is painted with before the try that passed the most checks is kept."""
BIRD_CLEARANCE = 3
"""Pixels at the edges of the patch's `interior` (which stops 15 px inside the cord's groove at `SIZE`) that the bird may
not reach: a bill, tail or wingtip there is under or against the border (#217, the maintainer's test for every patch)."""
SHAPE_LIMIT = 0.88
"""The least `shape_fit` of a patch that is its edition's shape; under it the patch is painted again, as for a peeled corner.
On the trial patches of #58 the Bay Area's hexagons on their flat measured 0.95 and 0.99 and those on a point 0.80 to 0.85; the
Pacific Northwest's pentagons 0.91 to 0.97, and two lopsided ones 0.83 and 0.86. An edition sets its own (`shape_limit`) where
a near shape scores close: of the Bay Area's 158 first patches the 11 octagons measured 0.88 to 0.915 and all but five of the
hexagons 0.92 and up."""
PEEL_PIECE = 150
"""The smallest patch of bare card, in pixels at `SIZE`, that counts as peeled: smaller ones are the sheen of the cord's thread."""
CORD_DEPTH = 25.0
# How deep a rim of card can reach, and how much of a patch it can be (the Los Angeles patches' run from 2% to 7%).
RIM_DEPTH = 60
RIM_MINIMUM = 0.015
RIM_LIMIT = 0.12
"""How far the merrowed cord runs in from the patch's edge at `SIZE`: measured on every edition's samples, the cord
ends in a dark groove about 25 px in, whatever the shape."""


DEFAULT_SETTING = "perch"


@dataclass(frozen=True)
class PatchPin:
    """What `overrides.json` says of one species' patch: its setting (`art.setting`), the pack photo to paint from instead
    of its pack art's (`art.patch.reference`), the plumage facts to state (`art.patch.markings`), and whether a dark bird
    gets the black-thread clause (`art.patch.dark_clause`)."""

    setting: str = DEFAULT_SETTING
    reference: int | None = None
    markings: str | None = None
    box: tuple[float, float, float, float] | None = None
    """The bird in the pinned photo as fractions of its width and height (x0, y0, x1, y1), for a bird the detector can't
    see: a poorwill on bark mulch."""
    dark_clause: bool = True
    """False for a bird that is black all over (#58: a crow, a cowbird): the clause keeps "the same contrast as the
    reference", so the sheen on black feathers was stitched as white patches, whatever the markings said."""
    crop: tuple[float, float, float, float] | None = None
    """The part of the isolated reference bird the patch is painted from, as fractions of the bird's own width and height
    (x0, y0, x1, y1; `art.patch.crop`), for a bird a badge's shape makes small: an upright hawk in the Continental
    edition's wide rectangle is painted from its head down to its feet, without the tail below the branch (#215)."""

    canvas: tuple[int, int] | None = None
    """The picture this bird's patch is painted on, width by height, in place of its edition's (`art.patch.canvas`): the
    model fits a badge to its picture and to its bird, so a long bird on water came out 1.63 to 1.74 wide on the
    Continental edition's 1152 x 864 over six seeds, and a narrower card leaves a wide badge no room (#215)."""

    defaults: bool = True
    """False for a bird its edition's defaults (`PatchSpec.defaults`) should leave alone (`art.patch.defaults: false`)."""

    seed: int | None = None
    """The seed the patch is painted at (`art.patch.seed`), one chosen from a trial sweep (#217, round 15)."""

    guide: dict | None = None
    """Paint from a guide (`art.patch.guide`: {"width": share of the badge's width the bird takes, "denoise"}): a
    picture of the badge with the reference bird pasted at that size, partly denoised (`patch-art-guided`), since the
    model otherwise paints a bird about two thirds of the badge wide whatever the reference shows (#217, round 13)."""

    margin_anchor: str = "bottom"
    """Where the picture drawn smaller stays put (`art.patch.margin_anchor`): "bottom" keeps its own ground at the border
    and paints only the top and sides (the maintainer, #217: "Keep the original bottom"); "centre" paints all round."""

    margin: float = 0.0
    """How much smaller the kept patch's picture is drawn inside its badge, the band round it painted on
    (`art.patch.margin`, `patch_margin`): a bird the model paints from border to border (#217)."""

    reuse_painting: bool = False
    """A rejected patch's own painting fitted again, not painted anew (`art.patch.reuse_painting`), for a bird whose
    painting is right and only needs its margin (#217, round 9)."""

    margin_tries: int = 0
    """Seeds the band may take, in place of `MARGIN_TRIES` when more (`art.patch.margin_tries`)."""

    margin_words: str | None = None
    """Words added to the band's prompt (`art.patch.margin_words`): "keep the head exactly as painted"."""

    margin_scenery: bool = False
    """Whether the band's thick scenery (a branch) reaching the cord fails a try (`art.patch.margin_scenery`)."""

    attempts: int = 0
    """Seeds this bird may take before the closest painting is kept (`art.patch.attempts`), in place of `PEEL_ATTEMPTS`
    when more: a bird whose paintings keep touching the border (#217)."""

    @classmethod
    def from_art(cls, art: dict) -> "PatchPin":
        patch = art.get("patch") or {}
        box, crop, canvas = patch.get("box"), patch.get("crop"), patch.get("canvas")
        return cls(
            setting=art.get("setting") or DEFAULT_SETTING,
            reference=patch.get("reference"),
            markings=patch.get("markings"),
            box=tuple(box) if box else None,
            dark_clause=patch.get("dark_clause", True),
            crop=tuple(float(part) for part in crop) if crop else None,
            canvas=tuple(int(side) for side in canvas) if canvas else None,
            defaults=patch.get("defaults", True),
            seed=int(patch["seed"]) if patch.get("seed") is not None else None,
            guide=patch.get("guide"),
            margin_anchor=patch.get("margin_anchor", "bottom"),
            margin=float(patch.get("margin", 0.0)),
            reuse_painting=bool(patch.get("reuse_painting", False)),
            margin_tries=int(patch.get("margin_tries", 0)),
            margin_words=patch.get("margin_words"),
            margin_scenery=bool(patch.get("margin_scenery", False)),
            attempts=int(patch.get("attempts", 0)),
        )


@dataclass(frozen=True)
class PatchDefault:
    """What an edition gives every bird of a group (`defaults` in `patch-prompts.json`), so a whole run needs no pin
    apiece (#215, the maintainer's round 2 answers for the 300 of #217): a `crop` or a `canvas` as `art.patch` would
    pin them, and `words` after the bird's own markings. A bird's own pin of the same thing stands, and the default
    gives it nothing."""

    name: str
    genera: tuple[str, ...]
    """The genera it is for, as the definition spells them; a species id begins with its genus."""
    crop: tuple[float, float, float, float] | None = None
    canvas: tuple[int, int] | None = None
    words: str | None = None
    upright: float | None = None
    """Only for a bird whose reference stands at least this many times as tall as it is wide: a crop from head to feet
    is for an upright bird in a wide badge, not a hawk soaring or a heron hunched along a branch."""

    @classmethod
    def from_mapping(cls, data: dict) -> "PatchDefault":
        return cls(data["name"], tuple(data["genera"]), tuple(float(part) for part in data["crop"]) if data.get("crop") else None,
                   tuple(int(side) for side in data["canvas"]) if data.get("canvas") else None, data.get("words"), data.get("upright"))

    def gives(self, pin: "PatchPin", reference: Image.Image) -> bool:
        """Whether it has anything to give this bird: what it would set, the bird's own pin hasn't, and the bird stands
        as it asks."""
        if (self.crop and pin.crop) or (self.canvas and pin.canvas):
            return False
        return self.upright is None or _tall(reference) >= self.upright


@dataclass(frozen=True)
class PatchSpec:
    """One edition's patch."""

    shape: str
    cord: str
    twill: str
    motif: str
    outline: tuple[tuple[float, float], ...] | None = None
    """The shape as a polygon in the patch's own bounding box (x right, y down, 0 to 1), for an edition whose words the
    model reads loosely: a hexagon comes out on its point as often as on its flat (`shape_fit`). Not a painting input,
    so not in `as_dict`, which the lock compares."""
    shape_limit: float | None = None
    """The least `shape_fit` of this edition's shape, where `SHAPE_LIMIT` lets a near shape through. Not in `as_dict` either."""
    canvas: tuple[int, int] | None = None
    """The picture the patch is painted on, width by height, where the card's own does not hold the shape: the model fits
    a badge to its picture, so the Continental edition's wide rectangle came out nearly square on the card's upright
    864 x 1152 (#213). A painting input, so in `as_dict` for an edition that has one."""
    aspect: tuple[float, float] | None = None
    """The least and the greatest width over height of a cut patch that is this edition's shape, for a shape whose
    outline fills its bounding box whatever its proportions (`shape_fit` measures inside that box, so a square fits a
    wide rectangle's outline perfectly). Not a painting input."""
    composition: str | None = None
    """Words every bird of the edition is painted with, after its own markings: where an exact shape takes cloth from
    two sides of a painting that isn't the shape, the bird is asked to keep clear of the border (#215). Prompt words,
    so not in `as_dict`: like a new prompts version, they repaint nothing that was reviewed."""
    exact: ExactShape | None = None
    """The one outline and border every patch of the edition is finished in, exactly (`patch_shape`, #215): the cut
    painting is fitted to it, with no model. Not a painting input, so not in `as_dict`: a lock entry records the outline
    it was fitted to (`exact`), and one fitted to another, or to none, is fitted again from its own painting."""
    defaults: tuple[PatchDefault, ...] = ()
    """What the edition gives whole groups of birds (`PatchDefault`). Not a painting input either: a default's crop,
    canvas and words are recorded in the lock as a pin's are, and like a pin's repaint nothing that was reviewed."""

    def with_defaults(self, species_id: str, pin: "PatchPin", reference: Image.Image) -> tuple["PatchPin", list[str]]:
        """The bird's pin with what its edition's defaults give it, and their names. `reference` is its isolated bird."""
        if not pin.defaults:
            return pin, []
        genus = species_id.split("-")[0].capitalize()
        names = []
        for default in self.defaults:
            if genus not in default.genera or not default.gives(pin, reference):
                continue
            markings = " ".join(part for part in (pin.markings, default.words) if part) or None
            pin = replace(pin, crop=pin.crop or default.crop, canvas=pin.canvas or default.canvas, markings=markings)
            names.append(default.name)
        return pin, names

    @property
    def least_fit(self) -> float:
        return self.shape_limit if self.shape_limit is not None else SHAPE_LIMIT

    def aspect_miss(self, width_over_height: float) -> float:
        """How far outside the edition's proportions a patch is, as a part of the nearer limit; 0 inside them, or for
        an edition that sets none."""
        if self.aspect is None:
            return 0.0
        least, greatest = self.aspect
        return max(least / width_over_height, width_over_height / greatest, 1.0) - 1.0

    def as_dict(self) -> dict:
        edition = {"shape": self.shape, "cord": self.cord, "twill": self.twill, "motif": self.motif}
        return {**edition, "canvas": list(self.canvas)} if self.canvas else edition


@dataclass(frozen=True)
class PatchPrompts:
    version: int
    template: str
    dark: str
    dark_lightness: float
    editions: dict[str, PatchSpec]
    settings: dict[str, str]

    @classmethod
    def load(cls, path: Path = ART_DIR / "patch-prompts.json") -> "PatchPrompts":
        data = json.loads(Path(path).read_text())
        return cls(data["version"], data["template"], data["dark"], data["dark_lightness"],
                   {pack: _spec(spec) for pack, spec in data["editions"].items()}, data["settings"])

    def render(self, spec: PatchSpec, dark: bool, setting: str = DEFAULT_SETTING, markings: str | None = None) -> str:
        words = " ".join(part for part in (markings, spec.composition) if part)
        return self.template.format(shape=spec.shape, cord=spec.cord, twill=spec.twill, motif=spec.motif, dark=self.dark if dark else "",
                                    setting=self.settings[setting], markings=f" {words}" if words else "")


def _spec(edition: dict) -> PatchSpec:
    """An entry of `editions` in patch-prompts.json; its lists are tuples here."""
    return PatchSpec(**{**edition, **{key: tuple(map(tuple, edition[key])) if key == "outline" else tuple(edition[key])
                                      for key in ("outline", "canvas", "aspect") if edition.get(key)},
                        **({"exact": ExactShape.from_mapping(edition["exact"])} if edition.get("exact") else {}),
                        **({"defaults": tuple(PatchDefault.from_mapping(default) for default in edition["defaults"])} if edition.get("defaults") else {})})


@dataclass(frozen=True)
class Patch:
    """One species' patch as the step has it."""

    species_id: str
    review: str
    file: Path | None
    """The cut patch (RGBA PNG) in the cache; None for a gap or a patch that failed."""
    photos: tuple[int, ...] = ()
    """The iNaturalist ids of the photos its reference bird was isolated from."""

    @property
    def ships(self) -> bool:
        return self.review == APPROVED and self.file is not None

    @property
    def settled(self) -> bool:
        return self.ships or self.review == GAP


class PatchLock(ArtLock):
    """`patch.lock.json`: per species id, what its patch was painted from and its review (see the module)."""

    COMMENT = (
        "Patch art (issue #133, of #131), written by `packbuilder patches` and `packbuilder patch-review`; review on the contact sheets in "
        "build/pack-art/<pack id>/patches/. Per species: the reference photo and isolation seed (from art.lock.json, or art.patch.reference), the "
        "workflow and patch prompts versions, the setting and any markings it was painted with, the edition's patch, the seed, the cut patch's SHA-256 (its file in <cache>/patches/), the bird's measure against its "
        "reference, whether the dark-bird clause was used, and the review: pending, approved (in the pack), rejected (painted again with the next "
        "seed by the next run) or gap (no patch; why)."
    )


@dataclass(frozen=True)
class Reference:
    """A species' reference bird, isolated on white, from its pack art."""

    photo_id: int
    isolate_seed: int
    image: Image.Image


@dataclass
class PatchArtist:
    """Paints what the patch lock lacks for one pack. `art_lock` is the pack's pack-art lock, which names each species'
    reference; `cache_dir` is the art cache (isolated birds in `isolated/`, patches written to `patches/`)."""

    client: ComfyClient
    pack_id: str
    lock: PatchLock
    art_lock: ArtLock
    cache_dir: Path
    prompts: PatchPrompts = field(default_factory=PatchPrompts.load)
    pins: dict[str, PatchPin] = field(default_factory=dict)
    originals: Path | None = None
    """The downloaded originals (`<photo id>.<extension>`), which a pinned reference is isolated from when the cache lacks it."""
    find_bird: Callable[[Image.Image], Box] | None = None
    """The bird's box in an original, for that isolation."""

    def __post_init__(self):
        self.cache_dir = Path(self.cache_dir)
        self.painter = Painter(self.client)
        self.workflow = Workflow.load("patch-art")
        self.spec = self.prompts.editions[self.pack_id]
        self.painted = 0

    def paint(self, species_ids: list[str]) -> dict[str, Patch]:
        """Every species' patch, painting only what the lock lacks; the lock is written after each, so a run resumes."""
        patches = {}
        for number, species_id in enumerate(species_ids, start=1):
            try:
                patches[species_id] = self._species(species_id, number, len(species_ids))
            except (PaintingFailed, ValueError, OSError, KeyError) as error:  # one species' failure never stops the run
                log.error("  patch for %s failed: %s", species_id, error)
                patches[species_id] = Patch(species_id, UNPAINTED, None)
        log.info("patches: %d painted, %d approved, %d to review, %d gaps", self.painted,
                 *(sum(p.review == state for p in patches.values()) for state in (APPROVED, PENDING, GAP)))
        return patches

    def reference(self, species_id: str) -> Reference:
        """The isolated bird the species' pack art was painted from. Raises KeyError when the pack art has none."""
        art = self.art_lock.species[species_id]
        pinned = self.pins.get(species_id, PatchPin()).reference
        if pinned is not None:
            return self._isolated(pinned, self.pins[species_id].box)
        if not art.get("photos"):
            raise KeyError(f"{species_id}: its pack art was painted from text; a patch needs a reference bird")
        photo_id, seed = art["photos"][0], art.get("isolate_seed") or ISOLATE_SEED
        found = cached_isolations(self.cache_dir, photo_id)
        if seed in found:
            return Reference(photo_id, seed, Image.open(found[seed]).convert("RGB"))
        raise KeyError(f"{species_id}: no isolated bird for photo {photo_id} seed {seed} in {self.cache_dir / 'isolated'}; run the pack build to make it")

    def _isolated(self, photo_id: int, box: tuple[float, float, float, float] | None = None) -> Reference:
        """A pinned photo's isolated bird, from the cache or isolated now from its original, as pack art does."""
        found = cached_isolations(self.cache_dir, photo_id)
        if found:
            seed = min(found)
            return Reference(photo_id, seed, Image.open(found[seed]).convert("RGB"))
        # The originals keep the extension iNaturalist gave them: .jpg, .jpeg, .png.
        original = next(iter(sorted(self.originals.glob(f"{photo_id}.*"))), None) if self.originals is not None else None
        if original is None or (self.find_bird is None and box is None):
            raise KeyError(f"photo {photo_id}: no isolated bird in the cache and no original to isolate it from")
        with Image.open(original) as opened:
            image = upright(opened).convert("RGB")
        crop = reference_crop(image, Box(*box) if box else self.find_bird(image))
        from packbuilder.art import ArtPrompts

        prompt = ArtPrompts.load().isolate
        isolation = self.painter.isolate(crop, self.painter.mask(crop), prompt, str(photo_id), seed=ISOLATE_SEED)
        key = f"{photo_id}-s{ISOLATE_SEED}-{self.painter.isolate_workflow.tag}-i{hashlib.sha256(prompt.encode()).hexdigest()[:10]}"
        path = self.cache_dir / "isolated" / f"{key}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        isolation.image.save(path)
        path.with_suffix(".json").write_text(json.dumps({"seed": isolation.attempt.seed, "attempts": isolation.attempts, "fitted": isolation.attempt.after.as_dict()}) + "\n")
        log.info("  photo %d: isolated, seed %d", photo_id, isolation.attempt.seed)
        return Reference(photo_id, isolation.attempt.seed, isolation.image.convert("RGB"))

    def _inputs(self, reference: Reference) -> dict:
        """What a reviewed patch is painted again for. The prompts aren't among them: see the module."""
        return {"photos": [reference.photo_id], "isolate_seed": reference.isolate_seed, "workflow": self.workflow.tag, "edition": self.spec.as_dict()}

    def _species(self, species_id: str, number: int, total: int) -> Patch:
        entry = self.lock.species.get(species_id)
        if entry is not None and entry["review"] == GAP:
            return Patch(species_id, GAP, None)
        reference = self.reference(species_id)
        inputs = self._inputs(reference)
        same = entry is not None and all(entry.get(key) == value for key, value in inputs.items())
        if same and entry["review"] in (PENDING, APPROVED) and self._file(entry["sha256"]).exists():
            if self.spec.exact is not None and entry.get("exact") != self.spec.exact.tag and self._file(entry["sha256"]).with_name(f"{entry['sha256']}-raw.png").exists():
                entry = self._looked_at(species_id, entry) or self._fit_again(species_id, entry)
            if self.spec.exact is None or entry.get("exact") == self.spec.exact.tag:
                return Patch(species_id, entry["review"], self._file(entry["sha256"]), tuple(entry["photos"]))
        rejected = list(entry.get("rejected_seeds", [])) if entry else []
        seed = zlib.crc32(f"{self.pack_id}/{species_id}/patch-art/{len(rejected)}".encode())
        if same and entry["review"] in (PENDING, APPROVED):
            seed = entry["seed"]  # the locked patch isn't cached: paint it again from its seed
        common = self.art_lock.species[species_id].get("common_name", species_id)
        pin, defaults = self.spec.with_defaults(species_id, self.pins.get(species_id, PatchPin()), reference.image)
        if pin.crop:
            reference = Reference(reference.photo_id, reference.isolate_seed, cropped_in(reference.image, pin.crop))
        if pin.seed is not None:
            seed = pin.seed
        painting = None
        if pin.reuse_painting and entry is not None and entry["review"] == REJECTED and entry.get("sha256"):
            raw = self._file(entry["sha256"]).with_name(f"{entry['sha256']}-raw.png")
            if raw.exists():
                with Image.open(raw) as opened:
                    painting = opened.convert("RGB")
                seed = entry["seed"]
        fresh = self._render(reference, seed, f"{species_id}", common, pin, painting)
        if painting is not None:
            fresh["reused_painting"] = entry["sha256"]
        fresh.update(inputs)
        fresh.update({"prompts": self.prompts.version, "setting": pin.setting})
        if pin.markings:
            fresh["markings"] = pin.markings
        if pin.crop:
            fresh["crop"] = list(pin.crop)
        if pin.guide:
            fresh["guide"] = dict(pin.guide)
        if pin.seed is not None:
            fresh["pinned_seed"] = pin.seed
        if pin.canvas:
            fresh["canvas"] = list(pin.canvas)
        if defaults:
            fresh["defaults"] = defaults
        if same and entry["review"] == APPROVED and fresh["sha256"] == entry["sha256"]:
            fresh["review"] = APPROVED
        else:
            fresh["review"] = PENDING
        for key in ("rejected_seeds", "why"):
            if entry and entry.get(key):
                fresh[key] = entry[key]
        self.lock.species[species_id] = fresh
        self.lock.write()
        log.info("  %03d/%03d %s: seed %d, dE %s, iou %s%s", number, total, common, seed,
                 fresh["measure"] and f"{fresh['measure']['dE_mean']:.1f}", fresh["measure"] and f"{fresh['measure']['iou']:.2f}",
                 " (dark clause)" if fresh["dark"] else "")
        return Patch(species_id, fresh["review"], self._file(fresh["sha256"]), tuple(fresh["photos"]))

    def _render(self, reference: Reference, seed: int, name: str, common_name: str, pin: PatchPin = PatchPin(), painting: Image.Image | None = None) -> dict:
        """Paints the patch with `seed`, then the next seeds while a corner of the card peels into the cut or the patch
        isn't its edition's shape (its outline, or its proportions where the edition sets them), at most `PEEL_ATTEMPTS`
        times, keeping the cleanest (a patch of the right shape before any of the wrong one, and of the wrong ones the
        nearest to the shape); then measures its bird."""
        dark = pin.dark_clause and is_dark(reference.image, self.prompts.dark_lightness)
        prompt = self.prompts.render(self.spec, dark, pin.setting, pin.markings)
        best = None
        given = painting
        for attempt in range(1 if given is not None else max(PEEL_ATTEMPTS, pin.attempts)):
            if given is not None:  # a kept painting fitted again (`reuse_painting`)
                raw = given
            else:
                bird = png(reference.image)  # named by its contents too: see `Painter.mask`
                images = [(f"patch-bird-{reference.photo_id}-{hashlib.sha256(bird).hexdigest()[:12]}.png", bird)]
                workflow = self.workflow
                if pin.guide:
                    from packbuilder.patch_margin import guide_picture

                    canvas_size = tuple(pin.canvas or self.spec.canvas or (864, 1152))
                    guide = png(guide_picture(reference.image, canvas_size, float(pin.guide.get("width", 0.6)), self.spec.exact,
                                              perch=pin.guide.get("perch", False)))
                    images.append((f"patch-guide-{hashlib.sha256(guide).hexdigest()[:16]}.png", guide))
                    workflow = guided_workflow(float(pin.guide.get("denoise", 0.7)))
                painted = self.client.paint(workflow, images=images, prompt=prompt, seed=seed + attempt,
                                            size=pin.canvas or self.spec.canvas)
                raw = Image.open(io.BytesIO(painted.image)).convert("RGB")
                self.painted += 1
            cut = cut_from_card(raw)
            card = peeled(cut)
            shape_fitted = shape_fit(cut, self.spec.outline) if self.spec.outline else 1.0
            # How far it is from its edition's shape: under its outline's least fit, or outside its proportions.
            off = max(self.spec.least_fit - shape_fitted, 0.0) + self.spec.aspect_miss(aspect(cut))
            # An exact edition's painting is also judged by what its exact shape would take of it (a rim of card under
            # a painting counts in its cut's proportions, so a 1.62 crow measured 1.51), and by a cord left showing.
            fitted = fit_to(cut, self.spec.exact, SIZE) if self.spec.exact is not None else None
            clear = None
            if fitted is not None:
                off += max(max(fitted.lost) - CUT_TO_FIT, 0.0) + (1.0 if fitted.cord_inside else 0.0)
                # The maintainer's test (#217): nothing of the bird under or touching the drawn border.
                clear = self._bird_clear(fitted.image)
                off += 0.0 if clear in (True, None) else 1.0
            rank = (True, off) if off > 0 else (False, card)
            if best is None or rank < best[0]:
                best = (rank, seed + attempt, raw, cut, attempt + 1, card, shape_fitted, fitted, clear)
            if card <= PEEL_LIMIT and off == 0:
                break
        _, seed, raw, cut, attempts, card, shape_fitted, fitted, clear = best
        result = {"common_name": common_name, "seed": seed, "dark": dark, "measure": None, "card_at_edge": round(card, 4), "attempts": attempts}
        if self.spec.outline:
            result["shape_fit"] = round(shape_fitted, 3)
        if self.spec.aspect:
            result["aspect"] = round(aspect(cut), 3)
        if self.spec.exact is not None:
            # What was measured above is the painting's own cut; what is kept is the edition's exact patch made from it.
            cut = fitted.image
            result.update({"exact": self.spec.exact.tag, "fit": _fit_record(fitted)})
            if pin.margin:
                from packbuilder.patch_margin import outpaint, prompt_for

                strip = self.spec.exact.strip()
                made = outpaint(cut, self.spec.exact, strip, pin.margin, self.client, Workflow.load("patch-outpaint"),
                                " ".join(part for part in (prompt_for(self.spec.twill, self.spec.motif), pin.margin_words) if part), seed,
                                tries=max(MARGIN_TRIES, pin.margin_tries),
                                check=lambda image: self._margin_checks(image, pin.margin, strip, pin.margin_anchor, pin.margin_scenery),
                                find_bird=lambda image: self.painter.mask(image, None), anchor=pin.margin_anchor)
                cut = made.image
                from packbuilder.patch_margin import band_checks

                checked = band_checks(cut, self.spec.exact, pin.margin, lambda image: self.painter.mask(image, None), pin.margin_anchor, pin.margin_scenery)
                checked["cord_inside"] = list(cord_inside(cut, self.spec.exact, strip))
                result.update({"margin": pin.margin, "margin_anchor": pin.margin_anchor, "margin_try": made.kept_try, "margin_checks": checked})
                # Anchored at the bottom, the bottom is the approved original: clear is the top and the sides, and the
                # bottom is advisory (in margin_checks); centred, it is every side, as for any patch.
                clear = checked["clear"] if pin.margin_anchor == "bottom" else self._bird_clear(cut)
            if clear is not None:
                result["bird_clear"] = clear
        try:
            interior_image = interior(cut)
            bird = self.painter.mask(interior_image, None)
            reference_mask = self.painter.mask(reference.image, None)
            result["measure"] = measure_bird(interior_image, bird, reference.image, reference_mask).as_dict()
        except ValueError as error:  # no bird found: the review sees it unmeasured
            log.warning("  %s: not measured: %s", name, error)
        result["sha256"] = self._store(cut, raw)
        return result

    def _margin_checks(self, patch: Image.Image, margin: float, strip: Image.Image, anchor: str = "bottom", scenery: bool = False) -> tuple[bool, ...]:
        """A painted margin's checks: the bird clear of the cord by `NEAR_CORD`, not run on into the band, no cord inside."""
        from packbuilder.patch_margin import band_checks

        found = band_checks(patch, self.spec.exact, margin, lambda image: self.painter.mask(image, None), anchor, scenery)
        return found["clear"], not found["runs_on"], not cord_inside(patch, self.spec.exact, strip), found.get("scenery_clear", True)

    def _bird_clear(self, patch: Image.Image) -> bool | None:
        """Whether the bird in an exact patch keeps clear of its border: BiRefNet's bird inside the cord (`interior`,
        which already stops a little inside the groove) reaches none of that picture's edges. None when no bird is found."""
        try:
            inside = interior(patch)
            bird = self.painter.mask(inside, None)
        except ValueError:
            return None
        if not bird.any():
            return None
        edge = BIRD_CLEARANCE
        return not (bird[:edge].any() or bird[-edge:].any() or bird[:, :edge].any() or bird[:, -edge:].any())

    def _looked_at(self, species_id: str, entry: dict) -> dict | None:
        """An approved patch from an earlier version of the fit, kept pixel for pixel when it is still right: the same
        outline and border as the edition's, and no painted cord showing inside it (`patch_shape.cord_inside`). The
        maintainer approved those pixels, so a corrected fit changes them only where it must. None when the patch has to
        be fitted again."""
        exact = self.spec.exact
        if entry["review"] != APPROVED or not exact.same_look(entry.get("exact")):
            return None
        with Image.open(self._file(entry["sha256"])) as opened:
            patch = opened.convert("RGBA")
        if patch.size != exact.size(SIZE) or not np.array_equal(np.asarray(patch)[..., 3], np.asarray(exact.outline(SIZE))) or cord_inside(patch, exact):
            return None
        kept = {**entry, "exact": exact.tag}
        self.lock.species[species_id] = kept
        self.lock.write()
        log.info("  %s: approved, and right under the fit of the day: kept as it is", entry.get("common_name", species_id))
        return kept

    def _fit_again(self, species_id: str, entry: dict) -> dict:
        """A patch cut before its edition's outline was exact, or fitted to another outline, fitted from its own
        painting: no model, the same picture, so its review stands. The entry records the cut it was (`fitted_from`)."""
        old = self._file(entry["sha256"])
        raw = old.with_name(f"{entry['sha256']}-raw.png")
        with Image.open(raw) as opened:
            painting = opened.convert("RGB")
        made = fit_to(cut_from_card(painting), self.spec.exact, SIZE)
        digest = self._store(made.image, painting)
        fitted = {**entry, "sha256": digest, "exact": self.spec.exact.tag, "fit": _fit_record(made),
                  "fitted_from": entry.get("fitted_from") or entry["sha256"]}
        self.lock.species[species_id] = fitted
        self.lock.write()
        log.info("  %s: fitted to its edition's exact outline from its own painting (%s)", entry.get("common_name", species_id), fitted["review"])
        return fitted

    def _store(self, cut: Image.Image, raw: Image.Image) -> str:
        data = png(cut)
        digest = hashlib.sha256(data).hexdigest()
        target = self._file(digest)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        raw.save(target.with_name(f"{digest}-raw.png"))
        return digest

    def _file(self, digest: str) -> Path:
        return self.cache_dir / "patches" / f"{digest}.png"

    def sheets(self, species_ids: list[str], patches: dict[str, Patch], out_dir: Path, per_sheet: int = 12, numbers: dict[str, int] | None = None) -> list[Path]:
        """Contact sheets for the review: each species' reference bird beside its patch, with its state and measure,
        numbered in the set's order, plus one overview of every patch, and `sheets.json` listing what each number is.
        `numbers` are the species' numbers in the whole pack, for sheets of some of its birds (#215); without them a
        species' number is its place among `species_ids`."""
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        for old in [*out_dir.glob("sheet-*.jpg"), out_dir / "overview.jpg"]:
            old.unlink(missing_ok=True)
        cells, listing = [], []
        for number, species_id in enumerate(species_ids, start=1):
            number = (numbers or {}).get(species_id, number)
            patch = patches.get(species_id)
            entry = self.lock.species.get(species_id, {})
            common = entry.get("common_name") or self.art_lock.species.get(species_id, {}).get("common_name", species_id)
            try:
                bird = self.reference(species_id).image.copy()
                bird.thumbnail((576, 768))
            except (KeyError, ValueError):  # one species' missing reference never stops the sheets
                bird = None
            measured = entry.get("measure")
            line = f"dE {measured['dE_mean']:.1f} iou {measured['iou']:.2f}" if measured else "not measured"
            flags = self.flags(entry)
            line += "".join(f" · {flag}" for flag in flags)
            state = (patch.review if patch else UNPAINTED).upper()
            picture = _on_card(patch.file) if patch and patch.file and patch.file.exists() else None
            cells.append(((bird, f"{number:03d} {common}\nreference"), (picture, f"{state}{' · dark clause' if entry.get('dark') else ''}\n{line}")))
            listing.append({"number": number, "species": species_id, "common_name": common, "review": patch.review if patch else UNPAINTED, "flags": flags})
        made = []
        for start in range(0, len(cells), per_sheet):
            chunk = cells[start:start + per_sheet]
            rows = [[cell for pair in chunk[i:i + 3] for cell in pair] for i in range(0, len(chunk), 3)]
            target = out_dir / f"sheet-{start // per_sheet + 1:02d}.jpg"
            grid(rows, f"{self.pack_id} patches {start + 1}-{start + len(chunk)} of {len(cells)}: patch prompts v{self.prompts.version}, {self.spec.shape}, {self.spec.cord} cord", []).save(target, quality=88)
            made.append(target)
        overview = [[pair[1] for pair in cells[i:i + 10]] for i in range(0, len(cells), 10)]
        if overview:
            target = out_dir / "overview.jpg"
            grid(overview, f"{self.pack_id} patches, all {len(cells)}", [], cell=(144, 192)).save(target, quality=85)
            made.append(target)
        write_listing(out_dir, listing, per_sheet)
        return made

    def flags(self, entry: dict) -> list[str]:
        """What the sheet marks a patch with: card left in its cut, not its edition's outline or proportions as painted,
        or a painting the exact shape took much of (`patch_shape`)."""
        return [flag for flag, raised in (
            ("CARD AT EDGE", entry.get("card_at_edge", 0) > PEEL_LIMIT),
            ("WRONG SHAPE", entry.get("shape_fit", 1) < self.spec.least_fit),
            ("WRONG ASPECT", "aspect" in entry and self.spec.aspect_miss(entry["aspect"]) > 0),
            ("CUT TO FIT", max((entry.get("fit") or {}).get("lost", [0])) > CUT_TO_FIT),
            ("CORD INSIDE", bool((entry.get("fit") or {}).get("cord_inside"))),
            ("BIRD AT BORDER", entry.get("bird_clear") is False),
        ) if raised]


def cached_isolations(cache_dir: Path, photo_id: int) -> dict[int, Path]:
    """The photo's isolated birds in the art cache by the seed each was kept with. The cache is keyed by the isolation's
    first seed; the lock keeps the seed of the attempt that was kept (49 and its retries, 59 and its after a rejection),
    which the cached isolation's info records."""
    isolate = hashlib.sha256(_isolate_prompt().encode()).hexdigest()[:10]
    suffix = f"-{Workflow.load('bird-isolate').tag}-i{isolate}"
    found = {}
    for image in sorted((Path(cache_dir) / "isolated").glob(f"{photo_id}-s*{suffix}.png")):
        info = image.with_suffix(".json")
        # Without its info, the seed in its name: an isolation kept on its first attempt.
        seed = json.loads(info.read_text())["seed"] if info.exists() else int(image.name.split("-s", 1)[1].split("-", 1)[0])
        found[seed] = image
    return found


def _isolate_prompt() -> str:
    from packbuilder.art import ArtPrompts
    return ArtPrompts.load().isolate


def _on_card(path: Path, size: tuple[int, int] = (576, 768)) -> Image.Image:
    """A cut patch on a mid grey card for the sheets, loaded small and closed."""
    with Image.open(path) as opened:
        patch = opened.convert("RGBA")
    patch.thumbnail(size)
    card = Image.new("RGBA", patch.size, (150, 150, 150, 255))
    return Image.alpha_composite(card, patch).convert("RGB")


def peeled(patch: Image.Image) -> float:
    """The share of the cut patch's cord (`CORD_DEPTH` in from its edge) that is bare card, light and unsaturated: a peeled
    corner. The band stops where the cord does: a deeper one, 45 px until #58, took a cream or pearl twill for card and
    painted half of such an edition's patches three times."""
    rgba = np.asarray(patch.convert("RGBA")).astype(float)
    rgb, inside = rgba[..., :3], rgba[..., 3] > 128
    # The cut is cropped to the patch, so a straight side lies along the picture's own edge: the distance is measured
    # with a rim of nothing around it, or a square patch's sides would count as its middle.
    band = inside & (ndimage.distance_transform_edt(np.pad(inside, 1))[1:-1, 1:-1] < CORD_DEPTH)
    light = rgb.mean(-1)
    # Card is also well lighter than the cord around it: a silver-grey cord (the Bay Area's) is light and unsaturated
    # itself, and every one of its patches was painted three times until this was measured against the cord's own tone.
    cord = float(np.median(light[band])) if band.any() else 0.0
    card = band & (light > 200) & ((rgb.max(-1) - rgb.min(-1)) < 28) & (light > cord + 40)
    # ...and lies in one piece: the sheen on a silver thread is as light as card, in streaks a few pixels wide.
    pieces, count = ndimage.label(card)
    if count:
        sizes = ndimage.sum_labels(card, pieces, index=np.arange(1, count + 1))
        card = np.isin(pieces, np.flatnonzero(sizes >= PEEL_PIECE) + 1)
    return float(card.sum() / max(band.sum(), 1))


def shape_fit(patch: Image.Image, outline: tuple[tuple[float, float], ...]) -> float:
    """How well the cut patch fills its edition's outline, as the overlap (intersection over union) of the two in the
    patch's own bounding box: 0.91 and up for the right shape with its corners rounded by the cord, about 0.8 for a
    hexagon on its point where one on its flat was asked for, or a pentagon upside down."""
    alpha = np.asarray(patch.convert("RGBA"))[..., 3] > 128
    rows, columns = np.flatnonzero(alpha.any(1)), np.flatnonzero(alpha.any(0))
    if not len(rows):
        return 0.0
    alpha = alpha[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]
    height, width = alpha.shape
    drawn = Image.new("L", (width, height), 0)
    ImageDraw.Draw(drawn).polygon([(x * (width - 1), y * (height - 1)) for x, y in outline], fill=255)
    wanted = np.asarray(drawn) > 0
    return float((alpha & wanted).sum() / max((alpha | wanted).sum(), 1))


def aspect(patch: Image.Image) -> float:
    """The cut patch's width over its height, measured on the patch itself, not on its picture's margin."""
    alpha = np.asarray(patch.convert("RGBA"))[..., 3] > 128
    return float(alpha.any(0).sum() / max(alpha.any(1).sum(), 1))


def _fit_record(fitted) -> dict:
    """What a lock entry keeps of a fit: how much larger the picture is drawn, what the shape took of its width and
    height, and the sides on which a painted cord still shows, when any does."""
    record = {"scale": fitted.scale, "lost": list(fitted.lost)}
    if fitted.cord_inside:
        record["cord_inside"] = list(fitted.cord_inside)
    return record


def _tall(bird_on_white: Image.Image) -> float:
    """How many times as tall as it is wide an isolated bird stands, by its box on the white."""
    ink = ~np.all(np.asarray(bird_on_white.convert("RGB")).astype(int) > 235, axis=-1)
    rows, columns = np.flatnonzero(ink.any(1)), np.flatnonzero(ink.any(0))
    return float(len(rows) and (rows[-1] + 1 - rows[0]) / (columns[-1] + 1 - columns[0]))


def guided_workflow(denoise: float) -> Workflow:
    """`patch-art-guided` with its sampler's denoise set: a copy, so the committed graph and its tag stay as they are."""
    import copy

    base = Workflow.load("patch-art-guided")
    graph = copy.deepcopy(base.graph)
    next(node for node in graph.values() if node.get("_meta", {}).get("title") == "sampler")["inputs"]["denoise"] = denoise
    return Workflow(name=base.name, version=base.version, graph=graph)


def cropped_in(bird_on_white: Image.Image, crop: tuple[float, float, float, float], margin: float = 0.06) -> Image.Image:
    """Part of an isolated bird, as fractions of the bird's own box (x0, y0, x1, y1), on white in a picture of the same
    size, as large as fits with a margin: what `art.patch.crop` paints a patch from. Fractions below 0 or above 1 reach
    past the bird and give it white room round it, so it is painted smaller (#217: nothing may touch the border)."""
    image = bird_on_white.convert("RGB")
    ink = ~np.all(np.asarray(image).astype(int) > 235, axis=-1)
    rows, columns = np.flatnonzero(ink.any(1)), np.flatnonzero(ink.any(0))
    if not len(rows):
        raise ValueError("no bird on the white")
    left, top, width, height = columns[0], rows[0], columns[-1] + 1 - columns[0], rows[-1] + 1 - rows[0]
    box = (round(left + crop[0] * width), round(top + crop[1] * height), round(left + crop[2] * width), round(top + crop[3] * height))
    part = Image.new("RGB", (box[2] - box[0], box[3] - box[1]), "white")
    part.paste(image, (-box[0], -box[1]))  # past the picture's edge is white, as the bird's own ground is
    scale = min(image.width * (1 - 2 * margin) / part.width, image.height * (1 - 2 * margin) / part.height)
    part = part.resize((max(1, round(part.width * scale)), max(1, round(part.height * scale))), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", image.size, "white")
    canvas.paste(part, ((image.width - part.width) // 2, (image.height - part.height) // 2))
    return canvas


def is_dark(bird_on_white: Image.Image, threshold: float) -> bool:
    """Whether the isolated bird's median lightness (L*) is under `threshold`: a black or sooty bird."""
    lightness = lab(bird_on_white.convert("RGB"))[..., 0]
    rgb = np.asarray(bird_on_white.convert("RGB")).astype(int)
    bird = ~np.all(rgb > 235, axis=-1)
    return bool(bird.any() and float(np.median(lightness[bird])) < threshold)


def cut_from_card(painting: Image.Image, size: int = SIZE) -> Image.Image:
    """The patch cut from the white card it lies on, cropped to it and scaled to `size` on its longest side. The card
    is what connects to the picture's edge and stays close to the card's colour; the soft shadow, card-coloured but
    darker, is dropped by keeping only what is clearly off the card, then the convex hull of that (every edition's shape
    is convex) puts back a pale cord's edge. BiRefNet is no use here: it takes the bird as often as the patch. Raises
    ValueError when nothing is on the card."""
    rgb = np.asarray(painting.convert("RGB")).astype(float)
    height, width, _ = rgb.shape
    edge = np.concatenate([rgb[:8].reshape(-1, 3), rgb[-8:].reshape(-1, 3), rgb[:, :8].reshape(-1, 3), rgb[:, -8:].reshape(-1, 3)])
    card = np.median(edge, axis=0)
    diff = np.linalg.norm(rgb - card, axis=-1)
    saturation = rgb.max(-1) - rgb.min(-1)
    cardlike = (diff < 34) | ((rgb.mean(-1) > 150) & (saturation < 22) & (diff < 70))
    labels, _ = ndimage.label(cardlike)
    border = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    badge = ndimage.binary_fill_holes(~np.isin(labels, border[border > 0]))
    core = ndimage.binary_opening(badge & ((diff > 60) | (saturation > 30)), iterations=3)
    labels, count = ndimage.label(core)
    if count == 0:
        raise ValueError("no patch on the card")
    if count > 1:
        core = labels == (np.argmax(ndimage.sum(core, labels, range(1, count + 1))) + 1)
    ys, xs = np.nonzero(ndimage.binary_erosion(core) ^ core)
    points = np.column_stack([xs, ys])
    hull = points[ConvexHull(points).vertices]
    outline = Image.new("L", (width, height), 0)
    ImageDraw.Draw(outline).polygon([tuple(p) for p in hull], fill=255)
    shape = ndimage.binary_erosion(np.asarray(outline) > 0, iterations=3)
    alpha = np.clip(ndimage.gaussian_filter(shape.astype(float), 0.9) * 1.4 - 0.2, 0, 1)
    cut = Image.fromarray(np.dstack([rgb, alpha * 255]).astype(np.uint8), "RGBA")
    ys, xs = np.nonzero(alpha > 0.1)
    pad = 6
    cut = cut.crop((max(xs.min() - pad, 0), max(ys.min() - pad, 0), min(xs.max() + pad, width), min(ys.max() + pad, height)))
    scale = size / max(cut.size)
    return cut.resize((round(cut.width * scale), round(cut.height * scale)), Image.LANCZOS)


def trim_rim(patch: Image.Image, size: int = SIZE, minimum: float = RIM_MINIMUM) -> Image.Image:
    """The cut patch without the pale crescent `cut_from_card` can leave along one side: the card under its soft shadow,
    which is why it never showed on the white review sheets, and on felt reads as a paper disc under the patch. It grows
    in from the edge through what is smooth and unsaturated, so a stitched cord stops it however pale its thread: thread
    has grain, shadow has none. The convex hull of the rest is the patch, as in the cut. A patch it would take less than
    `minimum` or more than `RIM_LIMIT` of comes back whole: it has no rim, or that isn't one. Cropped to the result and
    scaled to `size` again."""
    rgba = np.asarray(patch.convert("RGBA")).astype(float)
    rgb, alpha = rgba[..., :3], rgba[..., 3]
    inside = alpha > 128
    saturation = rgb.max(-1) - rgb.min(-1)
    dist = ndimage.distance_transform_edt(inside)
    outermost = inside & (dist <= 2)
    # What's under the transparency is no part of the grain: outside takes the nearest pixel of the patch.
    nearest = ndimage.distance_transform_edt(~inside, return_distances=False, return_indices=True)
    lightness = rgb.mean(-1)[nearest[0], nearest[1]]
    grain = ndimage.maximum_filter(np.abs(lightness - ndimage.gaussian_filter(lightness, 1.5)), 3)
    smooth = inside & (saturation < 40) & (grain < 9) & (lightness > 85)
    rim = ndimage.binary_propagation(outermost, mask=smooth | outermost) & (dist <= RIM_DEPTH)
    keep = ndimage.binary_opening(inside & ~rim, iterations=5)
    labels, count = ndimage.label(keep)
    if count == 0:
        return patch
    if count > 1:
        keep = labels == (np.argmax(ndimage.sum(keep, labels, range(1, count + 1))) + 1)
    ys, xs = np.nonzero(ndimage.binary_erosion(keep) ^ keep)
    hull = np.column_stack([xs, ys])
    hull = hull[ConvexHull(hull).vertices]
    outline = Image.new("L", patch.size, 0)
    ImageDraw.Draw(outline).polygon([tuple(p) for p in hull], fill=255)
    shape = np.asarray(outline) > 0
    if not minimum * inside.sum() < (inside & ~shape).sum() < RIM_LIMIT * inside.sum():
        return patch
    trimmed_alpha = np.clip(ndimage.gaussian_filter(shape.astype(float), 0.9) * 1.4 - 0.2, 0, 1) * alpha
    cut = Image.fromarray(np.dstack([rgb, trimmed_alpha]).astype(np.uint8), "RGBA")
    ys, xs = np.nonzero(trimmed_alpha > 25)
    pad = 4
    cut = cut.crop((max(xs.min() - pad, 0), max(ys.min() - pad, 0), min(xs.max() + pad, patch.width), min(ys.max() + pad, patch.height)))
    scale = size / max(cut.size)
    return cut.resize((round(cut.width * scale), round(cut.height * scale)), Image.LANCZOS)


def depth_in(inside: np.ndarray) -> np.ndarray:
    """How far each pixel of a patch is from the patch's edge. A patch is cropped to itself, so a straight side lies
    along its picture's own edge (the whole outline of an exact patch does, #215): the distance is measured with a rim
    of nothing around the picture, or the middle of such a side would count as the patch's middle and have no cord."""
    return ndimage.distance_transform_edt(np.pad(inside, 1))[1:-1, 1:-1]


def interior(patch: Image.Image) -> Image.Image:
    """Inside the cord, with everything else filled with the twill's colour and cropped to it: a picture in which the
    bird is the one object, so BiRefNet finds the bird and not the patch (it can take in leaves beside it)."""
    rgba = np.asarray(patch.convert("RGBA")).astype(float)
    rgb, inside = rgba[..., :3], rgba[..., 3] > 128
    dist = depth_in(inside)
    inner = dist > CORD_DEPTH + 15
    if not inner.any():
        raise ValueError("no room inside the cord")
    ground = np.median(rgb[(dist > CORD_DEPTH + 5) & (dist < CORD_DEPTH + 20)], axis=0)
    filled = np.where(inner[..., None], rgb, ground).astype(np.uint8)
    ys, xs = np.nonzero(inner)
    return Image.fromarray(filled).crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))


@dataclass(frozen=True)
class Layers:
    """What the app lights and animates (guide 2.0 page 13): the patch's colour on transparency, its height (thread
    relief plus the raised cord, 0..255), the cord's mask, the stitch order (0..255: one thread colour at a time,
    largest first, the cord last; `bounds` are the layers' starts) and the ground colour (the bare twill)."""

    colour: Image.Image
    height: Image.Image
    cord: Image.Image
    order: Image.Image
    bounds: tuple[int, ...]
    ground: tuple[int, int, int]


def layers(patch: Image.Image, colours: int = 9, seed: int = 3) -> Layers:
    """A cut patch's layers; deterministic for a patch and a seed."""
    rgba = np.asarray(patch.convert("RGBA")).astype(float)
    rgb, alpha = rgba[..., :3], rgba[..., 3]
    inside = alpha > 128
    dist = depth_in(inside)
    cord = inside & (dist <= CORD_DEPTH)
    lightness = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
    relief = lightness - ndimage.gaussian_filter(lightness, 5)
    relief = np.clip(relief / (np.std(relief) * 3 + 1e-3), -1, 1)
    rolled = np.where(dist <= CORD_DEPTH, np.sin(np.clip(dist / CORD_DEPTH, 0, 1) * np.pi), 0.0)
    height = np.where(inside, ndimage.gaussian_filter(0.55 + 0.22 * relief + 0.35 * rolled, 0.6), 0.0)

    quantized = np.asarray(Image.fromarray(rgb.astype(np.uint8)).quantize(colors=colours, method=Image.Quantize.MEDIANCUT))
    body = inside & ~cord
    counts = sorted(((int((quantized[body] == k).sum()), k) for k in range(colours)), reverse=True)
    ranked = [k for count, k in counts if count > 0]
    layer_count = len(ranked) + 1
    rows, cols = np.mgrid[0:rgb.shape[0], 0:rgb.shape[1]]
    sweep = ndimage.gaussian_filter((rows / rgb.shape[0]) * 0.75 + np.random.default_rng(seed).random(rows.shape) * 0.25, 2)
    sweep = (sweep - sweep.min()) / max(np.ptp(sweep), 1e-6)
    order = np.ones(rows.shape)
    for rank, k in enumerate(ranked):
        here = body & (quantized == k)
        order[here] = (rank + sweep[here] * 0.96) / layer_count
    angle = (np.arctan2(cols - rgb.shape[1] / 2, -(rows - rgb.shape[0] / 2)) / (2 * np.pi)) % 1.0
    order[cord] = (layer_count - 1 + angle[cord] * 0.98) / layer_count
    ground = np.median(rgb[(dist > CORD_DEPTH + 5) & (dist < CORD_DEPTH + 17)], axis=0)
    return Layers(
        colour=Image.fromarray(rgba.astype(np.uint8), "RGBA"),
        height=Image.fromarray(np.clip(height * 255, 0, 255).astype(np.uint8), "L"),
        cord=Image.fromarray((ndimage.gaussian_filter(cord.astype(float), 0.8) * 255).astype(np.uint8), "L"),
        order=Image.fromarray(np.clip(order * 255, 0, 255).astype(np.uint8), "L"),
        bounds=tuple(round(255 * r / layer_count) for r in range(layer_count + 1)),
        ground=tuple(int(c) for c in ground),
    )


def review(lock: PatchLock, approve: list[str] = (), reject: list[str] = (), gap: list[str] = (), approve_all: bool = False, why: str | None = None) -> None:
    """Records the maintainer's review, as for pack art; `approve_all` approves every pending patch (the measure only
    ranks, so nothing is held back by it)."""
    from packbuilder.pack_art import _find

    for name in approve:
        lock.species[_find(lock, name)]["review"] = APPROVED
    if approve_all:
        for entry in lock.species.values():
            if entry["review"] == PENDING:
                entry["review"] = APPROVED
    for name in reject:
        entry = lock.species[_find(lock, name)]
        if entry["review"] in (REJECTED, GAP):
            continue
        entry["rejected_seeds"] = [*entry.get("rejected_seeds", []), entry["seed"]]
        entry["review"] = REJECTED
        if why:
            entry["why"] = why
    for name in gap:
        entry = lock.species[_find(lock, name)]
        entry["review"] = GAP
        if why:
            entry["why"] = why
    lock.write()
