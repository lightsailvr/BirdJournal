"""A margin painted round a patch's picture (#217). Some birds the model paints from one side of the badge to the other
whatever it is told, so the fit leaves a tail or a bill under the border. For a bird with `art.patch.margin` the kept
patch's picture is drawn that much smaller inside its badge, and FLUX.3 paints the band round it (`patch-outpaint`,
the picture as its reference and the band as its noise mask), so the twill, the sun's rays and the ground or branch
run on into it; the picture's own pixels are kept, and the edition's border is laid round the result again."""

from __future__ import annotations

import hashlib
import io

import numpy as np
from PIL import Image

from packbuilder.patch_shape import ExactShape, _lay

BLEND = 10
"""Pixels inside the drawn-smaller picture over which the painted band fades into it, so no seam shows."""

UPSCALE = 2
"""The band is painted at twice the patch's size (and the result brought back), near the card's own resolution."""


def prompt_for(twill: str, motif: str) -> str:
    """What the band is painted as: the same embroidered scene running on to every edge, and nothing new in it."""
    return (f"Machine embroidery on {twill}, seen flat and filling the whole picture to every edge. The same stitched scene runs "
            f"on outward to every edge: {motif} continuing to the edges, the ground, water or branch running on to the sides, "
            "and plain twill everywhere else. There is no border, no cord, no frame and no second bird.")


def shrink_into_margin(patch: Image.Image, shape: ExactShape, margin: float) -> tuple[Image.Image, Image.Image]:
    """The patch's picture (inside its border) drawn `margin` smaller about its centre on a picture of the patch's
    size, and the mask of what is to be painted: the band round it, white, fading to black `BLEND` px inside it."""
    width, height = patch.size
    inset = shape.cord + shape.feather
    inner = patch.convert("RGB").crop((inset, inset, width - inset, height - inset))
    scale = 1 - margin
    small = inner.resize((max(1, round(inner.width * scale)), max(1, round(inner.height * scale))), Image.Resampling.LANCZOS)
    ring = np.asarray(inner).reshape(-1, 3)
    ground = tuple(int(v) for v in np.median(ring, axis=0))
    canvas = Image.new("RGB", (width, height), ground)
    left, top = (width - small.width) // 2, (height - small.height) // 2
    canvas.paste(small, (left, top))
    ys, xs = np.mgrid[0:height, 0:width]
    into = np.minimum.reduce([xs - left, left + small.width - 1 - xs, ys - top, top + small.height - 1 - ys]).astype(float)
    mask = np.clip(1 - into / BLEND, 0, 1)
    return canvas, Image.fromarray(np.round(mask * 255).astype(np.uint8), "L")


def outpaint(patch: Image.Image, shape: ExactShape, strip: Image.Image, margin: float, client, workflow, prompt: str, seed: int) -> Image.Image:
    """`patch` (an exact patch) with its picture `margin` smaller and the band round it painted, under the edition's
    border in its outline again."""
    canvas, mask = shrink_into_margin(patch, shape, margin)
    size = (canvas.width * UPSCALE // 16 * 16, canvas.height * UPSCALE // 16 * 16)
    big, big_mask = canvas.resize(size, Image.Resampling.LANCZOS), mask.resize(size, Image.Resampling.BILINEAR).convert("RGB")
    # Named by their contents: ComfyUI keeps one input per name, and two builds on one server would overwrite each other.
    pictures = [(f"patch-margin-{name}-{hashlib.sha256(data).hexdigest()[:16]}.png", data) for name, data in (("picture", _png(big)), ("band", _png(big_mask)))]
    painted = client.paint(workflow, images=pictures, prompt=prompt, seed=seed)
    band = Image.open(io.BytesIO(painted.image)).convert("RGB").resize(canvas.size, Image.Resampling.LANCZOS)
    weight = (np.asarray(mask).astype(np.float32) / 255)[..., None]
    picture = np.asarray(band).astype(np.float32) * weight + np.asarray(canvas).astype(np.float32) * (1 - weight)
    full = Image.fromarray(np.clip(np.round(picture), 0, 255).astype(np.uint8)).convert("RGBA")
    laid, _ = _lay(full, shape, max(patch.size), strip, [float(shape.cord)] * 4)
    return laid.image


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()
