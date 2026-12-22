"""Laadtijd in de vertrektijd, en de blueprints met echte automatiseringen."""

import shutil
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import template
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    MockPlatform,
    async_fire_time_changed,
    async_mock_service,
    mock_integration,
    mock_platform,
)

from .test_integratie import CC, NAAR, OPTIES, _installeer, _met_eindtijd, _route, basis  # noqa: F401

BLUEPRINTS = Path(__file__).parent.parent / "blueprints/automation/reistijd_afspraken"


async def _ronde(entry, **route):
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route(**route))) as tt,
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        await entry.runtime_data.async_refresh()
        await entry.runtime_data.hass.async_block_till_done()
    return entry.runtime_data.data["afspraken"][0], tt


async def test_laadtijd_in_vertrektijd(hass: HomeAssistant, basis, freezer):  # noqa: F811
    """Met een bijna lege auto eerder weg; elke ronde hetzelfde, en uit te zetten."""
    freezer.move_to(basis["start"] - timedelta(hours=8))
    hass.states.async_set("sensor.auto", "20", {"unit_of_measurement": "km"})
    entry, _, _ = await _installeer(hass, {**OPTIES, "auto_bereik_sensor": "sensor.auto"})
    a = entry.runtime_data.data["afspraken"][0]
    assert a["laden"]["status"] == "heenreis" and a["laadtijd"] == 10
    rit = a["minuten"] - 10
    vertrek = datetime.fromisoformat(a["aankomst"]) - timedelta(minutes=a["minuten"])
    assert datetime.fromisoformat(a["vertrek"]) == vertrek
    assert hass.states.get("sensor.reistijd_vertrek").attributes["laadtijd"] == 10
    for _ in range(3):  # hergebruikt, en het laden telt niet dubbel
        b, tt = await _ronde(entry)
        assert (b["minuten"], b["vertrek"]) == (a["minuten"], a["vertrek"]) and not tt.called
    # Opgeladen: weer gewoon.
    hass.states.async_set("sensor.auto", "300", {"unit_of_measurement": "km"})
    c, _ = await _ronde(entry)
    assert c["minuten"] == rit and "laadtijd" not in c
    hass.states.async_set("sensor.auto", "20", {"unit_of_measurement": "km"})
    with (
        patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
        patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
    ):
        hass.config_entries.async_update_entry(entry, options={**entry.options, "laadtijd": False})
        await hass.async_block_till_done()
    d = entry.runtime_data.data["afspraken"][0]
    assert d["minuten"] == rit and "laadtijd" not in d and d["laden"]["status"] == "heenreis"


async def test_laadtijd_blijft_na_vertrek(hass: HomeAssistant, basis, freezer):  # noqa: F811
    """Onderweg loopt de sensor leeg: de laadtijd verandert dan niet meer."""
    freezer.move_to(basis["start"] - timedelta(hours=8))
    hass.states.async_set("sensor.auto", "30", {"unit_of_measurement": "km"})
    entry, _, _ = await _installeer(hass, {**OPTIES, "auto_bereik_sensor": "sensor.auto"}, route=_route(300, 290))
    a = entry.runtime_data.data["afspraken"][0]
    vertrek, was = datetime.fromisoformat(a["vertrek"]), a["laadtijd"]
    assert was > 0
    freezer.move_to(vertrek + timedelta(minutes=30))
    hass.states.async_set("sensor.auto", "0", {"unit_of_measurement": "km"})
    b, _ = await _ronde(entry, minuten=300, rustig=290)
    assert b["laadtijd"] == was


@pytest.fixture
async def telefoon(hass: HomeAssistant):
    """Een telefoon met de app: de melding komt als aanroep van de meldingsdienst binnen."""
    for f in BLUEPRINTS.glob("*.yaml"):
        doel = Path(hass.config.path("blueprints/automation/reistijd_afspraken"))
        await hass.async_add_executor_job(lambda d=doel, b=f: (d.mkdir(parents=True, exist_ok=True), shutil.copy(b, d)))
    entry = MockConfigEntry(domain="mobile_app")
    entry.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mobile_app", "tel")})
    hass.config.components.add("mobile_app")
    return dev


async def _automatisering(hass, naam, invoer):
    assert await async_setup_component(
        hass,
        "automation",
        {"automation": {"use_blueprint": {"path": f"reistijd_afspraken/{naam}.yaml", "input": invoer}}},
    )
    await hass.async_block_till_done()
    staten = hass.states.async_all("automation")
    assert len(staten) == 1 and staten[0].state == "on", staten


@pytest.fixture
def meldingen(hass: HomeAssistant):
    """Een nagemaakte mobile_app (de echte sleept camera en spraak mee): zelfde schema voor de
    melding, en we bewaren wat er na het invullen van de sjablonen verstuurd zou worden."""
    lijst = []

    async def vang(hass, config, variables, context):
        velden = {k: v for k, v in config.items() if k in ("title", "message", "data")}
        lijst.append(template.render_complex(velden, variables))

    mock_integration(hass, MockModule("mobile_app"))
    platform = MockPlatform()
    platform.ACTION_SCHEMA = cv.DEVICE_ACTION_BASE_SCHEMA.extend(
        {
            vol.Required("type"): "notify",
            vol.Required("message"): cv.template,
            vol.Optional("title"): cv.template,
            vol.Optional("data"): cv.template_complex,
        }
    )
    platform.async_call_action_from_config = vang
    mock_platform(hass, "mobile_app.device_action", platform)
    return lijst


