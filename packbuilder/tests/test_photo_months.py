"""A pack can ask for its photos from the months its birds look their best (issue #216, of spec #206): the newest
uploads of late November are winter birds, so the North America definition asks for May to July first."""

import json
from pathlib import Path

from packbuilder import metadata_api
from packbuilder.definition import PackDefinition

from tests.test_metadata_api import OBSERVATION

PACKS = Path(__file__).resolve().parents[1] / "packs"


class ByMonth:
    """Answers an observations request for some months with `in_season` photo ids and any other with `any_time`, one
    observation a photo, and records the queries."""

    def __init__(self, in_season: list[int], any_time: list[int]):
        self.in_season, self.any_time = in_season, any_time
        self.params = []

    def get(self, url, params, headers, timeout):
        self.params.append(params)
        ids = self.in_season if "month" in params else self.any_time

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


def test_a_source_with_months_gives_those_months_newest_photos_and_no_others(tmp_path, monkeypatch):
    """However few they are: a bird short of suitable photos is widened by the build (tests/test_photo_windows.py)."""
    fake = ByMonth(in_season=[10, 11], any_time=[20, 10, 21])
    candidates = source(tmp_path, monkeypatch, fake, months=(5, 6, 7)).candidates_for(12727)
    assert [c.photo_id for c in candidates] == [10, 11]
    assert [p.get("month") for p in fake.params] == ["5,6,7"]
    assert all(p["quality_grade"] == "research" and p["created_d2"] == "2026-11-26" and p["place_id"] == "1,6712" for p in fake.params)


def test_the_months_are_part_of_the_cache_so_a_source_without_them_asks_again(tmp_path, monkeypatch):
    fake = ByMonth(in_season=[10], any_time=[20])
    source(tmp_path, monkeypatch, fake, months=(5, 6, 7)).candidates_for(12727)
    source(tmp_path, monkeypatch, fake, months=(5, 6, 7)).candidates_for(12727)
    assert len(fake.params) == 1, "the months' page, cached"
    assert [c.photo_id for c in source(tmp_path, monkeypatch, fake).candidates_for(12727)] == [20], "no months: the newest, as every pack had it"
    assert len(fake.params) == 2 and "month" not in fake.params[-1]
    assert sorted(path.name for path in (tmp_path / "api").iterdir()) == [
        "taxon-12727-place-1-6712-before-2026-11-26-licenses-cc0-cc-by-cc-by-sa-page-1.json",
        "taxon-12727-place-1-6712-before-2026-11-26-months-5-6-7-licenses-cc0-cc-by-cc-by-sa-page-1.json",
    ], "a query without months keeps the cache name it always had"
    assert [c.photo_id for c in source(tmp_path, monkeypatch, fake, months=(4, 5, 6)).candidates_for(12727)][0] == 10
    assert fake.params[-1]["month"] == "4,5,6", "other months are another query"


# --- The definition says which months ---------------------------------------------------------------------------------

import pytest  # noqa: E402

from tests.test_continental_pack import written  # noqa: E402


def test_a_definition_names_the_months_its_photos_are_asked_for_first(tmp_path):
    assert PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7])).photo_months == (5, 6, 7)
    assert PackDefinition.load(written(tmp_path)).photo_months == (), "a pack that names none asks for the newest, as before"
    with pytest.raises(ValueError, match="photo_months"):
        PackDefinition.load(written(tmp_path, photo_months=[5, 13]))


def test_north_america_asks_for_may_to_july_and_the_regional_packs_for_no_months():
    """The maintainer's answer on the tracer review, 2026-11-26: "Prefer May to July photos, then I review." """
    for folder in sorted(PACKS.iterdir()):
        months = PackDefinition.load(folder / "pack.json").photo_months
        assert months == ((5, 6, 7) if folder.name == "north-america" else ()), folder.name


def test_the_build_and_the_hero_candidates_ask_the_definitions_months(tmp_path, monkeypatch):
    """Both commands read the same candidates, so a review sheet shows the pool the build picks from."""
    from packbuilder import cli

    fake = ByMonth(in_season=[10], any_time=[20])
    monkeypatch.setattr(metadata_api, "session", lambda: fake)
    monkeypatch.setattr(metadata_api.time, "sleep", lambda seconds: None)
    definition = PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7], inat_created_before="2026-11-26"))
    for metadata in (cli.api_metadata(definition, tmp_path, {}), cli.api_metadata(PackDefinition.load(written(tmp_path)), tmp_path, {})):
        metadata.candidates_for(17013)
    assert [p.get("month") for p in fake.params] == ["5,6,7", None]


def test_a_bird_whose_photos_are_pinned_keeps_the_candidates_of_any_month(tmp_path, monkeypatch):
    """The tracer's ten birds were pinned from November's newest photos (#215) before the pack asked for months: a
    bird with a photo in `include` that the months don't give is asked about any month too, however many the months
    give, so its pins are still among its candidates."""
    from packbuilder import cli

    fake = ByMonth(in_season=list(range(100, 300)), any_time=[20, 21])
    monkeypatch.setattr(metadata_api, "session", lambda: fake)
    monkeypatch.setattr(metadata_api.time, "sleep", lambda seconds: None)
    definition = PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7], inat_created_before="2026-11-26"))
    pinned = cli.api_metadata(definition, tmp_path, {"Sayornis nigricans": {"include": [21]}}).candidates_for(17013)
    assert [c.photo_id for c in pinned][-2:] == [20, 21] and len(pinned) == 202, "the months' photos first, then any month's"
    unpinned = cli.api_metadata(definition, tmp_path, {"Sayornis nigricans": {"exclude": [100]}}).candidates_for(17013)
    assert len(unpinned) == 200, "a bird with no pin and enough photos in the months asks for nothing else"


