"""Candidates from the iNaturalist API (api.inaturalist.org/v1), the default source.

The API describes the same observations, photos and observers as the Open Data dump and serves open-licensed
photos from the Open Data bucket, at a fraction of the download. Responses are cached on disk so a rebuild is
reproducible and offline. The API asks for about one request per second.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import urlparse

from packbuilder.http import session

from packbuilder.candidates import MetadataSource, PhotoCandidate
from packbuilder.licenses import PHOTO_LICENSES, inat_codes

API = "https://api.inaturalist.org/v1/observations"
USER_AGENT = "BirdJournal packbuilder (https://github.com/lightsailvr/BirdJournal)"
PER_PAGE = 200
ANY_MONTH = "any month"
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def months_label(months: tuple[int, ...]) -> str:
    """"May to July" for a run of months, "May, July" for months apart."""
    months = tuple(sorted(set(months)))
    if len(months) > 1 and months[-1] - months[0] == len(months) - 1:
        return f"{MONTHS[months[0] - 1]} to {MONTHS[months[-1] - 1]}"
    return ", ".join(MONTHS[month - 1] for month in months)


class APIMetadata(MetadataSource):
    def __init__(
        self, place_ids: tuple[int, ...], cache_dir: Path, created_before: str | None = None, licenses: frozenset[str] = PHOTO_LICENSES,
        per_species: int = 200, pause_seconds: float = 1.0, wider: dict[int, tuple[int, ...]] | None = None,
        months: tuple[int, ...] = (), any_month: dict[int, frozenset[int]] | None = None, wider_months: tuple[tuple[int, ...], ...] = (),
        observations: dict[int, tuple[int, ...]] | None = None,
    ):
        """`created_before` (YYYY-MM-DD) pins the newest-first query to observations created up to that date, so a
        rebuild from a clean checkout sees the same candidates as the committed pack (barring deletions). Several
        `place_ids` are one query over their union. Only observations with a photo under one of `licenses` are asked
        for, so the newest `per_species` photos reach as far back as those licenses need. `wider` gives, by taxon id,
        further places a species borrows photos from (`wider_places` in `overrides.json`, #58: a species the region
        has no usable open-licensed photo of): its candidates are the region's first, then the wider places' newest.

        `months` (1 to 12, `photo_months` in `pack.json`, #216) makes the candidates the newest observations made in
        those months of any year: the newest uploads of a late-autumn build are winter birds, and a guide wants the
        breeding adult. The source then has windows (`window_labels`): those months, each of `wider_months`
        (`photo_months_wider`: April to August), then any month. `candidates_for` gives the first window's, and the
        build asks for a wider window's (`candidates_in_window`) only for a bird the windows before it can't give
        enough suitable photos of. `any_month` gives, by taxon id, the photos the overrides pin: a species one of whose
        pins the first window lacks gets the newest of any month after the first window's as well, since a pin may be
        a photo of another season (the tracer's ten, #215); one whose pins the months all gave (a review's "use D",
        #216) keeps the months' candidates, so the build fills its other slots by the windows' rule.

        `observations` gives, by taxon id, the observations of pins older than the newest photos any month reaches
        (`include_observations` in `overrides.json`, #217: another pack's approved photo): a species whose pins the
        queries above still lack is asked for those observations by id, under the same places, licenses, grade and
        date, so a pin gets in only where the pack's own query would take it."""
        self.place_ids = tuple(place_ids)
        self.months = tuple(int(month) for month in months)
        self.wider_months = tuple(tuple(int(month) for month in window) for window in wider_months) if self.months else ()
        self.any_month = {int(taxon_id): frozenset(int(photo_id) for photo_id in pins) for taxon_id, pins in (any_month or {}).items()}
        self.observations = {int(taxon_id): tuple(int(o) for o in ids) for taxon_id, ids in (observations or {}).items()}
        self.wider = {int(taxon_id): tuple(int(p) for p in places) for taxon_id, places in (wider or {}).items()}
        self.created_before = created_before
        self.license_codes = inat_codes(licenses)
        self.cache_dir = Path(cache_dir) / "api"
        self.per_species = per_species
        self.pause_seconds = pause_seconds
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @property
    def window_labels(self) -> tuple[str, ...]:
        """The windows a bird's photos may come from, the first choice first; none for a source without months."""
        if not self.months:
            return ()
        return (months_label(self.months), *(months_label(window) for window in self.wider_months), ANY_MONTH)

    def candidates_for(self, taxon_id: int) -> list[PhotoCandidate]:
        candidates = self._candidates_in_places(taxon_id, self.place_ids, self.months)
        if self.months and not self.any_month.get(taxon_id, frozenset()) <= {candidate.photo_id for candidate in candidates}:
            seen = {candidate.photo_id for candidate in candidates}
            candidates += [candidate for candidate in self._candidates_in_places(taxon_id, self.place_ids) if candidate.photo_id not in seen]
        if (ids := self.observations.get(taxon_id)) and not self.any_month.get(taxon_id, frozenset()) <= {candidate.photo_id for candidate in candidates}:
            seen = {candidate.photo_id for candidate in candidates}
            candidates += [candidate for observation in self._page(taxon_id, 1, self.place_ids, observations=ids) for candidate in _candidates_in(observation) if candidate.photo_id not in seen]
        if places := self.wider.get(taxon_id):
            seen = {candidate.photo_id for candidate in candidates}
            candidates += [candidate for candidate in self._candidates_in_places(taxon_id, places) if candidate.photo_id not in seen]
        return candidates

    def candidates_in_window(self, taxon_id: int, index: int) -> list[PhotoCandidate]:
        """What window `index` of `window_labels` (1 or later) adds to the windows before it: the newest observations
        made in the months it has and they lack, so no window's answer repeats another's."""
        windows = (self.months, *self.wider_months, tuple(range(1, 13)))
        asked = {month for window in windows[:index] for month in window}
        months = tuple(month for month in sorted(set(windows[index])) if month not in asked)
        return self._candidates_in_places(taxon_id, self.place_ids, months) if months else []

    def _candidates_in_places(self, taxon_id: int, place_ids: tuple[int, ...], months: tuple[int, ...] = ()) -> list[PhotoCandidate]:
        candidates: list[PhotoCandidate] = []
        page = 1
        while len(candidates) < self.per_species:
            results = self._page(taxon_id, page, place_ids, months)
            if not results:
                break
            for observation in results:
                candidates.extend(_candidates_in(observation))
            if len(results) < PER_PAGE:
                break
            page += 1
        return candidates

    def _page(self, taxon_id: int, page: int, place_ids: tuple[int, ...], months: tuple[int, ...] = (), observations: tuple[int, ...] = ()) -> list[dict]:
        pin = f"-before-{self.created_before}" if self.created_before else ""
        # The license set is in the name: another set is another query. So are the months, and a query without them
        # keeps the name it always had.
        licenses = "-".join(self.license_codes)
        season = f"-months-{"-".join(map(str, months))}" if months else ""
        season += f"-observations-{"-".join(map(str, sorted(observations)))}" if observations else ""
        cache_file = self.cache_dir / f"taxon-{taxon_id}-place-{"-".join(map(str, place_ids))}{pin}{season}-licenses-{licenses}-page-{page}.json"
        if cache_file.exists():
            return json.loads(cache_file.read_text())["results"]
        params = {
            "taxon_id": taxon_id,
            "place_id": ",".join(map(str, place_ids)),
            "quality_grade": "research",
            "photo_license": ",".join(self.license_codes),
            "photos": "true",
            # Newest first: the most-faved observations are the oddities (leucistic birds, rare plumages), which
            # make misleading reference cards.
            "order_by": "created_at",
            "order": "desc",
            "per_page": PER_PAGE,
            "page": page,
        }
        if self.created_before:
            params["created_d2"] = self.created_before
        if months:
            params["month"] = ",".join(map(str, months))
        if observations:
            params["id"] = ",".join(map(str, sorted(observations)))
        response = session().get(API, params=params, headers={"User-Agent": USER_AGENT}, timeout=60)
        response.raise_for_status()
        payload = response.json()
        cache_file.write_text(json.dumps(payload))
        time.sleep(self.pause_seconds)
        return payload["results"]


def _candidates_in(observation: dict) -> list[PhotoCandidate]:
    """The photo candidates one API observation describes (its taxon may be a subspecies; the pipeline queried by
    the species' taxon id, so the observation's taxon is recorded as given)."""
    user = observation.get("user") or {}
    taxon = observation.get("taxon") or {}
    out = []
    for position, photo in enumerate(observation.get("photos") or []):
        extension = _extension(photo.get("url"))
        dims = photo.get("original_dimensions") or {}
        out.append(
            PhotoCandidate(
                photo_id=int(photo["id"]),
                extension=extension,
                license=photo.get("license_code"),
                observer_name=user.get("name"),
                observer_login=user.get("login"),
                observation_id=observation.get("id"),
                observation_uuid=observation.get("uuid"),
                taxon_id=int(taxon["id"]) if taxon.get("id") is not None else -1,
                quality_grade=observation.get("quality_grade"),
                width=dims.get("width"),
                height=dims.get("height"),
                position=position,
                annotations=tuple(
                    (int(a["controlled_attribute_id"]), int(a["controlled_value_id"]))
                    for a in observation.get("annotations") or []
                    if a.get("controlled_attribute_id") is not None and a.get("controlled_value_id") is not None
                ),
            )
        )
    return out


def _extension(url: str | None) -> str:
    """The file extension of an Open Data photo URL such as .../photos/123/square.jpeg?1700000000."""
    path = urlparse(url or "").path
    name = path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1] if "." in name else "jpg"
