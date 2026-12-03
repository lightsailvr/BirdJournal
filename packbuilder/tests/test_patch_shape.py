"""One outline for every patch of an edition, exactly (issue #215, the maintainer's review of the first Continental
patches): the drawn outline the app also draws, the edition's one border, the painting's picture scaled but never
stretched, and the patch step fitting what it paints and what it painted before."""

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from packbuilder.patch_art import SIZE, PatchLock, PatchPrompts, review
from packbuilder.patch_shape import ExactShape, border_strip, fit
from tests.test_patch_art import FINCH, RAVEN, artist, comfy, continental_artist  # noqa: F401  (comfy is a fixture)

REPO = Path(__file__).resolve().parents[2]
GOLD, SILVER, TWILL, CARD, BIRD = (200, 150, 40), (190, 188, 196), (165, 155, 168), (244, 243, 240), (200, 40, 40)
CONTINENTAL = ExactShape(aspect=1.42, corner=0.1, border="unused", cord=24, feather=5, own_border=84)


def strip(length=120, depth=24) -> Image.Image:
    """An edition's border: gold thread whose shade runs along it and across it, so a misplaced border shows."""
    across = np.linspace(1.0, 0.6, depth)[:, None]
    along = (0.9 + 0.1 * np.sin(np.arange(length) * 2 * np.pi / 12))[None, :]
    return Image.fromarray(np.clip(np.array(GOLD)[None, None, :] * (across * along)[..., None], 0, 255).astype(np.uint8), "RGB")


HIGHLIGHT = (208, 184, 126)
"""The sheen along a satin cord: the cord's hue, half its strength of colour."""


