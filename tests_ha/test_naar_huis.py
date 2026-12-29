"""Nu naar huis: de reistijd vanaf waar je bent, ook met een lege agenda."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_capture_events, async_fire_time_changed

from custom_components.reistijd_afspraken.bronnen.tomtom import TomTomFout
from custom_components.reistijd_afspraken.const import DOMAIN, EVENT_NAAR_HUIS

from .test_integratie import CC, NAAR, OPTIES, THUIS, _blokken, _installeer, _route, basis  # noqa: F401
from .test_laadtijd_blueprints import _automatisering, meldingen, telefoon  # noqa: F401

WERK = (52.2, 5.9)
AAN = {
    "naar_huis_aan": True,
    "naar_huis_dagen": ["ma", "di", "wo", "do", "vr"],
    "naar_huis_van": "08:00:00",
    "naar_huis_tot": "18:00:00",
    "naar_huis_interval": 15,
    "naar_huis_vertraging": 10,
    "naar_huis_vervoer": "auto",
}
SENSOR = "sensor.reistijd_naar_huis"


def _plek(hass, plek, staat="not_home"):
    hass.states.async_set("person.sander", staat, {"latitude": plek[0], "longitude": plek[1]} if plek else {})


@pytest.fixture
async def op_werk(hass: HomeAssistant, basis):  # noqa: F811
    _plek(hass, WERK)
    return basis


async def _later(hass, freezer, verder, **route):
    """Zoveel minuten verder; geeft de TomTom-vragen vanaf het werk terug."""
    freezer.tick(timedelta(minutes=verder))
    fout = route.pop("fout", None)
    tt = AsyncMock(side_effect=fout) if fout else AsyncMock(return_value=_route(**route))
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", tt),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done(wait_background_tasks=True)
    return [c for c in tt.call_args_list if c.args[2] == WERK and c.args[3] == THUIS and c.kwargs.get("verkeer", True)]


async def test_standaard_uit(hass: HomeAssistant, op_werk):
    _, tt, _ = await _installeer(hass)
    assert hass.states.get(SENSOR) is None
    assert hass.states.get("sensor.reistijd_volgende_afspraak").attributes["naar_huis"] is None
    assert not [c for c in tt.call_args_list if c.args[2] == WERK]


async def test_reistijd_naar_huis_met_lege_agenda(hass: HomeAssistant, op_werk, freezer):
    with patch(f"{CC}.coordinator.ReistijdCoordinator._lees_kandidaten", AsyncMock(return_value=[])):
        await _installeer(hass, {**OPTIES, **AAN})
        assert hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"] == []
        st = hass.states.get(SENSOR)
        assert st.state == "32"
        assert (st.attributes["vertraging"], st.attributes["percentage"]) == (7, 28)
        assert st.attributes["thuis"] == "2026-12-14T12:32:00+01:00"
        assert not {"van", "naar", "latitude"} & set(st.attributes)  # je locatie staat er niet in

        # Pas na een kwartier weer een vraag aan TomTom.
        assert await _later(hass, freezer, 5) == []
        assert len(await _later(hass, freezer, 10, minuten=40)) == 1
        assert hass.states.get(SENSOR).state == "40"

        # Eén mislukte keer: de vorige blijft staan; blijft het mislukken, dan liever niets.
        await _later(hass, freezer, 15, fout=TomTomFout("storing"))
        assert hass.states.get(SENSOR).state == "40"
        await _later(hass, freezer, 15, fout=TomTomFout("storing"))
        await _later(hass, freezer, 15, fout=TomTomFout("storing"))
        assert hass.states.get(SENSOR).state == "unknown"


async def test_thuis_onbekend_en_buiten_tijden(hass: HomeAssistant, op_werk, freezer):
    await _installeer(hass, {**OPTIES, **AAN})
    assert hass.states.get(SENSOR).state == "32"
    _plek(hass, THUIS, "home")
    await _later(hass, freezer, 1)
    assert hass.states.get(SENSOR).state == "unknown"
    # Weer weg: meteen rekenen, niet eerst een kwartier wachten.
    _plek(hass, WERK)
    assert len(await _later(hass, freezer, 1)) == 1
    assert hass.states.get(SENSOR).state == "32"
    _plek(hass, None)
    await _later(hass, freezer, 1)
    assert hass.states.get(SENSOR).state == "unknown"
    _plek(hass, WERK)
    await _later(hass, freezer, 1)
    assert hass.states.get(SENSOR).state == "32"
    # Na 18:00 niet meer.
    assert await _later(hass, freezer, 6 * 60) == []
    assert hass.states.get(SENSOR).state == "unknown"


async def test_event_eenmaal_en_niet_opnieuw_na_herladen(hass: HomeAssistant, op_werk, freezer):
    events = async_capture_events(hass, EVENT_NAAR_HUIS)
    entry, _, _ = await _installeer(hass, {**OPTIES, **AAN})
    assert events == []  # 7 minuten is onder de grens
    await _later(hass, freezer, 15, minuten=37)
    await _later(hass, freezer, 15, minuten=38)
    assert [(e.data["soort"], e.data["vertraging"]) for e in events] == [("vertraging", 12)]
    assert events[0].data["persoon"] == "person.sander" and events[0].data["route"]

    # Herstart met dezelfde file: niet nog eens melden.
    with patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route(minuten=38))):
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get(SENSOR).state == "38" and len(events) == 1
    await _later(hass, freezer, 15, minuten=50)
    await _later(hass, freezer, 15, minuten=26)
    assert [e.data["soort"] for e in events] == ["vertraging", "erger", "voorbij"]


async def test_route_op_de_kaart(hass: HomeAssistant, op_werk, hass_ws_client):
    entry, _, _ = await _installeer(hass, {**OPTIES, **AAN})
    ws = await hass_ws_client(hass)
    with patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())):
        await ws.send_json_auto_id({"type": "reistijd_afspraken/naar_huis", "entry_id": entry.entry_id})
        uit = (await ws.receive_json())["result"]
    assert uit["afspraak"]["naar_huis"] and uit["afspraak"]["naar"]["lat"] == round(THUIS[0], 5)
    assert len(uit["punten"]) == 37 and uit["secties"] and "drukte" in uit
    assert "voortgang" not in uit
    # Met de fiets: zelfde punten, geen vertraging.
    fiets = _route(minuten=95, rustig=95)
    fiets.bron = "Valhalla"
    with (
        patch(f"{CC}.coordinator.valhalla.bereken_fietsroute", AsyncMock(return_value=fiets)) as vh,
        patch(f"{CC}.coordinator.ReistijdCoordinator._buienradar", AsyncMock(return_value=[])),
    ):
        for _ in range(2):
            await ws.send_json_auto_id({"type": "reistijd_afspraken/naar_huis", "vervoer": "fiets"})
            uit = (await ws.receive_json())["result"]
    assert uit["afspraak"]["vervoer"] == "fiets" and uit["afspraak"]["vertraging"] is None
    assert vh.await_count == 1
    # Thuis is er geen reis.
    _plek(hass, THUIS, "home")
    await entry.runtime_data.naar_huis.async_tik()
    await ws.send_json_auto_id({"type": "reistijd_afspraken/naar_huis"})
    assert (await ws.receive_json())["error"]["code"] == "niet_gevonden"


async def test_instellen_en_weer_uitzetten(hass: HomeAssistant, op_werk):
    entry, _, _ = await _installeer(hass)

    async def zet(**naar_huis):
        res = await hass.config_entries.options.async_init(entry.entry_id)
        with patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())):
            res = await hass.config_entries.options.async_configure(
                res["flow_id"], {**_blokken(OPTIES), "naar_huis": {**AAN, **naar_huis}}
            )
            await hass.async_block_till_done()
        return res

    assert (await zet(naar_huis_dagen=[]))["errors"] == {"base": "naar_huis_dagen"}
    assert (await zet(naar_huis_tot="08:00:00"))["errors"] == {"base": "naar_huis_tijden"}
    assert (await zet(naar_huis_percentage=25.0))["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {**OPTIES, **AAN, "naar_huis_percentage": 25}
    assert hass.states.get(SENSOR).state == "32"
    # Uitgezet: de sensor verdwijnt helemaal.
    await zet(naar_huis_aan=False)
    assert hass.states.get(SENSOR) is None and er.async_get(hass).async_get(SENSOR) is None


async def test_diagnose(hass: HomeAssistant, op_werk):
    from custom_components.reistijd_afspraken.diagnostics import async_get_config_entry_diagnostics

    entry, _, _ = await _installeer(hass, {**OPTIES, **AAN})
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["naar_huis"]["minuten"] == 32
    for prive in (str(WERK[1]), str(THUIS[0]), "Dorpsstraat"):
        assert prive not in str(diag), prive


async def test_blueprint(hass: HomeAssistant, op_werk, freezer, meldingen, telefoon):  # noqa: F811
    entry, _, _ = await _installeer(hass, {**OPTIES, **AAN})
    await _automatisering(hass, "vertraging_naar_huis", {"telefoon": telefoon.id})
    await _later(hass, freezer, 15, minuten=37)
    await _later(hass, freezer, 15, minuten=26)  # voorbij: standaard geen melding
    assert [m["title"] for m in meldingen] == ["Naar huis: 12 min vertraging"]
    assert meldingen[0]["message"].startswith("Vertrek je nu, dan ben je om 12:52 thuis (37 min via ")
    uri = meldingen[0]["data"]["actions"][0]["uri"]
    assert f"destination={THUIS[0]},{THUIS[1]}&" in uri
    # Een andere persoon met de integratie: niet voor deze telefoon.
    hass.bus.async_fire(EVENT_NAAR_HUIS, {"soort": "vertraging", "config_entry_id": "ander"})
    await hass.async_block_till_done()
    assert len(meldingen) == 1 and entry.entry_id


async def test_omrijden_telt_als_vertraging(hass: HomeAssistant, op_werk, freezer, meldingen, telefoon):  # noqa: F811
    """TomTom stuurt je om een file heen: 45 rustige minuten in plaats van de gewone 30."""
    om, gewoon = _route(minuten=45, rustig=45), _route(minuten=33, rustig=30)
    om.wegen, gewoon.wegen = ["A27"], ["A28", "A12"]
    normaal = []

    async def tt(_s, _k, van, _naar, *, verkeer=True, **kw):
        if verkeer:
            return om
        normaal.append((van, kw["vertrek"]))
        if len(normaal) == 1:
            raise TomTomFout("storing")
        return gewoon

    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", tt),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
        patch(f"{CC}.coordinator.ReistijdCoordinator._lees_kandidaten", AsyncMock(return_value=[])),
    ):
        entry = MockConfigEntry(domain=DOMAIN, data={"api_key": "x"}, options={**OPTIES, **AAN}, unique_id="p")
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        await _automatisering(hass, "vertraging_naar_huis", {"telefoon": telefoon.id})
        # De normale route lukte niet: dan gewoon zonder die vergelijking.
        st = hass.states.get(SENSOR)
        assert (st.state, st.attributes["vertraging"], st.attributes["omweg"]) == ("45", 0, 0)

        async def verder():
            freezer.tick(timedelta(minutes=15))
            async_fire_time_changed(hass, dt_util.utcnow())
            await hass.async_block_till_done(wait_background_tasks=True)

        await verder()
        st = hass.states.get(SENSOR)
        assert (st.attributes["vertraging"], st.attributes["percentage"], st.attributes["omweg"]) == (15, 50, 15)
        assert (st.attributes["route"], st.attributes["normale_route"]) == ("A27", "A28; A12")
        assert meldingen[0]["title"] == "Naar huis: 15 min vertraging"
        assert meldingen[0]["message"].endswith("(45 min via A27). Omrijden is nu sneller dan via A28; A12.")
        # De eerstvolgende zondagochtend, en per plek maar één keer gevraagd.
        assert normaal[1][1].isoformat() == "2026-12-20T08:00:00+01:00"
        await verder()
        assert len(normaal) == 2
        _plek(hass, (WERK[0] + 0.02, WERK[1]))
        await verder()
        assert len(normaal) == 3


async def test_veer_en_veren_vermijden(hass: HomeAssistant, op_werk, meldingen, telefoon):  # noqa: F811
    """Een veer staat in de sensoren en meldingen; omzetten rekent bewaarde routes opnieuw."""

    async def tt(*_a, zonder_veren=False, **_kw):
        route = _route(minuten=60 if zonder_veren else 40)
        route.veer, route.zonder_veren = not zonder_veren, zonder_veren
        return route

    def eerste():
        return hass.states.get("sensor.reistijd_volgende_afspraak").attributes["afspraken"][0]

    entry = MockConfigEntry(domain=DOMAIN, data={"api_key": "x"}, options={**OPTIES, **AAN}, unique_id="p")
    entry.add_to_hass(hass)
    await _automatisering(hass, "vertraging_naar_huis", {"telefoon": telefoon.id})
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", tt),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        a = eerste()
        assert a["veer"] and "zonder_veren" not in a
        assert hass.states.get("sensor.reistijd_vertrek").attributes["veer"] is True
        assert hass.states.get(SENSOR).attributes["veer"] is True

        hass.config_entries.async_update_entry(entry, options={**entry.options, "veren_vermijden": True})
        await hass.async_block_till_done(wait_background_tasks=True)
        b = eerste()
        assert "veer" not in b and b["zonder_veren"] and b["minuten"] > a["minuten"]
        assert hass.states.get("sensor.reistijd_vertrek").attributes["veer"] is False
        assert hass.states.get(SENSOR).attributes["veer"] is False
        hass.config_entries.async_update_entry(entry, options={**entry.options, "veren_vermijden": False})
        await hass.async_block_till_done(wait_background_tasks=True)
        assert eerste()["veer"]
    hass.bus.async_fire(
        EVENT_NAAR_HUIS,
        {
            "soort": "vertraging", "config_entry_id": entry.entry_id, "vertraging": 15, "minuten": 40, "route": "N57",
            "thuis": "2026-12-14T12:40:00+01:00", "naar": {"lat": 1, "lon": 2}, "veer": True,
        },
    )  # fmt: skip
    await hass.async_block_till_done()
    assert "(40 min via N57, met veer)." in meldingen[-1]["message"]


async def test_vertrekmelding_noemt_het_veer(hass: HomeAssistant, op_werk, meldingen, telefoon):  # noqa: F811
    entry, _, _ = await _installeer(hass)
    await _automatisering(hass, "vertrekmelding", {"telefoon": telefoon.id})
    gegevens = {
        "titel": "Eiland", "adres": "Den Burg", "vervoer": "auto", "minuten": 90,
        "vertrek": "2026-12-14T12:00:00+01:00", "persoon": "person.sander", "config_entry_id": entry.entry_id,
    }  # fmt: skip
    for extra in ({"veer": True}, {"veer": None}, {}):
        hass.bus.async_fire("reistijd_afspraken_vertrekken", {**gegevens, **extra})
        await hass.async_block_till_done()
    assert [m["message"] for m in meldingen] == [
        "Rijden: 90 min met een veer naar Den Burg",
        "Rijden: 90 min naar Den Burg",
        "Rijden: 90 min naar Den Burg",
    ]
