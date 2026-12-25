"""A margin painted round a patch's picture (#217). Some birds the model paints from one side of the badge to the other
whatever it is told, so the fit leaves a tail or a bill under the border. For a bird with `art.patch.margin` the kept
patch's picture is drawn that much smaller inside its badge, and FLUX.3 paints the band round it (`patch-outpaint`,
the picture as its reference and the band as its noise mask), so the twill, the sun's rays and the ground or branch
run on into it; the picture's own pixels are kept, and the edition's border is laid round the result again."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from typing import Callable

import numpy as np
from PIL import Image
from scipy import ndimage

from packbuilder.patch_shape import ExactShape, _lay

BLEND = 10
"""Pixels inside the drawn-smaller picture over which the painted band fades into it, so no seam shows."""

CORNER = 0.12
"""The kept picture's corner radius, as a share of its height: rounded, so the model draws nothing at a square corner."""

SCENERY_FAR = 90
"""Colour distance (summed over RGB) from the twill past which a thick element of the band is scenery, not twill."""

NEAR_CORD = 12
"""Pixels inside the cord's inner edge the bird may not reach in a painted band."""

PLAIN = 30.0
"""Colour distance from the twill under which the band is plain twill and takes the picture's own weave."""

TILE = 48
"""Pixels a side of the plain-twill tiles the weave is taken from."""

UPSCALE = 2
"""The band is painted at about twice the patch's size (and the result brought back), near the card's own resolution:
twice, divided by what the picture was shrunk to, since the model paints its weave at one size in its own pixels and a
band painted at twice came back coarser than the picture drawn smaller beside it (#217)."""


def prompt_for(twill: str, motif: str) -> str:
    """What the band is painted as: the same embroidered scene running on to the top and side edges, and nothing new."""
    return (f"Machine embroidery on {twill}, seen flat and filling the whole picture to every edge. The picture continues "
            f"outward exactly as it is: the same twill weave with the same thread sheen, grain and density, {motif} "
            "continuing to the edges, and anything already reaching an edge carried on with the same stitches, colours and "
            "texture as beside it. No new flat areas of colour, no new objects, no stars, sparkles or ornaments, no border, "
            "no cord, no frame and no second bird.")


def _geometry(size: tuple[int, int], shape: ExactShape, margin: float, anchor: str) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Where the picture is taken from in the patch (x0, y0, x1, y1) and where it is drawn smaller (left, top, w, h). A
    centred picture is what lies inside the border, drawn smaller about its centre; one anchored at the bottom reaches
    down under the cord's feather, and its bottom stays where it was, so its own ground runs to the border."""
    width, height = size
    inset = shape.cord + shape.feather
    bottom = height - shape.cord if anchor == "bottom" else height - inset
    source = (inset, inset, width - inset, bottom)
    w, h = round((source[2] - source[0]) * (1 - margin)), round((source[3] - source[1]) * (1 - margin))
    left = (width - w) // 2
    top = bottom - h if anchor == "bottom" else (height - h) // 2
    return source, (left, top, w, h)


def shrink_into_margin(patch: Image.Image, shape: ExactShape, margin: float, anchor: str = "centre") -> tuple[Image.Image, Image.Image]:
    """The patch's picture drawn `margin` smaller on a picture of the patch's size (`_geometry`), and the mask of what
    is to be painted: the band round it, white, fading to black `BLEND` px inside the picture's rounded outline
    (`CORNER`). Anchored at the bottom, the band is the top and the sides only, and only the top corners are rounded."""
    width, height = patch.size
    source, (left, top, w, h) = _geometry(patch.size, shape, margin, anchor)
    inner = patch.convert("RGB").crop(source)
    small = inner.resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)
    # The band starts plain, in the picture's middle colour: FLUX.3 Klein is an edit model and copies what its reference
    # shows, so a band started from the picture's edges carried outward came back as those streaks (round 2 of #217).
    plain = tuple(int(v) for v in np.median(np.asarray(inner).reshape(-1, 3), axis=0))
    canvas = Image.new("RGB", (width, height), plain)
    canvas.paste(small, (left, top))
    # Anchored at the bottom, the outline reaches far below the picture: no bottom edge, no rounded bottom corners.
    reach = h + (10 * height if anchor == "bottom" else 0)
    into = _inside_rounded(width, height, left, top, w, reach, CORNER * h)
    mask = np.clip(1 - into / BLEND, 0, 1)
    return canvas, Image.fromarray(np.round(mask * 255).astype(np.uint8), "L")


