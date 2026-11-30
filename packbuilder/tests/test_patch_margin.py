"""A margin painted round a patch's picture (#217, the 30 birds the model paints from border to border): the kept
painting is drawn smaller inside the badge and FLUX.3 paints the band round it, so the twill, rays and ground run on
into it, then the edition's border is laid again. Only a bird with `art.patch.margin` gets it."""

import numpy as np
import pytest
from PIL import Image

from packbuilder.patch_art import SIZE, PatchLock, PatchPin
from tests.test_patch_art import FINCH, comfy, continental_artist  # noqa: F401  (comfy is a fixture)


def test_a_margin_is_read_from_the_overrides():
    assert PatchPin.from_art({"patch": {"margin": 0.18}}).margin == 0.18
    assert PatchPin.from_art({}).margin == 0.0


def test_the_picture_is_drawn_smaller_and_only_the_band_round_it_is_painted():
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import shrink_into_margin

    shape = PatchPrompts.load().editions["north-america"].exact
    width, height = shape.size(SIZE)
    patch = Image.new("RGBA", (width, height), (200, 190, 210, 255))
    patch.paste((20, 20, 20, 255), (30, 200, width - 30, 300))  # a bird from border to border
    canvas, mask = shrink_into_margin(patch, shape, 0.2)
    pixels, paint = np.asarray(canvas).astype(int), np.asarray(mask) > 127
    dark = np.all(pixels < 60, axis=-1)
    columns = np.flatnonzero(dark.any(0))
    assert canvas.size == mask.size == (width, height)
    assert (columns[-1] - columns[0] + 1) / width < 0.8 and columns[0] > 0.08 * width, "the bird a fifth smaller, away from the sides"
    assert paint[:, : int(0.08 * width)].all() and paint[:, -int(0.08 * width):].all(), "the band at the sides is painted"
    middle = slice(int(0.2 * width), int(0.8 * width))
    assert not paint[height // 2, width // 2] and not paint[:, middle][dark[:, middle]].any(), "the picture's own pixels are kept, the bird among them"


def test_a_bird_with_a_margin_is_painted_with_the_band_round_it(tmp_path, comfy, gold_cord):  # noqa: F811
    comfy.patch_boxes = [(0.70, 0.66, 1.0)] * 3
    painter = continental_artist(tmp_path, comfy)
    painter.pins = {FINCH: PatchPin(margin=0.2)}
    painter.paint([FINCH])
    outpaints = [job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-outpaint"]
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert len(outpaints) == 1 and entry["margin"] == 0.2
    assert entry["bird_clear"] is True, "the bird that reached the border is drawn clear of it"
    alpha = np.asarray(Image.open(painter._file(entry["sha256"])))[..., 3]
    assert np.array_equal(alpha, np.asarray(painter.spec.exact.outline(SIZE))), "still the edition's exact outline"


def test_a_bird_without_a_margin_is_painted_as_before(tmp_path, comfy, gold_cord):  # noqa: F811
    comfy.patch_boxes = [(0.70, 0.66)]
    continental_artist(tmp_path, comfy).paint([FINCH])
    assert not [job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-outpaint"]
    assert "margin" not in PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
