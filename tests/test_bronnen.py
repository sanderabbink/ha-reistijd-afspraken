import gzip
import io
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from bronnen import ndw, osm, pdok, ritten, tomtom
from bronnen.tomtom import Route

TZ = ZoneInfo("Europe/Amsterdam")


def test_pdok():
    assert pdok.schoon_adres("Tellegenlaan 3, 6814 BT Arnhem, Nederland") == "Tellegenlaan 3, 6814 BT Arnhem"
    data = {
        "response": {
            "docs": [{"weergavenaam": "Tellegenlaan 3, 6814BT Arnhem", "centroide_ll": "POINT(5.90529 51.98962)"}]
        }
    }
    assert pdok.lees_antwoord(data) == {"lat": 51.98962, "lon": 5.90529, "naam": "Tellegenlaan 3, 6814BT Arnhem"}
    assert pdok.lees_antwoord({"response": {"docs": []}}) is None
    assert pdok.lees_antwoord("onzin") is None


TT = {
    "routes": [
        {
            "summary": {"travelTimeInSeconds": 1920, "noTrafficTravelTimeInSeconds": 1500, "lengthInMeters": 35512},
            "legs": [
                {
                    "points": [
                        {"latitude": 51.96, "longitude": 6.27},
                        {"latitude": 51.97, "longitude": 6.2},
                        {"latitude": 51.98, "longitude": 6.0},
                        {"latitude": 51.99, "longitude": 5.9},
                    ]
                }
            ],
            "guidance": {
                "instructions": [
                    {"street": "Dorpsstraat"},
                    {"roadNumbers": ["N317"], "street": "x"},
                    {"roadNumbers": ["A18"]},
                    {"roadNumbers": ["A18"]},
                    {"roadNumbers": ["A12"]},
                ]
            },
            "progress": [
                {"pointIndex": 0, "travelTimeInSeconds": 0},
                {"pointIndex": 2, "travelTimeInSeconds": 1000},
                {"pointIndex": 3, "travelTimeInSeconds": 1920},
            ],
            "sections": [
                {
                    "sectionType": "TRAFFIC",
                    "startPointIndex": 1,
                    "endPointIndex": 2,
                    "simpleCategory": "JAM",
                    "magnitudeOfDelay": 2,
                    "delayInSeconds": 240,
                },
                {"sectionType": "TRAVEL_MODE"},
            ],
        }
    ]
}


def test_tomtom_lezen():
    r = tomtom.lees_route(TT)
    assert (r.minuten, r.rustig, r.km) == (32, 25, 35.5)
    assert r.wegen == ["Dorpsstraat", "N317", "A18", "A12"]
    assert tomtom.grote_wegen(r.wegen) == "A18; A12"
    assert tomtom.grote_wegen(["Dorpsstraat", "N317", "N316"]) == "N317; N316"
    assert r.secties == [{"van": 1, "tot": 2, "soort": "JAM", "vertraging": 240, "niveau": 2, "snelheid": None}]
    assert r.tijd_bij_index(1) == 500
    assert r.tijd_bij_index(3) == 1920
    assert tomtom.lees_route({"routes": []}) is None


async def test_tomtom_sleutel_lekt_niet(aiohttp_server_fixture):
    import aiohttp

    server_url, monkey = aiohttp_server_fixture
    geheim = "GEHEIM-SLEUTEL-1234567890"
    async with aiohttp.ClientSession() as s:
        monkey.setattr(tomtom, "ROUTE_URL", server_url + "/403/{van}:{naar}/json")
        try:
            await tomtom.bereken_route(s, geheim, (52, 6), (52.1, 6.1))
        except tomtom.TomTomSleutelFout as e:
            assert geheim not in str(e) and e.status == 403
        else:
            raise AssertionError("verwachtte TomTomSleutelFout")
        monkey.setattr(tomtom, "ROUTE_URL", "http://127.0.0.1:9/{van}:{naar}/json")  # niemand luistert
        try:
            await tomtom.bereken_route(s, geheim, (52, 6), (52.1, 6.1), timeout=3)
        except tomtom.TomTomFout as e:
            assert geheim not in str(e) and e.__cause__ is None and e.__suppress_context__
        monkey.setattr(tomtom, "ROUTE_URL", server_url + "/ok/{van}:{naar}/json")
        r = await tomtom.bereken_route(
            s, geheim, (52, 6), (52.1, 6.1), aankomst=datetime(2026, 12, 18, 16, 50, tzinfo=TZ)
        )
        assert r.minuten == 32


