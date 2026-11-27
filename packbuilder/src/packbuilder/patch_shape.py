"""One outline for every patch of an edition, exactly (issue #215, the maintainer's review of the first Continental
patches: "Patch shape must be exact", "Need all patches to have the same aspect ratio. Exact matches", "Patch border
isn't the same as the others").

Painting can't promise a shape: the model fits a badge to its picture, so the first ten Continental patches came out
1.34 to 1.74 wide to 1 tall, with corners of several radii, cords from 13 to 25 px deep, one with a second, silver cord
outside the gold one and most with a pale crescent of card along one side. An edition that says `exact` in
`art/patch-prompts.json` is therefore finished here, with no model in it:

- **The outline is drawn, not cut**: a rounded rectangle of the edition's `aspect` whose corners are `corner` of its
  height, the shape the app draws for the edition (`PatchEdition`'s `.wideRectangle`: 1.42 to 1, a tenth of the height).
  Every patch's alpha is this drawing, to the pixel.
- **The border is the edition's own, the same on every patch**: a short length of merrowed cord sampled once from a
  patch the maintainer approved (`border_strip`; committed under `art/patch-borders/`) is run round the outline, its
  outer edge on the outline, so the cord has one depth and one stitch everywhere.
- **The picture is the painting's own, moved and scaled but never stretched**: what lies inside the painting's own cord
  is scaled, the same in both directions, until it fills the space inside the new border. A painting wider or taller
  than the shape loses a little of its cloth at two sides; its own cord, a second cord and any rim of card end under the
  new border or outside the outline. The bird keeps its proportions.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

from packbuilder.art import ART_DIR


FIT = 2
"""The fit's own version, in every tag: 2 measures a painting's border as its cord's run of thread, not as anything of
a warm colour near the edge (1 took sunlit ground and a tree trunk for border)."""


@dataclass(frozen=True)
class ExactShape:
    """An edition's exact outline and border (`exact` in an edition of `art/patch-prompts.json`)."""

    aspect: float
    """Width over height."""
    corner: float
    """The corners' radius, as a part of the height."""
    border: str
    """The border strip's file, under `art/`: `border_strip`'s picture of the edition's cord."""
    cord: int
    """How deep the border is laid over the picture, at the patch's size (720 px on its longest side): the cord and the
    groove along its inner side."""
    feather: int = 6
    """Over how many more pixels the border fades into the picture, so the join is the groove's own shadow."""
    own_border: int = 56
    """How deep, at most, a painting's own border is looked for in from its cut edge, at 720 px: its cord, a second
    cord, a rim of card (`own_border`). What lies deeper is the picture."""

    @classmethod
    def from_mapping(cls, data: dict) -> "ExactShape":
        return cls(**data)

    def size(self, longest: int) -> tuple[int, int]:
        """The patch's picture, `longest` px on its longer side."""
        return (longest, round(longest / self.aspect)) if self.aspect >= 1 else (round(longest * self.aspect), longest)

    def strip(self) -> Image.Image:
        with Image.open(ART_DIR / self.border) as opened:
            return opened.convert("RGB")

    @property
    def tag(self) -> str:
        """What a lock entry records of the outline it was fitted to: another shape or another border fits it again."""
        digest = hashlib.sha256((ART_DIR / self.border).read_bytes()).hexdigest()[:10]
        return f"fit@{FIT}-{self.aspect:g}x{self.corner:g}-cord{self.cord}+{self.feather}-own{self.own_border}-border@{digest}"

    def geometry(self, longest: int, oversample: int = 1) -> tuple[np.ndarray, np.ndarray, float]:
        """For every pixel of the patch's picture: how far inside the outline it is (negative outside) and where along
        the outline its nearest point lies, as a distance run clockwise from the top edge's left end; and the outline's
        whole length. `oversample` measures at that many samples a pixel each way."""
        width, height = self.size(longest)
        radius = self.corner * height
        half_x, half_y = width / 2, height / 2
        step = 1 / oversample
        xs = (np.arange(width * oversample) + 0.5) * step - half_x
        ys = (np.arange(height * oversample) + 0.5) * step - half_y
        px, py = np.meshgrid(xs, ys)
        ax, ay = half_x - radius, half_y - radius
        qx, qy = np.abs(px) - ax, np.abs(py) - ay
        outside = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - radius
        depth = -outside
        # Where along the outline: the eight pieces in turn, four sides and four quarter circles.
        vx, vy = px - np.clip(px, -ax, ax), py - np.clip(py, -ay, ay)
        quarter = radius * np.pi / 2
        starts = np.cumsum([0, 2 * ax, quarter, 2 * ay, quarter, 2 * ax, quarter, 2 * ay])
        along = np.zeros_like(px)
        top, bottom, left, right = (vy < 0) & (vx == 0), (vy > 0) & (vx == 0), (vx < 0) & (vy == 0), (vx > 0) & (vy == 0)
        along[top] = starts[0] + (px[top] + ax)
        along[right] = starts[2] + (py[right] + ay)
        along[bottom] = starts[4] + (ax - px[bottom])
        along[left] = starts[6] + (ay - py[left])
        for piece, where, angle in (
            (1, (vx > 0) & (vy < 0), lambda: np.arctan2(vx, -vy)), (3, (vx > 0) & (vy > 0), lambda: np.arctan2(vy, vx)),
            (5, (vx < 0) & (vy > 0), lambda: np.arctan2(-vx, vy)), (7, (vx < 0) & (vy < 0), lambda: np.arctan2(-vy, -vx)),
        ):
            along[where] = starts[piece] + radius * angle()[where]
        return depth, along, float(4 * ax + 4 * ay + 2 * np.pi * radius)

    def outline(self, longest: int, oversample: int = 4) -> Image.Image:
        """The outline as the patch's alpha: opaque inside, its edge smoothed over a pixel."""
        depth, _, _ = self.geometry(longest, oversample)
        width, height = self.size(longest)
        inside = (depth >= 0).reshape(height, oversample, width, oversample).mean(axis=(1, 3))
        return Image.fromarray(np.round(inside * 255).astype(np.uint8), "L")


