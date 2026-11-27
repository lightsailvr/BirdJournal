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
CONTINENTAL = ExactShape(aspect=1.42, corner=0.1, border="unused", cord=24, feather=5, own_border=56)


def strip(length=120, depth=24) -> Image.Image:
    """An edition's border: gold thread whose shade runs along it and across it, so a misplaced border shows."""
    across = np.linspace(1.0, 0.6, depth)[:, None]
    along = (0.9 + 0.1 * np.sin(np.arange(length) * 2 * np.pi / 12))[None, :]
    return Image.fromarray(np.clip(np.array(GOLD)[None, None, :] * (across * along)[..., None], 0, 255).astype(np.uint8), "RGB")


def painted(width=720, height=507, radius=60, cord=20, second_cord=0, rim=0, bird=(0.5, 0.5, 90)) -> Image.Image:
    """A cut patch as `cut_from_card` leaves a painting: a rounded rectangle of its own proportions and corners, a gold
    cord of its own depth (inside a second, silver cord and a rim of card when given), twill, and a round red bird at
    `bird`'s place (as parts of the patch) and radius."""
    cut = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(cut)
    inset = 0
    for depth, colour in ((rim, CARD), (second_cord, SILVER), (cord, GOLD), (0, TWILL)):
        draw.rounded_rectangle((inset, inset, width - 1 - inset, height - 1 - inset), max(radius - inset, 1), fill=(*colour, 255))
        inset += depth
    x, y, r = bird[0] * width, bird[1] * height, bird[2]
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
    for colour, what in ((GOLD, "gold cord"), (SILVER, "silver cord"), (CARD, "card")):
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


@pytest.fixture
def gold_cord(monkeypatch):
    """The stub paints its patches in Los Angeles' olive cord and tan twill; the Continental edition's are gold and
    lavender-grey, and the gold is how the fit knows a painting's own border from its picture."""
    import tests.comfy_stub as stub

    monkeypatch.setattr(stub, "PATCH_CORD", GOLD)
    monkeypatch.setattr(stub, "PATCH_TWILL", TWILL)


def test_every_continental_patch_the_step_paints_has_the_exact_outline_whatever_the_model_made(tmp_path, comfy, gold_cord):  # noqa: F811
    # The model fits a badge to its picture: one comes out as asked, one taller.
    comfy.patch_boxes = [(0.70, 0.66), (0.65, 0.66)]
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
    comfy.patch_boxes = [(0.70, 0.66), (0.65, 0.66)]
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