def painted(width=720, height=507, radius=60, cord=20, second_cord=0, rim=0, bird=(0.5, 0.5, 90), highlight=False, rim_under=0, thicker_under=0) -> Image.Image:
    """A cut patch as `cut_from_card` leaves a painting: a rounded rectangle of its own proportions and corners, a gold
    cord of its own depth (inside a second, silver cord and a rim of card when given), twill, and a round red bird at
    `bird`'s place (as parts of the patch) and radius. `highlight` runs a pale sheen along the middle of the cord, all
    the way round; `rim_under` is a rim of card under the bottom side alone, where a painting's shadow falls, and
    `thicker_under` makes the cord that much deeper along the bottom."""
    cut = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(cut)

    def ring(inset, colour, under=0):
        draw.rounded_rectangle((inset, inset, width - 1 - inset, height - 1 - inset - under), max(radius - inset, 1), fill=(*colour, 255))

    if rim_under:
        draw.rounded_rectangle((0, 0, width - 1, height - 1), radius, fill=(*CARD, 255))
    inset = 0
    for depth, colour in ((rim, CARD), (second_cord, SILVER)):
        ring(inset, colour, rim_under)
        inset += depth
    ring(inset, GOLD, rim_under)
    if highlight:
        ring(inset + cord // 3, HIGHLIGHT, rim_under + cord // 3 - (cord // 3) // 2 * 0)
        ring(inset + cord // 3 + 5, GOLD, rim_under + thicker_under * 0)
    ring(inset + cord, TWILL, rim_under + thicker_under)
    x, y, r = bird[0] * width, bird[1] * (height - rim_under), bird[2]  # in the patch itself, not in its rim
    draw.ellipse((x - r, y - r, x + r, y + r), fill=(*BIRD, 255))
    return cut


def colours(patch: Image.Image, colour, tolerance=40) -> np.ndarray:
    """Where the patch is about this colour."""
    rgba = np.asarray(patch.convert("RGBA")).astype(int)
    return (np.abs(rgba[..., :3] - np.array(colour)).max(-1) < tolerance) & (rgba[..., 3] > 128)


def alpha(patch: Image.Image) -> np.ndarray:
    return np.asarray(patch.convert("RGBA"))[..., 3]


# --- The outline ---------------------------------------------------------------------------------------------------


def test_the_outline_is_the_rounded_rectangle_the_app_draws():
    """`PatchEdition`'s `.wideRectangle`: 1.42 wide to 1 tall, `Path(roundedRect:cornerRadius:)` with a tenth of its height."""
    assert CONTINENTAL.size(SIZE) == (720, 507)
    outline = np.asarray(CONTINENTAL.outline(SIZE))
    assert outline.shape == (507, 720) and outline[253, 360] == 255
    assert outline[0, 360] == 255 and outline[253, 0] == 255 and outline[506, 360] == 255 and outline[253, 719] == 255, "the sides reach the picture's edge"
    assert outline[0, 0] == 0 and outline[506, 719] == 0, "the corners are cut away"
    # On a corner's diagonal the circle of radius 50.7 about (50.7, 50.7) passes 14.85 px in from the corner.
    assert outline[12, 12] == 0 and outline[17, 17] == 255
    assert np.array_equal(outline, outline[::-1]) and np.array_equal(outline, outline[:, ::-1])
    # Drawn another way, many times the size, it is the same shape to within the smoothing of its edge.
    big = Image.new("L", (720 * 8, 507 * 8), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, 720 * 8 - 1, 507 * 8 - 1), 50.7 * 8, fill=255)
    drawn = np.asarray(big.resize((720, 507), Image.Resampling.BOX)).astype(int)
    assert np.abs(drawn - outline.astype(int)).max() <= 40 and (np.abs(drawn - outline.astype(int)) > 8).mean() < 0.001


def test_the_committed_continental_edition_is_exact_in_the_apps_shape_with_a_border_of_its_own():
    edition = PatchPrompts.load().editions["north-america"]
    assert edition.exact is not None and (edition.exact.aspect, edition.exact.corner) == (1.42, 0.1)
    border = edition.exact.strip()
    assert border.height >= edition.exact.cord, "the strip is as deep as the border laid from it"
    assert all(spec.exact is None for pack, spec in PatchPrompts.load().editions.items() if pack != "north-america"), "the eight regional editions are as they were"
    swift = (REPO / "BirdJournal" / "BirdJournal" / "Patch" / "PatchEdition.swift").read_text()
    assert "case .wideRectangle: 1.42" in swift and "case .wideRectangle:\n            // A tenth of its height" in swift and "min(rect.width, rect.height) * 0.1)" in swift


# --- Fitting a painting to it -----------------------------------------------------------------------------------------

PAINTINGS = {
    "as asked": painted(),
    "too tall": painted(720, 538, radius=70, cord=18),
    "too wide": painted(720, 417, radius=40, cord=14),
    "a thin wavy cord and a rim of card": painted(720, 471, radius=55, cord=13, rim=6),
    "a second, silver cord": painted(720, 490, radius=50, cord=20, second_cord=14),
    # The crow of round 2 (the maintainer: "it has an extra border on the top and bottom"): a wide painting, trimmed at
    # its sides, whose cord has a sheen along it and whose shadow left a deep rim of card under it.
    "a wide painting whose cord has a sheen along it": painted(720, 476, radius=50, cord=27, highlight=True),
    "a tall painting whose cord has a sheen along it": painted(720, 536, radius=64, cord=27, highlight=True),
    "a deep rim of card under one side": painted(720, 500, radius=50, cord=25, rim_under=36),
    "a wide painting with a sheen and a rim": painted(720, 480, radius=50, cord=27, highlight=True, rim_under=36),
    "a cord deeper along one side": painted(720, 500, radius=50, cord=22, thicker_under=7),
}


@pytest.mark.parametrize("name", PAINTINGS)
def test_every_fitted_patch_has_the_outline_to_the_pixel(name):
    fitted = fit(PAINTINGS[name], CONTINENTAL, SIZE, strip())
    assert fitted.size == (720, 507)
    assert np.array_equal(alpha(fitted), np.asarray(CONTINENTAL.outline(SIZE))), "aspect, corners and edge: the drawn outline, not the painting's"


def test_every_fitted_patch_has_the_same_border_pixel_for_pixel():
    depth, _, _ = CONTINENTAL.geometry(SIZE)
    border = (depth >= 0) & (depth <= CONTINENTAL.cord)
    fitted = [np.asarray(fit(painting, CONTINENTAL, SIZE, strip()))[..., :3] for painting in PAINTINGS.values()]
    for other in fitted[1:]:
        assert np.array_equal(other[border], fitted[0][border]), "one cord, one depth, one stitch"
    ring = fitted[0][border].astype(int)
    assert (ring[:, 0] > ring[:, 1]).all() and (ring[:, 1] > ring[:, 2] + 30).all(), "and it is the edition's gold thread all the way round"


@pytest.mark.parametrize("name", PAINTINGS)
def test_nothing_of_the_paintings_own_border_is_left_inside_the_new_one(name):
    """The crow's uneven cord and the woodpecker's silver one: a painting's own border ends under the edition's or outside it."""
    fitted = fit(PAINTINGS[name], CONTINENTAL, SIZE, strip())
    depth, _, _ = CONTINENTAL.geometry(SIZE)
    picture = depth > CONTINENTAL.cord + CONTINENTAL.feather
    for colour, what in ((GOLD, "gold cord"), (HIGHLIGHT, "the cord's sheen"), (SILVER, "silver cord"), (CARD, "card")):
        assert not (colours(fitted, colour, 25) & picture).any(), f"{what} inside the border"
    assert colours(fitted, TWILL, 25)[picture].mean() > 0.7, "the picture is the painting's cloth"


@pytest.mark.parametrize("name", PAINTINGS)
def test_the_bird_is_scaled_and_never_stretched(name):
    bird = colours(fit(PAINTINGS[name], CONTINENTAL, SIZE, strip()), BIRD)
    width, height = bird.any(0).sum(), bird.any(1).sum()
    assert width > 100 and abs(width / height - 1) < 0.02, f"a round bird stays round: {width} x {height}"
    rows, columns = np.flatnonzero(bird.any(1)), np.flatnonzero(bird.any(0))
    assert abs((columns[0] + columns[-1]) / 2 - 360) < 6 and abs((rows[0] + rows[-1]) / 2 - 253) < 6, "and stays in the middle"


def test_a_painting_of_another_shape_loses_cloth_at_two_sides_and_none_of_a_bird_in_its_middle():
    wide = fit(PAINTINGS["too wide"], CONTINENTAL, SIZE, strip())
    asked = fit(PAINTINGS["as asked"], CONTINENTAL, SIZE, strip())
    wide_bird, asked_bird = colours(wide, BIRD).any(0).sum(), colours(asked, BIRD).any(0).sum()
    assert wide_bird > asked_bird * 1.1, "scaled up until its height fills the shape, so its ends are what go"


def test_a_border_strip_is_a_length_of_a_patchs_cord_that_meets_itself():
    cut = painted(cord=24)
    # A cord with a grain along it, so the join would show.
    pixels = np.asarray(cut).copy()
    pixels[:24, :, 0] = (150 + 60 * np.sin(np.arange(720) / 9))[None, :].astype(np.uint8)
    taken = np.asarray(border_strip(Image.fromarray(pixels, "RGBA"), depth=24, length=200)).astype(int)
    assert taken.shape == (24, 200, 3)
    assert (np.abs(taken[..., 1] - GOLD[1]) < 12).all(), "all of it cord"
    steps = np.abs(np.diff(np.concatenate([taken[10, :, 0], taken[10, :1, 0]])))
    assert steps[-1] <= steps[:-1].max() + 2, "laid end to end, the join is no sharper than the grain"


# --- In the patch step -----------------------------------------------------------------------------------------------


def test_every_continental_patch_the_step_paints_has_the_exact_outline_whatever_the_model_made(tmp_path, comfy, gold_cord):  # noqa: F811
    # The model fits a badge to its picture: one comes out as asked, one taller.
    comfy.patch_boxes = [(0.70, 0.66)] + [(0.65, 0.66)] * 3
    painter = continental_artist(tmp_path, comfy)
    patches = painter.paint([FINCH, RAVEN])

    exact = painter.spec.exact
    outline = np.asarray(exact.outline(SIZE))
    for species_id in (FINCH, RAVEN):
        cut = Image.open(patches[species_id].file)
        assert cut.size == (720, 507) and np.array_equal(alpha(cut), outline), species_id
    depth, _, _ = exact.geometry(SIZE)
    border = (depth >= 0) & (depth <= exact.cord)
    finch, raven = (np.asarray(Image.open(patches[s].file))[..., :3] for s in (FINCH, RAVEN))
    assert np.array_equal(finch[border], raven[border])
    lock = PatchLock.load(tmp_path / "patch.lock.json").species
    assert lock[FINCH]["exact"] == exact.tag == lock[RAVEN]["exact"]
    assert lock[RAVEN]["aspect"] == pytest.approx(0.65 * 1152 / (0.66 * 864), abs=0.02), "the lock still says how it was painted"
    assert lock[FINCH]["measure"]["iou"] > 0.6, "the bird inside it is still found and measured"
    # The lock says what the fit did to each painting: how much larger its picture is drawn, and how much of the
    # picture's width and height went to make the shape. The taller painting lost height, the other next to nothing.
    assert lock[FINCH]["fit"]["lost"] == pytest.approx([0, 0], abs=0.03) and 0.9 < lock[FINCH]["fit"]["scale"] < 1.2
    assert lock[RAVEN]["fit"]["lost"][0] < 0.02 and 0.06 < lock[RAVEN]["fit"]["lost"][1] < 0.12


def test_a_painting_the_fit_had_to_cut_much_of_is_marked_on_the_sheet(tmp_path, comfy, gold_cord):  # noqa: F811
    comfy.patch_boxes = [(0.70, 0.66)] + [(0.65, 0.66)] * 3  # the second bird's three tries all come out too tall
    painter = continental_artist(tmp_path, comfy)
    patches = painter.paint([FINCH, RAVEN])
    painter.sheets([FINCH, RAVEN], patches, tmp_path / "sheets")
    listed = {row["species"]: row["flags"] for row in json.loads((tmp_path / "sheets" / "sheets.json").read_text())}
    assert listed == {FINCH: [], RAVEN: ["CUT TO FIT"]}


def test_every_continental_bird_is_asked_to_keep_clear_of_the_border(tmp_path, comfy):  # noqa: F811
    """The fit takes cloth from two sides of a painting that is not the shape, so the bird must not be at the edge."""
    continental_artist(tmp_path, comfy).paint([FINCH])
    assert "plain twill between it and the border on every side" in comfy.paintings[-1].prompt
    artist(tmp_path / "citrus", comfy).paint([FINCH])
    assert "border on every side" not in comfy.paintings[-1].prompt, "the eight regional editions' prompts are as they were"


def test_the_eight_regional_editions_are_cut_as_they_were(tmp_path, comfy):  # noqa: F811
    patches = artist(tmp_path, comfy).paint([FINCH])
    cut = Image.open(patches[FINCH].file)
    assert "exact" not in PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    solid = alpha(cut) > 128
    assert abs(solid.any(0).sum() / solid.any(1).sum() - 1) < 0.05, "Los Angeles' round patch, as the model made it"


def test_a_patch_reviewed_before_the_exact_shape_is_fitted_from_its_own_painting_and_keeps_its_review(tmp_path, comfy, gold_cord):  # noqa: F811
    """The five the maintainer approved were cut before the shape was exact: they are fitted from the paintings in the
    cache, with no model, and stay approved; the lock says what each was."""
    comfy.patch_boxes = [(0.62, 0.66)]
    before = continental_artist(tmp_path, comfy)
    before.spec = type(before.spec)(**{**before.spec.__dict__, "exact": None})
    old = before.paint([FINCH])[FINCH]
    old_alpha = alpha(Image.open(old.file)) > 128
    assert not 1.40 < old_alpha.any(0).sum() / old_alpha.any(1).sum() < 1.44, "as painted: not the shape"
    review(PatchLock.load(tmp_path / "patch.lock.json"), approve=[FINCH])
    old_entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    jobs = len(comfy.jobs)

    painter = continental_artist(tmp_path, comfy)
    patch = painter.paint([FINCH])[FINCH]

    assert len(comfy.jobs) == jobs, "nothing is painted, isolated or measured again"
    assert patch.review == "approved" and np.array_equal(alpha(Image.open(patch.file)), np.asarray(painter.spec.exact.outline(SIZE)))
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert entry["review"] == "approved" and entry["seed"] == old_entry["seed"] and entry["exact"] == painter.spec.exact.tag
    assert entry["fitted_from"] == old_entry["sha256"] != entry["sha256"]
    assert patch.file.with_name(f"{entry['sha256']}-raw.png").exists(), "the painting it was cut from stays beside it"
    # A second run finds it fitted.
    again = continental_artist(tmp_path, comfy).paint([FINCH])[FINCH]
    assert again.file == patch.file and len(comfy.jobs) == jobs


def test_an_exact_patch_goes_into_the_pack_with_its_outline(tmp_path):
    from packbuilder.patch_art import layers, trim_rim

    fitted = fit(PAINTINGS["too tall"], CONTINENTAL, SIZE, strip())
    made = layers(trim_rim(fitted))
    assert made.colour.size == (720, 507) and np.array_equal(alpha(made.colour), np.asarray(CONTINENTAL.outline(SIZE))), "the pack's trim finds no rim to take"
    # Its sides lie along the picture's own edge: the cord the app raises and stitches last runs all the way round.
    cord, order = np.asarray(made.cord), np.asarray(made.order)
    for row, column in ((6, 360), (500, 360), (253, 6), (253, 713), (20, 20)):
        assert cord[row, column] > 200 and order[row, column] >= made.bounds[-2] - 2, (row, column)
    assert cord[253, 360] == 0 and cord[60, 360] == 0, "and nowhere else"


def test_in_a_pack_every_exact_patch_still_has_one_outline(tmp_path):
    """The pack's AVIF is lossy, alpha too, so a shipped patch's edge is the outline to within that loss; but the alpha
    is coded apart from the colour, so two patches' outlines are still each other's to the pixel."""
    from packbuilder.patch_art import Patch
    from packbuilder.writer import write_pack
    from tests.test_writer import definition, result_for

    pack = definition()
    results = [result_for(pack.species[0], [1, 2, 3], tmp_path), result_for(pack.species[1], [4, 5, 6], tmp_path)]
    patches = {}
    for result, name in zip(results, ("too tall", "too wide")):
        file = tmp_path / f"{result.entry.id}.png"
        fit(PAINTINGS[name], CONTINENTAL, SIZE, strip()).save(file)
        patches[result.entry.id] = Patch(result.entry.id, "approved", file, (result.photos[0].candidate.photo_id,))
    write_pack(pack, results, tmp_path / "out", built_at="2026-11-26T00:00:00Z", patches=patches, patch_versions="test")

    shipped = [alpha(Image.open(tmp_path / "out" / "patch" / f"{result.entry.id}.avif")).astype(int) for result in results]
    assert shipped[0].shape == (507, 720) and np.array_equal(shipped[0], shipped[1])
    drawn = np.asarray(CONTINENTAL.outline(SIZE)).astype(int)
    assert np.abs(shipped[0] - drawn).max() < 48 and ((shipped[0] > 128) != (drawn > 128)).mean() < 0.0002


def test_the_bird_inside_an_exact_patch_is_found_without_its_border():
    from packbuilder.patch_art import interior

    inner = interior(fit(PAINTINGS["as asked"], CONTINENTAL, SIZE, strip()))
    assert inner.size == (720 - 2 * 40, 507 - 2 * 40), "the picture inside the cord, on every side"
    assert not colours(inner, GOLD, 60).any() and colours(inner, BIRD).any()


# --- A bird cropped in on ---------------------------------------------------------------------------------------------


def test_a_patch_can_be_painted_from_part_of_its_reference_bird(tmp_path, comfy):  # noqa: F811
    """The hawk (the maintainer: "Since our frame is wider maybe we need to crop in on the bird"): an upright bird is
    small in a wide badge, so its patch is painted from the bird's upper part, `art.patch.crop` in `overrides.json`."""
    import io

    from packbuilder.patch_art import PatchPin

    whole = artist(tmp_path, comfy)
    whole.paint([FINCH])
    sent_whole = Image.open(io.BytesIO(comfy.paintings[-1].images[0]))
    assert PatchPin.from_art({"patch": {"crop": [0, 0, 1, 0.6]}}).crop == (0, 0, 1, 0.6)

    cropped = artist(tmp_path / "cropped", comfy)
    cropped.pins = {FINCH: PatchPin(crop=(0.0, 0.0, 1.0, 0.6))}
    cropped.paint([FINCH])
    sent = Image.open(io.BytesIO(comfy.paintings[-1].images[0])).convert("RGB")

    def bird_box(image):
        ink = ~np.all(np.asarray(image.convert("RGB")).astype(int) > 235, axis=-1)
        rows, columns = np.flatnonzero(ink.any(1)), np.flatnonzero(ink.any(0))
        return columns[-1] - columns[0] + 1, rows[-1] - rows[0] + 1

    (whole_width, whole_height), (width, height) = bird_box(sent_whole), bird_box(sent)
    assert height / width == pytest.approx(0.6 * whole_height / whole_width, rel=0.08), "the upper six tenths of the bird"
    assert sent.size == sent_whole.size and max(width / sent.width, height / sent.height) > 0.85, "and it fills the picture the model is given"
    entry = PatchLock.load(tmp_path / "cropped" / "patch.lock.json").species[FINCH]
    assert entry["crop"] == [0.0, 0.0, 1.0, 0.6]


def test_a_crop_wider_than_the_bird_gives_it_white_room_round_it():
    """Round 3 and 4 of #217 (the maintainer: nothing may touch the border): the model keeps the reference bird's scale,
    so words asking for a small bird left a warbler's tail under the border. A crop past the bird's own box (fractions
    below 0 or above 1) leaves the bird smaller in the picture the model is given, on white, never on black."""
    from packbuilder.patch_art import cropped_in

    bird = Image.new("RGB", (400, 300), "white")
    bird.paste((30, 60, 90), (20, 100, 380, 200))  # a long dark bird that reaches the picture's sides
    padded = cropped_in(bird, (-0.5, -0.5, 1.5, 1.5))
    pixels = np.asarray(padded).astype(int)
    ink = ~np.all(pixels > 235, axis=-1)
    columns = np.flatnonzero(ink.any(0))
    assert padded.size == bird.size
    assert (columns[-1] - columns[0] + 1) / padded.width == pytest.approx(0.88 / 2, abs=0.02), "half the width it filled"
    assert not np.all(pixels[~ink] < 20, axis=-1).any(), "the room round it is white, not the black past the photo's edge"
    assert np.all(pixels[0, 0] > 235) and np.all(pixels[-1, -1] > 235)


def test_a_bird_can_be_painted_on_a_canvas_of_its_own(tmp_path, comfy):  # noqa: F811
    """A long bird on water pulls the badge wide (the Mallard, 1.63 to 1.74 over six seeds): on a narrower card there is
    no room for a wide badge. `art.patch.canvas` in `overrides.json`; the lock says what it was painted on."""
    from packbuilder.patch_art import PatchPin

    assert PatchPin.from_art({"patch": {"canvas": [1008, 864]}}).canvas == (1008, 864)
    painter = continental_artist(tmp_path, comfy)
    painter.pins = {FINCH: PatchPin(canvas=(1008, 864))}
    painter.paint([FINCH, RAVEN])

    sizes = {(job.node("canvas")["inputs"]["width"], job.node("canvas")["inputs"]["height"]) for job in comfy.paintings}
    assert sizes == {(1008, 864), (1152, 864)}, "the pinned bird on its own canvas, the other on the edition's"
    lock = PatchLock.load(tmp_path / "patch.lock.json").species
    assert lock[FINCH]["canvas"] == [1008, 864] and "canvas" not in lock[RAVEN]
    assert lock[FINCH]["edition"] == lock[RAVEN]["edition"], "the edition is as it was, so nothing reviewed is painted again"


def test_ground_or_a_trunk_of_nearly_the_cords_colour_is_picture_and_not_border():
    """The second crow stood on sunlit gravel with dry grass, the woodpecker's trunk runs down one side: warm browns and
    tans beside a gold cord. Taken for border, they made the fit throw away a sixth of the picture."""
    from packbuilder.patch_shape import fit_to, own_border

    ground, trunk, grass = (172, 146, 96), (139, 105, 60), (196, 160, 84)
    painting = painted()
    draw = ImageDraw.Draw(painting)
    draw.rectangle((20, 400, 699, 486), fill=(*ground, 255))
    draw.rectangle((20, 20, 140, 486), fill=(*trunk, 255))
    for x in range(160, 690, 24):
        draw.line((x, 486, x + 6, 440), fill=(*grass, 255), width=4)
    top, right, bottom, left = own_border(painting, strip(), 56)
    assert max(top, right, bottom, left) <= 24 and min(top, right, bottom, left) >= 18, "the cord, 20 px deep, on every side"
    fitted = fit_to(painting, CONTINENTAL, SIZE, strip())
    assert fitted.lost == pytest.approx((0, 0), abs=0.03) and fitted.scale < 1.08
    assert colours(fitted.image, ground, 12).any(1).sum() > 60 and colours(fitted.image, trunk, 12).any(0).sum() > 90, "the ground and the trunk are still there"


# --- The crow of round 2 -----------------------------------------------------------------------------------------------

CROW = Path(__file__).parent / "fixtures" / "continental-crow-as-painted.png"
"""The second round's crow as it was cut from its painting (seed 1902652919), at half size. Its own cord, 31 px deep
with a sheen along it, sat on a 36 px rim of card at the bottom; the fit of the day measured 11 px of border at the
top, could not reach the cord at the bottom, and left both showing inside the drawn border."""


def golden_rows(patch: Image.Image, rows: range, columns=slice(200, 520)) -> list[int]:
    """The rows among these that are a line of gold thread from side to side: a cord, where a picture has a ray or two."""
    rgb = np.asarray(patch.convert("RGB")).astype(int)
    gold = (rgb[..., 0] > 140) & (rgb[..., 0] - rgb[..., 2] > 70) & (rgb[..., 1] > 90)
    return [row for row in rows if gold[row, columns].mean() > 0.5]


def test_the_crows_own_cord_is_gone_from_inside_the_drawn_border_top_and_bottom():
    """The maintainer on round 2's crow: "patch is not the same. it has an extra border on the top and bottom"."""
    from packbuilder.patch_shape import fit_to

    exact = PatchPrompts.load().editions["north-america"].exact
    with Image.open(CROW) as opened:
        painting = opened.convert("RGBA").resize((720, 480), Image.Resampling.LANCZOS)
    assert golden_rows(painting, range(6, 30)) and golden_rows(painting, range(440, 470)), "the painting has its own cord, top and bottom"

    fitted = fit_to(painting, exact, SIZE)

    inside = exact.cord + exact.feather + 1
    assert golden_rows(fitted.image, range(inside, inside + 40)) == [], "no line of cord under the top border"
    assert golden_rows(fitted.image, range(507 - inside - 40, 507 - inside)) == [], "nor above the bottom one"
    sideways = np.asarray(fitted.image.convert("RGB").rotate(90, expand=True))
    assert golden_rows(Image.fromarray(sideways), range(inside, inside + 40), slice(150, 357)) == [], "nor inside the left and right ones"
    assert np.array_equal(alpha(fitted.image), np.asarray(exact.outline(SIZE)))
    assert fitted.cord_inside == ()
    # Without its rim this painting is 1.62 wide, not the 1.51 its cut measured, and its cord was hiding the difference:
    # the shape takes a seventh of its picture's width. The fit says so, and the sheet marks it.
    assert 0.1 < fitted.lost[0] < 0.18 and fitted.lost[1] == 0


def test_the_fit_says_so_when_a_cord_is_still_showing_inside_the_border():
    from packbuilder.patch_shape import cord_inside

    clean = fit(PAINTINGS["as asked"], CONTINENTAL, SIZE, strip())
    assert cord_inside(clean, CONTINENTAL, strip()) == ()
    # A band of the cord's thread just under the top border, as the crow's had.
    spoiled = np.asarray(clean).copy()
    spoiled[34:44, 120:600, :3] = GOLD
    assert cord_inside(Image.fromarray(spoiled, "RGBA"), CONTINENTAL, strip()) == ("top",)
    # Ground of the cord's colour that goes on up into the picture is ground.
    ground = np.asarray(clean).copy()
    ground[400:480, 30:690, :3] = GOLD
    assert cord_inside(Image.fromarray(ground, "RGBA"), CONTINENTAL, strip()) == ()


def test_a_painting_the_exact_shape_would_cut_much_of_is_painted_again_with_the_next_seed(tmp_path, comfy, gold_cord):  # noqa: F811
    """A painting can be inside the painter's range as its cut measures (a rim of card under it counts as patch) and
    still lose a twelfth of itself to the shape: what the fit would take is what decides, as a peeled corner does."""
    comfy.patch_boxes = [(0.65, 0.66), (0.70, 0.66)]
    painter = continental_artist(tmp_path, comfy)
    painter.paint([FINCH])
    seeds = [job.seed for job in comfy.paintings]
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert len(seeds) == 2 and entry["seed"] == seeds[1] and entry["attempts"] == 2
    assert max(entry["fit"]["lost"]) < 0.03 and painter.flags(entry) == []


def test_a_painting_whose_bird_touches_the_border_is_painted_again_with_the_next_seed(tmp_path, comfy, gold_cord):  # noqa: F811
    """The maintainer's test for every patch (#217, rounds 3 and 4): no bill, head, tail or wingtip touches the border.
    The fit scales a painting up to its outline, so a bird the model drew from its own cord to its own cord ends under
    the drawn border; the painter tries the next seed, as for a cord left showing, and the lock says the bird is clear."""
    comfy.patch_boxes = [(0.70, 0.66, 1.0), (0.70, 0.66, 0.5)]
    painter = continental_artist(tmp_path, comfy)
    painter.paint([FINCH])
    seeds = [job.seed for job in comfy.paintings]
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert len(seeds) == 2 and entry["seed"] == seeds[1] and entry["attempts"] == 2
    assert entry["bird_clear"] is True and "BIRD AT BORDER" not in painter.flags(entry)


def test_a_bird_still_at_the_border_after_every_seed_is_marked_on_the_sheet(tmp_path, comfy, gold_cord):  # noqa: F811
    comfy.patch_boxes = [(0.70, 0.66, 1.0)] * 3
    painter = continental_artist(tmp_path, comfy)
    painter.paint([FINCH])
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert len(comfy.paintings) == 3, "three seeds tried"
    assert entry["bird_clear"] is False and "BIRD AT BORDER" in painter.flags(entry)


def test_a_bird_can_be_given_more_seeds_to_come_out_clear_of_the_border(tmp_path, comfy, gold_cord):  # noqa: F811
    """`art.patch.attempts` (#217, round 6b): a bird whose painting keeps touching the border gets more seeds than the
    painter's three, and the first clear one is kept."""
    from packbuilder.patch_art import PatchPin

    assert PatchPin.from_art({"patch": {"attempts": 6}}).attempts == 6
    comfy.patch_boxes = [(0.70, 0.66, 1.0)] * 4 + [(0.70, 0.66, 0.5)]
    painter = continental_artist(tmp_path, comfy)
    painter.pins = {FINCH: PatchPin(attempts=6)}
    painter.paint([FINCH])
    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert len(comfy.paintings) == 5 and entry["attempts"] == 5 and entry["bird_clear"] is True


def older_fit(lock_path: Path, species_id: str, sha256: str | None = None) -> dict:
    """Rewrites a lock entry as an earlier version of the fit left it (and, given one, with another file)."""
    lock = PatchLock.load(lock_path)
    entry = lock.species[species_id]
    entry["exact"] = entry["exact"].replace(f"fit@{__import__('packbuilder.patch_shape', fromlist=['FIT']).FIT}-", "fit@2-").replace("-own84-", "-own56-")
    if sha256:
        entry["sha256"] = sha256
    lock.write()
    return entry


def test_an_approved_patch_keeps_its_pixels_under_a_new_fit_when_no_cord_shows_in_it(tmp_path, comfy, gold_cord):  # noqa: F811
    """The maintainer approved pixels. A corrected fit looks at an approved patch and, finding its outline the edition's
    and no painted cord inside its border, leaves it as it is; only the lock's note of the fit moves on."""
    comfy.patch_boxes = [(0.70, 0.66)]
    painter = continental_artist(tmp_path, comfy)
    patch = painter.paint([FINCH])[FINCH]
    review(PatchLock.load(tmp_path / "patch.lock.json"), approve=[FINCH])
    before = older_fit(tmp_path / "patch.lock.json", FINCH)
    pixels, jobs = patch.file.read_bytes(), len(comfy.jobs)

    again = continental_artist(tmp_path, comfy)
    kept = again.paint([FINCH])[FINCH]

    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert kept.file == patch.file and kept.file.read_bytes() == pixels and len(comfy.jobs) == jobs
    assert entry["review"] == "approved" and entry["sha256"] == before["sha256"] and "fitted_from" not in entry
    assert entry["exact"] == again.spec.exact.tag != before["exact"], "looked at under the fit of the day"


def test_an_approved_patch_with_a_cord_showing_is_fitted_again_and_the_lock_keeps_what_it_was(tmp_path, comfy, gold_cord):  # noqa: F811
    import hashlib

    comfy.patch_boxes = [(0.70, 0.66)]
    painter = continental_artist(tmp_path, comfy)
    patch = painter.paint([FINCH])[FINCH]
    review(PatchLock.load(tmp_path / "patch.lock.json"), approve=[FINCH])
    # As the second crow was: its own cord in a band under the top border.
    spoiled = np.asarray(Image.open(patch.file)).copy()
    spoiled[30:42, 100:620, :3] = GOLD
    import io
    data = io.BytesIO()
    Image.fromarray(spoiled, "RGBA").save(data, "PNG")
    digest = hashlib.sha256(data.getvalue()).hexdigest()
    patch.file.with_name(f"{digest}.png").write_bytes(data.getvalue())
    patch.file.with_name(f"{digest}-raw.png").write_bytes(patch.file.with_name(patch.file.name.replace(".png", "-raw.png")).read_bytes())
    older_fit(tmp_path / "patch.lock.json", FINCH, digest)
    jobs = len(comfy.jobs)

    again = continental_artist(tmp_path, comfy)
    fitted = again.paint([FINCH])[FINCH]

    from packbuilder.patch_shape import cord_inside

    entry = PatchLock.load(tmp_path / "patch.lock.json").species[FINCH]
    assert len(comfy.jobs) == jobs and entry["review"] == "approved", "from its own painting, with no model, so its review stands"
    assert entry["sha256"] != digest and entry["fitted_from"] == digest, "its pixels changed, and the lock says from what"
    assert cord_inside(Image.open(fitted.file), again.spec.exact) == ()


def test_a_painting_with_rounder_corners_leaves_none_of_its_cord_in_the_drawn_corners():
    """The hawk of round 2: its painting's corners were rounder than the shape's, and a crescent of its own cord showed
    inside each drawn corner. The fit looks at the corners too, and draws the picture larger until they are clear."""
    from packbuilder.patch_shape import cord_inside, fit_to

    depth, _, _ = CONTINENTAL.geometry(SIZE)
    picture = depth > CONTINENTAL.cord + CONTINENTAL.feather
    # With and without the rim of card its shadow leaves under it, which moves the corners the fit reckons from.
    for rounder in (painted(720, 520, radius=120, cord=26, highlight=True), painted(720, 540, radius=120, cord=26, highlight=True, rim_under=30)):
        fitted = fit_to(rounder, CONTINENTAL, SIZE, strip())
        for colour, what in ((GOLD, "gold cord"), (HIGHLIGHT, "the cord's sheen"), (CARD, "card")):
            assert not (colours(fitted.image, colour, 25) & picture).any(), f"{what} inside the border"
        assert fitted.cord_inside == () and np.array_equal(alpha(fitted.image), np.asarray(CONTINENTAL.outline(SIZE)))
        assert colours(fitted.image, TWILL, 25)[picture].mean() > 0.7, "its corners are the painting's cloth, not a smear of its edge"
    # A corner alone is seen, as a side is.
    spoiled = np.asarray(fit(PAINTINGS["as asked"], CONTINENTAL, SIZE, strip())).copy()
    ys, xs = np.mgrid[0:507, 0:720]
    crescent = (np.hypot(xs - 62, ys - 62) < 34) & (np.hypot(xs - 62, ys - 62) > 22) & (xs < 62) & (ys < 62)
    spoiled[crescent, :3] = GOLD
    assert cord_inside(Image.fromarray(spoiled, "RGBA"), CONTINENTAL, strip()) == ("top-left",)


GROUND_CROW = Path(__file__).parent / "fixtures" / "continental-crow-on-gold-ground.png"
"""The crow painted again after round 2 (seed 2550892741, on the Mallard's 960 x 864 card), as cut from its painting,
at half size: 1.42 wide, standing on a band of ochre ground with grey pebbles that runs into both bottom corners."""


def test_ground_of_the_cords_colour_in_a_corner_is_not_a_crescent_of_cord():
    """A band of ground along the bottom, of the cord's colour with pebbles in it, fills both bottom corners of the
    drawn shape: it is picture, and the fit draws the picture no larger for it."""
    from packbuilder.patch_shape import cord_inside

    clean = fit(PAINTINGS["as asked"], CONTINENTAL, SIZE, strip())
    ground = np.asarray(clean).copy()
    # Its top a little under where the corners' arcs begin, as the repainted crow's was; half of it thread of the cord's
    # colour, the rest pebbles and twill between the stitches.
    speckle = np.random.default_rng(215).random((507 - 462, 720)) < 0.55
    ground[462:507, :, :3] = np.where(speckle[..., None], np.array(GOLD), np.array((150, 150, 155)))
    assert cord_inside(Image.fromarray(ground, "RGBA"), CONTINENTAL, strip()) == ()


def test_a_painting_on_gold_ground_already_the_shapes_proportions_loses_almost_nothing_to_the_fit():
    from packbuilder.patch_shape import CUT_TO_FIT, fit_to

    exact = PatchPrompts.load().editions["north-america"].exact
    with Image.open(GROUND_CROW) as opened:
        painting = opened.convert("RGBA").resize((720, 511), Image.Resampling.LANCZOS)

    fitted = fit_to(painting, exact, SIZE)

    assert fitted.cord_inside == ()
    # Its ground in the corners once drew it larger step by step, to 0.068 of its width and its bill under the border.
    assert max(fitted.lost) < CUT_TO_FIT, f"the fit took {fitted.lost} of a painting of the shape's own proportions"
