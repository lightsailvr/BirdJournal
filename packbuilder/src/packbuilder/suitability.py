"""What makes a photo unsuitable for a guide, by the signals the builder already has (issue #216): what its observation
says and where the detector found the bird. A pack whose photos come from windows of months (`photo_months`) passes over
an unsuitable photo while a suitable one is to be had, and widens a bird's window when it has too few suitable ones.

The signals miss a great deal: most observations carry no annotation, and the detector can't tell a dull bird from a
bright one. The photo review (`packbuilder photo-sheets`) is for the rest, and a reviewer's `exclude` in
`overrides.json` goes through the same rule.
"""

from __future__ import annotations

from packbuilder.candidates import PhotoCandidate
from packbuilder.geometry import Box

# iNaturalist's controlled annotations (GET /v1/controlled_terms): "Life Stage" (1) and "Sex" (9).
LIFE_STAGE, JUVENILE = 1, 8
SEX, FEMALE = 9, 10
FRAME_MARGIN = 0.012
"""A box this close to the photo's edge (a share of its side) has run into the frame."""


def said_of(candidate: PhotoCandidate, taxon_id: int) -> list[str]:
    """What a photo's observation says that a reviewer should know: a young bird, a female, or an identification below
    the species `taxon_id` (a subspecies, or a domestic form such as the farmyard Mallard). Most observations say nothing."""
    said = []
    if (LIFE_STAGE, JUVENILE) in candidate.annotations:
        said.append("annotated juvenile")
    if candidate.taxon_id not in (taxon_id, -1):
        said.append(f"identified below the species (taxon {candidate.taxon_id})")
    if (SEX, FEMALE) in candidate.annotations:
        said.append("annotated female")
    return said


def frame_cuts(box: Box) -> list[str]:
    """Where the bird in `box` (fractions of its photo) runs into the photo's edge. It is also what the detector says of
    a photo with no bird in it that it took for one: a box the size of the frame (a photo of reeds, #215)."""
    sides = (("left", box.x0), ("right", 1 - box.x1), ("top", box.y0), ("bottom", 1 - box.y1))
    return [f"frame: {side}" for side, gap in sides if gap < FRAME_MARGIN]


def unsuitable(candidate: PhotoCandidate, box: Box, taxon_id: int) -> list[str]:
    """Why a photo is passed over while a suitable one is to be had: a young bird, an identification below the species,
    a bird the frame cuts. Empty for a suitable photo. A female is as good a guide photo as a male."""
    return [note for note in said_of(candidate, taxon_id) if note != "annotated female"] + frame_cuts(box)
