"""Diagnose: zonder sleutel en zonder exacte locaties."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import ReistijdConfigEntry
from .const import CONF_API_KEY

# Ook de straten (de eerste is je eigen straat) en de titels van je afspraken blijven privé.
AFSCHERMEN = {CONF_API_KEY, "van", "naar", "adres", "locatie", "lat", "lon", "straten", "titel", "punten"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ReistijdConfigEntry) -> dict[str, Any]:
    c = getattr(entry, "runtime_data", None)
    if c is None:  # instellen mislukt (bijv. sleutel geweigerd): dan alleen de instellingen
        return async_redact_data({"data": dict(entry.data), "opties": dict(entry.options)}, AFSCHERMEN)
    return async_redact_data(
        {
            "data": dict(entry.data),
            "opties": dict(entry.options),
            "afspraken": (c.data or {}).get("afspraken", []),
            "ritten": c.ritten.ritten,
            "spitsfactor": c.ritten.spitsfactor,
            "ndw_trajecten": len(c.opendata.trajecten),
            "ndw_datum": c.opendata.trajecten_datum,
            "flitsers": len(c.opendata.flitsers),
            "flitsers_datum": c.opendata.flitsers_datum,
        },
        AFSCHERMEN,
    )
