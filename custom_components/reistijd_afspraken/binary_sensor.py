"""Binary sensor: tijd om te vertrekken, plus een event op de vertrektijd."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.util import dt as dt_util

from . import ReistijdConfigEntry
from .bronnen import rekenen
from .const import CONF_PERSOON, EVENT_VERTREKKEN
from .coordinator import ReistijdCoordinator, sleutel
from .sensor import _Basis

PARALLEL_UPDATES = 0

VELDEN = ("titel", "start", "vertrek", "aankomst", "locatie", "adres", "minuten", "route", "vervoer")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ReistijdConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([VertrekkenSensor(entry.runtime_data)])


class VertrekkenSensor(_Basis, BinarySensorEntity):
    """Aan van de vertrektijd tot het begin van de afspraak. Op de vertrektijd ook een event
    `reistijd_afspraken_vertrekken`, eenmaal per afspraak (niet opnieuw na een herstart)."""

    _domein = "binary_sensor"
    _attr_icon = "mdi:car-arrow-right"

    def __init__(self, coordinator: ReistijdCoordinator) -> None:
        super().__init__(coordinator, "tijd_om_te_vertrekken")
        self._nu: dict[str, Any] | None = None
        self._gemeld: set[str] = set()
        self._wekker: CALLBACK_TYPE | None = None
        self._klaar = False  # eerste keer na opstarten: niet melden, alleen de stand bepalen

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._bepaal()
        self._klaar = True
        self.async_on_remove(self._stop_wekker)

    @callback
    def _stop_wekker(self) -> None:
        if self._wekker:
            self._wekker()
            self._wekker = None

    @callback
    def _bepaal(self) -> None:
        nu = dt_util.now()
        afspraken = (self.coordinator.data or {}).get("afspraken", [])
        nu_weg = rekenen.nu_vertrekken(afspraken, nu)
        self._nu = nu_weg[0] if nu_weg else None
        # Elke afspraak eenmaal melden, ook als vertrekvensters elkaar overlappen.
        for a in nu_weg:
            k = sleutel(a["titel"], a["start"])
            if k in self._gemeld:
                continue
            self._gemeld.add(k)
            if self._klaar:
                self.hass.bus.async_fire(
                    EVENT_VERTREKKEN,
                    {
                        **{v: a.get(v) for v in VELDEN},
                        "persoon": self.coordinator.entry.options.get(CONF_PERSOON),
                        "config_entry_id": self.coordinator.entry.entry_id,
                    },
                )
        # Alleen onthouden wat nog niet begonnen is (anders groeit de lijst zonder eind).
        self._gemeld &= {sleutel(a["titel"], a["start"]) for a in afspraken if a.get("start")}
        self._stop_wekker()
        if (volgende := rekenen.volgend_omslagpunt(afspraken, nu)) is not None:
            self._wekker = async_track_point_in_time(self.hass, self._wekker_af, volgende)

    @callback
    def _wekker_af(self, _tijd: datetime) -> None:
        self._wekker = None
        self._bepaal()
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._bepaal()
        super()._handle_coordinator_update()

    @property
    def is_on(self) -> bool:
        return self._nu is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {v: (self._nu or {}).get(v) for v in VELDEN}