MEETLOCATIES = b"""<?xml version="1.0"?><d2LogicalModel xmlns="http://datex2.eu/schema/2/2_0"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><payloadPublication><measurementSiteTable>
<measurementSiteRecord id="RT1"><measurementSpecificCharacteristics><measurementSpecificCharacteristics>
<specificMeasurementValueType>travelTimeInformation</specificMeasurementValueType></measurementSpecificCharacteristics>
</measurementSpecificCharacteristics><measurementSiteLocation xsi:type="ItineraryByIndexedLocations">
<locationContainedInItinerary index="0"><location><supplementaryPositionalDescription><affectedCarriagewayAndLanes>
<lengthAffected>700</lengthAffected></affectedCarriagewayAndLanes></supplementaryPositionalDescription>
<linearExtension><linearByCoordinatesExtension>
<linearCoordinatesStartPoint><pointCoordinates><latitude>52.000</latitude><longitude>6.000</longitude></pointCoordinates></linearCoordinatesStartPoint>
<linearCoordinatesEndPoint><pointCoordinates><latitude>52.000</latitude><longitude>6.010</longitude></pointCoordinates></linearCoordinatesEndPoint>
</linearByCoordinatesExtension></linearExtension></location></locationContainedInItinerary>
<locationContainedInItinerary index="1"><location><supplementaryPositionalDescription><affectedCarriagewayAndLanes>
<lengthAffected>680</lengthAffected></affectedCarriagewayAndLanes></supplementaryPositionalDescription>
<linearExtension><linearByCoordinatesExtension>
<linearCoordinatesStartPoint><pointCoordinates><latitude>52.000</latitude><longitude>6.010</longitude></pointCoordinates></linearCoordinatesStartPoint>
<linearCoordinatesEndPoint><pointCoordinates><latitude>52.000</latitude><longitude>6.020</longitude></pointCoordinates></linearCoordinatesEndPoint>
</linearByCoordinatesExtension></linearExtension></location></locationContainedInItinerary>
</measurementSiteLocation></measurementSiteRecord>
<measurementSiteRecord id="LUS1"><measurementSpecificCharacteristics><measurementSpecificCharacteristics>
<specificMeasurementValueType>trafficSpeed</specificMeasurementValueType></measurementSpecificCharacteristics>
</measurementSpecificCharacteristics></measurementSiteRecord>
</measurementSiteTable></payloadPublication></d2LogicalModel>"""

REISTIJDEN = b"""<?xml version="1.0"?><d2LogicalModel xmlns="http://datex2.eu/schema/2/2_0"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><payloadPublication>
<siteMeasurements><measurementSiteReference id="RT1"/><measuredValue index="1"><measuredValue>
<basicData xsi:type="TravelTimeData"><travelTime><duration>150.0</duration></travelTime></basicData>
<measuredValueExtension><measuredValueExtended><basicDataReferenceValue><travelTimeData><travelTime>
<duration>60.0</duration></travelTime></travelTimeData></basicDataReferenceValue></measuredValueExtended>
</measuredValueExtension></measuredValue></measuredValue></siteMeasurements>
<siteMeasurements><measurementSiteReference id="KAPOT"/><measuredValue index="1"><measuredValue>
<basicData xsi:type="TravelTimeData"><travelTime><duration>-1</duration></travelTime></basicData></measuredValue>
</measuredValue></siteMeasurements></payloadPublication></d2LogicalModel>"""


