"""A margin painted round a patch's picture (#217, the 30 birds the model paints from border to border): the kept
painting is drawn smaller inside the badge and FLUX.3 paints the band round it, so the twill, rays and ground run on
into it, then the edition's border is laid again. Only a bird with `art.patch.margin` gets it."""

import io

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
    canvas, mask = shrink_into_margin(patch, shape, 0.15)
    paint = np.asarray(mask) > 127
    kept_rows, kept_columns = np.flatnonzero((~paint).any(1)), np.flatnonzero((~paint).any(0))
    inner = width - 2 * (shape.cord + shape.feather)
    assert canvas.size == mask.size == (width, height)
    assert (kept_columns[-1] - kept_columns[0] + 1) / inner == pytest.approx(0.85, abs=0.03), "the picture 15% smaller"
    assert paint[:, : int(0.06 * width)].all() and paint[:, -int(0.06 * width):].all(), "the band at the sides is painted"
    dark = np.all(np.asarray(canvas).astype(int) < 60, axis=-1)
    middle = slice(int(0.2 * width), int(0.8 * width))
    assert not paint[height // 2, width // 2] and not paint[:, middle][dark[:, middle]].any(), "the picture's own pixels are kept, the bird among them"


def test_the_band_is_painted_at_the_shrunk_pictures_own_grain(tmp_path, comfy, gold_cord):  # noqa: F811
    """Round 1 of the margin (#217): the model paints its weave at one size in its own pixels, so a band painted at twice
    the patch's size came back coarser than the picture drawn 15 % smaller beside it. The picture is sent at twice its
    size divided by what it was shrunk to, so the band's weave is as fine as the picture's."""
    comfy.patch_boxes = [(0.70, 0.66, 1.0)] * 3
    painter = continental_artist(tmp_path, comfy)
    painter.pins = {FINCH: PatchPin(margin=0.15)}
    painter.paint([FINCH])
    job = next(job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-outpaint")
    sent = Image.open(io.BytesIO(job.images[0]))
    width, height = painter.spec.exact.size(SIZE)
    assert sent.width == pytest.approx(width * 2 / 0.85, abs=16) and sent.height == pytest.approx(height * 2 / 0.85, abs=16)
    assert sent.width % 16 == 0 and sent.height % 16 == 0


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


def test_the_bands_plain_twill_is_given_the_pictures_own_weave():
    """Round 1 and 2 of the margin (#217): the painted twill came back shinier, crinkled and foil-like. In the band only,
    the painting's low frequencies (its colour, rays, tail and water) are kept and its high frequencies replaced, where it
    is plain twill, with the picture's own weave, sampled from its clean twill."""
    from packbuilder.patch_margin import match_weave

    rng = np.random.default_rng(1)
    height, width = 200, 300
    ys, xs = np.mgrid[0:height, 0:width]
    weave = 12 * np.sin(2 * np.pi * (xs + ys) / 6.0)  # a diagonal twill, one period every 6 px
    sample = np.dstack([np.full((height, width), c) + weave for c in (200.0, 190.0, 210.0)])
    painted = np.dstack([np.full((height, width), c) + 25 * rng.random((height, width)) for c in (200.0, 190.0, 210.0)])
    band = np.zeros((height, width))
    band[:, :60] = 1.0
    kept = np.zeros((height, width), bool)
    kept[:, :60] = True  # only the picture is sampled, never the band
    out = match_weave(painted, band, sample, kept, rng)
    detail = out[:, 10:50, 0] - out[:, 10:50, 0].mean()
    assert abs(detail.std() - weave.std()) < 3, "the band's grain is the weave's"
    assert abs(out[:, 10:50].mean() - painted[:, 10:50].mean()) < 3, "and its colour the painting's"
    assert np.array_equal(out[:, 60:], painted[:, 60:]), "nothing outside the band moves"


def test_the_margin_is_painted_again_with_the_next_seed_until_its_checks_pass():
    """Round 2 of the margin (#217): the merganser's tail ran on into the band and reached the border again. After each
    painting the patch's checks run (the bird clear of the border, no cord inside it); one that fails is painted again
    with the next seed, three times at most, and the try kept is recorded."""
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import outpaint, prompt_for
    from packbuilder.art import Workflow

    spec = PatchPrompts.load().editions["north-america"]
    width, height = spec.exact.size(SIZE)
    patch = Image.new("RGBA", (width, height), (200, 190, 210, 255))
    seeds = []

    class Client:
        def paint(self, workflow, images, prompt, seed):
            seeds.append(seed)
            picture = Image.open(io.BytesIO(images[0][1]))

            class Painted:
                image = images[0][1]
            return Painted()

    verdicts = iter([(False, True), (True, False), (True, True)])
    made = outpaint(patch, spec.exact, spec.exact.strip(), 0.18, Client(), Workflow.load("patch-outpaint"), prompt_for(spec.twill, spec.motif), 7,
                    tries=3, check=lambda image: next(verdicts))
    assert seeds == [7, 8, 9] and made.kept_try == 3 and made.passed
    assert np.array_equal(np.asarray(made.image)[..., 3], np.asarray(spec.exact.outline(SIZE)))


def test_the_kept_pictures_corners_are_rounded_so_nothing_is_cued_there():
    """Round 3 of the margin (#217): the model drew a small diamond at each square corner of the kept picture. The kept
    picture's corners are rounded, so its corners are painted over like the band."""
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import shrink_into_margin

    shape = PatchPrompts.load().editions["north-america"].exact
    width, height = shape.size(SIZE)
    canvas, mask = shrink_into_margin(Image.new("RGBA", (width, height), (200, 190, 210, 255)), shape, 0.18)
    paint = np.asarray(mask)
    kept_rows, kept_columns = np.flatnonzero((paint == 0).any(1)), np.flatnonzero((paint == 0).any(0))
    top, left = kept_rows[0], kept_columns[0]
    assert paint[top + 2, left + 2] == 255, "the corner is painted"
    assert paint[height // 2, left + BLEND_PX] == 0 and paint[top + BLEND_PX, width // 2] == 0, "the straight sides are kept"


BLEND_PX = 14


def test_the_prompt_names_no_ground_and_no_ornaments():
    """Round 18c (#217): naming pebbles and ripples made the model add a pebble strip to the owl and cobbles to the
    merganser. The bottom is the picture's own now, so the prompt names no ground; it still asks for no ornaments."""
    from packbuilder.patch_margin import prompt_for

    words = prompt_for("twill", "a sun")
    for word in ("pebbles", "grass tufts", "ripples"):
        assert word not in words
    assert "no stars" in words


def test_a_band_is_checked_for_a_bird_near_the_border_or_running_on_past_its_cut():
    """Round 3 of the margin (#217): the sparrow's tail ran on as a thin line to the right and the merganser's to near the
    border. A try fails when the bird comes within 12 px of the cord's inner edge, or when it reaches into the band on
    a side further than its cut edge on that side was long."""
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import band_checks, shrink_into_margin

    shape = PatchPrompts.load().editions["north-america"].exact
    width, height = shape.size(SIZE)
    _, mask = shrink_into_margin(Image.new("RGBA", (width, height), (200, 190, 210, 255)), shape, 0.18)
    kept = np.asarray(mask) == 0
    rows, columns = np.flatnonzero(kept.any(1)), np.flatnonzero(kept.any(0))
    right = columns[-1]
    patch = Image.new("RGBA", (width, height), (200, 190, 210, 255))

    def bird(*boxes):
        found = np.zeros((height, width), bool)
        for x0, y0, x1, y1 in boxes:
            found[y0:y1, x0:x1] = True
        return lambda image: found

    body = (250, 200, right - 30, 300)
    tail_cut_20 = (right - 30, 240, right + 1, 260)  # the tail reaches the picture's right edge over 20 rows
    assert band_checks(patch, shape, 0.18, bird(body, tail_cut_20, (right, 240, right + 15, 260))) == {"clear": True, "runs_on": False}
    assert band_checks(patch, shape, 0.18, bird(body, tail_cut_20, (right, 248, right + 45, 252)))["runs_on"] is True, "a thin line run on"
    assert band_checks(patch, shape, 0.18, bird(body, tail_cut_20, (right, 240, width - shape.cord - 6, 260)))["clear"] is False
    assert band_checks(patch, shape, 0.18, bird(body, (40, 20, 50, 30)))["runs_on"] is True, "a mark in the band where no bird was cut"


def test_a_margin_anchored_at_the_bottom_keeps_the_ground_and_paints_only_the_top_and_sides():
    """The maintainer, after round 18c (#217): "Keep the original bottom". The picture is drawn smaller with its bottom
    edge where it was, so its own ground runs to the border as before; only the top and both sides are painted, the
    top corners rounded and the bottom ones left as they are."""
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import shrink_into_margin

    shape = PatchPrompts.load().editions["north-america"].exact
    width, height = shape.size(SIZE)
    patch = Image.new("RGBA", (width, height), (200, 190, 210, 255))
    patch.paste((150, 110, 50, 255), (0, height - 90, width, height))  # ground to the bottom border
    canvas, mask = shrink_into_margin(patch, shape, 0.18, anchor="bottom")
    paint, pixels = np.asarray(mask), np.asarray(canvas).astype(int)
    kept = paint == 0
    rows, columns = np.flatnonzero(kept.any(1)), np.flatnonzero(kept.any(0))
    left = columns[0]
    assert rows[-1] >= height - shape.cord - 1, "kept down to the border's inner edge"
    assert (paint[:12] == 255).all() and (paint[height // 2, :left - BLEND_PX] == 255).all(), "the top and sides are painted"
    assert paint[rows[0] + 2, left + 2] == 255, "the top corners are rounded"
    assert paint[height - shape.cord - 3, left + 2] == 0, "the bottom corners are not"
    assert (np.abs(pixels[height - shape.cord - 4, width // 2] - (150, 110, 50)).sum() < 12), "the ground is the picture's own"


def test_a_margin_pin_anchors_at_the_bottom_unless_it_says_otherwise():
    assert PatchPin.from_art({"patch": {"margin": 0.18}}).margin_anchor == "bottom"
    assert PatchPin.from_art({"patch": {"margin": 0.18, "margin_anchor": "centre"}}).margin_anchor == "centre"


def test_a_bottom_anchored_band_has_no_bottom_to_run_on_into():
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import band_checks, shrink_into_margin

    shape = PatchPrompts.load().editions["north-america"].exact
    width, height = shape.size(SIZE)
    patch = Image.new("RGBA", (width, height), (200, 190, 210, 255))
    found = np.zeros((height, width), bool)
    found[200: height - 60, 300: 400] = True  # a bird standing on the ground, nothing cut, nothing in the band
    assert {k: v for k, v in band_checks(patch, shape, 0.18, lambda image: found, anchor="bottom").items() if k != "bottom_advisory"} == {"clear": True, "runs_on": False}


def test_a_bottom_anchored_bird_near_the_bottom_is_advisory_with_its_distance():
    """The coordinator, after round 18d (#217): the bottom of a bottom-anchored patch is the approved original, so a
    bird near the bottom border does not fail the try; the checks record how far its lowest pixel is from the cord's
    inner edge. The top and the sides still fail it."""
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import band_checks

    shape = PatchPrompts.load().editions["north-america"].exact
    width, height = shape.size(SIZE)
    patch = Image.new("RGBA", (width, height), (200, 190, 210, 255))
    found = np.zeros((height, width), bool)
    found[200: height - shape.cord - 5, 300: 400] = True  # feet 5 px above the cord's inner edge
    checked = band_checks(patch, shape, 0.18, lambda image: found, anchor="bottom")
    assert checked["clear"] is True and checked["bottom_advisory"] == {"near": True, "distance_px": 5}
    found[60: 70, 30: 40] = True  # and something at the left border
    assert band_checks(patch, shape, 0.18, lambda image: found, anchor="bottom")["clear"] is False


def test_a_bottom_anchored_patch_records_its_checks_and_its_bottom_as_advisory(tmp_path, comfy, gold_cord):  # noqa: F811
    comfy.patch_boxes = [(0.70, 0.66, 1.0)] * 3
    painter = continental_artist(tmp_path, comfy)
    painter.pins = {FINCH: PatchPin(margin=0.18)}
    painter.paint([FINCH])
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert entry["margin_anchor"] == "bottom" and set(entry["margin_checks"]) >= {"clear", "runs_on", "cord_inside", "bottom_advisory"}
    assert entry["bird_clear"] is entry["margin_checks"]["clear"], "clear of the top and the sides"


def test_a_margin_can_be_laid_on_the_kept_painting_without_painting_it_again(tmp_path, comfy, gold_cord):  # noqa: F811
    """Round 9 (#217): five birds still touching the bottom get a margin on their current painting, not another
    repaint. `art.patch.reuse_painting` fits the rejected patch's own painting (`<sha>-raw.png`) again and lays the
    margin on it; `margin_tries` and `margin_words` give the band more seeds and words of its own."""
    from packbuilder.patch_art import review

    comfy.patch_boxes = [(0.70, 0.66, 1.0)] * 3
    painter = continental_artist(tmp_path, comfy)
    painter.paint([FINCH])
    before = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    review(PatchLock.load(tmp_path / "patch.lock.json"), reject=[FINCH])
    paintings = len([job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-art"])
    again = continental_artist(tmp_path, comfy)
    again.pins = {FINCH: PatchPin.from_art({"patch": {"margin": 0.22, "margin_anchor": "centre", "reuse_painting": True,
                                                       "margin_tries": 5, "margin_words": "Keep the head exactly as painted."}})}
    again.paint([FINCH])
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert len([job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-art"]) == paintings, "not painted again"
    outpaints = [job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-outpaint"]
    assert outpaints and "Keep the head exactly as painted." in outpaints[-1].prompt
    assert entry["seed"] == before["seed"] and entry["reused_painting"] == before["sha256"] and entry["margin_anchor"] == "centre"
    assert entry["review"] == "pending"


def test_a_band_can_be_checked_for_scenery_reaching_the_border():
    """Round 8's Purple Finch (#217): a branch painted across the band ran into the border. With `scenery`, a thick
    element of the band other than the twill (a branch, not a thin ray) within 12 px of the cord fails the try."""
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import band_checks

    shape = PatchPrompts.load().editions["north-america"].exact
    width, height = shape.size(SIZE)
    nobird = lambda image: np.zeros((height, width), bool)  # noqa: E731
    plain = Image.new("RGBA", (width, height), (200, 190, 210, 255))
    rays = plain.copy()
    for y in range(60, 200, 30):
        rays.paste((230, 200, 120, 255), (width - 90, y, width - shape.cord, y + 2))  # thin rays to the border
    branch = plain.copy()
    branch.paste((110, 75, 40, 255), (width - 100, 240, width - shape.cord, 252))  # a branch into the right cord
    assert band_checks(rays, shape, 0.18, nobird, scenery=True)["scenery_clear"] is True
    assert band_checks(branch, shape, 0.18, nobird, scenery=True)["scenery_clear"] is False
    assert "scenery_clear" not in band_checks(branch, shape, 0.18, nobird)


def test_a_guided_patch_is_painted_over_a_picture_of_the_badge_with_the_bird_at_its_size(tmp_path, comfy, gold_cord):  # noqa: F811
    """Round 13 (#217): the model paints the bird at about two thirds of the badge's width whatever the reference
    shows (the padded crop gave it a bird 0.40 of its picture's width and the paintings measured 0.64 to 0.71). With
    `art.patch.guide` the painting starts from a picture of the badge (card, cord and twill) with the reference bird
    pasted at `width` of the badge's width, partly denoised (`denoise`), so the layout, and the bird's size, carry."""
    comfy.patch_boxes = [(0.70, 0.66)]
    painter = continental_artist(tmp_path, comfy)
    painter.pins = {FINCH: PatchPin.from_art({"patch": {"guide": {"width": 0.4, "denoise": 0.7}}})}
    painter.paint([FINCH])
    job = next(job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-art")
    assert len(job.images) == 2 and job.node("sampler")["inputs"]["denoise"] == 0.7
    guide = np.asarray(Image.open(io.BytesIO(job.images[1])).convert("RGB")).astype(int)
    twill = np.all(np.abs(guide - (190, 182, 200)) < 6, axis=-1)
    badge_columns = np.flatnonzero(twill.any(0))
    bird = ~np.all(np.abs(guide - (190, 182, 200)) < 40, axis=-1) & ~np.all(guide > 235, axis=-1)
    badge_rows = np.flatnonzero(twill.any(1))
    inside = np.zeros_like(bird)
    inside[badge_rows[0] + 20: badge_rows[-1] - 20, badge_columns[0] + 20: badge_columns[-1] - 20] = True  # not the cord
    bird_columns = np.flatnonzero((bird & inside).any(0))
    share = (bird_columns[-1] - bird_columns[0] + 1) / (badge_columns[-1] - badge_columns[0] + 1)
    assert share == pytest.approx(0.4, abs=0.05), "a round bird, so its height does not cap it"
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert entry["guide"] == {"width": 0.4, "denoise": 0.7}


def test_a_patch_without_a_guide_is_painted_from_an_empty_canvas_as_before(tmp_path, comfy, gold_cord):  # noqa: F811
    comfy.patch_boxes = [(0.70, 0.66)]
    continental_artist(tmp_path, comfy).paint([FINCH])
    job = next(job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-art")
    assert len(job.images) == 1 and "guide" not in PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]


def test_a_patch_can_be_painted_at_a_pinned_seed(tmp_path, comfy, gold_cord):  # noqa: F811
    """Round 15 (#217): the coordinator chose paintings from trial sweeps by their seed; `art.patch.seed` paints a
    bird at that seed through the normal patch step, so its lock, fit and silhouette come from the usual path."""
    comfy.patch_boxes = [(0.70, 0.66)]
    painter = continental_artist(tmp_path, comfy)
    painter.pins = {FINCH: PatchPin.from_art({"patch": {"seed": 2700204878}})}
    painter.paint([FINCH])
    job = next(job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-art")
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert job.seed == 2700204878 and entry["seed"] == 2700204878 and entry["pinned_seed"] == 2700204878


def test_a_guide_can_draw_a_perch_under_the_birds_feet():
    """Round 16 (#217): at denoise 0.9 the model keeps what the guide shows, and a kinglet whose photo shows its feet
    hanging never got the branch the words asked for. `perch` draws a plain brown branch under the pasted bird's feet,
    about 1.6 times their width, well inside the badge."""
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import GUIDE_TWILL, guide_picture
    from tests.comfy_stub import bird_on

    shape = PatchPrompts.load().editions["north-america"].exact
    bird = bird_on(Image.new("RGB", (400, 400), "white"))
    plain = np.asarray(guide_picture(bird, (864, 1152), 0.42, shape)).astype(int)
    perched = np.asarray(guide_picture(bird, (864, 1152), 0.42, shape, perch=True)).astype(int)
    branch = np.all(np.abs(perched - (92, 58, 30)) < 12, axis=-1) & ~np.all(np.abs(plain - (92, 58, 30)) < 12, axis=-1)
    assert branch.sum() > 200, "a brown branch is drawn"
    twill = np.all(np.abs(plain - GUIDE_TWILL) < 4, axis=-1)
    bird_rows = np.flatnonzero((~twill & ~np.all(np.abs(plain - (244, 243, 240)) < 4, axis=-1)).any(1))
    rows, columns = np.flatnonzero(branch.any(1)), np.flatnonzero(branch.any(0))
    badge_rows, badge_columns = np.flatnonzero(twill.any(1)), np.flatnonzero(twill.any(0))
    assert rows[0] > badge_rows[0] + (badge_rows[-1] - badge_rows[0]) * 0.4, "under the bird, in the lower part"
    assert columns[0] > badge_columns[0] + 20 and columns[-1] < badge_columns[-1] - 20 and rows[-1] < badge_rows[-1] - 20, "clear of the cord"


def test_a_perch_pin_reaches_the_guide(tmp_path, comfy, gold_cord):  # noqa: F811
    comfy.patch_boxes = [(0.70, 0.66)]
    painter = continental_artist(tmp_path, comfy)
    painter.pins = {FINCH: PatchPin.from_art({"patch": {"guide": {"width": 0.42, "denoise": 0.9, "perch": True}}})}
    painter.paint([FINCH])
    job = next(job for job in comfy.paintings if job.filename_prefix == "birdjournal/patch-art")
    guide = np.asarray(Image.open(io.BytesIO(job.images[1])).convert("RGB")).astype(int)
    assert np.all(np.abs(guide - (92, 58, 30)) < 12, axis=-1).sum() > 200


def test_a_strong_perch_is_thicker_longer_darker_and_textured():
    """Round 19 (#217): at denoise 0.85 the model dropped the plain drawn branch. `perch: "strong"` draws it about twice
    as thick, at least 0.7 of the bird's width, in a darker brown with paler stitched lines along it."""
    from packbuilder.patch_art import PatchPrompts
    from packbuilder.patch_margin import GUIDE_PERCH, GUIDE_PERCH_STRONG, guide_picture
    from tests.comfy_stub import bird_on

    shape = PatchPrompts.load().editions["north-america"].exact
    bird = bird_on(Image.new("RGB", (400, 400), "white"))
    plain = np.asarray(guide_picture(bird, (864, 1152), 0.35, shape)).astype(int)
    normal = np.asarray(guide_picture(bird, (864, 1152), 0.35, shape, perch=True)).astype(int)
    strong = np.asarray(guide_picture(bird, (864, 1152), 0.35, shape, perch="strong")).astype(int)

    def branch(picture, colour):
        return np.all(np.abs(picture - colour) < 12, axis=-1) & ~np.all(np.abs(plain - colour) < 12, axis=-1)

    weak, heavy = branch(normal, GUIDE_PERCH), branch(strong, GUIDE_PERCH_STRONG)
    assert heavy.sum() > 1.8 * weak.sum(), "about twice the thread"
    columns = np.flatnonzero(heavy.any(0))
    bird_columns = np.flatnonzero((~np.all(np.abs(plain - plain[5, 5]) < 4, axis=-1)).any(0))
    assert sum(GUIDE_PERCH_STRONG) < sum(GUIDE_PERCH), "darker"
    rows = np.flatnonzero(heavy.any(1))
    band = strong[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]
    assert (np.abs(band - GUIDE_PERCH_STRONG).sum(-1) > 60).any(), "paler stitched lines along it"