def _inside_rounded(width: int, height: int, left: int, top: int, w: int, h: int, radius: float) -> np.ndarray:
    """How far each pixel lies inside a rounded rectangle (negative outside)."""
    ys, xs = np.mgrid[0:height, 0:width].astype(float)
    cx, cy, hw, hh = left + (w - 1) / 2, top + (h - 1) / 2, (w - 1) / 2, (h - 1) / 2
    qx, qy = np.abs(xs - cx) - (hw - radius), np.abs(ys - cy) - (hh - radius)
    outside = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0))
    inside = np.minimum(np.maximum(qx, qy), 0)
    return -(outside + inside - radius)


def band_checks(patch: Image.Image, shape: ExactShape, margin: float, find_bird: Callable[[Image.Image], np.ndarray], anchor: str = "centre",
                scenery: bool = False) -> dict:
    """A painted margin's own checks, from the bird found in the whole patch (its border filled with the twill so the
    finder sees the bird, not the badge): `clear`, the bird is at least `NEAR_CORD` px inside the cord's inner edge;
    `runs_on`, the bird reaches into the band on a side further than its cut edge on that side was long (a tail run on
    as a line, or a mark where no bird was cut)."""
    rgba = np.asarray(patch.convert("RGBA"))
    depth, _, _ = shape.geometry(max(patch.size))
    rgb = rgba[..., :3].copy()
    ring = (depth > shape.cord + shape.feather) & (depth < shape.cord + shape.feather + 12)
    rgb[depth <= shape.cord + shape.feather] = np.median(rgb[ring], axis=0).astype(np.uint8)
    bird = np.asarray(find_bird(Image.fromarray(rgb))).astype(bool)
    near = bird & (depth < shape.cord + NEAR_CORD)
    advisory = None
    if anchor == "bottom":
        # The bottom is the approved original: a bird near it is recorded, not failed (the coordinator, after 18d).
        height_px = patch.size[1]
        rows = np.arange(height_px)[:, None]
        bottom_side = (rows >= height_px // 2) & (height_px - rows <= depth + 1.5)  # the bottom is the nearest edge
        lowest = np.flatnonzero(bird.any(1))
        distance = int(height_px - shape.cord - 1 - lowest[-1]) if len(lowest) else None
        advisory = {"near": bool((near & bottom_side).any()), "distance_px": distance}
        near = near & ~bottom_side
    clear = not bool(near.any())
    _, (left, top, small_w, small_h) = _geometry(patch.size, shape, margin, anchor)
    right, bottom = left + small_w, top + small_h
    runs_on = False
    for side in ("left", "right", "top") + (() if anchor == "bottom" else ("bottom",)):
        if side in ("left", "right"):
            edge = bird[top:bottom, left:left + 3] if side == "left" else bird[top:bottom, right - 3:right]
            cut = int(edge.any(1).sum())
            band = bird[:, :left] if side == "left" else bird[:, right:]
            reach = int(band.any(0).sum())
        else:
            edge = bird[top:top + 3, left:right] if side == "top" else bird[bottom - 3:bottom, left:right]
            cut = int(edge.any(0).sum())
            band = bird[:top] if side == "top" else bird[bottom:]
            reach = int(band.any(1).sum())
        if reach > cut + 4:
            runs_on = True
    found = {"clear": clear, "runs_on": runs_on}
    if scenery:
        # A thick element of the band that isn't the twill or the bird (a branch: the thin rays are opened away) within
        # NEAR_CORD of the cord at the top or a side (round 8's Purple Finch, #217).
        rgbf = rgba[..., :3].astype(float)
        smooth = np.stack([ndimage.gaussian_filter(rgbf[..., c], 2) for c in range(3)], -1)
        inside = depth > shape.cord + shape.feather
        twill = np.median(smooth[inside & ~bird].reshape(-1, 3), axis=0)
        thing = ndimage.binary_opening(np.abs(smooth - twill).sum(-1) > SCENERY_FAR, structure=np.ones((5, 5)))
        _, mask = shrink_into_margin(patch, shape, margin, anchor)
        band = np.asarray(mask) > 0
        rows = np.arange(patch.size[1])[:, None]
        bottom_side = (rows >= patch.size[1] // 2) & (patch.size[1] - rows <= depth + 1.5)
        found["scenery_clear"] = not bool((thing & band & ~bird & (depth < shape.cord + NEAR_CORD) & (depth > shape.cord - 1) & ~bottom_side).any())
    if advisory is not None:
        found["bottom_advisory"] = advisory
    return found


def _period(plain: np.ndarray) -> float:
    """The weave's period in pixels: the strongest frequency of a plain twill tile's lightness."""
    light = plain.mean(-1) - plain.mean()
    power = np.abs(np.fft.fft2(light)) ** 2
    fy, fx = np.meshgrid(np.fft.fftfreq(light.shape[0]), np.fft.fftfreq(light.shape[1]), indexing="ij")
    radius = np.hypot(fy, fx)
    power[radius < 1 / 24] = 0  # the twill's gentle shading, not its weave
    peak = radius.flat[int(np.argmax(power))]
    return float(1 / peak) if peak > 0 else 6.0


def match_weave(painted: np.ndarray, band: np.ndarray, sample: np.ndarray, kept: np.ndarray, rng: np.random.Generator,
                bird: np.ndarray | None = None) -> np.ndarray:
    """`painted` (H x W x 3, float) with the high frequencies of its plain twill inside `band` (0 to 1) replaced by the
    weave of `sample`'s own plain twill: tiles cut where `kept` (the picture, not the band) is clean of the bird, its
    motif and its ground, at random places, and laid over the band. The blur that splits them is half a weave period,
    so one period falls in the high band. Its colour, rays, tail and water (the low frequencies, and the high ones
    wherever it isn't plain twill) are the painting's; nothing outside the band moves."""
    sample = sample.astype(float)
    twill = np.median(sample[kept].reshape(-1, 3), axis=0) if kept.any() else np.median(sample.reshape(-1, 3), axis=0)
    rough_low = np.stack([ndimage.gaussian_filter(sample[..., c], 3) for c in range(3)], -1)
    clean = kept & (np.abs(rough_low - twill).sum(-1) < PLAIN)
    if bird is not None:
        clean &= ~ndimage.binary_dilation(bird, iterations=8)
    clean = ndimage.binary_erosion(clean, iterations=4)
    whole = ndimage.uniform_filter(clean.astype(float), TILE) > 0.999
    half = TILE // 2
    whole[:half], whole[-half:], whole[:, :half], whole[:, -half:] = False, False, False, False
    centres = np.argwhere(whole)
    out = painted.astype(float).copy()
    if not len(centres):
        return out
    cy, cx = centres[len(centres) // 2]
    sigma = float(np.clip(_period(sample[cy - half:cy + half, cx - half:cx + half]) / 2, 1.0, 6.0))
    sample_high = sample - np.stack([ndimage.gaussian_filter(sample[..., c], sigma) for c in range(3)], -1)
    low = np.stack([ndimage.gaussian_filter(out[..., c], sigma) for c in range(3)], -1)
    height, width = out.shape[:2]
    tiles = np.zeros_like(out)
    for y in range(0, height, TILE):
        for x in range(0, width, TILE):
            sy, sx = centres[rng.integers(len(centres))]
            piece = sample_high[sy - half:sy + half, sx - half:sx + half]
            tiles[y:y + TILE, x:x + TILE] = piece[: min(TILE, height - y), : min(TILE, width - x)]
    plain = np.clip(1 - np.abs(low - twill).sum(-1) / PLAIN, 0, 1)[..., None]
    woven = low + tiles * plain + (out - low) * (1 - plain)
    weight = band[..., None]
    return np.where(weight > 0, woven * weight + out * (1 - weight), out)


@dataclass(frozen=True)
class Outpainted:
    image: Image.Image
    kept_try: int
    """Which try was kept (1 for the first seed)."""
    passed: bool
    """Whether the kept try passed its checks; when none did, the one that passed the most is kept."""


def outpaint(patch: Image.Image, shape: ExactShape, strip: Image.Image, margin: float, client, workflow, prompt: str, seed: int,
             tries: int = 1, check: Callable[[Image.Image], tuple[bool, ...]] | None = None,
             find_bird: Callable[[Image.Image], np.ndarray] | None = None, anchor: str = "centre") -> Outpainted:
    """`patch` (an exact patch) with its picture `margin` smaller and the band round it painted, given the picture's own
    weave, under the edition's border in its outline again. With `check` (the patch's checks, each True when it
    passes), a try that fails one is painted again with the next seed, `tries` times at most."""
    canvas, mask = shrink_into_margin(patch, shape, margin, anchor)
    factor = UPSCALE / (1 - margin)
    size = (round(canvas.width * factor / 16) * 16, round(canvas.height * factor / 16) * 16)
    big, big_mask = canvas.resize(size, Image.Resampling.LANCZOS), mask.resize(size, Image.Resampling.BILINEAR).convert("RGB")
    # Named by their contents: ComfyUI keeps one input per name, and two builds on one server would overwrite each other.
    pictures = [(f"patch-margin-{name}-{hashlib.sha256(data).hexdigest()[:16]}.png", data) for name, data in (("picture", _png(big)), ("band", _png(big_mask)))]
    weight = np.asarray(mask).astype(np.float32) / 255
    sample = np.asarray(canvas).astype(np.float32)
    bird = find_bird(canvas) if find_bird is not None else None
    best = None
    for attempt in range(max(1, tries)):
        painted = client.paint(workflow, images=pictures, prompt=prompt, seed=seed + attempt)
        band = np.asarray(Image.open(io.BytesIO(painted.image)).convert("RGB").resize(canvas.size, Image.Resampling.LANCZOS)).astype(np.float32)
        band = match_weave(band, weight, sample, weight == 0, np.random.default_rng(seed + attempt), bird)
        picture = band * weight[..., None] + sample * (1 - weight[..., None])
        full = Image.fromarray(np.clip(np.round(picture), 0, 255).astype(np.uint8)).convert("RGBA")
        laid, _ = _lay(full, shape, max(patch.size), strip, [float(shape.cord)] * 4)
        verdict = tuple(check(laid.image)) if check is not None else (True,)
        score = sum(bool(v) for v in verdict)
        if best is None or score > best[0]:
            best = (score, Outpainted(laid.image, attempt + 1, all(verdict)))
        if all(verdict):
            break
    return best[1]


GUIDE_CARD = (244, 243, 240)
GUIDE_TWILL = (190, 182, 200)
GUIDE_CORD = (196, 156, 60)


GUIDE_PERCH = (92, 58, 30)
GUIDE_PERCH_STRONG = (62, 38, 18)
GUIDE_BARK = (128, 92, 56)


def guide_picture(bird_on_white: Image.Image, size: tuple[int, int], width: float, shape: ExactShape, perch: bool | str = False) -> Image.Image:
    """The picture a guided patch starts from (#217, round 13): white card, a badge of the edition's proportions in
    gold cord and lavender twill, about four fifths of the card's width, and the reference bird pasted on it so its
    width is `width` of the badge's, its middle a little below the badge's, plain twill all round it."""
    canvas_w, canvas_h = size
    picture = Image.new("RGB", size, GUIDE_CARD)
    badge_w = round(canvas_w * 0.86)
    badge_h = min(round(badge_w / shape.aspect), round(canvas_h * 0.9))
    badge_w = round(badge_h * shape.aspect) if badge_h * shape.aspect < badge_w else badge_w
    left, top = (canvas_w - badge_w) // 2, (canvas_h - badge_h) // 2
    from PIL import ImageDraw

    draw = ImageDraw.Draw(picture)
    corner = round(shape.corner * badge_h)
    cord = max(6, round(badge_h * 0.045))
    draw.rounded_rectangle((left, top, left + badge_w, top + badge_h), corner, fill=GUIDE_CORD)
    draw.rounded_rectangle((left + cord, top + cord, left + badge_w - cord, top + badge_h - cord), max(corner - cord, 1), fill=GUIDE_TWILL)
    pixels = np.asarray(bird_on_white.convert("RGB")).astype(int)
    ink = ~np.all(pixels > 235, axis=-1)
    rows, columns = np.flatnonzero(ink.any(1)), np.flatnonzero(ink.any(0))
    bird = bird_on_white.convert("RGB").crop((columns[0], rows[0], columns[-1] + 1, rows[-1] + 1))
    keep = Image.fromarray((ink[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1] * 255).astype(np.uint8))
    scale = width * badge_w / bird.width
    inner_h = badge_h - 2 * cord
    if bird.height * scale > 0.8 * inner_h:  # a tall bird is limited by the badge's height instead
        scale = 0.8 * inner_h / bird.height
    w, h = max(1, round(bird.width * scale)), max(1, round(bird.height * scale))
    bird, keep = bird.resize((w, h), Image.Resampling.LANCZOS), keep.resize((w, h), Image.Resampling.LANCZOS)
    x = left + (badge_w - w) // 2
    y = top + cord + max(0, round((inner_h - h) * 0.6))
    picture.paste(bird, (x, y), keep)
    if perch:
        # A plain brown branch under the feet (round 16 of #217): the lowest tenth of the bird's mask is its feet; the
        # branch spans 1.6 times their width, slightly angled, with a short fork, drawn over the bird's toes.
        mask = np.asarray(keep) > 127
        rows = np.flatnonzero(mask.any(1))
        feet = mask[rows[-1] - max(2, h // 10): rows[-1] + 1]
        feet_columns = np.flatnonzero(feet.any(0))
        feet_x0, feet_x1 = x + feet_columns[0], x + feet_columns[-1]
        strong = perch == "strong"  # round 19: twice as thick, 0.7 of the bird or more, darker, with stitched bark
        span = max(1.6 * (feet_x1 - feet_x0), (0.7 if strong else 0.45) * w)  # never a stub
        middle = (feet_x0 + feet_x1) / 2
        x0 = max(left + cord + 24, middle - span / 2)
        x1 = min(left + badge_w - cord - 24, middle + span / 2)
        foot_y = y + rows[-1]
        thick = max(5, round(badge_h * 0.022)) * (2 if strong else 1)
        colour = GUIDE_PERCH_STRONG if strong else GUIDE_PERCH
        y0, y1 = foot_y - thick // 2 + 3, foot_y - thick // 2 - 6
        bottom_limit = top + badge_h - cord - 24 - (thick // 2 if strong else 0)
        y0, y1 = min(y0, bottom_limit), min(y1, bottom_limit)
        draw.line((x0, y0, x1, y1), fill=colour, width=thick)
        fork_x = x0 + (x1 - x0) * 0.78
        fork_y = y0 + (y1 - y0) * 0.78
        draw.line((fork_x, fork_y, fork_x + span * 0.14, fork_y - thick * 3), fill=colour, width=max(3, thick * 2 // 3))
        if strong:  # a couple of paler stitched lines along the bark
            for offset in (-thick // 4, thick // 5):
                draw.line((x0 + 6, y0 + offset, x1 - 6, y1 + offset), fill=GUIDE_BARK, width=2)
    return picture


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()
