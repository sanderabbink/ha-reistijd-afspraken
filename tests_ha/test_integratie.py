import gzip
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, ServiceResponse, SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.reistijd_afspraken.bronnen.tomtom import Route, TomTomSleutelFout
from custom_components.reistijd_afspraken.const import DOMAIN, EVENT_RIT_GELOGD, EVENT_VERSCHOVEN, EVENT_VERTREKKEN

SLEUTEL = "GEHEIM-TOMTOM-SLEUTEL-123456"
THUIS = (52.0907, 5.1214)
NAAR = {"lat": 51.98962, "lon": 5.90529, "naam": "Tellegenlaan 3, 6814BT Arnhem"}
CC = "custom_components.reistijd_afspraken"

OPTIES = {
    "persoon": "person.sander",
    "agendas": ["calendar.prive"],
    "werk_agendas": ["calendar.werk"],
    "geen_werk_entiteit": "input_boolean.geen_werk",
    "thuis_zone": "zone.home",
    "marge": 10,
    "spitstijden": "07:00-09:00, 16:00-18:30",
    "tomtom": True,
    "pauzes": True,
    "terugreis": True,
    "veren_vermijden": False,
    "zonder_adres": False,
    "verschuiving_min": 5,
    "ndw": True,
    "flitsers": True,
    "uitgesloten_titels": "thuis werken, thuiswerken",
    "fiets_woorden": "fiets, 🚲, 🚴",
    "fiets_type": "gewoon",
    "ov_woorden": "ov, trein, 🚆, 🚌",
    "dagen_vooruit": 31,
    "interval_minuten": 10,
}


def _route(minuten=32, rustig=25):
    punten = [(THUIS[0] + i * 0.001, THUIS[1] - i * 0.01) for i in range(37)]
    return Route(
        minuten,
        rustig,
        35.5,
        ["Dorpsstraat", "N317", "A18", "A12"],
        punten,
        [(i, i * minuten * 60 // 36) for i in range(37)],
        [{"van": 3, "tot": 9, "soort": "JAM", "vertraging": 120, "niveau": 2, "snelheid": 40}],
    )


@pytest.fixture
async def basis(hass: HomeAssistant, freezer):
    # Maandag 14-12-2026 12:00; de afspraak is woensdag 17:00 (vertrek in de avondspits).
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-12-14T12:00:00+01:00")
    hass.config.latitude, hass.config.longitude = THUIS
    hass.states.async_set("zone.home", "0", {"latitude": THUIS[0], "longitude": THUIS[1], "radius": 100})
    hass.states.async_set("person.sander", "home", {"latitude": THUIS[0], "longitude": THUIS[1]})
    hass.states.async_set("calendar.prive", "off")
    hass.states.async_set("calendar.werk", "off")
    hass.states.async_set("input_boolean.geen_werk", "on")
    start = (dt_util.now() + timedelta(days=2)).replace(hour=17, minute=0, second=0, microsecond=0)
    aangeroepen = []

    async def get_events(call) -> ServiceResponse:
        aangeroepen.append(list(call.data["entity_id"]))
        return {
            "calendar.prive": {
                "events": [
                    {
                        "summary": "Kerstdiner",
                        "start": start.isoformat(),
                        "end": start.isoformat(),
                        "location": "Tellegenlaan 3, 6814 BT Arnhem, Nederland",
                    },
                    {
                        "summary": "Thuiswerken",
                        "start": start.isoformat(),
                        "end": start.isoformat(),
                        "location": "Tellegenlaan 3, Arnhem",
                    },
                ]
            },
        }

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    return {"start": start, "agenda_aanroepen": aangeroepen}


async def _installeer(hass, opties=OPTIES, route=None):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Reistijd naar afspraken (Sander)",
        data={"api_key": SLEUTEL},
        options=opties,
        unique_id=opties["persoon"],
    )
    entry.add_to_hass(hass)
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=route or _route())) as tt,
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)) as pdok,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry, tt, pdok


def _blokken(opties):
    """Platte opties → formulier met de inklapbare blokken 'werk' en 'extra'."""
    werk = ("werk_agendas", "geen_werk_entiteit")
    basis = ("persoon", "agendas", "thuis_zone", "marge")
    return {
        **{k: v for k, v in opties.items() if k in basis},
        "werk": {k: v for k, v in opties.items() if k in werk},
        "extra": {k: v for k, v in opties.items() if k not in basis + werk},
    }


def _voorstel(schema, naam):
    for veld in schema.schema:
        if str(veld) == naam:
            return (veld.description or {}).get("suggested_value")
    return None


async def test_config_flow(hass: HomeAssistant, basis):
    res = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert res["type"] is FlowResultType.FORM and res["step_id"] == "user"
    with patch(f"{CC}.config_flow.tomtom.bereken_route", AsyncMock(side_effect=TomTomSleutelFout("nee", 403))):
        res = await hass.config_entries.flow.async_configure(res["flow_id"], {"api_key": "fout"})
    assert res["errors"] == {"base": "invalid_auth"}
    with patch(f"{CC}.config_flow.tomtom.bereken_route", AsyncMock(return_value=_route())):
        res = await hass.config_entries.flow.async_configure(res["flow_id"], {"api_key": f" {SLEUTEL} "})
    assert res["step_id"] == "instellingen"
    assert _voorstel(res["data_schema"], "persoon") == "person.sander"  # de enige persoon
    fout = _blokken({**OPTIES, "spitstijden": "spits"})
    res = await hass.config_entries.flow.async_configure(res["flow_id"], fout)
    assert res["errors"] == {"base": "spitstijden"}
    with patch(f"{CC}.async_setup_entry", return_value=True):
        res = await hass.config_entries.flow.async_configure(res["flow_id"], _blokken(OPTIES))
    assert res["type"] is FlowResultType.CREATE_ENTRY
    assert res["data"] == {"api_key": SLEUTEL}
    assert res["options"] == OPTIES  # plat bewaard, precies zoals ingevuld


async def test_nieuwe_gebruiker_alleen_basis(hass: HomeAssistant, basis):
    """Wie alleen persoon en agenda kiest, krijgt dezelfde standaardwerking."""
    res = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch(f"{CC}.config_flow.tomtom.bereken_route", AsyncMock(return_value=_route())):
        res = await hass.config_entries.flow.async_configure(res["flow_id"], {"api_key": SLEUTEL})
    with patch(f"{CC}.async_setup_entry", return_value=True):
        res = await hass.config_entries.flow.async_configure(
            res["flow_id"], {"persoon": "person.sander", "agendas": ["calendar.prive"], "werk": {}, "extra": {}}
        )
    assert res["type"] is FlowResultType.CREATE_ENTRY
    assert res["options"] == {
        "persoon": "person.sander",
        "tomtom": True,
        "pauzes": True,
        "terugreis": True,
        "veren_vermijden": False,
        "verschuiving_min": 5,
        "zonder_adres": False,
        "agendas": ["calendar.prive"],
        "thuis_zone": "zone.home",
        "marge": 10,
        "spitstijden": "07:00-09:00, 16:00-18:30",
        "ndw": True,
        "flitsers": True,
        "uitgesloten_titels": "thuis werken, thuiswerken",
        "fiets_woorden": "fiets, 🚲, 🚴",
        "fiets_type": "gewoon",
        "ov_woorden": "ov, trein, 🚆, 🚌",
        "dagen_vooruit": 31,
        "interval_minuten": 10,
    }


async def test_opties_blijven_gelijk(hass: HomeAssistant, basis):
    """Bestaande (platte) opties staan in de blokken en komen ongewijzigd terug."""
    opties = {
        **OPTIES,
        "weer_entiteit": "weather.thuis",
        "marge_entiteit": "input_number.marge",
        "ritten_importeren_van": "sensor.rit_ervaring",
    }
    entry, _, _ = await _installeer(hass, opties)
    res = await hass.config_entries.options.async_init(entry.entry_id)
    blokken = {str(k): v for k, v in res["data_schema"].schema.items()}
    assert _voorstel(blokken["extra"].schema, "weer_entiteit") == "weather.thuis"
    assert blokken["werk"].options["collapsed"] is False  # werkagenda's ingesteld: blok staat open
    with patch(f"{CC}.async_setup_entry", return_value=True):
        res = await hass.config_entries.options.async_configure(
            res["flow_id"], _blokken({k: v for k, v in opties.items() if k != "ritten_importeren_van"})
        )
    assert res["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == opties


async def test_sensor_zelfde_attributen_en_geen_sleutel(hass: HomeAssistant, basis):
    entry, tt, pdok = await _installeer(hass)
    st = hass.states.get("sensor.reistijd_volgende_afspraak")
    assert st is not None, [s.entity_id for s in hass.states.async_all("sensor")]
    assert st.state == "39"  # 32 + spits 7 (factor 2), net als nu
    (a,) = st.attributes["afspraken"]  # 'Thuiswerken' overgeslagen
    assert a["titel"] == "Kerstdiner" and a["spits_extra"] == 7 and a["route"] == "A18; A12"
    assert a["adres"] == NAAR["naam"] and a["vanaf_huis"] is True
    # Werkagenda niet gelezen, want 'geen werk' staat aan.
    assert basis["agenda_aanroepen"][0] == ["calendar.prive"]
    # arriveAt = start − marge
    assert tt.call_args.kwargs["aankomst"] == basis["start"] - timedelta(minutes=10)
    assert tt.call_args.kwargs["taal"] == "en-GB"  # taal van Home Assistant (in tests 'en')
    pdok.assert_called_once()
    assert hass.states.get("sensor.reistijd_vertrek").state != "unknown"
    for s in hass.states.async_all():
        assert SLEUTEL not in str(s.attributes) and SLEUTEL not in s.state


async def test_oud_onthouden_adres_wordt_opnieuw_opgezocht(hass: HomeAssistant, basis):
    """Adressen van vóór 0.9 (zonder versie) kunnen een verkeerde Nederlandse treffer zijn."""
    entry, tt, pdok = await _installeer(hass)
    c = entry.runtime_data
    for v in c._geo.values():
        v.pop("v")
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)) as pdok2,
    ):
        await hass.services.async_call(DOMAIN, "herberekenen", blocking=True)
        pdok2.assert_called_once()
    assert all(v.get("v") for v in c._geo.values())