def test_ndw_lezen_en_vergelijken(tmp_path):
    pad = tmp_path / "m.xml.gz"
    pad.write_bytes(gzip.compress(MEETLOCATIES))
    trajecten = ndw.lees_gz(pad, ndw.lees_meetlocaties, (52.0, 6.0), 200)
    assert set(trajecten) == {"RT1"}
    assert trajecten["RT1"] == (52.0, 6.0, 52.0, 6.02, 1380.0)  # begin eerste, eind laatste, lengtes opgeteld
    assert ndw.lees_meetlocaties(io.BytesIO(MEETLOCATIES), (53.5, 6.0), 100) == {}  # buiten straal

    tijden = ndw.lees_reistijden(io.BytesIO(REISTIJDEN))
    assert tijden == {"RT1": 150.0}  # gemeten, niet de referentiewaarde; -1 valt weg

    # Rechte route oost-west over het traject, 1 punt per ± 69 m, TomTom 5 s per punt.
    punten = [(52.0, 5.99 + i * 0.001) for i in range(41)]
    route = Route(4, 3, 2.8, ["A1"], punten, [(i, i * 5) for i in range(41)])
    v = ndw.vergelijk(route, trajecten, tijden)
    assert v["ok"] and v["km"] == 1
    assert v["stukken"][0]["van"] == 10 and v["stukken"][0]["tot"] == 30
    assert v["stukken"][0]["tomtom"] == 100
    assert v["extra"] == 1  # 150 − 100 = 50 s -> 1 min (naar boven)

    terug = Route(4, 3, 2.8, ["A1"], list(reversed(punten)), [(i, i * 5) for i in range(41)])
    assert not ndw.vergelijk(terug, trajecten, tijden)["ok"]  # andere rijrichting telt niet

    assert ndw.trajecten_uit_lijst(ndw.trajecten_als_lijst(trajecten)) == trajecten


def test_ndw_extra_begrensd():
    punten = [(52.0, 5.99 + i * 0.001) for i in range(41)]
    route = Route(4, 3, 2.8, ["A1"], punten, [(i, i * 5) for i in range(41)])
    trajecten = {"RT1": (52.0, 6.0, 52.0, 6.02, 1380.0)}
    assert ndw.vergelijk(route, trajecten, {"RT1": 9999.0})["extra"] == 45


def test_flitsers():
    data = {
        "elements": [
            {"type": "node", "lat": 52.0, "lon": 6.005, "tags": {"highway": "speed_camera", "maxspeed": "80"}},
            {"type": "relation", "center": {"lat": 52.5, "lon": 6.0}, "tags": {"enforcement": "average_speed"}},
            {"type": "node", "tags": {}},
        ]
    }
    f = osm.lees_flitsers(data)
    assert f == [
        {"lat": 52.0, "lon": 6.005, "soort": "flitser", "max": "80"},
        {"lat": 52.5, "lon": 6.0, "soort": "traject", "max": None},
    ]
    punten = [(52.0, 5.99 + i * 0.001) for i in range(41)]
    langs = osm.langs_route(f, punten)
    assert len(langs) == 1 and langs[0]["index"] == 15


def test_flitser_alleen_gewone_snelheid():
    """Iedereen kan OpenStreetMap bewerken: andere tekst dan een getal komt niet op de kaart."""
    for goed in ("30", " 130 ", 80):
        assert osm.snelheid(goed) == str(goed).strip()
    for fout in ("<img src=x onerror=alert(1)>", "50 mph", "none", "80<b>", "1000", "٨٠", "80\n<", "", None):
        assert osm.snelheid(fout) is None, fout


def test_ritten():
    vensters = [(420, 540), (960, 1110)]
    nu = datetime(2026, 12, 10, 7, 59, tzinfo=TZ)
    afspraak = {
        "titel": "Werk",
        "vanaf_huis": True,
        "vertrek": (nu + timedelta(minutes=10)).isoformat(),
        "naar": {"lat": 52.0, "lon": 5.9},
        "minuten": 47,
        "minuten_tomtom": 47,
        "minuten_rustig": 32,
        "km": 53.4,
        "spits_extra": 11,
        "ndw_extra": 0,
    }
    assert ritten.rit_voor_vertrek([afspraak], nu)["titel"] == "Werk"
    assert ritten.rit_voor_vertrek([afspraak], nu + timedelta(hours=1)) is None
    assert ritten.rit_voor_vertrek([{**afspraak, "vanaf_huis": False}], nu) is None

    rit = ritten.maak_rit(afspraak, nu, nu + timedelta(minutes=62), vensters)
    # Zelfde rit als in sensor.rit_ervaring op 10-12-2026.
    assert rit == {
        "datum": "2026-12-10",
        "vertrek": "07:59",
        "spits": True,
        "km": 53.4,
        "rustig": 32,
        "tomtom": 47,
        "werkelijk": 62,
        "spits_extra": 11,
        "ndw_extra": 0,
        "voorspeld": 47,
    }
    assert ritten.maak_rit(afspraak, nu, nu + timedelta(minutes=5), vensters) is None  # te snel
    assert ritten.maak_rit(afspraak, nu, nu + timedelta(hours=3), vensters) is None  # te lang

    assert ritten.spitsfactor([rit]) is None  # te weinig ritten -> integratie rekent met 2
    assert ritten.spitsfactor([rit, rit, rit]) == 2.0  # (62-32)/(47-32)
    rustig = {**rit, "werkelijk": 40}
    assert ritten.spitsfactor([rustig] * 3) == 1.0  # (40-32)/15 = 0,53 -> minimaal 1
    assert ritten.spitsfactor([{**rit, "spits": False}] * 5) is None


