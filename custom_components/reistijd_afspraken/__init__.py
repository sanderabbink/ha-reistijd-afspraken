"""Reistijd naar afspraken: rijtijd met verkeer voor afspraken met een locatie."""

from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path

import voluptuous as vol
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import (
    DOMAIN,
    KAART_URL,
    MAPLIBRE_URL,
    SERVICE_HERBEREKENEN,
    SERVICE_POPUP_OPENEN,
    SERVICE_POPUP_SLUITEN,
    SIGNAAL_POPUP,
)
from .coordinator import OpenData, ReistijdCoordinator
from .ritten_volger import RittenVolger
from .websocket_api import registreer_websocket

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ReistijdConfigEntry = ConfigEntry[ReistijdCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Eenmalig: kaart serveren, websocket-commando's en de dienst."""
    hass.data.setdefault(DOMAIN, {})
    map_ = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(KAART_URL, str(map_ / "reistijd-afspraken-card.js"), cache_headers=False),
            # De kaart zet de versie van MapLibre in het adres, dus de browser mag dit bewaren.
            StaticPathConfig(MAPLIBRE_URL, str(map_ / "maplibre"), cache_headers=True),
        ]
    )
    if "frontend" in hass.config.components:  # in tests (en zonder UI) is er geen frontend
        # Versie in het adres, zodat browsers en de app na een update de nieuwe kaart ophalen.
        versie = (await async_get_integration(hass, DOMAIN)).version
        add_extra_js_url(hass, f"{KAART_URL}?v={versie}")
    registreer_websocket(hass)

    async def herberekenen(call: ServiceCall) -> None:
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            await entry.runtime_data.async_herbereken_alles()

    hass.services.async_register(DOMAIN, SERVICE_HERBEREKENEN, herberekenen)

    def popup_opdracht(call: ServiceCall, actie: str) -> None:
        # Personen: de config entries achter de genoemde entiteiten (sensor van die persoon).
        reg = er.async_get(hass)
        entries = [e.config_entry_id for e in map(reg.async_get, call.data.get("entity_id", [])) if e]
        async_dispatcher_send(
            hass,
            SIGNAAL_POPUP,
            {
                "id": uuid.uuid4().hex,
                "actie": actie,
                "browser_id": call.data.get("browser_id", []),
                "entry_id": entries,
                "sluiten_na": call.data.get("sluiten_na", 0),
                "titel": call.data.get("titel"),
                "start": call.data.get("start"),
            },
        )

    async def popup_openen(call: ServiceCall) -> None:
        popup_opdracht(call, "openen")

    async def popup_sluiten(call: ServiceCall) -> None:
        popup_opdracht(call, "sluiten")

    doel = {
        vol.Optional("browser_id"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("entity_id"): cv.entity_ids,
    }

    hass.services.async_register(
        DOMAIN,
        SERVICE_POPUP_OPENEN,
        popup_openen,
        schema=vol.Schema(
            {
                **doel,
                vol.Optional("titel"): cv.string,
                vol.Optional("start"): cv.string,
                vol.Optional("sluiten_na", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=86400)),
            }
        ),
    )
    hass.services.async_register(DOMAIN, SERVICE_POPUP_SLUITEN, popup_sluiten, schema=vol.Schema(doel))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ReistijdConfigEntry) -> bool:
    """Eén entry = één persoon met zijn agenda's."""
    if "opendata" not in hass.data[DOMAIN]:
        opendata = OpenData(hass)
        await opendata.async_laden()
        hass.data[DOMAIN]["opendata"] = opendata
    opendata: OpenData = hass.data[DOMAIN]["opendata"]

    coordinator = ReistijdCoordinator(hass, entry, opendata)
    await coordinator.async_laden()
    coordinator.ritten = RittenVolger(hass, entry, coordinator)
    await coordinator.ritten.async_laden()
    await coordinator.async_config_entry_first_refresh()
    await coordinator.ritten.async_start()
    entry.runtime_data = coordinator
    opendata.koppel(entry.entry_id, coordinator)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_opties_gewijzigd))
    # Elke minuut in de agenda kijken: nieuwe afspraken meteen tonen, de route volgt later.
    entry.async_on_unload(async_track_time_interval(hass, coordinator.async_kijk_agenda, timedelta(minutes=1)))
    if coordinator.naar_huis.aan:
        entry.async_on_unload(async_track_time_interval(hass, coordinator.naar_huis.async_tik, timedelta(minutes=1)))

        async def _naar_huis_begin(_hass: HomeAssistant) -> None:
            await coordinator.naar_huis.async_tik()

        entry.async_on_unload(async_at_started(hass, _naar_huis_begin))

    if not hass.is_running:
        # Agenda's (bijv. Google) zijn pas na het opstarten beschikbaar: dan meteen opnieuw rekenen.
        # async_at_started i.p.v. bus.async_listen_once: die afmelding is ook veilig als het
        # opstartmoment al voorbij is (herladen na de start gaf "Unable to remove unknown job listener").
        async def _na_opstarten(_hass: HomeAssistant) -> None:
            await coordinator.async_request_refresh()

        entry.async_on_unload(async_at_started(hass, _na_opstarten))
    return True


async def _opties_gewijzigd(hass: HomeAssistant, entry: ReistijdConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Integratie verwijderd: ook de bewaarde routes, adressen en ritten weg."""
    for naam in (f"{DOMAIN}.{entry.entry_id}", f"{DOMAIN}.{entry.entry_id}.ritten"):
        await Store(hass, 1, naam).async_remove()


async def async_unload_entry(hass: HomeAssistant, entry: ReistijdConfigEntry) -> bool:
    """Opruimen."""
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        coordinator = entry.runtime_data
        coordinator.ritten.stop()
        await coordinator.async_opslaan_nu()
        opendata: OpenData = hass.data[DOMAIN]["opendata"]
        opendata.ontkoppel(entry.entry_id)
    return ok