async def test_zuinig_hergebruik_en_herberekenen(hass: HomeAssistant, basis):
    entry, tt, pdok = await _installeer(hass)
    c = entry.runtime_data
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route(40))) as tt2,
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)) as pdok2,
    ):
        await c.async_refresh()
        tt2.assert_not_called()  # afspraak > 6 uur weg en < 55 min geleden berekend
        await hass.services.async_call(DOMAIN, "herberekenen", blocking=True)
        tt2.assert_called_once()
        pdok2.assert_not_called()  # adres onthouden
    assert hass.states.get("sensor.reistijd_volgende_afspraak").state == "55"  # 40 + spits (40 − 25) × 1


async def test_reauth_bij_ongeldige_sleutel(hass: HomeAssistant, basis):
    entry, _, _ = await _installeer(hass)
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(side_effect=TomTomSleutelFout("nee", 403))),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        await hass.services.async_call(DOMAIN, "herberekenen", blocking=True)
        await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)


async def test_websocket_route(hass: HomeAssistant, basis, hass_ws_client):
    await _installeer(hass)
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"]})
    res = await ws.receive_json()
    assert res["success"], res
    assert len(res["result"]["punten"]) == 37
    assert res["result"]["secties"][0]["soort"] == "JAM"
    assert res["result"]["afspraak"]["minuten"] == 39
    assert "voortgang" not in res["result"]
    await ws.send_json({"id": 2, "type": f"{DOMAIN}/route", "titel": "x", "start": a["start"]})
    assert not (await ws.receive_json())["success"]


async def test_kaart_drukte_en_werkzaamheden(hass: HomeAssistant, basis, hass_ws_client):
    entry, _, _ = await _installeer(hass)
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    punten = [(THUIS[0] + i * 0.001, THUIS[1] - i * 0.01) for i in range(37)]
    nu = basis["start"].timestamp()
    # Werkzaamheden van NDW op routepunt 20-25, in de rijrichting, tijdens de rit.
    entry.runtime_data.opendata.meldingen = [
        {
            "id": "w1",
            "bron": "Melvin",
            "tekst": "Rijstrook dicht, wegwerkzaamheden",
            "niveau": 1,
            "icoon": "mdi:cone",
            "werk": True,
            "begin": nu - 86400,
            "eind": nu + 86400,
            "lijn": punten[20:26],
            "voorkeur": True,
        },
        # zelfde stuk, maar in de tegenrichting: niet tonen
        {
            "id": "w2",
            "bron": "NDW",
            "tekst": "Afgesloten",
            "niveau": 3,
            "icoon": "mdi:cancel",
            "werk": True,
            "begin": nu - 86400,
            "eind": nu + 86400,
            "lijn": punten[30:24:-1],
            "voorkeur": True,
        },
        # al voorbij vóór vertrek: niet tonen
        {
            "id": "w3",
            "bron": "NDW",
            "tekst": "Afgesloten",
            "niveau": 3,
            "icoon": "mdi:cancel",
            "werk": True,
            "begin": nu - 86400 * 3,
            "eind": nu - 86400,
            "lijn": punten[2:6],
            "voorkeur": True,
        },
    ]
    nacht = _route(16, 16)  # 's nachts de helft zo lang: overal druk (factor 2)
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=nacht)) as tt,
        patch(f"{CC}.coordinator.meldingen.haal_tomtom", AsyncMock(return_value=[])),
    ):
        ws = await hass_ws_client(hass)
        await ws.send_json({"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"]})
        res = (await ws.receive_json())["result"]
        assert tt.call_args.kwargs["vertrek"].hour == 3  # nachtroute
        await ws.send_json({"id": 2, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"]})
        assert (await ws.receive_json())["success"]
        tt.assert_called_once()  # nachtroute onthouden
    assert res["drukte"]["nacht"] is True
    assert [s["niveau"] for s in res["drukte"]["stukken"]] == [2]
    (m,) = res["meldingen"]
    assert m["tekst"].startswith("Rijstrook dicht") and (m["van"], m["tot"]) == (20, 25)


async def test_kaart_wordt_geserveerd(hass: HomeAssistant, basis, hass_client):
    await _installeer(hass)
    client = await hass_client()
    resp = await client.get("/reistijd_afspraken/reistijd-afspraken-card.js")
    assert resp.status == 200
    assert "reistijd-afspraken-card" in await resp.text()


async def test_rit_wordt_gelogd(hass: HomeAssistant, basis, freezer):
    # Afspraak over ± 60 min: vertrek ± nu.
    freezer.move_to(basis["start"] - timedelta(minutes=50))
    opties = {**OPTIES, "ritten_importeren_van": "sensor.rit_ervaring"}
    hass.states.async_set(
        "sensor.rit_ervaring",
        "1",
        {
            "ritten": [
                {
                    "datum": "2026-12-10",
                    "vertrek": "07:59",
                    "spits": True,
                    "km": 53.4,
                    "rustig": 32,
                    "tomtom": 47,
                    "werkelijk": 62,
                }
            ]
        },
    )
    entry, _, _ = await _installeer(hass, opties, _route(40, 30))
    rit_sensor = "sensor.reistijd_rit_ervaring"
    assert hass.states.get(rit_sensor).state == "1"  # overgenomen
    events = async_capture_events(hass, EVENT_RIT_GELOGD)

    hass.states.async_set("person.sander", "not_home", {"latitude": THUIS[0] + 0.01, "longitude": THUIS[1]})
    await hass.async_block_till_done()
    assert hass.states.get(rit_sensor).attributes["lopende_rit"] == "Kerstdiner"
    freezer.tick(timedelta(minutes=45))
    hass.states.async_set("person.sander", "not_home", {"latitude": NAAR["lat"] + 0.002, "longitude": NAAR["lon"]})
    await hass.async_block_till_done()

    assert len(events) == 1 and events[0].data["werkelijk"] == 45
    st = hass.states.get(rit_sensor)
    assert st.state == "2" and st.attributes["lopende_rit"] is None


async def test_afspraken_blijven_als_agenda_nog_opstart(hass: HomeAssistant, basis):
    """Na een herstart is de agenda even 'unavailable': de vorige afspraken moeten blijven staan."""
    entry, _, _ = await _installeer(hass)
    c = entry.runtime_data
    hass.states.async_set("calendar.prive", "unavailable")
    with patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route(40))) as tt:
        await c.async_refresh()
        tt.assert_not_called()
    st = hass.states.get("sensor.reistijd_volgende_afspraak")
    assert st.state == "39" and len(st.attributes["afspraken"]) == 1
    # Zonder bekende thuislocatie ook niets wissen.
    hass.states.async_set("calendar.prive", "off")
    hass.states.async_remove("zone.home")
    await c.async_refresh()
    assert hass.states.get("sensor.reistijd_volgende_afspraak").state == "39"


async def test_zonder_route_en_route_berekenen(hass: HomeAssistant, basis, hass_ws_client):
    """Uitgesloten agenda-items staan in `zonder_route`; 'Route berekenen' neemt ze alsnog mee."""
    entry, _, _ = await _installeer(hass)
    st = hass.states.get("sensor.reistijd_volgende_afspraak")
    (z,) = st.attributes["zonder_route"]
    assert z["titel"] == "Thuiswerken" and z["reden"] == "uitgesloten"
    ws = await hass_ws_client(hass)
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        await ws.send_json({"id": 1, "type": f"{DOMAIN}/bereken", "titel": z["titel"], "start": z["start"]})
        res = await ws.receive_json()
    assert res["success"], res
    assert res["result"]["afspraak"]["titel"] == "Thuiswerken"
    st = hass.states.get("sensor.reistijd_volgende_afspraak")
    assert {a["titel"] for a in st.attributes["afspraken"]} == {"Kerstdiner", "Thuiswerken"}
    assert st.attributes["zonder_route"] == []


async def test_fiets_op_aanvraag(hass: HomeAssistant, basis, hass_ws_client):
    """De wisselknop op de kaart vraagt dezelfde afspraak met de fiets op, zonder verkeer."""
    await _installeer(hass)
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    assert a["vervoer"] == "auto"
    ws = await hass_ws_client(hass)
    fietsroute = _route(150, 150)
    fietsroute.bron = "Valhalla"
    with (
        patch(f"{CC}.coordinator.valhalla.bereken_fietsroute", AsyncMock(return_value=fietsroute)) as tt,
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route(40))) as tt0,
    ):
        await ws.send_json(
            {"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "vervoer": "fiets"}
        )
        res = await ws.receive_json()
        assert tt.call_args.kwargs["fietstype"] == "gewoon"
        assert tt0.call_count == 0  # de fiets gaat via Valhalla, niet via TomTom
        # Nog een keer: uit de cache (een fietsroute hangt niet van het verkeer af).
        await ws.send_json(
            {"id": 2, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "vervoer": "fiets"}
        )
        assert (await ws.receive_json())["success"]
        tt.assert_called_once()
    assert res["success"], res
    r = res["result"]
    assert r["afspraak"]["vervoer"] == "fiets" and r["afspraak"]["minuten"] == 150 + 15  # + een kwartier pauze
    assert r["afspraak"]["pauze_extra"] == 15
    assert r["afspraak"]["bron"] == "Valhalla"
    assert r["afspraak"]["spits_extra"] == 0 and r["flitsers"] == [] and r["meldingen"] == []
    # De afspraak zelf blijft met de auto.
    assert hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]["minuten"] == 39


