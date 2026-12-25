"""The photo review's sheets (issue #216, of spec #206): each bird's chosen photos beside the next best of its pool, by
the pack's numbers, so 300 birds' automatic picks can be judged by a birder and the wrong ones replaced by number."""

import json

from packbuilder.candidates import MetadataSource
from packbuilder import cli
from packbuilder.geometry import Box
from packbuilder.hero_photos import pick_sheets
from packbuilder.writer import write_pack
from tests.conftest import make_candidate
from tests.test_hero_photos import HUMMINGBIRD, PHOEBE, FixedDetector, cached_large
from tests.test_writer import definition, result_for

JUVENILE, FEMALE = (1, 8), (9, 10)


class ByTaxon(MetadataSource):
    def __init__(self, found):
        self.found = found

    def candidates_for(self, taxon_id):
        return self.found.get(taxon_id, [])


def candidate(photo_id, taxon_id=17013, **fields):
    return make_candidate(photo_id=photo_id, observation_id=photo_id * 10, taxon_id=taxon_id, license="CC0", width=2048, height=1536, **fields)


def built(tmp_path, phoebe=(1, 2, 3), hummingbird=(4, 5, 6)):
    pack = definition()
    write_pack(pack, [result_for(pack.species[0], list(phoebe), tmp_path), result_for(pack.species[1], list(hummingbird), tmp_path)], tmp_path / "out", built_at="2026-11-26T00:00:00Z")
    return pack, tmp_path / "out"


def sheets_of(tmp_path, monkeypatch, pack, out, found, detector=None, **options):
    monkeypatch.setattr("packbuilder.hero_photos.score_crop", lambda image, box: type("S", (), {"sharpness": 0.9})())
    made, listing = pick_sheets(pack, {}, out, ByTaxon(found), detector or FixedDetector(), tmp_path / "cache", tmp_path / "sheets", **options)
    return made, json.loads(listing.read_text())


def test_each_bird_has_its_picks_then_the_next_of_its_pool_under_the_packs_number(tmp_path, monkeypatch):
    pack, out = built(tmp_path)
    for photo_id in (1, 7, 8):
        cached_large(tmp_path, photo_id)
    made, listing = sheets_of(tmp_path, monkeypatch, pack, out, {17013: [candidate(i) for i in (1, 2, 3, 7, 8, 9)]})
    assert [path.name for path in made] == ["sheet-01.jpg"] and made[0].exists()
    assert [(row["number"], row["id"], row["species"], row["picks"]) for row in listing] == [(1, PHOEBE, "Black Phoebe", [1, 2, 3]), (2, HUMMINGBIRD, "Anna's Hummingbird", [4, 5, 6])]
    assert sorted(listing[0]["next"]) == [7, 8], "the pool's best that aren't picks already; 9 isn't in the cache, and a review downloads nothing"
    assert listing[1]["next"] == []
    assert {row["sheet"] for row in listing} == {"sheet-01.jpg"}


def test_a_bird_short_of_photos_is_on_the_sheet_and_flagged(tmp_path, monkeypatch):
    pack, out = built(tmp_path, phoebe=(), hummingbird=(4, 5))
    _, listing = sheets_of(tmp_path, monkeypatch, pack, out, {})
    assert [(row["number"], row["picks"], row["flags"]) for row in listing] == [(1, [], ["no photo"]), (2, [4, 5], ["2 photos"])]


def test_what_the_observation_says_and_what_the_detector_sees_are_flagged_by_pick(tmp_path, monkeypatch):
    pack, out = built(tmp_path)
    found = {17013: [candidate(1, annotations=(JUVENILE,)), candidate(2, taxon_id=236935), candidate(3, annotations=(FEMALE,))]}
    _, listing = sheets_of(tmp_path, monkeypatch, pack, out, found, detector=FixedDetector(Box(0.0, 0.2, 0.5, 0.8)))
    assert listing[0]["flags"] == ["pick 1: annotated juvenile", "pick 1: frame: left", "pick 2: identified below the species (taxon 236935)", "pick 2: frame: left", "pick 3: annotated female", "pick 3: frame: left"]


def test_a_sheet_holds_so_many_birds_and_a_part_of_the_pack_keeps_its_numbers(tmp_path, monkeypatch):
    pack, out = built(tmp_path)
    made, listing = sheets_of(tmp_path, monkeypatch, pack, out, {}, per_sheet=1)
    assert [path.name for path in made] == ["sheet-01.jpg", "sheet-02.jpg"]
    assert [row["sheet"] for row in listing] == ["sheet-01.jpg", "sheet-02.jpg"]
    made, listing = sheets_of(tmp_path, monkeypatch, pack.only([HUMMINGBIRD]), out, {}, per_sheet=1)
    assert [(row["number"], row["sheet"]) for row in listing] == [(2, "sheet-01.jpg")]
    assert not (tmp_path / "sheets" / "sheet-02.jpg").exists(), "an older run's sheets go"


def test_the_command_draws_them_from_a_built_pack(tmp_path, monkeypatch, capsys):
    from tests.test_silhouettes import definition_folder

    pack, out = built(tmp_path)
    folder = definition_folder(tmp_path)
    monkeypatch.setattr(cli, "BirdDetector", lambda model: FixedDetector())
    monkeypatch.setattr(cli, "ensure_model", lambda cache: None)
    monkeypatch.setattr(cli, "api_metadata", lambda *args, **kwargs: ByTaxon({}))
    assert cli.main(["photo-sheets", str(folder), "--pack", str(out), "--cache", str(tmp_path / "cache"), "--sheets", str(tmp_path / "sheets")]) == 0
    assert (tmp_path / "sheets" / "sheet-01.jpg").exists() and (tmp_path / "sheets" / "sheets.json").exists()
    assert "0 of 2 birds flagged" in capsys.readouterr().err


def test_a_widened_bird_says_its_window_and_shows_the_pool_it_was_picked_from(tmp_path, monkeypatch):
    """#216: a bird May to July couldn't give three suitable photos of is picked from a wider window, and the sheet's next
    photos come from that window too."""
    class Windowed(ByTaxon):
        window_labels = ("May to July", "April to August", "any month")

        def candidates_in_window(self, taxon_id, index):
            return [candidate(7), candidate(8)] if (taxon_id, index) == (17013, 1) else [candidate(9)] if taxon_id == 17013 else []

    pack, out = built(tmp_path)
    report = json.loads((out / "report.json").read_text())
    report["species"][PHOEBE]["photo_window"] = "April to August"
    report["species"][HUMMINGBIRD]["photo_window"] = "May to July"
    (out / "report.json").write_text(json.dumps(report))
    for photo_id in (7, 8, 9):
        cached_large(tmp_path, photo_id)
    monkeypatch.setattr("packbuilder.hero_photos.score_crop", lambda image, box: type("S", (), {"sharpness": 0.9})())
    _, listing = pick_sheets(pack, {}, out, Windowed({17013: [candidate(1), candidate(2), candidate(3)]}), FixedDetector(), tmp_path / "cache", tmp_path / "sheets")
    rows = json.loads(listing.read_text())
    assert [row["window"] for row in rows] == ["April to August", "May to July"]
    assert sorted(rows[0]["next"]) == [7, 8], "April to August's photos, and not any month's, which the bird never needed"
    assert rows[0]["flags"] == ["widened to April to August"]


def test_a_pack_built_without_windows_has_none_on_its_sheets(tmp_path, monkeypatch):
    pack, out = built(tmp_path)
    _, listing = sheets_of(tmp_path, monkeypatch, pack, out, {})
    assert all("window" not in row for row in listing)