async def test_blueprint_vertrekmelding(hass: HomeAssistant, basis, freezer, meldingen, telefoon):  # noqa: F811
    freezer.move_to(basis["start"] - timedelta(hours=8))
    hass.states.async_set("sensor.auto", "20", {"unit_of_measurement": "km"})
    entry, _, _ = await _installeer(hass, {**OPTIES, "auto_bereik_sensor": "sensor.auto"})
    extra = async_mock_service(hass, "test", "extra")
    await _automatisering(
        hass,
        "vertrekmelding",
        {"telefoon": telefoon.id, "persoon": "person.sander", "extra_acties": [{"action": "test.extra"}]},
    )
    vertrek = datetime.fromisoformat(entry.runtime_data.data["afspraken"][0]["vertrek"])

    async def naar(t):
        freezer.move_to(t)
        with (
            patch(f"{CC}.coordinator.tomtom.bereken_route", AsyncMock(return_value=_route())),
            patch(f"{CC}.coordinator.pdok.zoek_adres", AsyncMock(return_value=NAAR)),
        ):
            async_fire_time_changed(hass, t)
            await hass.async_block_till_done()

    await naar(vertrek - timedelta(minutes=16))
    assert not meldingen
    await naar(dt_util.parse_datetime(hass.states.get("sensor.reistijd_vertrek").state) - timedelta(minutes=15))
    assert len(meldingen) == 1 and len(extra) == 1
    m = meldingen[0]
    assert m["title"].startswith("Om ") and m["title"].endswith("weg naar Kerstdiner")
    assert "(met 10 min laden) naar Tellegenlaan 3" in m["message"]
    assert m["data"]["actions"][0]["uri"].startswith("https://www.google.com/maps/dir/?api=1&destination=Tellegenlaan")
    # Op de vertrektijd zelf nog een, maar niet als je al weg bent of voor iemand anders.
    gegevens = {
        "titel": "Kerstdiner",
        "vertrek": vertrek.isoformat(),
        "adres": "Arnhem",
        "minuten": 50,
        "vervoer": "auto",
    }
    hass.bus.async_fire("reistijd_afspraken_vertrekken", {**gegevens, "config_entry_id": "iemand anders"})
    await hass.async_block_till_done()
    assert len(meldingen) == 1
    hass.bus.async_fire("reistijd_afspraken_vertrekken", {**gegevens, "config_entry_id": entry.entry_id})
    await hass.async_block_till_done()
    assert len(meldingen) == 2 and meldingen[1]["title"] == "Tijd om te gaan: Kerstdiner"
    hass.states.async_set("person.sander", "not_home")
    hass.bus.async_fire("reistijd_afspraken_vertrekken", {**gegevens, "config_entry_id": entry.entry_id})
    await hass.async_block_till_done()
    assert len(meldingen) == 2


async def test_blueprint_verschoven(hass: HomeAssistant, basis, meldingen, telefoon):  # noqa: F811
    entry, _, _ = await _installeer(hass)
    await _automatisering(hass, "vertrektijd_verschoven", {"telefoon": telefoon.id})
    gegevens = {
        "titel": "Kerstdiner",
        "vertrek": "2026-12-16T15:50:00+01:00",
        "vorig_vertrek": "2026-12-16T16:00:00+01:00",
        "minuten": 60,
        "verschil": 10,
        "config_entry_id": entry.entry_id,
    }
    for richting in ("later", "eerder"):
        hass.bus.async_fire("reistijd_afspraken_vertrek_verschoven", {**gegevens, "richting": richting})
        await hass.async_block_till_done()
    assert [m["title"] for m in meldingen] == ["Kerstdiner: 10 min eerder weg"]
    assert "15:50 in plaats van 16:00" in meldingen[0]["message"]


@pytest.mark.parametrize(("stand", "aantal"), [("20", 1), ("400", 0)])
async def test_blueprint_laden(hass: HomeAssistant, basis, freezer, meldingen, telefoon, stand, aantal):  # noqa: F811
    avond = (basis["start"] - timedelta(days=1)).replace(hour=20)
    freezer.move_to(avond - timedelta(minutes=5))
    hass.states.async_set("sensor.auto", stand, {"unit_of_measurement": "km"})
    await _installeer(hass, {**OPTIES, "auto_bereik_sensor": "sensor.auto"})
    await _automatisering(hass, "laden_avond_tevoren", {"telefoon": telefoon.id})
    freezer.move_to(avond)
    async_fire_time_changed(hass, avond)
    await hass.async_block_till_done()
    assert len(meldingen) == aantal
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    if aantal:
        assert "haal je de heenreis niet zonder laden" in meldingen[0]["message"]


async def test_laadtijd_terugreis(hass: HomeAssistant, basis, freezer):  # noqa: F811
    """Alleen de terugreis lukt niet: op tijd weg, maar later thuis; ook na een paar rondes en op de kaart."""
    freezer.move_to(basis["start"] - timedelta(hours=8))
    _met_eindtijd(hass, basis["start"])
    entry, _, _ = await _installeer(hass, {**OPTIES, "auto_bereik": 60})
    a = entry.runtime_data.data["afspraken"][0]
    terug = a["terug"]
    assert a["laden"]["status"] == "terugreis" and "laadtijd" not in a and terug["laadtijd"] == 10
    assert terug["minuten"] == (
        datetime.fromisoformat(terug["thuis"]) - datetime.fromisoformat(terug["vertrek"])
    ) / timedelta(minutes=1)
    b, _ = await _ronde(entry)
    assert b["terug"]["thuis"] == terug["thuis"]
    kaart = await entry.runtime_data.async_terug_kaart(b)
    assert kaart["afspraak"]["laadtijd"] == 10 and kaart["afspraak"]["thuis"] == terug["thuis"]