async def test_agenda_elke_minuut_zonder_te_rekenen(hass: HomeAssistant, basis):
    """Nieuwe afspraak staat binnen een minuut als 'nieuw' in de lijst, zonder TomTom; verwijderd = weg."""
    entry, _, _ = await _installeer(hass)
    c = entry.runtime_data
    start = basis["start"]
    events = [
        {"summary": "Zwemmen", "start": start.isoformat(), "end": start.isoformat(), "location": "Bezelhorstweg 115"},
        {"summary": "Thuiswerken", "start": start.isoformat(), "end": start.isoformat(), "location": "Thuis"},
    ]

    async def get_events(call) -> ServiceResponse:
        return {"calendar.prive": {"events": events}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    with patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())) as tt:
        await c.async_kijk_agenda()
        await hass.async_block_till_done()
        assert tt.call_count == 0
    st = hass.states.get("sensor.reistijd_volgende_afspraak")
    assert st.attributes["afspraken"] == []  # Kerstdiner staat niet meer in de agenda
    assert {(z["titel"], z["reden"]) for z in st.attributes["zonder_route"]} == {
        ("Zwemmen", "nieuw"),
        ("Thuiswerken", "uitgesloten"),
    }
    # Niets veranderd: niets doen.
    with patch.object(c, "async_set_updated_data") as gezet:
        await c.async_kijk_agenda()
        assert gezet.call_count == 0


async def test_fiets_valt_terug_op_tomtom(hass: HomeAssistant, basis, hass_ws_client):
    """Is Valhalla niet bereikbaar, dan komt de fietsroute van TomTom."""
    from custom_components.reistijd_afspraken.bronnen.valhalla import ValhallaFout

    await _installeer(hass)
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    ws = await hass_ws_client(hass)
    with (
        patch(f"{CC}.coordinator.valhalla.bereken_fietsroute", AsyncMock(side_effect=ValhallaFout("weg"))),
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route(120, 120))) as tt,
    ):
        await ws.send_json(
            {"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "vervoer": "fiets"}
        )
        res = await ws.receive_json()
    assert res["success"] and res["result"]["afspraak"]["minuten"] == 120
    assert tt.call_args.kwargs["vervoer"] == "fiets"


async def test_lange_fietsrit_via_osrm(hass: HomeAssistant, basis, hass_ws_client):
    """Te ver voor Valhalla: OSRM rekent de fietsroute, ook zonder TomTom; lukt dat ook niet,
    dan een duidelijke fout."""
    from custom_components.reistijd_afspraken.bronnen.osrm import OsrmFout
    from custom_components.reistijd_afspraken.bronnen.valhalla import ValhallaFout

    entry, _, _ = await _installeer(hass)
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    zonder = _route()
    zonder.bron = "Valhalla"
    with (
        patch(f"{CC}.coordinator.valhalla.bereken_autoroute", AsyncMock(return_value=zonder)),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        hass.config_entries.async_update_entry(entry, data={**entry.data, "api_key": ""})
        await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    lang = _route(1300, 1300)
    lang.bron = "OSRM"
    te_ver = ValhallaFout("te ver voor de gratis routeplanner (max. 150 km)", te_ver=True)
    with (
        patch(f"{CC}.coordinator.valhalla.bereken_fietsroute", AsyncMock(side_effect=te_ver)),
        patch(f"{CC}.coordinator.osrm.bereken_fietsroute", AsyncMock(return_value=lang)) as o,
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock()) as tt,
    ):
        await ws.send_json(
            {"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "vervoer": "fiets"}
        )
        res = await ws.receive_json()
    assert res["success"] and res["result"]["afspraak"]["minuten"] == 1300 + 10 * 15  # tien pauzes
    assert res["result"]["afspraak"]["bron"] == "OSRM"
    assert o.call_args.kwargs["fietstype"] == "gewoon"
    tt.assert_not_called()
    # Andere afspraak-sleutel niet nodig: wis de bewaarde routes en laat OSRM ook falen.
    entry.runtime_data._alt.clear()
    entry.runtime_data._valhalla.clear()
    with (
        patch(f"{CC}.coordinator.valhalla.bereken_fietsroute", AsyncMock(side_effect=te_ver)),
        patch(f"{CC}.coordinator.osrm.bereken_fietsroute", AsyncMock(side_effect=OsrmFout("OSRM niet bereikbaar"))),
    ):
        await ws.send_json(
            {"id": 2, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "vervoer": "fiets"}
        )
        res = await ws.receive_json()
    assert not res["success"]
    assert "150 km" in res["error"]["message"] and "OSRM" in res["error"]["message"]


async def test_ov_op_aanvraag(hass: HomeAssistant, basis, hass_ws_client):
    """Met OV: echte vertrek- en aankomsttijd van de reis, de delen erbij, geen drukte of flitsers."""
    await _installeer(hass)
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    aankomst = datetime.fromisoformat(a["start"]) - timedelta(minutes=17)
    reis = _route(55, 55)
    reis.bron, reis.wegen = "Transitous", ["bus 8", "IC6"]
    reis.vertrek, reis.aankomst = aankomst - timedelta(minutes=55), aankomst
    reis.delen = [
        {
            "soort": "trein",
            "lijn": "IC6",
            "richting": "Leeuwarden",
            "van": "Utrecht Centraal",
            "naar": "Arnhem Centraal",
            "vertrek": reis.vertrek.isoformat(),
            "aankomst": aankomst.isoformat(),
            "begin": 0,
            "eind": 36,
        }
    ]
    ws = await hass_ws_client(hass)
    with patch(f"{CC}.coordinator.transitous.bereken_ov", AsyncMock(return_value=reis)) as ov:
        await ws.send_json(
            {"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "vervoer": "ov"}
        )
        res = await ws.receive_json()
    assert res["success"], res
    alt = res["result"]["afspraak"]
    # Gevraagd: aankomen vóór de afspraak min de marge.
    assert ov.call_args.kwargs["aankomst"] == datetime.fromisoformat(a["start"]) - timedelta(minutes=10)
    assert alt["vervoer"] == "ov" and alt["minuten"] == 55 and alt["route"] == "bus 8 · IC6"
    assert alt["aankomst"] == aankomst.isoformat() and alt["delen"][0]["lijn"] == "IC6"
    assert res["result"]["meldingen"] == [] and res["result"]["flitsers"] == []


async def test_zonder_tomtom_sleutel(hass: HomeAssistant, basis):
    """Lege sleutel: geen test bij het instellen, route via Valhalla, spits geschat, geen TomTom."""
    res = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    with patch(f"{CC}.config_flow.tomtom.bereken_route", AsyncMock()) as test:
        res = await hass.config_entries.flow.async_configure(res["flow_id"], {})
    test.assert_not_called()
    assert res["step_id"] == "instellingen"
    with patch(f"{CC}.async_setup_entry", return_value=True):
        res = await hass.config_entries.flow.async_configure(res["flow_id"], _blokken(OPTIES))
    assert res["type"] is FlowResultType.CREATE_ENTRY and res["data"] == {"api_key": ""}

    entry = MockConfigEntry(domain=DOMAIN, title="Reistijd", data={"api_key": ""}, options=OPTIES, unique_id="zonder")
    entry.add_to_hass(hass)
    rustig = _route(40, 40)
    rustig.bron = "Valhalla"
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock()) as tt,
        patch(f"{CC}.coordinator.valhalla.bereken_autoroute", AsyncMock(return_value=rustig)) as vh,
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        # Nog een ronde: de route zonder verkeer komt uit de cache.
        await entry.runtime_data.async_refresh()
    tt.assert_not_called()
    vh.assert_called_once()
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    # Vertrek in de avondspits: 40 min + 20 % geschat (8) + spitsmarge 8 × (2 − 1).
    assert a["bron"] == "Valhalla" and a["verkeer_geschat"] is True
    assert (a["minuten_rustig"], a["minuten_tomtom"], a["spits_extra"], a["minuten"]) == (40, 48, 8, 56)


async def test_fiets_wind_en_brug(hass: HomeAssistant, basis, hass_ws_client):
    """Fiets: tegenwind uit de uurverwachting maakt de rit langer; een open brug op de route komt op de kaart."""
    entry, _, _ = await _installeer(hass, {**OPTIES, "weer_entiteit": "weather.thuis"})
    hass.states.async_set("weather.thuis", "cloudy", {"wind_speed_unit": "km/h"})
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    fiets = _route(100, 100)
    fiets.bron = "Valhalla"
    # De testroute loopt naar het westen: wind uit het westen is tegenwind.
    midden = datetime.fromisoformat(a["start"]).replace(minute=0)

    async def verwachting(call) -> ServiceResponse:
        uren = [
            {"datetime": (midden - timedelta(hours=i)).isoformat(), "wind_speed": 30, "wind_bearing": 270}
            for i in range(4)
        ]
        return {"weather.thuis": {"forecast": uren}}

    hass.services.async_register("weather", "get_forecasts", verwachting, supports_response=SupportsResponse.ONLY)
    entry.runtime_data.opendata.meldingen = [
        {
            "id": "b",
            "bron": "NDW",
            "tekst": "Brug open (gepland)",
            "niveau": 2,
            "icoon": "mdi:bridge",
            "werk": False,
            "begin": None,
            "eind": None,
            "lijn": [fiets.punten[10]],
            "koers": None,
            "voorkeur": True,
        },
        {
            "id": "w",
            "bron": "NDW",
            "tekst": "Wegwerkzaamheden",
            "niveau": 1,
            "icoon": "mdi:cone",
            "werk": True,
            "begin": None,
            "eind": None,
            "lijn": [fiets.punten[20]],
            "koers": None,
            "voorkeur": True,
        },
    ]
    ws = await hass_ws_client(hass)
    with patch(f"{CC}.coordinator.valhalla.bereken_fietsroute", AsyncMock(return_value=fiets)):
        await ws.send_json(
            {"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "vervoer": "fiets"}
        )
        res = await ws.receive_json()
    assert res["success"], res
    alt = res["result"]["afspraak"]
    assert alt["wind"]["bft"] == 5 and alt["wind"]["tegen"] > 25 and alt["wind_extra"] > 30
    # 100 min + tegenwind > 2 uur: daardoor ook een kwartier pauze.
    assert alt["pauze_extra"] == 15
    assert alt["minuten"] == 100 + alt["wind_extra"] + 15
    # Op de kaart alleen de brug, geen wegwerkzaamheden.
    assert [m["tekst"] for m in res["result"]["meldingen"]] == ["Brug open (gepland)"]


async def test_duitse_meldingen_op_de_kaart(hass: HomeAssistant, basis, hass_ws_client):
    """Een route over een Duitse snelweg krijgt de Autobahn-meldingen op de kaart."""
    entry, _, _ = await _installeer(hass)
    c = entry.runtime_data
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    from custom_components.reistijd_afspraken.coordinator import sleutel

    k = sleutel(a["titel"], a["start"])
    lijn = [(51.40 + i * 0.01, 6.90 + i * 0.01) for i in range(20)]  # stuk A3 bij Duisburg, naar het noordoosten
    c.details[k] = {
        **c.details[k],
        "punten": [list(p) for p in lijn],
        "wegnummers": [[0, "A3"]],
        "voortgang": [[0, 0], [19, 600]],
    }
    werk = {
        "id": "ab-1",
        "bron": "Autobahn",
        "tekst": "Wegwerkzaamheden · A3 Kaiserberg – Breitscheid",
        "niveau": 1,
        "icoon": "mdi:cone",
        "werk": True,
        "begin": 0,
        "eind": 4102444800,
        "lijn": lijn[5:9],
        "vertraging": 0,
        "weg": "A3",
        "voorkeur": True,
    }
    with (
        patch(f"{CC}.coordinator.autobahn.haal_weg", AsyncMock(return_value=[werk])) as haal,
        patch(f"{CC}.coordinator.meldingen.haal_tomtom", AsyncMock(return_value=[])),
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
    ):
        ws = await hass_ws_client(hass)
        await ws.send_json({"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"]})
        res = await ws.receive_json()
    assert res["success"], res
    haal.assert_called_once()
    assert [m["tekst"] for m in res["result"]["meldingen"]] == ["Wegwerkzaamheden · A3 Kaiserberg – Breitscheid"]


async def test_tomtom_tijdelijk_uit(hass: HomeAssistant, basis):
    """TomTom uitgezet: sleutel blijft bewaard, route meteen opnieuw via Valhalla; weer aan: TomTom."""
    entry, tt, _ = await _installeer(hass)
    assert hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]["bron"] == "TomTom"
    rustig = _route(40, 40)
    rustig.bron = "Valhalla"
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock()) as tt_uit,
        patch(f"{CC}.coordinator.valhalla.bereken_autoroute", AsyncMock(return_value=rustig)) as vh,
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        hass.config_entries.async_update_entry(entry, options={**OPTIES, "tomtom": False})
        await hass.async_block_till_done()
    tt_uit.assert_not_called()
    vh.assert_called_once()
    assert entry.data["api_key"] == SLEUTEL
    assert hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]["bron"] == "Valhalla"

    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())) as tt_aan,
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        hass.config_entries.async_update_entry(entry, options={**OPTIES, "tomtom": True})
        await hass.async_block_till_done()
    tt_aan.assert_called()
    assert hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]["bron"] == "TomTom"