def own_border(cut: Image.Image, strip: Image.Image, deepest: float) -> tuple[float, float, float, float]:
    """How deep a cut painting's own border reaches in from its top, right, bottom and left sides, in the cut's pixels.
    Down each column from the edge, the border is whatever lies outside the cord (a rim of card, a second cord of
    another colour) and then the cord itself: the first run of thread of the edition's cord colour, which must begin
    within `deepest / 2` of the edge and ends where that colour does (`CORD_GAP` px of anything else end it). The
    side's depth is the middle of its columns', since a bird, a sun or a branch can touch the cord anywhere. The colour
    is the strip's own, hue and strength both: warm ground, dry grass or a tree trunk beside the cord are weaker in
    colour than its thread, and are picture. A side with no such thread takes the deepest of the others."""
    from packbuilder.fidelity import lab

    def hue_and_chroma(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        values = lab(Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB"))
        return np.degrees(np.arctan2(values[..., 2], values[..., 1])), np.hypot(values[..., 1], values[..., 2])

    thread = np.median(np.asarray(strip.convert("RGB")).reshape(-1, 3), axis=0)
    thread_hue, thread_chroma = (float(v[0, 0]) for v in hue_and_chroma(thread[None, None, :]))
    rgba = np.asarray(cut.convert("RGBA"))
    hue, chroma = hue_and_chroma(rgba[..., :3])
    corded = (np.abs((hue - thread_hue + 180) % 360 - 180) < 20) & (chroma > CORD_STRENGTH * thread_chroma) & (rgba[..., 3] > 128)
    reach = max(2, round(deepest))
    depths = []
    for turned in (corded, np.rot90(corded, 1), np.rot90(corded, 2), np.rot90(corded, 3)):  # top, right, bottom, left
        side = turned[:reach, turned.shape[1] // 5: turned.shape[1] - turned.shape[1] // 5]
        begun = np.zeros(side.shape[1], bool)
        ended = np.zeros(side.shape[1], bool)
        gap = np.zeros(side.shape[1], int)
        depth = np.zeros(side.shape[1])
        for row in range(side.shape[0]):
            thread_here = side[row]
            begun |= thread_here & (row < reach / 2)
            running = begun & ~ended
            depth = np.where(running & thread_here, row + 1, depth)
            gap = np.where(running & ~thread_here, gap + 1, 0)
            ended |= running & (gap > CORD_GAP)
        depths.append(float(np.median(depth)))
    return tuple(depth if depth > 0 else max(depths) for depth in depths)


CORD_STRENGTH = 0.7
"""How strong in colour, against the border strip's own thread, a painting's thread must be to be its cord."""
CORD_GAP = 3
"""How many pixels of another colour a cord's run of thread can hold: a stitch's shadow, not the groove at its end."""
GROOVE = 3
"""The shadow along a cord's inner side, at 720 px: it goes with the border."""


@dataclass(frozen=True)
class Fitted:
    """A painting fitted to its edition's exact shape, and what the fit did to it."""

    image: Image.Image
    scale: float
    """How much larger the painting's picture is drawn than it was cut (both 720 px patches): 1.05 is a bird a
    twentieth larger."""
    lost: tuple[float, float]
    """The share of the picture's width and of its height that went to make the shape: a painting wider than the shape
    loses width, a taller one height, half at each side."""


CUT_TO_FIT = 0.06
"""A fit that takes more of a picture's width or height than this is marked on the sheet: look at what went."""


def fit(cut: Image.Image, shape: ExactShape, longest: int, strip: Image.Image | None = None) -> Image.Image:
    """A cut patch as its edition's exact patch (see the module): the picture inside its own border, scaled without
    stretching to fill the space inside the edition's border, under that border, in the drawn outline."""
    return fit_to(cut, shape, longest, strip).image


def fit_to(cut: Image.Image, shape: ExactShape, longest: int, strip: Image.Image | None = None) -> Fitted:
    """`fit`, with what it did to the painting."""
    strip = strip if strip is not None else shape.strip()
    width, height = shape.size(longest)
    cut = cut.convert("RGBA")
    solid = np.asarray(cut)[..., 3] > 128
    rows, columns = np.flatnonzero(solid.any(1)), np.flatnonzero(solid.any(0))
    if not len(rows):
        raise ValueError("nothing was cut from the card")
    cut = cut.crop((columns[0], rows[0], columns[-1] + 1, rows[-1] + 1))
    rgba = np.asarray(cut).astype(np.float32)
    inside = rgba[..., 3] > 128
    rows, columns = np.arange(inside.shape[0]), np.arange(inside.shape[1])
    # The picture: what is deeper in the cut than its own border, side by side, at the cut's own scale.
    scale_of_cut = max(cut.size) / longest
    top, right, bottom, left = (depth + GROOVE * scale_of_cut for depth in own_border(cut, strip, shape.own_border * scale_of_cut))
    x0, x1, y0, y1 = columns[0] + left, columns[-1] + 1 - right, rows[0] + top, rows[-1] + 1 - bottom
    if x1 - x0 < 8 or y1 - y0 < 8:
        raise ValueError("the cut patch has no picture inside its border")
    ys, xs = np.mgrid[0:inside.shape[0], 0:inside.shape[1]]
    picture = (xs >= x0) & (xs < x1) & (ys >= y0) & (ys < y1) & (ndimage.distance_transform_edt(np.pad(inside, 1))[1:-1, 1:-1] >= min(top, right, bottom, left))
    # Scaled the same both ways until it covers the space inside the new border, centre on centre.
    scale = max((width - 2 * shape.cord) / (x1 - x0), (height - 2 * shape.cord) / (y1 - y0))
    lost = (1 - (width - 2 * shape.cord) / ((x1 - x0) * scale), 1 - (height - 2 * shape.cord) / ((y1 - y0) * scale))
    offset_x, offset_y = (x0 + x1) / 2 - (width / 2) / scale, (y0 + y1) / 2 - (height / 2) / scale
    matrix = (1 / scale, 0, offset_x, 0, 1 / scale, offset_y)
    moved = np.asarray(cut.convert("RGB").transform((width, height), Image.Transform.AFFINE, matrix, Image.Resampling.BICUBIC)).astype(np.float32)
    kept = np.asarray(Image.fromarray((picture * 255).astype(np.uint8)).transform((width, height), Image.Transform.AFFINE, matrix, Image.Resampling.BILINEAR)) > 200
    # A corner of the new shape can reach past the picture's own rounder corner: the nearest of the picture fills it.
    if not kept.all():
        nearest = ndimage.distance_transform_edt(~kept, return_distances=False, return_indices=True)
        moved = moved[nearest[0], nearest[1]]

    depth, along, length = shape.geometry(longest)
    border = np.asarray(strip.convert("RGB")).astype(np.float32)
    strip_depth, strip_length = border.shape[0], border.shape[1]
    # A whole number of the strip's lengths goes round the outline, so the cord meets itself where it began.
    turns = max(1, round(length / strip_length))
    column = (along * (turns * strip_length / length)) % strip_length
    # Past the border's depth its last row, the groove along its inner side, fades into the picture as a shadow.
    row = np.clip(depth, 0, min(strip_depth, shape.cord) - 1)
    cord = np.stack([ndimage.map_coordinates(border[..., channel], [row, column], order=1, mode="grid-wrap") for channel in range(3)], axis=-1)
    over = np.clip((shape.cord + shape.feather - depth) / max(shape.feather, 1), 0, 1)[..., None]
    colour = cord * over + moved * (1 - over)
    alpha = np.asarray(shape.outline(longest))
    image = Image.fromarray(np.dstack([np.clip(np.round(colour), 0, 255).astype(np.uint8), alpha]), "RGBA")
    return Fitted(image, round(float(scale * scale_of_cut), 3), (round(float(max(lost[0], 0)), 3), round(float(max(lost[1], 0)), 3)))


def border_strip(cut: Image.Image, depth: int, length: int, seam: int = 16) -> Image.Image:
    """A length of a cut patch's cord, for an edition's border: `depth` px deep from the patch's top edge inwards and
    `length` px long, taken from the middle of its top side, each column measured from the patch's own edge so a tilted
    or wavy side comes out straight. Its two ends are blended into each other over `seam` px, so it can be laid end to
    end round an outline."""
    rgba = np.asarray(cut.convert("RGBA")).astype(np.float32)
    inside = rgba[..., 3] > 128
    width = inside.shape[1]
    first = (width - (length + seam)) // 2
    columns = []
    for x in range(first, first + length + seam):
        top = int(np.argmax(inside[:, x]))
        columns.append(rgba[top:top + depth, x, :3])
    taken = np.stack(columns, axis=1)
    strip = taken[:, :length].copy()
    blend = (np.arange(seam) / seam)[None, :, None]
    strip[:, :seam] = taken[:, length:length + seam] * (1 - blend) + taken[:, :seam] * blend
    return Image.fromarray(np.clip(np.round(strip), 0, 255).astype(np.uint8), "RGB")