def _polyline(punten, precisie=6):
    """Tegenhanger van geo.ontcijfer_polyline, voor testgegevens."""
    uit, vorig = [], (0, 0)
    for la, lo in punten:
        p = (round(la * 10**precisie), round(lo * 10**precisie))
        for d in (p[0] - vorig[0], p[1] - vorig[1]):
            v = ~(d << 1) if d < 0 else d << 1
            while v >= 0x20:
                uit.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            uit.append(chr(v + 63))
        vorig = p
    return "".join(uit)


def test_polyline_heen_en_terug():
    from bronnen.geo import ontcijfer_polyline

    punten = [(52.0907, 5.1214), (52.1, 5.2), (52.1561, 5.3878)]
    assert ontcijfer_polyline(_polyline(punten, 6), 6) == punten
    assert ontcijfer_polyline(_polyline(punten, 7), 7) == punten


def test_valhalla_fietsroute():
    from bronnen import valhalla

    punten = [(52.09, 5.12), (52.10, 5.20), (52.15, 5.38)]
    data = {
        "trip": {
            "summary": {"time": 5040, "length": 21.2},
            "legs": [
                {
                    "shape": _polyline(punten),
                    "maneuvers": [
                        {"begin_shape_index": 0, "time": 600, "street_names": ["Domplein"]},
                        {"begin_shape_index": 1, "time": 4440, "street_names": ["Fietspad"]},
                    ],
                }
            ],
        }
    }
    r = valhalla.lees_route(data)
    assert (r.minuten, r.rustig, r.km, r.bron) == (84, 84, 21.2, "Valhalla")
    assert r.wegen == ["Domplein", "Fietspad"] and r.weg_bij_index(2) == "Fietspad"
    assert r.voortgang == [(0, 0), (1, 600), (2, 5040)]
    assert valhalla.lees_route({"trip": {"legs": []}}) is None


def test_transitous_reis_kiezen_en_lezen():
    from bronnen import transitous

    def been(mode, van, tot, lijn=None, punten=((52.09, 5.12), (52.1, 5.2))):
        return {
            "mode": mode,
            "routeShortName": lijn,
            "headsign": "Leeuwarden" if lijn else None,
            "startTime": f"2026-12-15T{van}:00Z",
            "endTime": f"2026-12-15T{tot}:00Z",
            "from": {"name": "START" if mode == "WALK" and van == "07:04" else "Utrecht Centraal"},
            "to": {"name": "Amersfoort Centraal"},
            "legGeometry": {"points": _polyline(punten, 7), "precision": 7},
        }

    vroeg = {"startTime": "2026-12-15T06:30:00Z", "endTime": "2026-12-15T07:20:00Z", "legs": []}
    goed = {
        "startTime": "2026-12-15T07:04:00Z",
        "endTime": "2026-12-15T07:51:00Z",
        "legs": [
            been("WALK", "07:04", "07:10"),
            been("REGIONAL_RAIL", "07:21", "07:37", "IC6", ((52.1, 5.2), (52.15, 5.38))),
            been("BUS", "07:43", "07:45", "4", ((52.15, 5.38), (52.156, 5.388))),
        ],
    }
    te_laat = {"startTime": "2026-12-15T07:30:00Z", "endTime": "2026-12-15T08:10:00Z", "legs": []}
    aankomst = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
    assert transitous.kies_reis([vroeg, goed, te_laat], aankomst) is goed
    # De kortste reis wint, ook als die vroeger vertrekt; alleen lopen telt ook mee.
    kort = {"startTime": "2026-12-15T06:40:00Z", "endTime": "2026-12-15T07:15:00Z", "transfers": 1, "legs": []}
    assert transitous.kies_reis([vroeg, goed, kort, te_laat], aankomst) is kort
    lopen = {"startTime": "2026-12-15T07:30:00Z", "endTime": "2026-12-15T08:00:00Z", "transfers": 0, "legs": []}
    assert transitous.kies_reis([goed, kort, lopen], aankomst) is lopen
    # Bijna even kort (binnen 2 min): minder overstappen gaat voor.
    rustig = {"startTime": "2026-12-15T06:00:00Z", "endTime": "2026-12-15T06:36:00Z", "transfers": 0, "legs": []}
    assert transitous.kies_reis([kort, rustig], aankomst) is rustig

    # Een lang stuk lopen tussen twee ritten in telt niet; lopen aan begin en eind wel.
    def benen(*duur):
        return [{"mode": "WALK" if i % 2 == 0 else "BUS", "duration": d * 60} for i, d in enumerate(duur)]

    tussendoor = {**kort, "transfers": 1, "legs": benen(20, 10, 12, 10, 20)}
    netjes = {**rustig, "legs": benen(25, 10, 3, 10, 25)}
    assert transitous.kies_reis([tussendoor, netjes], aankomst) is netjes
    assert transitous.kies_reis([tussendoor], aankomst) is tussendoor  # niets anders: dan toch deze
    r = transitous.lees_reis(goed)
    assert (r.minuten, r.bron, r.wegen) == (47, "Transitous", ["IC6", "bus 4"])
    assert [d["soort"] for d in r.delen] == ["lopen", "trein", "bus"]
    assert r.delen[0]["van"] == "" and r.delen[1]["richting"] == "Leeuwarden"
    # De stukken sluiten op elkaar aan: geen dubbel punt op de overgang.
    assert len(r.punten) == 4 and r.delen[1]["begin"] == 1 and r.delen[2]["eind"] == 3


