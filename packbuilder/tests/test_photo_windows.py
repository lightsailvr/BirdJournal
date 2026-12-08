"""Widening a bird's photo window (issue #216, the maintainer on 2026-11-28: "If a suitable photo is not in may/june,
then widen the search"). North America asks for May to July first; a bird that window can't give three suitable photos
is asked about April to August, then any month, and the build records which window its picks came from."""

import json
from pathlib import Path

import pytest

from packbuilder.candidates import MetadataSource
from packbuilder import metadata_api, pipeline
from packbuilder.definition import PackDefinition
from packbuilder.detector import Detection
from packbuilder.geometry import Box
from packbuilder.selection import Overrides
from tests.conftest import make_candidate
from tests.test_continental_pack import written
from tests.test_metadata_api import OBSERVATION
from tests.test_pipeline import BIG, ENTRY, FakeDetector, chosen_ids, options, photos  # noqa: F401

PACKS = Path(__file__).resolve().parents[1] / "packs"


# --- The source: one query a window, each for the months the windows before it did not ask ---------------------------

class ByMonths:
    """Answers an observations request with the photo ids listed for its `month` parameter (None: no months asked)."""

    def __init__(self, answers: dict):
        self.answers, self.params = answers, []

    def get(self, url, params, headers, timeout):
        self.params.append(params)
        ids = self.answers.get(params.get("month"), [])

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                results = [{**OBSERVATION, "id": photo_id, "photos": [{**OBSERVATION["photos"][1], "id": photo_id}]} for photo_id in ids]
                return {"results": results, "total_results": len(results), "page": params["page"]}

        return Response()


def source(tmp_path, monkeypatch, fake, **fields):
    monkeypatch.setattr(metadata_api, "session", lambda: fake)
    return metadata_api.APIMetadata((1, 6712), tmp_path, created_before="2026-11-26", pause_seconds=0, **fields)


def test_a_source_with_windows_names_them_and_asks_each_for_the_months_not_yet_asked(tmp_path, monkeypatch):
    fake = ByMonths({"5,6,7": [10, 11], "4,8": [20], "1,2,3,9,10,11,12": [30, 31]})
    windowed = source(tmp_path, monkeypatch, fake, months=(5, 6, 7), wider_months=((4, 5, 6, 7, 8),))
    assert windowed.window_labels == ("May to July", "April to August", "any month")
    assert [c.photo_id for c in windowed.candidates_for(12727)] == [10, 11], "the first window alone, however few it gives"
    assert len(fake.params) == 1, "a wider window is asked only for a bird that needs it"
    assert [c.photo_id for c in windowed.candidates_in_window(12727, 1)] == [20]
    assert [c.photo_id for c in windowed.candidates_in_window(12727, 2)] == [30, 31]
    assert [p.get("month") for p in fake.params] == ["5,6,7", "4,8", "1,2,3,9,10,11,12"]
    windowed.candidates_in_window(12727, 1)
    assert len(fake.params) == 3, "each window's answer is cached"


def test_a_source_with_months_and_no_wider_window_widens_straight_to_any_month(tmp_path, monkeypatch):
    fake = ByMonths({"5,6,7": [10], "1,2,3,4,8,9,10,11,12": [30]})
    windowed = source(tmp_path, monkeypatch, fake, months=(5, 6, 7))
    assert windowed.window_labels == ("May to July", "any month")
    assert [c.photo_id for c in windowed.candidates_in_window(12727, 1)] == [30]


def test_a_source_without_months_has_no_windows(tmp_path, monkeypatch):
    plain = source(tmp_path, monkeypatch, ByMonths({None: [1]}))
    assert plain.window_labels == ()
    assert [c.photo_id for c in plain.candidates_for(12727)] == [1]


# --- The build: a bird is widened when its window can't give three suitable photos -----------------------------------

JUVENILE = ((1, 8),)
EDGE = Box(0.0, 0.2, 0.6, 0.8)


class Windowed(MetadataSource):
    """A source with windows: `windows[0]` is what `candidates_for` gives, the rest what each wider window adds."""

    window_labels = ("May to July", "April to August", "any month")

    def __init__(self, *windows):
        self.windows, self.asked = windows, []

    def candidates_for(self, taxon_id):
        return list(self.windows[0])

    def candidates_in_window(self, taxon_id, index):
        self.asked.append(index)
        return list(self.windows[index]) if index < len(self.windows) else []


class CutsSome(FakeDetector):
    """Finds the bird run into the frame's left edge in the photos named (the fetcher encodes the id in the width)."""

    def __init__(self, cut=()):
        super().__init__()
        self.cut = {400 + photo_id for photo_id in cut}

    def detect(self, image):
        return [Detection(box=EDGE, score=0.9)] if image.size[0] in self.cut else super().detect(image)


def bird(photo_id, **fields):
    return make_candidate(photo_id=photo_id, observation_id=photo_id * 10, **fields)


def build(tmp_path, photos, source, overrides=Overrides(), detector=None, dark=()):
    """Builds ENTRY with three photos kept; the photos in `dark` score best (the lens score likes a dark background)."""
    for window in getattr(source, "windows", [getattr(source, "candidates", [])]):
        for candidate in window:
            photos.specs[candidate.photo_id] = {"background": 20 if candidate.photo_id in dark else 90}
    return pipeline.build_species(ENTRY, overrides, source, detector or FakeDetector(), options(tmp_path, photos, max_photos=3))


def test_a_bird_with_three_suitable_photos_in_the_first_window_is_asked_about_no_other(tmp_path, photos):
    source = Windowed([bird(1), bird(2), bird(3), bird(4, annotations=JUVENILE)], [bird(5)])
    result = build(tmp_path, photos, source, dark=[4])
    assert set(chosen_ids(result)) == {1, 2, 3}, "the young bird scores best and is passed over while three others are suitable"
    assert result.photo_window == "May to July" and not result.unsuitable
    assert source.asked == []


