"""Websocket-commando's voor de kaart.

De kaart krijgt zo de routelijn, drukte, NDW-stukken en flitsers zonder zelf de
TomTom-sleutel te kennen of een externe routeplanner te hoeven gebruiken.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .bronnen import tomtom
from .const import AUTO, DOMAIN, VERVOER
from .coordinator import ReistijdCoordinator, sleutel

_LOGGER = logging.getLogger(__name__)
LIVE_MIN_INTERVAL = 60  # s tussen twee live-routes per afspraak


@callback
def registreer_websocket(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_route)
    websocket_api.async_register_command(hass, ws_live)
    websocket_api.async_register_command(hass, ws_bereken)


def _coordinators(hass: HomeAssistant, entry_id: str | None) -> list[ReistijdCoordinator]:
    return [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN) if entry_id in (None, e.entry_id)]


def _zoek(
    hass: HomeAssistant, entry_id: str | None, titel: str, start: str
) -> tuple[ReistijdCoordinator, dict[str, Any]] | None:
    for c in _coordinators(hass, entry_id):
        for a in (c.data or {}).get("afspraken", []):
            if a.get("titel") == titel and a.get("start") == start:
                return c, a
    return None


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/route",
        vol.Required("titel"): str,
        vol.Required("start"): str,
        vol.Optional("entry_id"): str,
        vol.Optional("vervoer"): vol.In(VERVOER),
        vol.Optional("richting"): vol.In(["heen", "terug"]),
    }
)
@websocket_api.async_response
async def ws_route(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """Routelijn en details van één afspraak, met drukte per stuk en meldingen langs de route."""
    gevonden = _zoek(hass, msg.get("entry_id"), msg["titel"], msg["start"])
    if gevonden is None:
        connection.send_error(msg["id"], "niet_gevonden", "Afspraak niet gevonden")
        return
    c, afspraak = gevonden
    if msg.get("richting") == "terug":
        try:
            terug = await c.async_terug_kaart(afspraak, msg.get("vervoer"))
        except tomtom.TomTomFout as err:
            connection.send_error(msg["id"], "tomtom", str(err))
            return
        if terug is None:
            connection.send_error(msg["id"], "geen_terugreis", "Geen terugreis voor deze afspraak")
        else:
            connection.send_result(msg["id"], terug)
        return
    vervoer = msg.get("vervoer")
    if vervoer and vervoer != afspraak.get("vervoer", AUTO):
        try:
            connection.send_result(msg["id"], await c.async_alternatief(afspraak, vervoer))
        except tomtom.TomTomFout as err:
            connection.send_error(msg["id"], "tomtom", str(err))
        return
    details = c.details.get(sleutel(msg["titel"], msg["start"]), {})
    try:
        extra = await c.async_kaart(afspraak)
    except Exception:
        _LOGGER.exception("Drukte en meldingen voor de kaart mislukt")
        extra = {}
    connection.send_result(
        msg["id"],
        {"afspraak": afspraak, **{k: v for k, v in details.items() if k not in ("voortgang", "wegnummers")}, **extra},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/bereken",
        vol.Required("titel"): str,
        vol.Required("start"): str,
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_bereken(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """'Route berekenen' voor een agenda-item zonder route."""
    for c in _coordinators(hass, msg.get("entry_id")):
        if any(
            z["titel"] == msg["titel"] and z["start"] == msg["start"] for z in (c.data or {}).get("zonder_route", [])
        ):
            connection.send_result(msg["id"], await c.async_bereken_handmatig(msg["titel"], msg["start"]))
            return
    connection.send_error(msg["id"], "niet_gevonden", "Agenda-item niet gevonden")


_live_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/live",
        vol.Required("titel"): str,
        vol.Required("start"): str,
        vol.Optional("entry_id"): str,
        vol.Optional("vervoer"): vol.In(VERVOER),
    }
)
@websocket_api.async_response
async def ws_live(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    """Live rijtijd vanaf de huidige plek; hooguit eens per minuut een TomTom-vraag."""
    gevonden = _zoek(hass, msg.get("entry_id"), msg["titel"], msg["start"])
    if gevonden is None:
        connection.send_error(msg["id"], "niet_gevonden", "Afspraak niet gevonden")
        return
    c, _ = gevonden
    k = c.entry.entry_id + sleutel(msg["titel"], msg["start"]) + "|" + str(msg.get("vervoer"))
    tijd, uitkomst = _live_cache.get(k, (0.0, None))
    if time.monotonic() - tijd >= LIVE_MIN_INTERVAL:
        try:
            uitkomst = await c.async_live(msg["titel"], msg["start"], msg.get("vervoer"))
        except tomtom.TomTomFout as err:
            connection.send_error(msg["id"], "tomtom", str(err))
            return
        if len(_live_cache) > 100:
            _live_cache.clear()
        _live_cache[k] = (time.monotonic(), uitkomst)
    connection.send_result(msg["id"], uitkomst)