def test_valhalla_wegnummer_gaat_voor():
    from bronnen import valhalla

    punten = [(52.09, 5.12), (52.10, 5.20), (52.15, 5.38)]
    data = {
        "trip": {
            "summary": {"time": 2040, "length": 29.4},
            "legs": [
                {
                    "shape": _polyline(punten),
                    "maneuvers": [
                        {"begin_shape_index": 0, "time": 300, "street_names": ["Domplein"]},
                        {"begin_shape_index": 1, "time": 1740, "street_names": ["Rijksweg 28", "A28"]},
                    ],
                }
            ],
        }
    }
    r = valhalla.lees_route(data)
    assert r.wegen == ["Domplein", "A28"] and (r.minuten, r.rustig) == (34, 34)


def test_wind_langs_route():
    from bronnen import fietsweer

    oost = [(52.0, 5.0 + i * 0.01) for i in range(20)]  # recht naar het oosten
    tegen = fietsweer.wind_langs_route(oost, 25, 90, "gewoon")  # wind uit het oosten
    mee = fietsweer.wind_langs_route(oost, 25, 270, "gewoon")
    zij = fietsweer.wind_langs_route(oost, 25, 0, "gewoon")
    assert tegen["bft"] == 4 and tegen["tegen"] == 25.0 and tegen["tegen_deel"] == 1.0
    assert 1.4 < tegen["factor"] < 1.5 and mee["factor"] < 1 and abs(zij["factor"] - 1) < 0.01
    assert fietsweer.wind_langs_route(oost, 25, 90, "e-bike")["factor"] < 1.15
    # Uit de uurverwachting (m/s) en als tekst ('ONO' / 'ENE').
    nu = datetime(2026, 12, 14, 12, 0, tzinfo=TZ)
    uren = [{"datetime": "2026-12-14T16:00:00+01:00", "wind_speed": 7, "wind_bearing": "ONO"}]
    kmh, van = fietsweer.wind_op(nu.replace(hour=16, minute=20), uren, None, "m/s", nu)
    assert round(kmh, 1) == 25.2 and van == 67.5
    assert fietsweer.wind_op(nu.replace(hour=22), uren, None, "m/s", nu) is None


