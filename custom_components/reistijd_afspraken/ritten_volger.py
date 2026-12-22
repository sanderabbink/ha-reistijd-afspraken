"""Eigen ritten bijhouden en daaruit de spitsfactor leren.

Vervangt de automation 'Ritten naar afspraken bijhouden' en sensor.rit_ervaring:
- vertrekt de persoon van huis rond de berekende vertrektijd van een afspraak, dan
  onthouden we de vertrektijd en de voorspelling;
- komt hij binnen 1 km van het adres, dan is de echte rijtijd bekend;
- vertrekt hij opnieuw van huis, dan begint het opnieuw (net als mode: restart).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_LATITUDE, ATTR_LONGITUDE, STATE_HOME
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .bronnen import ritten as ritregels
from .bronnen.geo import afstand_km
from .const import (
    CONF_PERSOON,
    CONF_RITTEN_IMPORT,
    DOMAIN,
    EVENT_RIT_GELOGD,
    RIT_TIMEOUT_UUR,
    RIT_VENSTER_MIN,
    RITTEN_BEWAREN,
)

if TYPE_CHECKING:
    from .coordinator import ReistijdCoordinator

_LOGGER = logging.getLogger(__name__)
AANKOMST_KM = 1.0


class RittenVolger:
    """Volgt ritten van één persoon naar zijn afspraken."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, coordinator: ReistijdCoordinator) -> None:
        self.hass = hass
        self.entry = entry
        self.coordinator = coordinator
        self._store = Store[dict[str, Any]](hass, 1, f"{DOMAIN}.{entry.entry_id}.ritten")
        self.ritten: list[dict[str, Any]] = []
        self.spitsfactor: float | None = None
        self._afmelden: list[Callable[[], None]] = []
        self._lopend: dict[str, Any] | None = None
        self._stop_lopend: list[Callable[[], None]] = []
        self._luisteraars: list[Callable[[], None]] = []

    @property
    def persoon(self) -> str | None:
        return self.entry.options.get(CONF_PERSOON)

    @property
    def lopende_rit(self) -> dict[str, Any] | None:
        return self._lopend

    @callback
    def luister(self, cb: Callable[[], None]) -> Callable[[], None]:
        """Voor de sensor 'Rit ervaring': seintje bij een nieuwe rit."""
        self._luisteraars.append(cb)
        return lambda: self._luisteraars.remove(cb)

    async def async_laden(self) -> None:
        data = await self._store.async_load()
        if data:
            self.ritten = data.get("ritten", [])
        elif bron := self.entry.options.get(CONF_RITTEN_IMPORT):
            # Eenmalig de ritten van de oude sensor (bijv. sensor.rit_ervaring) overnemen.
            st = self.hass.states.get(bron)
            oude = (st.attributes.get("ritten") if st else None) or []
            self.ritten = [dict(r) for r in oude if isinstance(r, dict)][-RITTEN_BEWAREN:]
            if self.ritten:
                _LOGGER.info("%d ritten overgenomen van %s", len(self.ritten), bron)
            await self._store.async_save({"ritten": self.ritten})
        self.spitsfactor = ritregels.spitsfactor(self.ritten)

    async def async_start(self) -> None:
        if self.persoon:
            self._afmelden.append(async_track_state_change_event(self.hass, [self.persoon], self._persoon_gewijzigd))

    @callback
    def stop(self) -> None:
        self._stop_rit()
        for f in self._afmelden:
            f()
        self._afmelden.clear()

    @callback
    def _stop_rit(self) -> None:
        for f in self._stop_lopend:
            f()
        self._stop_lopend.clear()
        self._lopend = None

    @callback
    def _persoon_gewijzigd(self, event: Event[EventStateChangedData]) -> None:
        oud, nieuw = event.data["old_state"], event.data["new_state"]
        if nieuw is None:
            return
        if oud is not None and oud.state == STATE_HOME and nieuw.state != STATE_HOME:
            self._vertrek(dt_util.now())
        elif self._lopend is not None:
            self._controleer_aankomst(nieuw.attributes)

    @callback
    def _vertrek(self, nu: datetime) -> None:
        self._stop_rit()  # opnieuw vertrekken = opnieuw beginnen
        # Alleen autoritten zonder laadstop: ze leren hoe druk de spits is.
        alle = (self.coordinator.data or {}).get("afspraken", [])
        afspraken = [a for a in alle if a.get("vervoer", "auto") == "auto" and not a.get("laadtijd")]
        rit = ritregels.rit_voor_vertrek(afspraken, nu, RIT_VENSTER_MIN)
        if rit is None:
            return
        self._lopend = {"afspraak": rit, "vertrokken": nu}
        self._stop_lopend.append(async_call_later(self.hass, timedelta(hours=RIT_TIMEOUT_UUR), self._te_laat))
        _LOGGER.debug("Rit naar %s gestart", rit.get("titel"))
        self._seintje()

    @callback
    def _te_laat(self, _: datetime) -> None:
        self._stop_lopend.clear()
        self._lopend = None
        self._seintje()

    @callback
    def _controleer_aankomst(self, attrs: dict[str, Any]) -> None:
        lat, lon = attrs.get(ATTR_LATITUDE), attrs.get(ATTR_LONGITUDE)
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            return
        rit = self._lopend
        assert rit is not None
        naar = rit["afspraak"]["naar"]
        if afstand_km((lat, lon), (naar["lat"], naar["lon"])) >= AANKOMST_KM:
            return
        record = ritregels.maak_rit(rit["afspraak"], rit["vertrokken"], dt_util.now(), self.coordinator.vensters())
        self._stop_rit()
        if record is None:
            return
        self.ritten = ([*self.ritten, record])[-RITTEN_BEWAREN:]
        self.spitsfactor = ritregels.spitsfactor(self.ritten)
        self._store.async_delay_save(lambda: {"ritten": self.ritten}, 1)
        self.hass.bus.async_fire(EVENT_RIT_GELOGD, {**record, "entry_id": self.entry.entry_id})
        self._seintje()

    @callback
    def _seintje(self) -> None:
        for cb in list(self._luisteraars):
            cb()