def test_a_bird_whose_pins_are_all_among_the_months_photos_asks_for_no_other_month(tmp_path, monkeypatch):
    """The photo review's answers (#216, round 1): "use D" pins a photo of the bird's own pool, which the months gave. Its
    candidates stay the months', so a slot left to the build ("find another") is filled by the May to July rule, and the
    pool, and so the photos two birds share, is the one the reviewer looked at."""
    from packbuilder import cli

    fake = ByMonth(in_season=list(range(100, 300)), any_time=[20, 21])
    monkeypatch.setattr(metadata_api, "session", lambda: fake)
    monkeypatch.setattr(metadata_api.time, "sleep", lambda seconds: None)
    definition = PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7], inat_created_before="2026-11-26"))
    pinned = cli.api_metadata(definition, tmp_path, {"Sayornis nigricans": {"include": [150, 101]}}).candidates_for(17013)
    assert len(pinned) == 200 and all("month" in p for p in fake.params), "no query without months"
    mixed = cli.api_metadata(definition, tmp_path, {"Sayornis nigricans": {"include": [150, 21]}}).candidates_for(17013)
    assert [c.photo_id for c in mixed][-2:] == [20, 21], "one pin from another season asks about any month, as for the tracer's ten"


class ByObservation(ByMonth):
    """As ByMonth, and answers a request for observations by id with those of `findable` the query asks for: the
    observations iNaturalist has under the query's place, license, grade and date."""

    def __init__(self, in_season: list[int], any_time: list[int], findable: dict[int, int]):
        super().__init__(in_season, any_time)
        self.findable = findable  # observation id: its photo id

    def get(self, url, params, headers, timeout):
        if "id" not in params:
            return super().get(url, params, headers, timeout)
        self.params.append(params)
        asked = [int(i) for i in params["id"].split(",")]
        found = [(observation, photo) for observation, photo in self.findable.items() if observation in asked]

        class Response:
            def raise_for_status(self):
                pass

            def json(self):
                results = [{**OBSERVATION, "id": observation, "photos": [{**OBSERVATION["photos"][1], "id": photo}]} for observation, photo in found]
                return {"results": results, "total_results": len(results), "page": params["page"]}

        return Response()


def test_a_pin_older_than_the_newest_photos_is_asked_for_by_its_observation(tmp_path, monkeypatch):
    """The photo review's round 2 (#217): the maintainer's "Add better photos. Even if they come from other previously
    approved patches." The Pacific Northwest's red Red Crossbill was uploaded in November 2024, far older than the
    newest 200 photos of any month that North America's query reaches. `include_observations` names the observation
    such a pin belongs to, and the build asks iNaturalist for it with the pack's own place, license, grade and date,
    so the pin is a candidate like any other and nothing is let in that the pack's query would refuse."""
    from packbuilder import cli

    fake = ByObservation(in_season=list(range(100, 300)), any_time=list(range(400, 600)), findable={250640545: 448305756})
    monkeypatch.setattr(metadata_api, "session", lambda: fake)
    monkeypatch.setattr(metadata_api.time, "sleep", lambda seconds: None)
    definition = PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7], inat_created_before="2026-11-26"))
    overrides = {"Sayornis nigricans": {"include": [448305756], "include_observations": [250640545]}}
    candidates = cli.api_metadata(definition, tmp_path, overrides).candidates_for(17013)
    assert [c.photo_id for c in candidates][-1] == 448305756 and len(candidates) == 401
    asked = fake.params[-1]
    assert asked["id"] == "250640545" and asked["taxon_id"] == 17013 and asked["place_id"] == "1"
    assert asked["quality_grade"] == "research" and asked["created_d2"] == "2026-11-26" and asked["photo_license"] == "cc0,cc-by,cc-by-sa"


def test_an_observation_is_asked_for_only_while_its_pin_is_missing_and_gives_only_what_the_query_allows(tmp_path, monkeypatch):
    """A pin the months or any month already gave asks for nothing more. An observation iNaturalist doesn't return
    under the pack's place, license, grade and date (a bird seen in Mexico) gives no candidate, so the pin stays out
    and the build says so ("override includes ..., not among the cleared candidates")."""
    from packbuilder import cli

    monkeypatch.setattr(metadata_api.time, "sleep", lambda seconds: None)
    definition = PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7], inat_created_before="2026-11-26"))
    reached = ByObservation(in_season=[100, 101], any_time=[400, 448305756], findable={250640545: 448305756})
    monkeypatch.setattr(metadata_api, "session", lambda: reached)
    overrides = {"Sayornis nigricans": {"include": [448305756], "include_observations": [250640545]}}
    assert [c.photo_id for c in cli.api_metadata(definition, tmp_path / "a", overrides).candidates_for(17013)] == [100, 101, 400, 448305756]
    assert all("id" not in p for p in reached.params), "any month reached the pin"
    outside = ByObservation(in_season=[100, 101], any_time=[400], findable={})
    monkeypatch.setattr(metadata_api, "session", lambda: outside)
    assert [c.photo_id for c in cli.api_metadata(definition, tmp_path / "b", overrides).candidates_for(17013)] == [100, 101, 400]
    assert outside.params[-1]["id"] == "250640545"
