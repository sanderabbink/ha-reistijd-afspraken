"""Geplande hinder uit GIPOD: zones lezen en alleen tellen als de route er echt door rijdt."""

from __future__ import annotations

from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

from bronnen import gipod, meldingen

# Een straat van 300 m oost-west (± 15 m breed) bij lat 51.2.
_LAT, _LON0, _LON1 = 51.2, 4.40, 4.4043
_D = 0.00007  # ± 8 m naar noord en zuid


def _zone(gevolgen: str, ring: list[tuple[float, float]] | None = None, zid: str = "z1") -> dict:
    ring = ring or [(_LAT - _D, _LON0), (_LAT - _D, _LON1), (_LAT + _D, _LON1), (_LAT + _D, _LON0)]
    return {
        "type": "Feature",
        "geometry": {"type": "MultiPolygon", "coordinates": [[[[lon, lat] for lat, lon in [*ring, ring[0]]]]]},
        "properties": {
            "ZoneId": zid,
            "Consequences": gevolgen,
            "HindranceStart": "2026-12-01T06:00:00Z",
            "HindranceEnd": "2027-01-15T17:00:00Z",
        },
    }


def test_lezen():
    zones = gipod.lees(
        [
            {
                "features": [
                    _zone("Beperkte doorgang voor voetgangers;Geen doorgang voor gemotoriseerd verkeer", zid="a"),
                    _zone("Versmalde rijstroken;Afgesloten in 1 rijrichting", zid="b"),
                    _zone("Geen doorgang voor gemotoriseerd verkeer uitgezonderd plaatselijk verkeer", zid="c"),
                    _zone("Parkeerverbod;Geen doorgang voor fietsers", zid="d"),  # niet voor de auto
                    # Een hele wijk van 1 × 1 km: zegt niets over jouw straat.
                    _zone(
                        "Vermindering van rijstroken", [(51.2, 4.4), (51.2, 4.414), (51.209, 4.414), (51.209, 4.4)], "e"
                    ),
                    {"geometry": None, "properties": {"Consequences": "Versmalde rijstroken"}},
                ]
            }
        ]
    )
    assert [(z["id"], z["tekst"], z["niveau"]) for z in zones] == [
        ("gipod-a", "Afgesloten", 3),
        ("gipod-b", "Eén rijrichting afgesloten", 2),
        ("gipod-c", "Afgesloten, behalve plaatselijk verkeer", 3),
    ]
    z = zones[0]
    assert z["bron"] == "GIPOD" and z["werk"] and z["voorkeur"]
    assert z["begin"] == datetime(2026, 12, 1, 6, tzinfo=UTC).timestamp()
    assert 290 < z["maat"] < 310


def _straat() -> list[dict]:
    return gipod.lees([{"features": [_zone("Geen doorgang voor gemotoriseerd verkeer")]}])


def test_route_door_de_straat():
    # Van west naar oost door de hele straat.
    route = [(_LAT, _LON0 - 0.002), (_LAT, _LON1 + 0.002)]
    (m,) = gipod.op_route(_straat(), route)
    (a, b) = m["lijn"]
    assert a[1] < b[1]  # in de rijrichting
    assert abs(a[1] - _LON0) < 0.0001 and abs(b[1] - _LON1) < 0.0001
    assert "ringen" not in m and "kader" not in m
    # En daarna net als de andere meldingen: op de route, tijdens de rit.
    nu = datetime(2026, 12, 10, 8, tzinfo=UTC).timestamp()
    assert meldingen.op_route([m], route, nu, nu + 600, nu - 60)


def test_route_kruist_of_gaat_langs():
    # Dwars over de straat (een kruispunt, een brug): 16 m door de zone, niet erdoor.
    dwars = [(_LAT - 0.002, 4.402), (_LAT + 0.002, 4.402)]
    assert gipod.op_route(_straat(), dwars) == []
    # Een straat verderop, evenwijdig: niet in de zone.
    langs = [(_LAT + 0.0003, _LON0 - 0.002), (_LAT + 0.0003, _LON1 + 0.002)]
    assert gipod.op_route(_straat(), langs) == []
    # Ver weg: niet eens bekeken.
    assert gipod.op_route(_straat(), [(52.0, 5.0), (52.1, 5.1)]) == []


def test_adres():
    u = urlparse(gipod.adres(datetime(2026, 12, 20, 20, 0, 5, 123, tzinfo=UTC)))
    q = parse_qs(u.query)
    assert u.path.endswith("/collections/HINDER/items")
    f = q["filter"][0]
    assert "HindranceEnd > TIMESTAMP('2026-12-20T20:00:05Z')" in f
    assert "HindranceStart < TIMESTAMP('2026-12-28T20:00:05Z')" in f
    assert "Consequences LIKE '%gemotoriseerd%'" in f and q["filter-lang"] == ["cql2-text"]