def test_buienradar_en_regen():
    from bronnen import fietsweer

    nu = datetime(2026, 12, 14, 23, 50, tzinfo=TZ)
    tekst = "000|23:50\n000|23:55\n110|00:00\n140|00:05\n000|00:10\n000|00:15\n000|00:20\n000|00:25\n"
    radar = fietsweer.lees_buienradar(tekst, nu)
    assert radar[2][0].day == 15 and radar[2][1] == 1.07 and radar[3][1] == 9.31
    r = fietsweer.regen_tijdens(nu, nu + timedelta(minutes=15), radar, [])
    assert r["bron"] == "Buienradar" and not r["droog"] and r["mm"] == 9.31
    assert r["droog_vanaf"] == (nu + timedelta(minutes=20)).isoformat()
    # Buiten de 2 uur van Buienradar: de uurverwachting.
    later = nu + timedelta(hours=10)
    uren = [
        {
            "datetime": later.replace(minute=0).isoformat(),
            "precipitation": 1.2,
            "condition": "rainy",
            "precipitation_probability": 80,
        }
    ]
    assert fietsweer.regen_tijdens(later, later + timedelta(minutes=30), radar, uren) == {
        "bron": "verwachting",
        "mm": 1.2,
        "droog": False,
        "kans": 80,
    }


def test_brugopeningen():
    xml = (
        b'<?xml version="1.0"?><c xmlns:sit="http://datex2.eu/schema/3/situation" '
        b'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        b'<sit:situationRecord xsi:type="sit:GeneralNetworkManagement" id="b1">'
        b'<x:trafficManagementType xmlns:x="x"></x:trafficManagementType>'
        b"<sit:generalNetworkManagementType>bridgeSwingInOperation</sit:generalNetworkManagementType>"
        b"<sit:overallStartTime>2026-12-15T06:31:00Z</sit:overallStartTime>"
        b"<sit:overallEndTime>2026-12-15T06:37:00Z</sit:overallEndTime>"
        b"<sit:latitude>52.31247</sit:latitude><sit:longitude>4.81586</sit:longitude>"
        b"</sit:situationRecord></c>"
    )
    from bronnen import meldingen

    (gepland,) = meldingen.lees_situaties(xml, "bruggen")
    assert (gepland["tekst"], gepland["icoon"], gepland["bron"]) == ("Brug open (gepland)", "mdi:bridge", "NDW")
    (nu,) = meldingen.lees_situaties(xml, "actueel")
    assert nu["tekst"] == "Brug open" and nu["niveau"] == 2


def test_valhalla_fout_en_wegnamen():
    from bronnen import valhalla

    fout = {"error_code": 154, "error": "Path distance exceeds the max distance limit: 150000 meters"}
    assert valhalla.foutmelding(fout, 400) == "te ver voor de gratis routeplanner (max. 150 km)"
    assert valhalla.foutmelding({"error_code": 442, "error": "No path could be found"}, 400) == (
        "geen route te vinden tussen deze punten"
    )
    assert valhalla.foutmelding(None, 502) == "Valhalla gaf HTTP 502"
    assert [valhalla.wegnaam(n) for n in ("A 3", "B 8", "N317", "A 66", "Hansaallee")] == [
        "A3",
        "B8",
        "N317",
        "A66",
        "Hansaallee",
    ]
    assert tomtom.grote_wegen(["N317", "A 3"]) == "N317"  # zonder normaliseren zag hij de A3 niet
    assert tomtom.grote_wegen(["N317", valhalla.wegnaam("A 3")]) == "A3"


def test_osrm_lezen():
    from bronnen import geo, osrm

    def codeer(punten):
        uit, vorige = [], (0, 0)
        for la, lo in punten:
            for d in (round(la * 1e6) - vorige[0], round(lo * 1e6) - vorige[1]):
                d = ~(d << 1) if d < 0 else d << 1
                while d >= 0x20:
                    uit.append(chr((0x20 | (d & 0x1F)) + 63))
                    d >>= 5
                uit.append(chr(d + 63))
            vorige = (round(la * 1e6), round(lo * 1e6))
        return "".join(uit)

    punten = [(51.96, 6.27), (51.90, 6.30), (51.82, 6.32)]
    assert geo.ontcijfer_polyline(codeer(punten), 6) == punten
    data = {
        "code": "Ok",
        "routes": [
            {
                "distance": 16000.0,
                "duration": 999,
                "geometry": codeer(punten),
                "legs": [
                    {
                        "steps": [
                            {"name": "Salemate", "ref": None, "distance": 8000.0},
                            {"name": "Emmericher Straße", "ref": "B 220;B 8", "distance": 8000.0},
                            {"name": "", "distance": 0.0},
                        ]
                    }
                ],
            }
        ],
    }
    r = osrm.lees_route(data, 16.0)
    assert (r.minuten, r.km, r.bron) == (60, 16.0, "OSRM")  # 16 km op 16 km/u, niet OSRM's eigen tijd
    assert r.wegen == ["Salemate", "B220"]
    assert r.voortgang[0] == (0, 0) and r.voortgang[-1] == (2, 3600)
    assert r.wegnummers[1][0] == 1  # tweede stap begint halverwege: bij het middelste punt
    assert osrm.lees_route({"code": "NoRoute", "routes": []}, 16.0) is None


