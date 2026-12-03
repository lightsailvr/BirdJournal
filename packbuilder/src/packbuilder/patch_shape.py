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


FIT = 3
"""The fit's own version, in every tag, so a changed fit fits every patch again from its own painting. 2 measured a
painting's border as its cord's run of thread, not as anything warm near the edge (1 took sunlit ground and a tree trunk
for border). 3 takes the whole painted cord off every side: the sheen along a cord no longer ends it, a rim of card
under one side no longer hides the cord from the measure, and the fitted patch is looked at for a cord still showing
(2 left the second crow's own cord inside the drawn border, top and bottom)."""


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
    own_border: int = 84
    """How deep, at most, a painting's own border is looked for in from its cut edge, at 720 px: a rim of card, a second
    cord, and its cord (`own_border`; the second crow's rim was 36 px and its cord 31). What lies deeper is the picture."""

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

    def same_look(self, tag: str | None) -> bool:
        """Whether a patch fitted under `tag` wears this outline and this border, whatever version of the fit made it."""
        import re

        look = lambda value: re.sub(r"^fit@\d+-|-own\d+(?=-)", "", value or "")
        return bool(tag) and look(tag) == look(self.tag)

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


SIDES = ("top", "right", "bottom", "left")
CORD_HUE = 20
"""How many degrees of hue from the border strip's own thread a painting's thread may be and still be its cord."""
CORD_STRENGTH = 0.4
"""How strong in colour, against the strip's thread, it must be at least: the sheen along a satin cord is half the
thread's strength, and a cord measured by full-strength thread alone ended at its sheen (the crow of round 2, whose cord
was left showing inside the drawn border)."""
CORD_SHOWING = 0.55
"""How strong a line of thread inside a fitted patch's border must be to be called a painted cord left showing."""
CORD_SIDE = 0.7
"""How much of a side, at one depth, must be thread for that depth to be cord: a bird, a ray or a branch crosses it."""
CORD_GAP = 3
"""How many pixels of another colour a cord's run of thread can hold: a stitch's shadow, not the groove at its end."""
GROOVE = 3
"""The shadow along a cord's inner side, at 720 px: it goes with the border."""
SLACK = 3
"""Taken off with the border on every side, at 720 px, in case the cord is a little deeper there than it measured."""
DEEPER = 6
"""How much more is taken off a side whose cord is found still showing after the fit, each of `DEEPENINGS` times."""
DEEPENINGS = 4
LARGER_BY = 0.015
"""How much larger the picture is drawn, each of `LARGER` times, while a painted cord shows in a corner or the picture
does not reach a corner that shows."""
LARGER = 8