async def test_tijd_om_te_vertrekken(hass: HomeAssistant, basis, freezer):
    """Binary sensor aan van vertrek tot begin; event eenmaal op de vertrektijd."""
    entry, _, _ = await _installeer(hass)
    events = async_capture_events(hass, EVENT_VERTREKKEN)
    bs = "binary_sensor.reistijd_tijd_om_te_vertrekken"
    assert hass.states.get(bs).state == "off"
    vertrek = dt_util.parse_datetime(hass.states.get("sensor.reistijd_vertrek").state)

    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        freezer.move_to(vertrek + timedelta(seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        st = hass.states.get(bs)
        assert st.state == "on" and st.attributes["titel"] == "Kerstdiner"
        assert len(events) == 1
        assert events[0].data["titel"] == "Kerstdiner" and events[0].data["persoon"] == "person.sander"

        # Nog een ronde rekenen: geen tweede melding.
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert len(events) == 1 and hass.states.get(bs).state == "on"

        freezer.move_to(basis["start"] + timedelta(seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert hass.states.get(bs).state == "off"

        # Herstart tijdens het vertrekvenster: aan, maar geen nieuwe melding.
        freezer.move_to(vertrek + timedelta(minutes=1))
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(bs).state == "on" and len(events) == 1


async def test_vertrek_verschoven(hass: HomeAssistant, basis, freezer):
    """Een file vlak voor vertrek: event met de oude en nieuwe tijd, eenmaal per verschuiving."""
    entry, _, _ = await _installeer(hass)
    events = async_capture_events(hass, EVENT_VERSCHOVEN)

    async def ronde(moment, minuten):
        freezer.move_to(moment)
        with (
            patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route(minuten))),
            patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
        ):
            await entry.runtime_data.async_refresh()
            await hass.async_block_till_done()
        return dt_util.parse_datetime(entry.runtime_data.data["afspraken"][0]["vertrek"])

    start = basis["start"]
    await ronde(start - timedelta(hours=5), 60)
    assert not events  # nog ver voor vertrek: stil
    oud = await ronde(start - timedelta(minutes=150), 32)
    events.clear()
    nieuw = await ronde(start - timedelta(minutes=120), 45)
    assert len(events) == 1
    data = events[0].data
    assert data["titel"] == "Kerstdiner" and data["richting"] == "eerder" and nieuw < oud
    assert data["verschil"] == round((oud - nieuw).total_seconds() / 60) >= 5
    assert dt_util.parse_datetime(data["vorig_vertrek"]) == oud and dt_util.parse_datetime(data["vertrek"]) == nieuw
    await ronde(start - timedelta(minutes=110), 46)
    assert len(events) == 1  # nauwelijks anders: geen tweede melding
    await ronde(start - timedelta(minutes=100), 32)
    assert len(events) == 2 and events[1].data["richting"] == "later"

    # 0 = uit.
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        hass.config_entries.async_update_entry(entry, options={**OPTIES, "verschuiving_min": 0})
        await hass.async_block_till_done()
    await ronde(start - timedelta(minutes=95), 32)
    await ronde(start - timedelta(minutes=90), 50)
    assert len(events) == 2


@pytest.mark.parametrize(
    ("opties", "stand", "eenheid", "bereik", "bron", "status"),
    [
        ({"auto_bereik": 400}, None, None, 400, "ingesteld", "niet_nodig"),
        ({"auto_bereik_sensor": "sensor.auto"}, "60", "km", 60, "sensor", "terugreis"),
        ({"auto_bereik_sensor": "sensor.auto"}, "20", "mi", 32, "sensor", "heenreis"),
        ({"auto_bereik": 400, "auto_bereik_sensor": "sensor.auto"}, "50", "%", 200, "sensor", "niet_nodig"),
        (
            {"auto_bereik": 400, "auto_bereik_sensor": "sensor.auto"},
            "unavailable",
            "km",
            400,
            "ingesteld",
            "niet_nodig",
        ),
        ({"auto_bereik_sensor": "sensor.auto"}, "unknown", "km", None, None, None),
        ({"fiets_bereik": 40}, None, None, None, None, None),
    ],
)
async def test_laadcheck(hass: HomeAssistant, basis, freezer, opties, stand, eenheid, bereik, bron, status):
    """Ingevulde actieradius of een sensor (km, mijl, %) van de auto."""
    freezer.move_to(basis["start"] - timedelta(hours=5))
    if stand is not None:
        hass.states.async_set("sensor.auto", stand, {"unit_of_measurement": eenheid})
    entry, _, _ = await _installeer(hass, {**OPTIES, **opties})
    laden = entry.runtime_data.data["afspraken"][0].get("laden") or {}
    assert (laden.get("bereik"), laden.get("bron"), laden.get("status")) == (bereik, bron, status)
    st = hass.states.get("sensor.reistijd_vertrek")
    assert st.attributes["laden"] == status and st.attributes["bereik"] == bereik


def _ndw_palen():
    def paal(lat, lon, kw, vrij, naam):
        stekker = {"total": 4, "available": vrij, "power_max": kw * 1000.0, "connector_type": "CCS"}
        return {
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"country": "NLD", "operator_name": naam, "address": "Weg 1", "availabilities": [stekker]},
        }

    lat, lon = _route().punten[-1]
    lijst = [paal(lat, lon, 11, 2, "Straat"), paal(lat + 0.3, lon, 300, 4, "Te ver")]
    return gzip.compress(json.dumps({"type": "FeatureCollection", "features": lijst}).encode())


async def test_laadpalen_op_de_kaart(hass: HomeAssistant, basis, freezer):
    """Alleen als het aan staat; bij moeten laden valt de paal bij de afspraak op."""
    freezer.move_to(basis["start"] - timedelta(hours=5))
    haal = AsyncMock(return_value=_ndw_palen())
    with patch(f"{CC}.coordinator.laadpalen.haal", haal):
        entry, _, _ = await _installeer(hass, {**OPTIES, "auto_bereik": 60})
        c = entry.runtime_data
        a = c.data["afspraken"][0]
        assert (await c.async_kaart(a))["laadpalen"] == [] and not haal.called
        with (
            patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
            patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
        ):
            hass.config_entries.async_update_entry(entry, options={**entry.options, "laadpalen": True})
            await hass.async_block_till_done()
        c = entry.runtime_data
        a = c.data["afspraken"][0]
        assert a["laden"]["status"] == "terugreis"
        # Een storing bij TomTom laat de andere bronnen staan; Duitsland vult de grensstreek aan.
        lat, lon = _route().punten[-1]
        bocholt = {"lat": lat + 0.002, "lon": lon, "naam": "Bocholt", "adres": "", "kw": 22, "totaal": 2, "bron": "X"}
        with (
            patch(f"{CC}.coordinator.laadpalen.haal_tomtom", AsyncMock(side_effect=ValueError)) as tomtom_palen,
            patch(f"{CC}.coordinator.laadpalen.haal_tomtom_doel", AsyncMock(side_effect=ValueError)),
            patch(f"{CC}.coordinator.laadpalen_eu.landen", return_value=["duitsland", "frankrijk"]),
            patch(f"{CC}.coordinator.laadpalen_eu.haal_land", AsyncMock(side_effect=[[bocholt], TimeoutError])),
        ):
            palen = (await c.async_kaart(a))["laadpalen"]
        assert tomtom_palen.called
        assert [(p["naam"], p["vrij"], p["bij_doel"], p["tip"]) for p in palen] == [
            ("Straat", 2, True, True),
            ("Bocholt", None, True, True),
        ]
        await c.async_kaart(a)
        assert haal.call_count == 1  # daarna uit het geheugen


async def test_laadpalen_storing(hass: HomeAssistant, basis):
    """NDW onbereikbaar: de kaart werkt gewoon door zonder laadpalen."""
    with patch(f"{CC}.coordinator.laadpalen.haal", AsyncMock(side_effect=TimeoutError)):
        entry, _, _ = await _installeer(hass, {**OPTIES, "laadpalen": True})
        c = entry.runtime_data
        kaart = await c.async_kaart(c.data["afspraken"][0])
    assert kaart["laadpalen"] == [] and "drukte" in kaart


async def test_laden_instellen(hass: HomeAssistant, basis):
    """Een sensor in % vraagt ook om de actieradius; leegmaken zet de laadcheck weer uit."""
    entry, _, _ = await _installeer(hass)
    hass.states.async_set("sensor.fiets", "80", {"unit_of_measurement": "%"})

    async def stel_in(laden):
        res = await hass.config_entries.options.async_init(entry.entry_id)
        if res["type"] is FlowResultType.MENU:
            res = await hass.config_entries.options.async_configure(res["flow_id"], {"next_step_id": "init"})
        with (
            patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
            patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
        ):
            res = await hass.config_entries.options.async_configure(
                res["flow_id"], {**_blokken(OPTIES), "laden": laden}
            )
            await hass.async_block_till_done()
        return res

    res = await stel_in({"fiets_bereik_sensor": "sensor.fiets"})
    assert res["type"] is FlowResultType.FORM and res["errors"] == {"base": "bereik_nodig"}
    res = await stel_in({"fiets_bereik_sensor": "sensor.fiets", "fiets_bereik": 90})
    assert res["type"] is FlowResultType.CREATE_ENTRY and entry.options["fiets_bereik"] == 90
    await stel_in({})
    assert "fiets_bereik" not in entry.options and "fiets_bereik_sensor" not in entry.options


async def test_extra_marge_in_titel(hass: HomeAssistant, basis):
    """'+15' in de titel: een kwartier eerder aankomen, alleen bij die afspraak."""
    start = basis["start"]

    async def get_events(call) -> ServiceResponse:
        return {
            "calendar.prive": {
                "events": [
                    {
                        "summary": t,
                        "start": (start + timedelta(days=d)).isoformat(),
                        "end": (start + timedelta(days=d, hours=1)).isoformat(),
                        "location": "Tellegenlaan 3, 6814 BT Arnhem, Nederland",
                    }
                    for d, t in enumerate(("Museum +15", "Tandarts"))
                ]
            }
        }

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    entry, _, _ = await _installeer(hass)
    museum, tandarts = entry.runtime_data.data["afspraken"]
    assert (museum["titel"], museum["marge"], museum["marge_extra"]) == ("Museum +15", 25, 15)
    assert datetime.fromisoformat(museum["aankomst"]) == start - timedelta(minutes=25)
    assert tandarts["marge"] == 10 and "marge_extra" not in tandarts


async def test_overlappende_vertrektijden_beide_gemeld(hass: HomeAssistant, basis, freezer):
    """Twee afspraken waarvan de vertrekvensters overlappen: elk krijgt zijn eigen melding."""
    entry, _, _ = await _installeer(hass)
    c = entry.runtime_data
    start = basis["start"]
    a1 = {
        **c.data["afspraken"][0],
        "titel": "Eerste",
        "start": start.isoformat(),
        "vertrek": (start - timedelta(minutes=30)).isoformat(),
    }
    a2 = {
        **a1,
        "titel": "Tweede",
        "start": (start + timedelta(minutes=15)).isoformat(),
        "vertrek": (start - timedelta(minutes=20)).isoformat(),
    }
    events = async_capture_events(hass, EVENT_VERTREKKEN)
    data = {**c.data, "afspraken": [a1, a2]}
    # Zonder de klok af te laten gaan (dat zou opnieuw rekenen): nieuwe gegevens op het moment zelf.
    for minuten in (29, 19, 18):
        freezer.move_to(start - timedelta(minutes=minuten))
        c.async_set_updated_data(data)
        await hass.async_block_till_done()
    assert [e.data["titel"] for e in events] == ["Eerste", "Tweede"]
    assert hass.states.get("binary_sensor.reistijd_tijd_om_te_vertrekken").attributes["titel"] == "Eerste"


async def test_diagnose_zonder_privegegevens(hass: HomeAssistant, basis):
    """De diagnose noemt geen sleutel, adressen, straten, coördinaten of titels."""
    from custom_components.reistijd_afspraken.diagnostics import async_get_config_entry_diagnostics

    entry, _, _ = await _installeer(hass)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    tekst = str(diag)
    for prive in (SLEUTEL, "Tellegenlaan", "Dorpsstraat", "Kerstdiner", str(NAAR["lat"]), str(THUIS[0])):
        assert prive not in tekst, prive
    assert diag["afspraken"][0]["minuten"] > 0  # de rest blijft bruikbaar
    # Afspraken achter elkaar noemen de titel ook onder vanaf en door_naar; persoon en agenda's zijn namen.
    entry.runtime_data.data["afspraken"][0] |= {"vanaf": "Klant A", "door_naar": "Klant B"}
    tekst = str(await async_get_config_entry_diagnostics(hass, entry))
    for prive in ("Klant A", "Klant B", "person.sander", "calendar.prive", "calendar.werk"):
        assert prive not in tekst, prive


async def test_maplibre_komt_mee(hass: HomeAssistant, basis, hass_client):
    """De kaartsoftware komt van Home Assistant zelf, niet van een externe site."""
    await _installeer(hass)
    client = await hass_client()
    for naam in ("maplibre-gl.js", "maplibre-gl.css", "LICENSE.txt"):
        resp = await client.get(f"/{DOMAIN}/maplibre/{naam}")
        assert resp.status == 200 and len(await resp.read()) > 1000, naam
    kaart = await (await client.get(f"/{DOMAIN}/reistijd-afspraken-card.js")).text()
    assert "unpkg.com" not in kaart


async def test_andere_persoon_in_opties_en_opruimen(hass: HomeAssistant, basis):
    """Andere persoon kiezen past de unique_id aan; verwijderen ruimt de opslag op."""
    hass.states.async_set("person.anne", "home", {"latitude": THUIS[0], "longitude": THUIS[1]})
    entry, _, _ = await _installeer(hass)
    res = await hass.config_entries.options.async_init(entry.entry_id)
    with patch(f"{CC}.async_setup_entry", return_value=True):
        res = await hass.config_entries.options.async_configure(
            res["flow_id"], _blokken({**OPTIES, "persoon": "person.anne"})
        )
    assert res["type"] is FlowResultType.CREATE_ENTRY
    assert entry.unique_id == "person.anne"

    # Een tweede entry voor Anne mag de eerste niet overnemen.
    tweede = MockConfigEntry(
        domain=DOMAIN, data={"api_key": ""}, options={**OPTIES, "persoon": "person.sander"}, unique_id="person.sander"
    )
    tweede.add_to_hass(hass)
    res = await hass.config_entries.options.async_init(tweede.entry_id)
    res = await hass.config_entries.options.async_configure(
        res["flow_id"], _blokken({**OPTIES, "persoon": "person.anne"})
    )
    assert res["errors"] == {"persoon": "persoon_bestaat"} and tweede.unique_id == "person.sander"

    from homeassistant.helpers.storage import Store

    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_save({"x": 1})
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_load() is None


async def test_route_bij_de_goede_persoon(hass: HomeAssistant, basis, hass_ws_client):
    """Gedeelde agenda: met entry_id komt de route van die persoon, niet van de eerste."""
    entry, _, _ = await _installeer(hass)
    st = hass.states.get("sensor.reistijd_volgende_afspraak")
    assert st.attributes["entry_id"] == entry.entry_id
    a = st.attributes["afspraken"][0]
    ws = await hass_ws_client(hass)
    await ws.send_json(
        {"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "entry_id": "iemand-anders"}
    )
    res = await ws.receive_json()
    assert not res["success"]  # niet stilletjes de route van een ander
    await ws.send_json(
        {"id": 2, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "entry_id": entry.entry_id}
    )
    assert (await ws.receive_json())["success"]


async def test_nieuwe_afspraak_tijdens_ronde_blijft_zichtbaar(hass: HomeAssistant, basis):
    """Komt er tijdens een lange ronde een afspraak bij, dan ziet de volgende minuutcontrole hem nog."""
    entry, _, _ = await _installeer(hass)
    c = entry.runtime_data
    gezien = {("ander", "", "", "")}

    async def trage_route(*args, **kwargs):
        c._handtekening = gezien  # de minuutcontrole ziet midden in de ronde iets nieuws
        return _route()

    c._forceer = True
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(side_effect=trage_route)),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        await c.async_refresh()
    # Na de ronde: de handtekening is wat deze ronde las, zodat de volgende controle het verschil ziet.
    assert ("ander", "", "", "") not in c._handtekening


async def test_vlaamse_meldingen_op_de_kaart(hass: HomeAssistant, basis, hass_ws_client):
    """Een route door Vlaanderen krijgt de meldingen van het Verkeerscentrum, maar één keer opgehaald."""
    entry, _, _ = await _installeer(hass)
    c = entry.runtime_data
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    from custom_components.reistijd_afspraken.coordinator import sleutel

    k = sleutel(a["titel"], a["start"])
    lijn = [(51.10 + i * 0.01, 4.40 + i * 0.002) for i in range(20)]  # A12 richting Antwerpen
    c.details[k] = {
        **c.details[k],
        "punten": [list(p) for p in lijn],
        "wegnummers": [],
        "voortgang": [[0, 0], [19, 600]],
    }
    file = {
        "id": "vl-1",
        "bron": "Verkeerscentrum",
        "tekst": "File · 1,1 km",
        "niveau": 2,
        "icoon": "mdi:car-multiple",
        "werk": False,
        "begin": 0,
        "eind": 4102444800,
        "lijn": lijn[5:9],
        "vertraging": 0,
        "voorkeur": False,
    }
    # Een smalle GIPOD-zone (± 15 m breed) langs de route tussen punt 12 en 13: een straat met werk.
    (a0, b0), (a1, b1) = lijn[12], lijn[13]
    langs = [(a0 + (a1 - a0) * t, b0 + (b1 - b0) * t) for t in (0.2, 0.5)]
    ring = [
        (la, lo + d)
        for (la, lo), d in zip([langs[0], langs[1], langs[1], langs[0]], (-1e-4, -1e-4, 1e-4, 1e-4), strict=True)
    ]
    gipod_zone = {
        "type": "Feature",
        "geometry": {"type": "MultiPolygon", "coordinates": [[[[lo, la] for la, lo in [*ring, ring[0]]]]]},
        "properties": {
            "ZoneId": "z1",
            "Consequences": "Afgesloten in 1 rijrichting",
            "HindranceStart": "2020-01-01T00:00:00Z",
            "HindranceEnd": "2100-01-01T00:00:00Z",
        },
    }
    with (
        patch(f"{CC}.coordinator.vlaanderen.haal", AsyncMock(return_value=b"<x/>")) as haal,
        patch(f"{CC}.coordinator.vlaanderen.lees", return_value=[file]),
        patch(f"{CC}.coordinator.gipod.haal", AsyncMock(return_value=[{"features": [gipod_zone]}])) as haal_gipod,
        patch(f"{CC}.coordinator.meldingen.haal_tomtom", AsyncMock(return_value=[])),
        patch(f"{CC}.coordinator.autobahn.haal_weg", AsyncMock(return_value=[])),
    ):
        ws = await hass_ws_client(hass)
        for i in (1, 2):
            await ws.send_json({"id": i, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"]})
            res = await ws.receive_json()
            assert res["success"], res
            assert sorted((m["bron"], m["tekst"]) for m in res["result"]["meldingen"]) == [
                ("GIPOD", "Eén rijrichting afgesloten"),
                ("Verkeerscentrum", "File · 1,1 km"),
            ]
    haal.assert_called_once()  # binnen 5 minuten niet opnieuw
    haal_gipod.assert_called_once()  # binnen het uur niet opnieuw


async def test_franse_meldingen_op_de_kaart(hass: HomeAssistant, basis, hass_ws_client):
    """Een route door Frankrijk krijgt de meldingen van Bison Futé; een route door Nederland niet."""
    entry, _, _ = await _installeer(hass)
    c = entry.runtime_data
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    from custom_components.reistijd_afspraken.coordinator import sleutel

    k = sleutel(a["titel"], a["start"])
    lijn = [(49.10 - i * 0.01, 6.17) for i in range(20)]  # A31 van Metz naar het zuiden
    c.details[k] = {
        **c.details[k],
        "punten": [list(p) for p in lijn],
        "wegnummers": [],
        "voortgang": [[0, 0], [19, 600]],
    }
    werk = {
        "id": "bf-1",
        "bron": "Bison Futé",
        "tekst": "Rijstrook dicht · A31 Metz – Marly",
        "niveau": 1,
        "icoon": "mdi:cone",
        "werk": True,
        "begin": 0,
        "eind": 4102444800,
        "lijn": [lijn[5], lijn[8]],
        "koers": None,
        "vertraging": 0,
        "voorkeur": True,
    }
    with (
        patch(f"{CC}.coordinator.frankrijk.haal", AsyncMock(return_value=b"<x/>")) as haal,
        patch(f"{CC}.coordinator.frankrijk.lees", return_value=[werk]),
        patch(f"{CC}.coordinator.vlaanderen.haal", AsyncMock(return_value=None)) as vl,
        patch(f"{CC}.coordinator.meldingen.haal_tomtom", AsyncMock(return_value=[])),
        patch(f"{CC}.coordinator.autobahn.haal_weg", AsyncMock(return_value=[])),
    ):
        ws = await hass_ws_client(hass)
        await ws.send_json({"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"]})
        res = await ws.receive_json()
    assert res["success"], res
    assert [m["tekst"] for m in res["result"]["meldingen"]] == ["Rijstrook dicht · A31 Metz – Marly"]
    haal.assert_called_once()
    vl.assert_not_called()  # niet door Vlaanderen


async def test_belgische_meldingen_op_de_kaart(hass: HomeAssistant, basis, hass_ws_client):
    """Een route door Brussel en Wallonië krijgt de meldingen van Brussel Mobiliteit en Trafiroutes."""
    entry, _, _ = await _installeer(hass)
    c = entry.runtime_data
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    from custom_components.reistijd_afspraken.coordinator import sleutel

    k = sleutel(a["titel"], a["start"])
    # Van Brussel naar het zuiden, Wallonië in (richting Charleroi).
    lijn = [(50.85 - i * 0.02, 4.36) for i in range(20)]
    c.details[k] = {
        **c.details[k],
        "punten": [list(p) for p in lijn],
        "wegnummers": [],
        "voortgang": [[0, 0], [19, 600]],
    }
    basis_m = {"vertraging": 0, "eind": 4102444800, "begin": 0}
    bru = {
        **basis_m,
        "id": "bru-1",
        "bron": "Brussel Mobiliteit",
        "tekst": "Afgesloten · Louizalaan",
        "niveau": 3,
        "icoon": "mdi:cancel",
        "werk": True,
        "lijn": [lijn[1]],
        "voorkeur": True,
    }
    wa = {
        **basis_m,
        "id": "wa-1",
        "bron": "Trafiroutes",
        "tekst": "Rijstrook dicht · R0 Waterloo",
        "niveau": 1,
        "icoon": "mdi:cone",
        "werk": True,
        "lijn": [lijn[12]],
        "voorkeur": False,
    }
    with (
        patch(f"{CC}.coordinator.brussel.haal", AsyncMock(return_value={"features": []})) as haal_bru,
        patch(f"{CC}.coordinator.brussel.lees", return_value=[bru]),
        patch(f"{CC}.coordinator.wallonie.haal", AsyncMock(return_value={})) as haal_wa,
        patch(f"{CC}.coordinator.wallonie.lees", return_value=[wa]),
        patch(f"{CC}.coordinator.vlaanderen.haal", AsyncMock(return_value=None)),
        patch(f"{CC}.coordinator.gipod.haal", AsyncMock(return_value=None)),
        patch(f"{CC}.coordinator.frankrijk.haal", AsyncMock(return_value=None)) as fr,
        patch(f"{CC}.coordinator.meldingen.haal_tomtom", AsyncMock(return_value=[])),
        patch(f"{CC}.coordinator.autobahn.haal_weg", AsyncMock(return_value=[])),
    ):
        ws = await hass_ws_client(hass)
        for i in (1, 2):
            await ws.send_json({"id": i, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"]})
            res = await ws.receive_json()
            assert res["success"], res
            assert sorted(m["bron"] for m in res["result"]["meldingen"]) == ["Brussel Mobiliteit", "Trafiroutes"]
    haal_bru.assert_called_once()  # binnen een kwartier niet opnieuw
    haal_wa.assert_called_once()
    fr.assert_not_called()  # niet door Frankrijk


async def test_gemeten_snelheden_vlaanderen(hass: HomeAssistant, basis):
    """Door Vlaanderen: de meetpunten van het Verkeerscentrum tellen mee, samen met NDW; één keer opgehaald."""
    entry, _, _ = await _installeer(hass)
    od = entry.runtime_data.opendata
    route = Route(
        30, 25, 40.0, ["A12"], [(51.20 - i * 0.01, 4.40) for i in range(30)], [(i, i * 60) for i in range(30)]
    )
    miv_uit = {"ok": True, "extra": 4, "km": 12, "stukken": [{"van": 5, "tot": 9, "ndw": 400, "tomtom": 240}]}
    ndw_uit = {"ok": True, "extra": 3, "km": 8, "stukken": [{"van": 1, "tot": 3, "ndw": 300, "tomtom": 120}]}
    with (
        patch(f"{CC}.coordinator.vlaanderen_miv.haal", AsyncMock(return_value=b"<x/>")) as haal,
        patch(f"{CC}.coordinator.vlaanderen_miv.lees_config", return_value={"1": ("A0120002", 1.0, 51.1, 4.4)}),
        patch(f"{CC}.coordinator.vlaanderen_miv.lees_snelheden", return_value={"1": (50.0, 3)}),
        patch(f"{CC}.coordinator.vlaanderen_miv.vergelijk", return_value=miv_uit),
        patch.object(od, "_vergelijk_ndw", AsyncMock(return_value=None)),
    ):
        uit = await od.async_vergelijk(route)
        assert uit["bronnen"] == ["Verkeerscentrum"] and uit["extra"] == 4
        with patch.object(od, "_vergelijk_ndw", AsyncMock(return_value=ndw_uit)):
            uit = await od.async_vergelijk(route)
    assert uit["bronnen"] == ["NDW", "Verkeerscentrum"]
    assert (uit["extra"], uit["km"], [s["van"] for s in uit["stukken"]]) == (7, 20, [1, 5])
    assert haal.call_count == 2  # meetpunten en snelheden, de tweede keer uit het geheugen

    # Niet door Vlaanderen: niets opgehaald.
    utrecht = Route(
        30, 25, 40.0, ["A12"], [(52.09 - i * 0.01, 5.12) for i in range(30)], [(i, i * 60) for i in range(30)]
    )
    with (
        patch(f"{CC}.coordinator.vlaanderen_miv.haal", AsyncMock()) as haal,
        patch.object(od, "_vergelijk_ndw", AsyncMock(return_value=None)),
    ):
        assert await od.async_vergelijk(utrecht) is None
    haal.assert_not_called()


async def test_pauzes_instelbaar(hass: HomeAssistant, basis):
    """Pauzes uitgezet: een lange rit wordt meteen zonder kwartier pauze gerekend; weer aan: met."""
    entry, _, _ = await _installeer(hass)
    lang = _route(150, 150)

    def eerste():
        return hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]

    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=lang)),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        await hass.services.async_call(DOMAIN, "herberekenen", blocking=True)
        await hass.async_block_till_done()
        met = eerste()
        assert met["pauze_extra"] == 15

        hass.config_entries.async_update_entry(entry, options={**OPTIES, "pauzes": False})
        await hass.async_block_till_done()
        zonder = eerste()
        assert "pauze_extra" not in zonder and zonder["minuten"] == met["minuten"] - 15

        hass.config_entries.async_update_entry(entry, options={**OPTIES, "pauzes": True})
        await hass.async_block_till_done()
        assert eerste()["pauze_extra"] == 15


async def test_herladen_na_opstarten_zonder_listenerfout(hass: HomeAssistant, basis, caplog):
    """Ingesteld tijdens het opstarten en daarna herladen: geen 'Unable to remove unknown job listener'."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
    from homeassistant.core import CoreState

    hass.set_state(CoreState.not_running)
    entry, _, _ = await _installeer(hass)
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert "Unable to remove unknown job listener" not in caplog.text


def _met_eindtijd(hass, start, uur=2):
    async def get_events(call) -> ServiceResponse:
        return {
            "calendar.prive": {
                "events": [
                    {
                        "summary": "Kerstdiner",
                        "start": start.isoformat(),
                        "end": (start + timedelta(hours=uur)).isoformat(),
                        "location": "Tellegenlaan 3, 6814 BT Arnhem, Nederland",
                    }
                ]
            },
        }

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)


async def test_terugreis(hass: HomeAssistant, basis, hass_ws_client, freezer):
    start = basis["start"]
    _met_eindtijd(hass, start)
    entry, tt, _ = await _installeer(hass)
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    terug = a["terug"]
    # Vertrek 5 minuten na het einde (19:00), vooruit gerekend vanaf dat moment, naar huis.
    assert terug["vertrek"] == (start + timedelta(hours=2, minutes=5)).isoformat()
    assert terug["naar"] == {"lat": THUIS[0], "lon": THUIS[1]}
    aanroep = [c for c in tt.call_args_list if c.kwargs.get("vertrek")]
    assert aanroep and aanroep[0].args[2] == (NAAR["lat"], NAAR["lon"])
    vertrek = hass.states.get("sensor.reistijd_vertrek").attributes
    assert vertrek["thuis"] == terug["thuis"] and vertrek["terug_minuten"] == terug["minuten"]

    ws = await hass_ws_client(hass)
    await ws.send_json(
        {"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "richting": "terug"}
    )
    res = await ws.receive_json()
    assert res["success"], res
    assert res["result"]["afspraak"]["richting"] == "terug"
    assert res["result"]["afspraak"]["aankomst"] == terug["thuis"]
    assert len(res["result"]["punten"]) == 37

    # Tijdens de afspraak: hij blijft in de lijst (nu met de terugreis als hoofdzaak).
    freezer.move_to(start + timedelta(minutes=30))
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    lijst = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"]
    assert lijst and lijst[0]["titel"] == "Kerstdiner" and lijst[0]["terug"]
    # Ruim na thuiskomst: weg.
    freezer.move_to(start + timedelta(hours=5))
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    assert hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"] == []


async def test_terugreis_uit(hass: HomeAssistant, basis, hass_ws_client):
    _met_eindtijd(hass, basis["start"])
    await _installeer(hass, {**OPTIES, "terugreis": False})
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    assert "terug" not in a and "eind" not in a
    assert hass.states.get("sensor.reistijd_vertrek").attributes["thuis"] is None
    ws = await hass_ws_client(hass)
    await ws.send_json(
        {"id": 1, "type": f"{DOMAIN}/route", "titel": a["titel"], "start": a["start"], "richting": "terug"}
    )
    assert not (await ws.receive_json())["success"]


async def test_terugreis_op_verzoek(hass: HomeAssistant, basis, hass_ws_client):
    """Een afspraak verder weg krijgt geen terugreis in de lijst, maar wel als de kaart erom vraagt."""
    start = basis["start"]
    later = start + timedelta(days=1)

    async def get_events(call) -> ServiceResponse:
        return {
            "calendar.prive": {
                "events": [
                    {
                        "summary": titel,
                        "start": s.isoformat(),
                        "end": (s + timedelta(hours=1)).isoformat(),
                        "location": "Tellegenlaan 3, 6814 BT Arnhem, Nederland",
                    }
                    for titel, s in (("Kerstdiner", start), ("Tweede kerstdag", later))
                ]
            },
        }

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    entry, _, _ = await _installeer(hass)
    lijst = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"]
    assert lijst[0].get("terug") and "terug" not in lijst[1]
    assert lijst[1]["eind"] == (later + timedelta(hours=1)).isoformat()
    ws = await hass_ws_client(hass)
    with patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())) as tt:
        for i in (1, 2):
            await ws.send_json(
                {
                    "id": i,
                    "type": f"{DOMAIN}/route",
                    "titel": lijst[1]["titel"],
                    "start": lijst[1]["start"],
                    "richting": "terug",
                }
            )
            res = await ws.receive_json()
            assert res["success"], res
            assert res["result"]["afspraak"]["vertrek"] == (later + timedelta(hours=1, minutes=5)).isoformat()
            assert len(res["result"]["punten"]) == 37
    # Eén terugreis (vanaf het adres) en één nachtroute voor de drukte; de tweede keer uit het geheugen.
    terugvragen = [
        c for c in tt.call_args_list if c.args[2] == (NAAR["lat"], NAAR["lon"]) and c.kwargs.get("aankomst") is None
    ]
    assert len([c for c in terugvragen if c.kwargs.get("vertrek") and c.kwargs["vertrek"].hour != 3]) == 1
    assert tt.call_count == 2


async def test_terugreis_met_ander_vervoer(hass: HomeAssistant, basis, hass_ws_client):
    """De vervoerwissel op de kaart geldt ook terug: de integratie rekent de terugreis met dat vervoer."""
    _met_eindtijd(hass, basis["start"])
    await _installeer(hass)
    a = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]
    fietsroute = Route(95, 95, 33.0, ["Fietspad"], [(NAAR["lat"], NAAR["lon"]), THUIS], bron="Valhalla")
    ws = await hass_ws_client(hass)
    with patch(f"{CC}.coordinator.valhalla.bereken_fietsroute", AsyncMock(return_value=fietsroute)) as fiets:
        await ws.send_json(
            {
                "id": 1,
                "type": f"{DOMAIN}/route",
                "titel": a["titel"],
                "start": a["start"],
                "richting": "terug",
                "vervoer": "fiets",
            }
        )
        res = await ws.receive_json()
    assert res["success"], res
    reis = res["result"]["afspraak"]
    assert reis["vervoer"] == "fiets" and reis["minuten"] == 95 and reis["richting"] == "terug"
    assert fiets.call_args.args[1] == (NAAR["lat"], NAAR["lon"])  # van het adres naar huis
    # De terugreis met de auto in de lijst blijft gewoon staan.
    assert hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]["terug"]["vervoer"] == "auto"


async def test_afspraken_achter_elkaar(hass: HomeAssistant, basis, hass_ws_client):
    """Twee klanten op een dag: de tweede rekent vanaf de eerste, met een waarschuwing als het te krap is."""
    dag = basis["start"].replace(hour=10)
    klant_b = {"lat": 52.2215, "lon": 6.8937, "naam": "Hengelosestraat 1, Enschede"}

    async def get_events(call) -> ServiceResponse:
        return {
            "calendar.prive": {
                "events": [
                    {
                        "summary": "Klant A",
                        "start": dag.isoformat(),
                        "end": (dag + timedelta(hours=2)).isoformat(),
                        "location": "Tellegenlaan 3, 6814 BT Arnhem",
                    },
                    {
                        "summary": "Klant B",
                        "start": (dag + timedelta(hours=2, minutes=30)).isoformat(),
                        "end": (dag + timedelta(hours=4)).isoformat(),
                        "location": "Hengelosestraat 1, Enschede",
                    },
                ]
            },
        }

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)

    async def zoek(_sessie, adres, **_kw):
        return klant_b if "Enschede" in adres else NAAR

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"api_key": SLEUTEL},
        options={**OPTIES, "keten_agendas": ["calendar.prive"]},
        unique_id="person.sander",
    )
    entry.add_to_hass(hass)
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())) as tt,
        patch(f"{CC}.coordinator.pdok.zoek_adres", side_effect=zoek),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    a, b = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"]
    # Klant B: vanaf Klant A, niet van huis.
    assert b["vanaf"] == "Klant A" and not b["vanaf_huis"]
    assert b["van"] == {"lat": NAAR["lat"], "lon": NAAR["lon"]}
    assert any(
        c.args[2] == (NAAR["lat"], NAAR["lon"]) and c.args[3] == (klant_b["lat"], klant_b["lon"])
        for c in tt.call_args_list
    )
    # 20 min tussen einde en aankomst, 32 min rijden: 12 min te laat, vertrek bij het einde van Klant A.
    assert b["minuten"] == 32 and b["krap"] == 12
    assert b["vertrek"] == (dag + timedelta(hours=2)).isoformat()
    # Klant A: geen terugreis naar huis, wel door naar Klant B; de terugreis komt na Klant B.
    assert a["door_naar"] == "Klant B" and a["door_naar_start"] == b["start"] and "terug" not in a
    assert b["terug"]["van"] == {"lat": klant_b["lat"], "lon": klant_b["lon"]}
    # Met de fiets (de vervoerwissel op de kaart): ook vanaf Klant A, en nog krapper.
    fietsroute = Route(
        80, 80, 20.0, ["Fietspad"], [(NAAR["lat"], NAAR["lon"]), (klant_b["lat"], klant_b["lon"])], bron="Valhalla"
    )
    ws = await hass_ws_client(hass)
    with patch(f"{CC}.coordinator.valhalla.bereken_fietsroute", AsyncMock(return_value=fietsroute)) as fiets:
        await ws.send_json(
            {"id": 9, "type": f"{DOMAIN}/route", "titel": "Klant B", "start": b["start"], "vervoer": "fiets"}
        )
        res = await ws.receive_json()
    assert res["success"], res
    alt = res["result"]["afspraak"]
    assert fiets.call_args.args[1] == (NAAR["lat"], NAAR["lon"])
    assert alt["vanaf"] == "Klant A" and alt["krap"] == 60  # 20 min tijd, 80 min fietsen
    assert alt["vertrek"] == (dag + timedelta(hours=2)).isoformat()
    # Met het OV: ook vanaf Klant A; de reis kan pas na het einde van Klant A beginnen.
    t0 = dag + timedelta(hours=1, minutes=45)
    ovreis = Route(
        50,
        50,
        60.0,
        ["Trein"],
        [(NAAR["lat"], NAAR["lon"]), (klant_b["lat"], klant_b["lon"])],
        bron="Transitous",
        vertrek=t0,
        aankomst=t0 + timedelta(minutes=50),
    )
    with patch(f"{CC}.coordinator.transitous.bereken_ov", AsyncMock(return_value=ovreis)) as ov:
        await ws.send_json(
            {"id": 11, "type": f"{DOMAIN}/route", "titel": "Klant B", "start": b["start"], "vervoer": "ov"}
        )
        res = await ws.receive_json()
    assert res["success"], res
    alt = res["result"]["afspraak"]
    assert ov.call_args.args[1] == (NAAR["lat"], NAAR["lon"])
    assert alt["vervoer"] == "ov" and alt["vanaf"] == "Klant A"
    assert alt["krap"] == 15 and alt["vertrek"] == (dag + timedelta(hours=2)).isoformat()
    # Toch naar huis na Klant A? Op de kaart blijft Terug te kiezen: dan rekent hij hem op verzoek.
    with patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())):
        await ws.send_json(
            {"id": 12, "type": f"{DOMAIN}/route", "titel": "Klant A", "start": a["start"], "richting": "terug"}
        )
        res = await ws.receive_json()
    assert res["success"], res
    assert res["result"]["afspraak"]["naar"] == {"lat": THUIS[0], "lon": THUIS[1]}


async def test_achter_elkaar_uit_zonder_agenda(hass: HomeAssistant, basis):
    """Zonder de optie rekent elke afspraak gewoon vanaf huis."""
    dag = basis["start"].replace(hour=10)

    async def get_events(call) -> ServiceResponse:
        return {
            "calendar.prive": {
                "events": [
                    {
                        "summary": t,
                        "start": s.isoformat(),
                        "end": (s + timedelta(hours=1)).isoformat(),
                        "location": "Tellegenlaan 3, 6814 BT Arnhem",
                    }
                    for t, s in (("Klant A", dag), ("Klant B", dag + timedelta(hours=1, minutes=15)))
                ]
            },
        }

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    await _installeer(hass)
    lijst = hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"]
    assert all("vanaf" not in a and "door_naar" not in a for a in lijst)


async def test_popup_openen_vanuit_automatisering(
    hass: HomeAssistant, basis, hass_ws_client, hass_read_only_access_token
):
    """De acties popup_openen en popup_sluiten bereiken alleen de genoemde browsers en personen, ook als gewone gebruiker."""
    entry, _, _ = await _installeer(hass)
    keuken = await hass_ws_client(hass, hass_read_only_access_token)  # wandtablet zonder beheerrechten
    gang = await hass_ws_client(hass)  # zonder browser_mod
    ander = await hass_ws_client(hass)  # kaart van een andere persoon
    await keuken.send_json(
        {"id": 1, "type": f"{DOMAIN}/popup", "browser_id": "keuken_tablet", "entry_id": entry.entry_id}
    )
    await gang.send_json({"id": 1, "type": f"{DOMAIN}/popup", "entry_id": entry.entry_id})
    await ander.send_json({"id": 1, "type": f"{DOMAIN}/popup", "browser_id": "keuken_tablet", "entry_id": "x"})
    for ws in (keuken, gang, ander):
        assert (await ws.receive_json())["success"]

    pings = iter(range(100, 200))

    async def ontvangen(ws):
        """Het eerstvolgende popup-bericht, of None. Een ping erachter: komt de pong eerst, dan kwam er niets."""
        await ws.send_json({"id": next(pings), "type": "ping"})
        bericht = await ws.receive_json()
        if bericht["type"] == "pong":
            return None
        assert (await ws.receive_json())["type"] == "pong"
        return bericht

    # Alleen de keuken-tablet, en alleen de kaarten van deze persoon.
    await hass.services.async_call(
        DOMAIN,
        "popup_openen",
        {"browser_id": "keuken_tablet", "entity_id": "sensor.reistijd_vertrek", "sluiten_na": 600},
        blocking=True,
    )
    bericht = await ontvangen(keuken)
    assert bericht["type"] == "event" and bericht["event"]["sluiten_na"] == 600 and bericht["event"]["id"]
    assert bericht["event"]["actie"] == "openen"
    assert await ontvangen(gang) is None
    assert await ontvangen(ander) is None

    # Zonder browser_id en entiteit: elk scherm.
    await hass.services.async_call(DOMAIN, "popup_openen", {}, blocking=True)
    for ws in (keuken, gang, ander):
        assert (await ontvangen(ws))["event"]["sluiten_na"] == 0

    # Een pagina zonder kaart abonneert zonder persoon: krijgt het bericht met de entry_id en de gekozen afspraak.
    pagina = await hass_ws_client(hass)
    await pagina.send_json({"id": 1, "type": f"{DOMAIN}/popup", "browser_id": "keuken_tablet"})
    assert (await pagina.receive_json())["success"]
    await hass.services.async_call(
        DOMAIN,
        "popup_openen",
        {"browser_id": "keuken_tablet", "entity_id": "sensor.reistijd_vertrek", "titel": "Kerstdiner"},
        blocking=True,
    )
    bericht = (await ontvangen(pagina))["event"]
    assert bericht["entry_id"] == [entry.entry_id] and bericht["titel"] == "Kerstdiner" and bericht["start"] is None
    assert (await ontvangen(keuken))["event"]["titel"] == "Kerstdiner"
    assert await ontvangen(ander) is None

    # Weer sluiten, alleen op de keuken-tablet.
    await hass.services.async_call(DOMAIN, "popup_sluiten", {"browser_id": ["keuken_tablet"]}, blocking=True)
    assert (await ontvangen(keuken))["event"]["actie"] == "sluiten"
    assert await ontvangen(gang) is None
    assert (await ontvangen(ander))["event"]["actie"] == "sluiten"  # zelfde browser, geen persoon genoemd


async def test_agenda_items_zonder_adres(hass: HomeAssistant, basis):
    """Met de optie staan agenda-items zonder adres als vermelding in een eigen attribuut; zonder niet."""
    start = basis["start"]
    events = [
        {
            "summary": "Kerstdiner",
            "start": start.isoformat(),
            "end": start.isoformat(),
            "location": "Tellegenlaan 3, Arnhem",
        },
        {"summary": "Bellen met Kees", "start": (start - timedelta(hours=3)).isoformat(), "end": start.isoformat()},
        {"summary": "Verjaardag oma", "start": start.date().isoformat(), "end": start.date().isoformat()},
        {"summary": "Thuiswerken", "start": (start - timedelta(hours=8)).isoformat()},
    ]

    async def get_events(call) -> ServiceResponse:
        return {"calendar.prive": {"events": events}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    entry, _, _ = await _installeer(hass, {**OPTIES, "zonder_adres": True})
    st = hass.states.get("sensor.reistijd_volgende_afspraak")
    assert [a["titel"] for a in st.attributes["afspraken"]] == ["Kerstdiner"]
    assert [(v["titel"], v.get("hele_dag", False)) for v in st.attributes["zonder_adres"]] == [
        ("Verjaardag oma", True),
        ("Bellen met Kees", False),
    ]  # Thuiswerken is een uitgesloten titel

    # Binnen een minuut bij: een nieuw item zonder adres, zonder nieuwe ronde.
    events.append({"summary": "Kapper bellen", "start": (start - timedelta(hours=1)).isoformat()})
    c = entry.runtime_data
    with patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())) as tt:
        await c.async_kijk_agenda()
        await hass.async_block_till_done()
        assert tt.call_count == 0
    st = hass.states.get("sensor.reistijd_volgende_afspraak")
    assert [v["titel"] for v in st.attributes["zonder_adres"]][-1] == "Kapper bellen"

    # Optie uit: leeg.
    hass.config_entries.async_update_entry(entry, options={**OPTIES, "zonder_adres": False})
    await hass.async_block_till_done()
    with patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())):
        await hass.services.async_call(DOMAIN, "herberekenen", blocking=True)
        await hass.async_block_till_done()
    assert hass.states.get("sensor.reistijd_volgende_afspraak").attributes["zonder_adres"] == []
