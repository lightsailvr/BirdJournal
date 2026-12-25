"""An edition's defaults for whole groups of birds (#215, the maintainer's round 2 answers, for the full run of #217):
big birds standing upright are painted cropped in close, head to feet, as the Red-tailed Hawk was approved ("Yes, crop
in close"); long birds on water get the Mallard's taller badge, its card and its words ("Yes, for all long birds").
They are the edition's, in `art/patch-prompts.json`, so the 300 need no pin apiece."""

from pathlib import Path

from PIL import Image, ImageDraw

from packbuilder.patch_art import PatchPin, PatchPrompts
from tests.test_patch_art import comfy  # noqa: F401  (a fixture)

REPO = Path(__file__).resolve().parents[2]


def bird(width: int, height: int) -> Image.Image:
    """An isolated reference bird `width` by `height` on white."""
    image = Image.new("RGB", (1000, 1000), "white")
    ImageDraw.Draw(image).ellipse((500 - width // 2, 500 - height // 2, 500 + width // 2, 500 + height // 2), fill=(90, 70, 50))
    return image


UPRIGHT, LEVEL, SPREAD = bird(180, 430), bird(650, 530), bird(880, 300)
"""A perched hawk (0.42 wide to 1 tall), a robin (1.23) and a hawk soaring (2.9)."""


def given(species_id: str, reference: Image.Image = LEVEL, pin: PatchPin = PatchPin()):
    made, names = PatchPrompts.load().editions["north-america"].with_defaults(species_id, pin, reference)
    return made, names


def test_long_birds_on_water_get_the_mallards_card_and_taller_badge_whatever_their_pose():
    for species_id in ("anas-platyrhynchos", "aix-sponsa", "aythya-valisineria", "mergus-merganser", "lophodytes-cucullatus", "branta-canadensis",
                       "anser-caerulescens", "cygnus-olor", "podilymbus-podiceps", "aechmophorus-occidentalis", "gavia-immer", "nannopterum-auritum"):
        for reference in (LEVEL, UPRIGHT):  # "Yes, for all long birds", not only those that come out too wide
            made, names = given(species_id, reference)
            assert (made.canvas, names) == ((960, 864), ["long birds on water"]), species_id
            assert "four units wide to three units tall" in made.markings, species_id
    made, _ = given("gavia-immer", pin=PatchPin(setting="water", markings="The back is chequered black and white."))
    assert made.markings.startswith("The back is chequered black and white. ") and made.setting == "water"


def test_big_birds_standing_upright_are_cropped_in_close_head_to_feet():
    # Raptors perch with the tail hanging below the feet: head to feet is the top 72 % of the bird, as the hawk's was.
    for species_id in ("buteo-jamaicensis", "accipiter-striatus", "astur-cooperii", "circus-hudsonius", "haliaeetus-leucocephalus", "aquila-chrysaetos",
                       "pandion-haliaetus", "falco-sparverius", "cathartes-aura", "coragyps-atratus"):
        made, names = given(species_id, UPRIGHT)
        assert (made.crop, made.canvas, names) == ((0, 0, 1, 0.72), None, ["raptors, cropped in close"]), species_id
    # An owl's short tail ends about where its feet do.
    for species_id in ("bubo-virginianus", "strix-varia", "tyto-furcata", "megascops-asio", "asio-flammeus", "athene-cunicularia", "aegolius-acadicus"):
        made, names = given(species_id, UPRIGHT)
        assert (made.crop, names) == ((0, 0, 1, 0.9), ["owls, cropped in close"]), species_id
    # A heron's or a crane's feet are the lowest of it: head to feet is the whole bird, drawn as large as it fits.
    for species_id in ("ardea-herodias", "ardea-alba", "egretta-thula", "butorides-virescens", "nycticorax-nycticorax", "botaurus-lentiginosus", "antigone-canadensis"):
        made, names = given(species_id, UPRIGHT)
        assert (made.crop, names) == ((0, 0, 1, 1), ["herons, egrets and cranes, cropped in close"]), species_id


def test_a_big_bird_that_is_not_standing_upright_is_left_whole():
    """A hawk soaring or a heron hunched along a branch: head to feet is a vertical crop, for an upright bird in a wide badge."""
    for species_id in ("buteo-jamaicensis", "ardea-herodias", "bubo-virginianus"):
        for reference in (SPREAD, LEVEL):
            assert given(species_id, reference) == (PatchPin(), []), species_id


def test_a_birds_own_pin_stands_and_a_bird_can_do_without_the_defaults():
    assert given("anas-platyrhynchos", pin=PatchPin(canvas=(1008, 864))) == (PatchPin(canvas=(1008, 864)), [])
    assert given("buteo-jamaicensis", UPRIGHT, PatchPin(crop=(0, 0, 1, 0.5))) == (PatchPin(crop=(0, 0, 1, 0.5)), [])
    opted_out = PatchPin.from_art({"patch": {"defaults": False}})
    assert given("buteo-jamaicensis", UPRIGHT, opted_out) == (opted_out, []) and given("anas-platyrhynchos", pin=opted_out) == (opted_out, [])


def test_other_birds_are_left_as_they_are():
    for species_id in ("turdus-migratorius", "corvus-brachyrhynchos", "eudocimus-albus", "fulica-americana"):
        made, names = given(species_id, UPRIGHT)
        assert (made, names) == (PatchPin(), []), species_id


def test_every_genus_the_defaults_name_is_in_the_north_america_list_and_in_one_group():
    from packbuilder.definition import PackDefinition

    listed = {entry.scientific_name.split()[0] for entry in PackDefinition.load(REPO / "packbuilder" / "packs" / "north-america" / "pack.json").species}
    editions = PatchPrompts.load().editions
    named = [genus for default in editions["north-america"].defaults for genus in default.genera]
    assert named and set(named) <= listed, sorted(set(named) - listed)
    assert len(named) == len(set(named)), "a genus is in one group"
    assert all(spec.defaults == () for pack, spec in editions.items() if pack != "north-america"), "the regional editions are as they were"


def test_the_patch_step_paints_with_its_editions_defaults_and_the_lock_says_which(tmp_path, comfy, gold_cord):  # noqa: F811
    import io
    from dataclasses import replace

    import numpy as np

    from packbuilder.patch_art import PatchDefault, PatchLock
    from tests.test_patch_art import FINCH, RAVEN, continental_artist

    painter = continental_artist(tmp_path, comfy)
    # The stub's two birds stand upright (0.68 wide to 1 tall): the finch's genus is cropped in on, the raven's given a card.
    painter.spec = replace(painter.spec, defaults=(
        PatchDefault(name="cropped in", genera=("Haemorhous",), upright=1.25, crop=(0, 0, 1, 0.6)),
        PatchDefault(name="its own card", genera=("Corvus",), canvas=(1008, 864), words="The badge keeps its shape."),
    ))
    painter.pins = {RAVEN: PatchPin(markings="All black.")}
    painter.paint([FINCH, RAVEN])

    finch, raven = comfy.paintings[0], comfy.paintings[-1]
    sent = np.asarray(Image.open(io.BytesIO(finch.images[0])).convert("RGB")).astype(int)
    ink = ~np.all(sent > 235, axis=-1)
    assert ink.any(0).sum() > 0.8 * sent.shape[1], "the finch's upper part fills the picture the model is given"
    assert (raven.node("canvas")["inputs"]["width"], raven.node("canvas")["inputs"]["height"]) == (1008, 864)
    assert "All black. The badge keeps its shape." in raven.prompt and "The badge keeps its shape." not in finch.prompt
    lock = PatchLock.load(tmp_path / "patch.lock.json").species
    assert (lock[FINCH]["crop"], lock[FINCH]["defaults"]) == ([0, 0, 1, 0.6], ["cropped in"])
    assert (lock[RAVEN]["canvas"], lock[RAVEN]["defaults"], lock[RAVEN]["markings"]) == ([1008, 864], ["its own card"], "All black. The badge keeps its shape.")
