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


def test_a_source_with_months_gives_those_months_photos_first_then_the_newest_of_any_month(tmp_path, monkeypatch):
    fake = ByMonth(in_season=[10, 11], any_time=[20, 10, 21])
    candidates = source(tmp_path, monkeypatch, fake, months=(5, 6, 7)).candidates_for(12727)
    assert [c.photo_id for c in candidates] == [10, 11, 20, 21], "the season's first, then the rest, none twice"
    assert [p.get("month") for p in fake.params] == ["5,6,7", None]
    assert all(p["quality_grade"] == "research" and p["created_d2"] == "2026-11-26" and p["place_id"] == "1,6712" for p in fake.params)


def test_a_species_with_enough_photos_in_the_months_is_asked_about_nothing_else(tmp_path, monkeypatch):
    fake = ByMonth(in_season=[10, 11, 12], any_time=[20])
    candidates = source(tmp_path, monkeypatch, fake, months=(5, 6, 7), per_species=3).candidates_for(12727)
    assert [c.photo_id for c in candidates] == [10, 11, 12]
    assert len(fake.params) == 1


def test_the_months_are_part_of_the_cache_so_a_source_without_them_asks_again(tmp_path, monkeypatch):
    fake = ByMonth(in_season=[10], any_time=[20])
    source(tmp_path, monkeypatch, fake, months=(5, 6, 7)).candidates_for(12727)
    source(tmp_path, monkeypatch, fake, months=(5, 6, 7)).candidates_for(12727)
    assert len(fake.params) == 2, "the season's page and the any-month page, each cached"
    assert [c.photo_id for c in source(tmp_path, monkeypatch, fake).candidates_for(12727)] == [20], "no months: the newest, as every pack had it"
    assert len(fake.params) == 2, "and that page was already in the cache, under the name it always had"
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
    assert [p.get("month") for p in fake.params] == ["5,6,7", None, None]


def test_a_bird_whose_photos_are_pinned_keeps_the_candidates_of_any_month(tmp_path, monkeypatch):
    """The tracer's ten birds were pinned from November's newest photos (#215) before the pack asked for months: a
    bird with photos in `include` is asked about any month too, however many the months give, so its pins are still
    among its candidates."""
    from packbuilder import cli

    fake = ByMonth(in_season=list(range(100, 300)), any_time=[20, 21])
    monkeypatch.setattr(metadata_api, "session", lambda: fake)
    monkeypatch.setattr(metadata_api.time, "sleep", lambda seconds: None)
    definition = PackDefinition.load(written(tmp_path, photo_months=[5, 6, 7], inat_created_before="2026-11-26"))
    pinned = cli.api_metadata(definition, tmp_path, {"Sayornis nigricans": {"include": [21]}}).candidates_for(17013)
    assert [c.photo_id for c in pinned][-2:] == [20, 21] and len(pinned) == 202, "the months' photos first, then any month's"
    unpinned = cli.api_metadata(definition, tmp_path, {"Sayornis nigricans": {"exclude": [100]}}).candidates_for(17013)
    assert len(unpinned) == 200, "a bird with no pin and enough photos in the months asks for nothing else"