async def test_tomtom_onverwacht_antwoord_is_tomtomfout(aiohttp_server_fixture):
    """Een wifi-inlogpagina of half antwoord mag de hele ronde niet laten vallen."""
    import aiohttp

    server_url, monkey = aiohttp_server_fixture
    async with aiohttp.ClientSession() as s:
        for pad in ("html", "raar"):
            monkey.setattr(tomtom, "ROUTE_URL", server_url + f"/{pad}/{{van}}:{{naar}}/json")
            try:
                await tomtom.bereken_route(s, "k", (52, 6), (52.1, 6.1))
            except tomtom.TomTomFout:
                pass
            else:
                raise AssertionError(f"verwachtte TomTomFout bij {pad}")


def test_veer_herkennen():
    import copy

    from bronnen import valhalla

    assert tomtom.lees_route(TT).veer is False
    met = copy.deepcopy(TT)
    met["routes"][0]["sections"].append({"sectionType": "FERRY", "startPointIndex": 1, "endPointIndex": 2})
    r = tomtom.lees_route(met)
    assert r.veer and len(r.secties) == 1  # het veer is geen file
    trip = {"summary": {"time": 1500, "length": 2.7, "has_ferry": True}}
    trip["legs"] = [{"shape": _polyline([(51.919, 4.256), (51.905, 4.248)]), "maneuvers": []}]
    assert valhalla.lees_route({"trip": trip}).veer
    trip["summary"]["has_ferry"] = False
    assert not valhalla.lees_route({"trip": trip}).veer


async def test_veren_vermijden_in_de_vraag(aiohttp_server_fixture):
    import json

    import aiohttp
    from bronnen import valhalla

    server_url, monkey = aiohttp_server_fixture
    monkey.setattr(tomtom, "ROUTE_URL", server_url + "/ok/{van}:{naar}/json")
    async with aiohttp.ClientSession() as s:
        for zonder in (False, True):
            r = await tomtom.bereken_route(
                s, "k", (52, 6), (52.1, 6.1), aankomst=datetime(2026, 12, 18, 16, 50, tzinfo=TZ), zonder_veren=zonder
            )
            assert r.zonder_veren is zonder
            assert monkey.vraag.getall("sectionType") == ["traffic", "ferry"]
            assert monkey.vraag.getall("avoid", []) == (["ferries"] if zonder else [])
    vragen = []

    async def vang(_sessie, vraag, _timeout):
        vragen.append(json.loads(json.dumps(vraag))["costing_options"])
        return tomtom.Route(10, 10, 5.0, [])

    monkey.setattr(valhalla, "_vraag", vang)
    assert (await valhalla.bereken_fietsroute(None, (52, 6), (52.1, 6.1), zonder_veren=True)).zonder_veren
    await valhalla.bereken_autoroute(None, (52, 6), (52.1, 6.1), zonder_veren=True)
    await valhalla.bereken_autoroute(None, (52, 6), (52.1, 6.1))
    assert vragen[0]["bicycle"]["use_ferry"] == 0 and vragen[1:] == [{"auto": {"use_ferry": 0}}, {"auto": {}}]


async def test_veer_onvermijdelijk(monkeypatch):
    """Naar een eiland: dan de gewone route met het veer, niet een omweg naar een ander veer."""
    from bronnen import valhalla

    async def vraag(_sessie, vraag, _timeout):
        om = "use_ferry" in vraag["costing_options"]["auto"]
        return tomtom.Route(72 if om else 43, 43, 15.0, [], veer=True)

    monkeypatch.setattr(valhalla, "_vraag", vraag)
    r = await valhalla.bereken_autoroute(None, (52.955, 4.76), (53.055, 4.797), zonder_veren=True)
    assert (r.minuten, r.veer, r.zonder_veren) == (43, True, True)
