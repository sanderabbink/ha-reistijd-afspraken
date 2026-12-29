"""Nu naar huis: de reistijd vanaf waar je bent, ook zonder afspraak.

Binnen de ingestelde dagen en tijden rekent dit uit hoe laat je thuis bent als je nu vertrekt, en
meldt het (met een event) als de vertraging boven je grens komt. Staat standaard uit.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .bronnen import osm, rekenen, tomtom
from .bronnen.geo import afstand_km
from .const import (
    AUTO,
    CONF_FLITSERS,
    CONF_NAAR_HUIS,
    CONF_NAAR_HUIS_DAGEN,
    CONF_NAAR_HUIS_INTERVAL,
    CONF_NAAR_HUIS_PERCENTAGE,
    CONF_NAAR_HUIS_TOT,
    CONF_NAAR_HUIS_VAN,
    CONF_NAAR_HUIS_VERTRAGING,
    CONF_NAAR_HUIS_VERVOER,
    CONF_NDW,
    CONF_PAUZES,
    CONF_PERSOON,
    CONF_THUIS,
    EVENT_NAAR_HUIS,
    FIETS,
    OV,
    STANDAARD_NAAR_HUIS_INTERVAL,
    STANDAARD_NAAR_HUIS_TOT,
    STANDAARD_NAAR_HUIS_VAN,
    STANDAARD_NAAR_HUIS_VERTRAGING,
    WEEKDAGEN,
    WERKDAGEN,
)

if TYPE_CHECKING:
    from .coordinator import ReistijdCoordinator

_LOGGER = logging.getLogger(__name__)
TITEL = "Naar huis"
THUIS_KM = 0.3  # zo dichtbij ben je thuis (net als bij adressen dicht bij huis)
ALT_MAX_LEEFTIJD = 300  # s; ander vervoer, gekozen op de kaart


class NaarHuis:
    """De reis naar huis van één persoon."""

    def __init__(self, coordinator: ReistijdCoordinator) -> None:
        self._c = coordinator
        self.reis: dict[str, Any] | None = None
        self.details: dict[str, Any] = {}
        self._poging: datetime | None = None  # laatste keer dat we een route vroegen (ook als dat mislukte)
        self._gemeld: int | None = None  # vertraging bij de laatste melding; None: niets gemeld
        self._alt: dict[str, tuple[float, dict[str, Any], dict[str, Any]]] = {}
        self._slot = asyncio.Lock()

    # ---------- opslag: na een herstart niet nog eens hetzelfde melden ----------

    def laden(self, data: dict[str, Any] | None) -> None:
        if data and data.get("dag") == dt_util.now().date().isoformat():
            self._gemeld = data.get("gemeld")

    def opslag(self) -> dict[str, Any] | None:
        if self._gemeld is None:
            return None
        return {"dag": dt_util.now().date().isoformat(), "gemeld": self._gemeld}

    # ---------- wanneer ----------

    @property
    def aan(self) -> bool:
        return bool(self._c.optie(CONF_NAAR_HUIS, False))

    def _binnen_tijden(self, nu: datetime) -> bool:
        dagen = self._c.optie(CONF_NAAR_HUIS_DAGEN, WERKDAGEN)
        return rekenen.binnen_tijden(
            dt_util.as_local(nu),
            {WEEKDAGEN.index(d) for d in dagen if d in WEEKDAGEN},
            self._c.optie(CONF_NAAR_HUIS_VAN, STANDAARD_NAAR_HUIS_VAN),
            self._c.optie(CONF_NAAR_HUIS_TOT, STANDAARD_NAAR_HUIS_TOT),
        )

    def _is_thuis(self, hier: tuple[float, float], thuis: tuple[float, float]) -> bool:
        zone = self._c.hass.states.get(self._c.optie(CONF_THUIS, "zone.home"))
        try:
            straal = float(zone.attributes.get("radius", 0)) / 1000  # type: ignore[union-attr]
        except (AttributeError, TypeError, ValueError):
            straal = 0.0
        return afstand_km(hier, thuis) <= max(THUIS_KM, straal)

    async def async_tik(self, _nu: datetime | None = None, *, forceer: bool = False) -> None:
        """Elke minuut: moet er (opnieuw) gerekend worden, of ben je thuis of buiten je tijden?"""
        if not self.aan:
            return
        async with self._slot:
            nu = dt_util.now()
            hier, thuis = self._c.huidige_plek(), self._c.thuis()
            if not self._binnen_tijden(nu) or (hier and thuis and self._is_thuis(hier, thuis)):
                self._gemeld = None  # volgende keer dat je weg bent mag er weer een melding komen
                self._wis()
                return
            if hier is None or thuis is None:
                self._wis()
                return
            interval = timedelta(minutes=int(self._c.optie(CONF_NAAR_HUIS_INTERVAL, STANDAARD_NAAR_HUIS_INTERVAL)))
            # Een paar seconden speling: de minuutklok loopt niet precies gelijk.
            if not forceer and self._poging and nu - self._poging < interval - timedelta(seconds=5):
                return
            self._poging = nu
            vervoer = self._c.optie(CONF_NAAR_HUIS_VERVOER, AUTO)
            try:
                self.reis, self.details = await self._bereken(hier, thuis, vervoer, nu)
            except tomtom.TomTomFout as err:
                _LOGGER.debug("Geen route naar huis: %s", err)
                # Eén keer overslaan mag; daarna liever niets dan een oude reistijd.
                if self.reis and nu - datetime.fromisoformat(self.reis["berekend"]) > 2 * interval:
                    self._wis()
                return
            self._alt.clear()
            self._meld()
            self._c.async_update_listeners()

    @callback
    def _wis(self) -> None:
        self._poging = None
        self._alt.clear()
        if self.reis is not None:
            self.reis, self.details = None, {}
            self._c.async_update_listeners()

    # ---------- rekenen ----------

    async def _bereken(
        self, hier: tuple[float, float], thuis: tuple[float, float], vervoer: str, nu: datetime
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        c = self._c
        route = await c.vraag_route(hier, thuis, vervoer, vertrek=nu if vervoer == OV else None)
        ndw = None
        if vervoer == AUTO and c.optie(CONF_NDW, True):
            ndw = await c.opendata.async_vergelijk(route)
        # Geen spitsvensters: je vertrekt nu, dus alleen het verkeer dat er echt is telt.
        reis = rekenen.bouw_terug(
            route,
            eind=nu,
            vertrek=nu,
            nu=nu,
            vensters=[],
            spitsfactor=None,
            vervoer=vervoer,
            ndw=ndw,
            tijdzone=dt_util.get_default_time_zone(),
            pauzes=bool(c.optie(CONF_PAUZES, True)),
        )
        del reis["eind"]
        reis |= {
            "titel": TITEL,
            "naar_huis": True,
            "richting": "terug",
            "van": {"lat": round(hier[0], 5), "lon": round(hier[1], 5)},
            "naar": {"lat": round(thuis[0], 5), "lon": round(thuis[1], 5)},
        }
        if vervoer == FIETS:
            reis = await c.fietsweer_terug(reis, route, nu)
        reis["vertraging"], reis["percentage"] = rekenen.vertraging(reis)
        reis["aankomst"] = reis["thuis"]
        details = {
            "punten": [[round(x, 5), round(y, 5)] for x, y in route.punten],
            "secties": [] if vervoer != AUTO else route.secties,
            "voortgang": route.voortgang,
            "wegnummers": route.wegnummers,
            "ndw": (ndw or {}).get("stukken", []),
            "flitsers": osm.langs_route(c.opendata.flitsers, route.punten)
            if vervoer == AUTO and c.optie(CONF_FLITSERS, True)
            else [],
        }
        return reis, details

    @callback
    def _meld(self) -> None:
        reis = self.reis
        if reis is None or reis["vertraging"] is None:
            return
        self._gemeld, soort = rekenen.meld_vertraging(
            self._gemeld,
            reis["vertraging"],
            reis["percentage"],
            int(self._c.optie(CONF_NAAR_HUIS_VERTRAGING, STANDAARD_NAAR_HUIS_VERTRAGING) or 0),
            int(self._c.optie(CONF_NAAR_HUIS_PERCENTAGE) or 0),
        )
        if soort is None:
            return
        self._c.bewaar_straks()
        velden = ("minuten", "vertraging", "percentage", "vertrek", "thuis", "km", "route", "vervoer", "naar")
        self._c.hass.bus.async_fire(
            EVENT_NAAR_HUIS,
            {
                "soort": soort,
                **{v: reis.get(v) for v in velden},
                "persoon": self._c.optie(CONF_PERSOON),
                "config_entry_id": self._c.entry.entry_id,
            },
        )

    async def async_kaart(self, vervoer: str | None = None) -> dict[str, Any] | None:
        """De reis naar huis voor de kaart: route, drukte en meldingen, eventueel met ander vervoer."""
        reis, details = self.reis, self.details
        if reis is None:
            return None
        if vervoer and vervoer != reis["vervoer"]:
            tijd, reis_alt, details_alt = self._alt.get(vervoer, (-1e9, {}, {}))
            if time.monotonic() - tijd > ALT_MAX_LEEFTIJD:
                van, naar = reis["van"], reis["naar"]
                reis_alt, details_alt = await self._bereken(
                    (van["lat"], van["lon"]), (naar["lat"], naar["lon"]), vervoer, dt_util.now()
                )
                self._alt[vervoer] = (time.monotonic(), reis_alt, details_alt)
            reis, details = reis_alt, details_alt
        try:
            extra = await self._c.async_kaart(reis, details, f"naar_huis|{reis['vervoer']}|{reis['berekend']}")
        except Exception:
            _LOGGER.exception("Drukte en meldingen voor de reis naar huis mislukt")
            extra = {}
        return {
            "afspraak": reis,
            **{x: v for x, v in details.items() if x not in ("voortgang", "wegnummers")},
            **extra,
        }