def test_a_bird_short_of_suitable_photos_is_widened_to_the_next_window(tmp_path, photos):
    """Unsuitable: annotated juvenile, identified below the species (a domestic form is its own taxon), run into the frame."""
    source = Windowed([bird(1), bird(2, annotations=JUVENILE), bird(3, taxon_id=236935), bird(4)], [bird(5), bird(6)], [bird(7)])
    result = build(tmp_path, photos, source, detector=CutsSome(cut=[4]), dark=[2, 3, 4])
    assert set(chosen_ids(result)) == {1, 5, 6}
    assert result.photo_window == "April to August" and not result.unsuitable
    assert source.asked == [1], "any month isn't asked once April to August gives enough"


def test_a_bird_no_window_gives_three_suitable_photos_of_keeps_the_best_of_the_rest_and_says_so(tmp_path, photos):
    source = Windowed([bird(1), bird(2, annotations=JUVENILE), bird(3, annotations=JUVENILE)], [], [bird(7)])
    result = build(tmp_path, photos, source, dark=[3])
    assert chosen_ids(result) == [1, 7, 3] or chosen_ids(result) == [7, 1, 3], "the suitable ones first, then the best of the others"
    assert result.photo_window == "any month"
    assert result.unsuitable == {3: ["annotated juvenile"]}
    assert source.asked == [1, 2]


def test_a_bird_whose_three_photos_are_pinned_is_not_widened(tmp_path, photos):
    source = Windowed([bird(1), bird(2, annotations=JUVENILE), bird(3, taxon_id=236935), bird(4)], [bird(5)])
    result = build(tmp_path, photos, source, overrides=Overrides(include=[2, 3, 4]), detector=CutsSome(cut=[4]))
    assert chosen_ids(result) == [2, 3, 4], "a pin is the maintainer's choice, whatever the builder would say of it"
    assert result.photo_window == "pinned" and not result.unsuitable
    assert source.asked == []


def test_excluding_a_pick_widens_the_bird_by_the_same_rule(tmp_path, photos):
    """How a reviewer answers a pick the signals can't see (a photo of reeds, a dull bird): exclude it."""
    source = Windowed([bird(1), bird(2), bird(3)], [bird(5)])
    result = build(tmp_path, photos, source, overrides=Overrides(exclude=[3]))
    assert set(chosen_ids(result)) == {1, 2, 5}
    assert result.photo_window == "April to August"


def test_a_source_without_windows_picks_as_it_always_did(tmp_path, photos):
    """The regional packs: the best scores, whatever the observations say, and no window to record."""
    from tests.test_pipeline import FakeMetadata

    source = FakeMetadata([bird(1), bird(2), bird(3), bird(4, annotations=JUVENILE)])
    result = build(tmp_path, photos, source, dark=[4])
    assert chosen_ids(result)[0] == 4
    assert result.photo_window is None and not result.unsuitable


# --- The definition names the wider window, and the build's report and the sheets say which window a bird's came from --

def test_a_definition_names_the_wider_windows_after_its_months(tmp_path):
    definition = PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7], photo_months_wider=[[4, 5, 6, 7, 8]]))
    assert definition.photo_months_wider == ((4, 5, 6, 7, 8),)
    assert PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7])).photo_months_wider == ()
    with pytest.raises(ValueError, match="photo_months_wider"):
        PackDefinition.load(written(tmp_path, photo_months_wider=[[4, 5, 6, 7, 8]]))  # wider than what?
    with pytest.raises(ValueError, match="photo_months_wider"):
        PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7], photo_months_wider=[[0, 5]]))


def test_north_america_widens_may_to_july_to_april_to_august_then_any_month_and_no_other_pack_has_windows(tmp_path):
    from packbuilder import cli

    for folder in sorted(PACKS.iterdir()):
        definition = PackDefinition.load(folder / "pack.json")
        labels = cli.api_metadata(definition, tmp_path, {}).window_labels
        assert labels == (("May to July", "April to August", "any month") if folder.name == "north-america" else ()), folder.name


def test_the_report_says_which_window_each_birds_photos_came_from(tmp_path, photos):
    from tests.test_continental_pack import continental

    source = Windowed([bird(1), bird(2, annotations=JUVENILE), bird(3, annotations=JUVENILE)], [bird(5)], [])
    for photo_id in (1, 2, 3, 5):
        photos.specs[photo_id] = {"background": 60}
    pipeline.build_pack(continental([ENTRY]), tmp_path / "overrides.json", source, FakeDetector(), options(tmp_path, photos))
    species = json.loads((tmp_path / "out" / "report.json").read_text())["species"]["sayornis-nigricans"]
    assert species["photo_window"] == "April to August"
    assert species["chosen"][:2] == [1, 5] or species["chosen"][:2] == [5, 1]
    assert list(species["unsuitable"].values()) == [["annotated juvenile"]], "the third photo is a young bird: nothing wider had another"


def test_a_pack_without_windows_reports_none(tmp_path, photos):
    from tests.test_continental_pack import continental
    from tests.test_pipeline import FakeMetadata

    photos.specs[1] = {"background": 60}
    pipeline.build_pack(continental([ENTRY]), tmp_path / "overrides.json", FakeMetadata([bird(1)]), FakeDetector(), options(tmp_path, photos))
    species = json.loads((tmp_path / "out" / "report.json").read_text())["species"]["sayornis-nigricans"]
    assert "photo_window" not in species and "unsuitable" not in species