def corded(image: Image.Image, strip: Image.Image, strength: float) -> np.ndarray:
    """Where a picture is thread of the border strip's colour: its hue, and at least `strength` of its strength."""
    from packbuilder.fidelity import lab

    def hue_and_chroma(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        values = lab(Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB"))
        return np.degrees(np.arctan2(values[..., 2], values[..., 1])), np.hypot(values[..., 1], values[..., 2])

    thread = np.median(np.asarray(strip.convert("RGB")).reshape(-1, 3), axis=0)
    thread_hue, thread_chroma = (float(v[0, 0]) for v in hue_and_chroma(thread[None, None, :]))
    rgba = np.asarray(image.convert("RGBA"))
    hue, chroma = hue_and_chroma(rgba[..., :3])
    return (np.abs((hue - thread_hue + 180) % 360 - 180) < CORD_HUE) & (chroma > strength * thread_chroma) & (rgba[..., 3] > 128)


def _sides(mask: np.ndarray, reach: int) -> list[np.ndarray]:
    """For the top, right, bottom and left of a picture, the share of the side's middle that is set at each depth in
    from that side, up to `reach`."""
    shares = []
    for turned in (mask, np.rot90(mask, 1), np.rot90(mask, 2), np.rot90(mask, 3)):
        margin = turned.shape[1] // 5
        shares.append(turned[:reach, margin: turned.shape[1] - margin].mean(axis=1))
    return shares


def own_border(cut: Image.Image, strip: Image.Image, deepest: float) -> tuple[float, float, float, float]:
    """How deep a cut painting's own border reaches in from its top, right, bottom and left sides, in the cut's pixels,
    so that all of it can be taken off before the picture is scaled.

    On each side the border is whatever lies outside the cord (a rim of card where the painting's shadow fell, a second
    cord of another colour) and then the cord: thread of the edition's cord colour across most of the side
    (`CORD_SIDE`), sheen included (`CORD_STRENGTH`). Where the cord begins is read side by side, since a rim lies under
    one side only. How deep the cord is is read once for the patch, as the second thinnest of the four sides' runs of
    thread: a painted cord is one cord, while warm ground along the bottom or a trunk down one side carries a side's
    thread on into the picture, and a thinnest side may be a bird's wing across it. `GROOVE` and `SLACK` are added. A
    side with no cord begins at its edge; a cut with none has no border to take."""
    thread = corded(cut, strip, CORD_STRENGTH)
    reach = max(2, round(deepest))
    begins, runs = [], []
    for share in _sides(thread, reach):
        cord = share >= CORD_SIDE
        if not cord.any():
            begins.append(0)
            continue
        begin = int(np.argmax(cord))
        end, gap = begin, 0
        for depth in range(begin, len(cord)):
            if cord[depth]:
                end, gap = depth + 1, 0
            else:
                gap += 1
                if gap > CORD_GAP:
                    break
        begins.append(begin)
        runs.append(end - begin)
    if not runs:
        return (0.0, 0.0, 0.0, 0.0)
    cord_depth = sorted(runs)[min(1, len(runs) - 1)]
    return tuple(float(begin + cord_depth) for begin in begins)


CORNERS = ("top-right", "bottom-right", "bottom-left", "top-left")
CORD_CORNER = 0.45
"""How much of a corner's arc, at one depth, must be thread for it to be a painted cord's corner: a ray or two cross it."""
CORD_ALONG = 0.25
"""How much of the strip just inside the border beside a corner, along either side, may be thread for the corner's
thread to be a crescent of cord. A crescent ends in the corner, since the sides are clean; ground of the cord's colour
runs on along the side (the crow painted after round 2 stood on ochre ground that filled both bottom corners)."""
BESIDE = 60
"""How far along each side, from a corner's arc, that strip runs, at 720 px."""


def cord_inside(fitted: Image.Image, shape: ExactShape, strip: Image.Image | None = None, within: int = 24, ends: int = 40) -> tuple[str, ...]:
    """The sides and corners of a fitted patch where cord-coloured thread still runs just inside the drawn border: a
    painting's own cord left showing (the maintainer on round 2's crow: "it has an extra border on the top and bottom";
    the hawk of the same round had a crescent of its cord in each corner, its painting's corners being rounder than
    the shape's).

    Along a side a cord is a band: thread across most of the side that begins within `within` px of the border and has
    ended `ends` px further in. Warm ground or a tree trunk of the cord's colour goes on into the picture, and is
    picture. In a corner it is a crescent: thread along much of the arc at some depth within `within`, and next to
    none of it at another, and not running on along either side beside it (`CORD_ALONG`). The fit looks, takes more off
    such a side, and draws the picture larger for such a corner."""
    strip = strip if strip is not None else shape.strip()
    thread = corded(fitted, strip, CORD_SHOWING)
    first = shape.cord + shape.feather
    showing = []
    for side, share in zip(SIDES, _sides(thread, first + within + ends)):
        line = share[first:] >= CORD_SIDE
        if line[:within].any() and not line[int(np.argmax(line)):].all():
            showing.append(side)
    longest = max(fitted.size)
    depth, along, length = shape.geometry(longest)
    width, height = shape.size(longest)
    radius = shape.corner * height
    quarter = radius * np.pi / 2
    starts = np.cumsum([0, width - 2 * radius, quarter, height - 2 * radius, quarter, width - 2 * radius, quarter, height - 2 * radius])
    near = (depth >= first) & (depth < first + within)
    for corner, piece in zip(CORNERS, (1, 3, 5, 7)):
        arc = (along >= starts[piece]) & (along < starts[piece] + quarter)
        before = near & (along >= starts[piece] - BESIDE) & (along < starts[piece])
        after = near & ((along - starts[piece] - quarter) % length < BESIDE)
        if max(float(thread[before].mean()), float(thread[after].mean())) >= CORD_ALONG:
            continue  # thread that runs on along a side is that side's: ground, or a band the side's own look finds
        shares = []
        for ring in range(first, int(radius) - 2):
            here = arc & (depth >= ring) & (depth < ring + 1)
            if here.sum() >= 6:
                shares.append(float(thread[here].mean()))
        # A crescent: thread near the border and none of it further in. Ground of the cord's colour fills the corner.
        if any(share >= CORD_CORNER for share in shares[:within]) and min(shares, default=1.0) < CORD_CORNER / 3:
            showing.append(corner)
    return tuple(showing)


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
    cord_inside: tuple[str, ...] = ()
    """The sides on which a line of the painting's own cord still shows inside the border after everything the fit
    could take off: none, or the sheet says so and the patch is not right."""


CUT_TO_FIT = 0.06
"""A fit that takes more of a picture's width or height than this is marked on the sheet: look at what went."""


def fit(cut: Image.Image, shape: ExactShape, longest: int, strip: Image.Image | None = None) -> Image.Image:
    """A cut patch as its edition's exact patch (see the module): the picture inside its own border, scaled without
    stretching to fill the space inside the edition's border, under that border, in the drawn outline."""
    return fit_to(cut, shape, longest, strip).image


def fit_to(cut: Image.Image, shape: ExactShape, longest: int, strip: Image.Image | None = None) -> Fitted:
    """`fit`, with what it did to the painting. The painting's own border is taken off every side before the picture is
    scaled (`own_border`), and the result is looked at (`cord_inside`): a side on which a cord still shows has more
    taken off and the patch is fitted again, `DEEPENINGS` times at most."""
    strip = strip if strip is not None else shape.strip()
    cut = cut.convert("RGBA")
    solid = np.asarray(cut)[..., 3] > 128
    rows, columns = np.flatnonzero(solid.any(1)), np.flatnonzero(solid.any(0))
    if not len(rows):
        raise ValueError("nothing was cut from the card")
    cut = cut.crop((columns[0], rows[0], columns[-1] + 1, rows[-1] + 1))
    scale_of_cut = max(cut.size) / longest
    border = [depth + (GROOVE + SLACK) * scale_of_cut for depth in own_border(cut, strip, shape.own_border * scale_of_cut)]
    zoom = 1.0
    for _ in range(DEEPENINGS + LARGER + 1):
        fitted, covered = _lay(cut, shape, longest, strip, border, zoom)
        showing = cord_inside(fitted.image, shape, strip)
        if covered and not showing:
            return fitted
        # A side's cord: more off that side. A corner's, or a corner the picture doesn't reach: the picture larger, which
        # moves the painting's own corners out under the border.
        border = [depth + (DEEPER * scale_of_cut if side in showing else 0) for side, depth in zip(SIDES, border)]
        if not covered or any(corner in showing for corner in CORNERS):
            zoom *= 1 + LARGER_BY
    return Fitted(fitted.image, fitted.scale, fitted.lost, showing)


def _lay(cut: Image.Image, shape: ExactShape, longest: int, strip: Image.Image, border: list[float], zoom: float = 1.0) -> tuple[Fitted, bool]:
    """The cut's picture, what lies inside `border` (top, right, bottom, left, in the cut's pixels), under the edition's
    border in the drawn outline, `zoom` times larger than just covers the space inside it; and whether the picture
    reaches everywhere that shows (where it doesn't, the nearest of it is drawn, which is a smear)."""
    width, height = shape.size(longest)
    scale_of_cut = max(cut.size) / longest
    rgba = np.asarray(cut).astype(np.float32)
    inside = rgba[..., 3] > 128
    top, right, bottom, left = border
    x0, x1, y0, y1 = left, inside.shape[1] - right, top, inside.shape[0] - bottom
    if x1 - x0 < 8 or y1 - y0 < 8:
        raise ValueError("the cut patch has no picture inside its border")
    ys, xs = np.mgrid[0:inside.shape[0], 0:inside.shape[1]]
    picture = (xs >= x0) & (xs < x1) & (ys >= y0) & (ys < y1) & (ndimage.distance_transform_edt(np.pad(inside, 1))[1:-1, 1:-1] >= min(border))
    # Scaled the same both ways until it covers the space inside the new border, centre on centre.
    scale = zoom * max((width - 2 * shape.cord) / (x1 - x0), (height - 2 * shape.cord) / (y1 - y0))
    lost = (1 - (width - 2 * shape.cord) / ((x1 - x0) * scale), 1 - (height - 2 * shape.cord) / ((y1 - y0) * scale))
    offset_x, offset_y = (x0 + x1) / 2 - (width / 2) / scale, (y0 + y1) / 2 - (height / 2) / scale
    matrix = (1 / scale, 0, offset_x, 0, 1 / scale, offset_y)
    moved = np.asarray(cut.convert("RGB").transform((width, height), Image.Transform.AFFINE, matrix, Image.Resampling.BICUBIC)).astype(np.float32)
    kept = np.asarray(Image.fromarray((picture * 255).astype(np.uint8)).transform((width, height), Image.Transform.AFFINE, matrix, Image.Resampling.BILINEAR)) > 200
    # Under the border a corner of the new shape can reach past the picture's own rounder corner: the nearest of the
    # picture fills it. Where that would show, inside the border, the picture has to be drawn larger instead.
    depth, along, length = shape.geometry(longest)
    covered = bool(kept[depth >= shape.cord + shape.feather].all())
    if not kept.all():
        nearest = ndimage.distance_transform_edt(~kept, return_distances=False, return_indices=True)
        moved = moved[nearest[0], nearest[1]]

    thread = np.asarray(strip.convert("RGB")).astype(np.float32)
    strip_depth, strip_length = thread.shape[0], thread.shape[1]
    # A whole number of the strip's lengths goes round the outline, so the cord meets itself where it began.
    turns = max(1, round(length / strip_length))
    column = (along * (turns * strip_length / length)) % strip_length
    # Past the border's depth its last row, the groove along its inner side, fades into the picture as a shadow.
    row = np.clip(depth, 0, min(strip_depth, shape.cord) - 1)
    cord = np.stack([ndimage.map_coordinates(thread[..., channel], [row, column], order=1, mode="grid-wrap") for channel in range(3)], axis=-1)
    over = np.clip((shape.cord + shape.feather - depth) / max(shape.feather, 1), 0, 1)[..., None]
    colour = cord * over + moved * (1 - over)
    alpha = np.asarray(shape.outline(longest))
    image = Image.fromarray(np.dstack([np.clip(np.round(colour), 0, 255).astype(np.uint8), alpha]), "RGBA")
    return Fitted(image, round(float(scale * scale_of_cut), 3), (round(float(max(lost[0], 0)), 3), round(float(max(lost[1], 0)), 3))), covered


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
