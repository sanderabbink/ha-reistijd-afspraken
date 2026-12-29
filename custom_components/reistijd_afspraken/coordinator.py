"""Coordinator: agenda's -> PDOK -> TomTom (+ spits, NDW, regen) -> afspraken."""

from __future__ import annotations

import asyncio
import gzip
import logging
import math
import shutil
import tempfile
import time
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_LATITUDE,
    ATTR_LONGITUDE,
    ATTR_UNIT_OF_MEASUREMENT,
    PERCENTAGE,
    STATE_ON,
    UnitOfLength,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import DistanceConverter

from .bronnen import (
    autobahn,
    brussel,
    drukte,
    fietsweer,
    frankrijk,
    gipod,
    laadpalen,
    laadpalen_eu,
    meldingen,
    ndw,
    osm,
    osrm,
    pdok,
    rekenen,
    tomtom,
    transitous,
    valhalla,
    vlaanderen,
    vlaanderen_miv,
    wallonie,
)
from .bronnen.adres import taalcode
from .bronnen.adres import zoek_adres as adres_zoeken
from .bronnen.geo import afstand_km
from .const import (
    AUTO,
    AUTO_WOORDEN,
    CONF_AGENDAS,
    CONF_API_KEY,
    CONF_AUTO_BEREIK,
    CONF_AUTO_BEREIK_SENSOR,
    CONF_DAGEN,
    CONF_FIETS,
    CONF_FIETS_AGENDAS,
    CONF_FIETS_BEREIK,
    CONF_FIETS_BEREIK_SENSOR,
    CONF_FIETSTYPE,
    CONF_FLITSERS,
    CONF_GEEN_WERK,
    CONF_HELE_DAG,
    CONF_INTERVAL,
    CONF_KETEN_AGENDAS,
    CONF_LAADPALEN,
    CONF_LAADTIJD,
    CONF_LAADVERMOGEN,
    CONF_MARGE,
    CONF_MARGE_ENTITEIT,
    CONF_NDW,
    CONF_OV,
    CONF_OV_AGENDAS,
    CONF_PAUZES,
    CONF_PERSOON,
    CONF_SPITSTIJDEN,
    CONF_TERUGREIS,
    CONF_THUIS,
    CONF_TOMTOM,
    CONF_UITSLUITEN,
    CONF_VEREN_VERMIJDEN,
    CONF_VERSCHUIVING,
    CONF_WEER,
    CONF_WERK_AGENDAS,
    CONF_ZONDER_ADRES,
    DOMAIN,
    EVENT_VELDEN,
    EVENT_VERSCHOVEN,
    FIETS,
    MAX_AFSPRAKEN,
    MAX_ZONDER_ADRES,
    MAX_ZONDER_ROUTE,
    OV,
    STANDAARD_DAGEN,
    STANDAARD_FIETS,
    STANDAARD_FIETSTYPE,
    STANDAARD_INTERVAL,
    STANDAARD_LAADVERMOGEN,
    STANDAARD_MARGE,
    STANDAARD_OV,
    STANDAARD_SPITSTIJDEN,
    STANDAARD_UITSLUITEN,
    STANDAARD_VERSCHUIVING,
)
from .naar_huis import NaarHuis

if TYPE_CHECKING:
    from .ritten_volger import RittenVolger

_LOGGER = logging.getLogger(__name__)
OPSLAG_VERSIE = 1
GEO_CACHE_DAGEN = 30
AUTOBAHN_MAX_LEEFTIJD = 300  # s
FRANKRIJK_MAX_LEEFTIJD = 900  # s; de feed zelf is hooguit een uur oud
MIV_CONFIG_MAX_LEEFTIJD = 86400  # s; de meetpunten zelf veranderen zelden
GIPOD_MAX_LEEFTIJD = 3600  # s; geplande hinder, die verandert niet elke minuut
LAADPALEN_MAX_LEEFTIJD = 600  # s; hoeveel er vrij zijn verandert steeds, maar het bestand is ± 5 MB
BRUSSEL_MAX_LEEFTIJD = 900  # s; alleen geplande werken, die veranderen zelden
GEO_VERSIE = 5  # 2: buitenland (beta.1); 3: gestructureerd (beta.2); 4: naam (beta.9); 5: plaats (beta.14)
NDW_LIVE_MAX_LEEFTIJD = 270  # s; NDW ververst elke minuut, wij hooguit elke 4,5 min
NACHT_BEWAREN_DAGEN = 7  # de nachtroute (rustig) verandert zelden
TOMTOM_MELDINGEN_MAX_LEEFTIJD = 600  # s per afspraak
ALT_AUTO_MAX_LEEFTIJD = 600  # s; een autoroute op aanvraag hangt af van het verkeer
ALT_FIETS_MAX_LEEFTIJD = 7 * 86400  # s; een fietsroute verandert zelden
VALHALLA_MAX_LEEFTIJD = 6 * 3600  # s; een route zonder verkeer per van-naar bewaren (eerlijk gebruik)


def _begrens(cache: dict[str, tuple[float, Any]], maximum: int = 100) -> None:
    """Houd een tijd-cache klein: bij te veel de oudste helft weg."""
    if len(cache) >= maximum:
        for k, _ in sorted(cache.items(), key=lambda x: x[1][0])[: maximum // 2]:
            cache.pop(k, None)


TERUG = "|terug"  # achter de sleutel: de route-details van de terugreis


def sleutel(titel: str, start: str) -> str:
    """Sleutel van een afspraak voor de route-details."""
    return f"{titel}|{start}"


class OpenData:
    """Gedeelde open data voor alle entries: NDW-trajecten en -reistijden, flitsers."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store_ndw = Store[dict[str, Any]](hass, OPSLAG_VERSIE, f"{DOMAIN}.ndw_trajecten")
        self._store_flits = Store[dict[str, Any]](hass, OPSLAG_VERSIE, f"{DOMAIN}.flitsers")
        self.trajecten: dict[str, ndw.Traject] = {}
        self.trajecten_datum: str | None = None
        self.flitsers: list[dict[str, Any]] = []
        self.flitsers_datum: str | None = None
        self.meldingen: list[dict[str, Any]] = []
        self.meldingen_tijd: datetime | None = None
        self._reistijden: dict[str, float] = {}
        self._reistijden_tijd = 0.0
        self._entries: dict[str, ReistijdCoordinator] = {}
        self._autobahn: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._vlaanderen: tuple[float, list[dict[str, Any]]] = (-1e9, [])
        self._vlaanderen_slot = asyncio.Lock()
        self._frankrijk: tuple[float, list[dict[str, Any]]] = (-1e9, [])
        self._frankrijk_slot = asyncio.Lock()
        self._wallonie: tuple[float, list[dict[str, Any]]] = (-1e9, [])
        self._wallonie_slot = asyncio.Lock()
        self._brussel: tuple[float, list[dict[str, Any]]] = (-1e9, [])
        self._brussel_slot = asyncio.Lock()
        self._miv_config: tuple[float, dict[str, vlaanderen_miv.Meetpunt]] = (-1e9, {})
        self._miv: tuple[float, dict[str, tuple[float, int]]] = (-1e9, {})
        self._miv_slot = asyncio.Lock()
        self._gipod: tuple[float, list[dict[str, Any]]] = (-1e9, [])
        self._gipod_slot = asyncio.Lock()
        self._laadpalen: tuple[float, bytes | None] = (-1e9, None)
        self._laadpalen_slot = asyncio.Lock()
        self._afmelden: list[Any] = []
        self._bezig: set[str] = set()

    async def async_laden(self) -> None:
        if data := await self._store_ndw.async_load():
            self.trajecten = ndw.trajecten_uit_lijst(data.get("trajecten", []))
            self.trajecten_datum = data.get("datum")
        if data := await self._store_flits.async_load():
            # Ook wat al bewaard was controleren: dat kan van voor deze controle zijn.
            self.flitsers = [{**f, "max": osm.snelheid(f.get("max"))} for f in data.get("flitsers", [])]
            self.flitsers_datum = data.get("datum")

    async def autobahn_meldingen(self, route: tomtom.Route) -> list[dict[str, Any]]:
        """Meldingen van de Duitse snelwegen op de route (per weg hooguit eens per 5 minuten)."""
        wegen = autobahn.snelwegen_in_duitsland(route.wegnummers, route.punten)
        if not wegen:
            return []
        _LOGGER.debug("Autobahn: snelwegen op de route: %s", ", ".join(wegen))
        sessie = async_get_clientsession(self.hass)
        nu = time.monotonic()
        oud = [w for w in wegen if nu - self._autobahn.get(w, (-1e9, []))[0] > AUTOBAHN_MAX_LEEFTIJD]
        if oud:
            for w, lijst in zip(oud, await asyncio.gather(*(autobahn.haal_weg(sessie, w) for w in oud)), strict=True):
                self._autobahn[w] = (nu, lijst)
        uit = [m for w in wegen for m in self._autobahn[w][1]]
        _LOGGER.debug("Autobahn: %d meldingen opgehaald voor %s", len(uit), ", ".join(wegen))
        return uit

    async def vlaamse_meldingen(self, route: tomtom.Route) -> list[dict[str, Any]]:
        """Meldingen van het Verkeerscentrum Vlaanderen, als de route door Vlaanderen gaat (hooguit eens per 5 min)."""
        if not vlaanderen.route_door_vlaanderen(route.punten):
            return []
        # Eén ophaalronde tegelijk: twee kaarten tegelijk open halen de feed (± 1 MB) maar één keer.
        async with self._vlaanderen_slot:
            if time.monotonic() - self._vlaanderen[0] > AUTOBAHN_MAX_LEEFTIJD:
                ruw = await vlaanderen.haal(async_get_clientsession(self.hass))
                if ruw is not None:
                    lijst = await self.hass.async_add_executor_job(vlaanderen.lees, ruw)
                    self._vlaanderen = (time.monotonic(), lijst)
                    _LOGGER.debug("Verkeerscentrum: %d meldingen opgehaald", len(lijst))
        return self._vlaanderen[1]

    async def franse_meldingen(self, route: tomtom.Route) -> list[dict[str, Any]]:
        """Meldingen van Bison Futé (Franse rijkswegen), als de route door Frankrijk gaat.

        De feed wordt maar eens per uur bijgewerkt: hooguit eens per kwartier ophalen is genoeg.
        """
        if not frankrijk.route_door_frankrijk(route.punten):
            return []
        async with self._frankrijk_slot:
            if time.monotonic() - self._frankrijk[0] > FRANKRIJK_MAX_LEEFTIJD:
                ruw = await frankrijk.haal(async_get_clientsession(self.hass))
                if ruw is not None:
                    lijst = await self.hass.async_add_executor_job(frankrijk.lees, ruw)
                    self._frankrijk = (time.monotonic(), lijst)
                    _LOGGER.debug("Bison Futé: %d meldingen opgehaald", len(lijst))
        return self._frankrijk[1]

    async def waalse_meldingen(self, route: tomtom.Route) -> list[dict[str, Any]]:
        """Meldingen van nu van Trafiroutes (Waalse snelwegen en N-wegen), als de route door Wallonië
        gaat (hooguit eens per 5 min)."""
        if not wallonie.route_door_wallonie(route.punten):
            return []
        async with self._wallonie_slot:
            if time.monotonic() - self._wallonie[0] > AUTOBAHN_MAX_LEEFTIJD:
                ruw = await wallonie.haal(async_get_clientsession(self.hass))
                if ruw is not None:
                    self._wallonie = (time.monotonic(), wallonie.lees(ruw))
                    _LOGGER.debug("Trafiroutes: %d meldingen opgehaald", len(self._wallonie[1]))
        return self._wallonie[1]

    async def gipod_meldingen(self, route: tomtom.Route) -> list[dict[str, Any]]:
        """Geplande hinder uit GIPOD (alle Vlaamse wegen en straten), als de route door Vlaanderen gaat.

        Heel Vlaanderen in één keer (± 1,5 MB ingepakt), hooguit eens per uur.
        """
        if not vlaanderen.route_door_vlaanderen(route.punten):
            return []
        async with self._gipod_slot:
            if time.monotonic() - self._gipod[0] > GIPOD_MAX_LEEFTIJD:
                paginas = await gipod.haal(async_get_clientsession(self.hass))
                if paginas is not None:
                    lijst = await self.hass.async_add_executor_job(gipod.lees, paginas)
                    self._gipod = (time.monotonic(), lijst)
                    _LOGGER.debug("GIPOD: %d hinderzones opgehaald", len(lijst))
        # Alleen de zones waar de route echt door rijdt.
        return await self.hass.async_add_executor_job(gipod.op_route, self._gipod[1], list(route.punten))

    async def brusselse_meldingen(self, route: tomtom.Route) -> list[dict[str, Any]]:
        """Wegenwerken van Brussel Mobiliteit, als de route door Brussel gaat (hooguit eens per kwartier)."""
        if not brussel.route_door_brussel(route.punten):
            return []
        async with self._brussel_slot:
            if time.monotonic() - self._brussel[0] > BRUSSEL_MAX_LEEFTIJD:
                ruw = await brussel.haal(async_get_clientsession(self.hass))
                if ruw is not None:
                    self._brussel = (time.monotonic(), brussel.lees(ruw))
                    _LOGGER.debug("Brussel Mobiliteit: %d meldingen opgehaald", len(self._brussel[1]))
        return self._brussel[1]

    async def laadpalen_ruw(self) -> bytes | None:
        """Alle Nederlandse laadpalen (NDW), ingepakt bewaard; alleen opgehaald als een kaart erom vraagt."""
        async with self._laadpalen_slot:
            if time.monotonic() - self._laadpalen[0] > LAADPALEN_MAX_LEEFTIJD:
                try:
                    ruw = await laadpalen.haal(async_get_clientsession(self.hass))
                except (TimeoutError, aiohttp.ClientError) as err:
                    # De vorige stand houden en over een minuut weer proberen.
                    _LOGGER.debug("Laadpalen ophalen mislukt: %s", err)
                    self._laadpalen = (time.monotonic() - LAADPALEN_MAX_LEEFTIJD + 60, self._laadpalen[1])
                else:
                    self._laadpalen = (time.monotonic(), ruw)
        return self._laadpalen[1]

    @property
    def ndw_nodig(self) -> bool:
        return any(c.entry.options.get(CONF_NDW, True) for c in self._entries.values())

    @property
    def flitsers_nodig(self) -> bool:
        return any(c.entry.options.get(CONF_FLITSERS, True) for c in self._entries.values())

    @callback
    def koppel(self, entry_id: str, coordinator: ReistijdCoordinator) -> None:
        self._entries[entry_id] = coordinator
        if not self._afmelden:
            self._afmelden = [
                async_track_time_change(self.hass, self._nacht, hour=3, minute=23, second=0),
                async_track_time_change(self.hass, self._elk_uur, minute=7, second=0),
            ]
        self._ververs_als_oud()

    @callback
    def ontkoppel(self, entry_id: str) -> None:
        self._entries.pop(entry_id, None)
        if not self._entries:
            for f in self._afmelden:
                f()
            self._afmelden = []

    @callback
    def _ververs_als_oud(self) -> None:
        vandaag = dt_util.now().date()
        if self.ndw_nodig and (
            not self.trajecten
            or not self.trajecten_datum
            or (vandaag - datetime.fromisoformat(self.trajecten_datum).date()).days >= 2
        ):
            self._achtergrond("trajecten", self.async_ververs_trajecten())
        if self.flitsers_nodig and (
            not self.flitsers_datum or (vandaag - datetime.fromisoformat(self.flitsers_datum).date()).days >= 7
        ):
            self._achtergrond("flitsers", self.async_ververs_flitsers())
        if self.ndw_nodig and not self.meldingen:
            self._achtergrond("meldingen", self.async_ververs_meldingen())

    def _achtergrond(self, naam: str, coro: Any) -> None:
        if naam in self._bezig:
            coro.close()
            return
        self._bezig.add(naam)

        async def taak() -> None:
            try:
                await coro
            finally:
                self._bezig.discard(naam)

        self.hass.async_create_background_task(taak(), f"{DOMAIN}_{naam}")

    async def _nacht(self, _: datetime) -> None:
        if self.ndw_nodig:
            self._achtergrond("trajecten", self.async_ververs_trajecten())
        if self.flitsers_nodig and dt_util.now().weekday() == 0:
            self._achtergrond("flitsers", self.async_ververs_flitsers())

    async def _elk_uur(self, _: datetime) -> None:
        if self.ndw_nodig:
            self._achtergrond("meldingen", self.async_ververs_meldingen())

    async def async_ververs_meldingen(self) -> None:
        """Wegwerkzaamheden en meldingen van NDW (actueel beeld en Melvin-afsluitingen)."""
        sessie = async_get_clientsession(self.hass)
        alle: dict[str, dict[str, Any]] = {}
        for soort in meldingen.NDW_URLS:
            try:
                data = await meldingen.haal_ndw(sessie, soort)
                lijst = await self.hass.async_add_executor_job(
                    lambda d=data, s=soort: meldingen.lees_situaties(gzip.decompress(d), s)
                )
            except Exception as err:  # noqa: BLE001 - open data mag nooit iets breken
                _LOGGER.debug("NDW-meldingen (%s) ophalen mislukt: %s", soort, err)
                continue
            for m in lijst:
                alle.setdefault(m["id"], m)  # zelfde melding in beide bestanden: één keer
        if alle:
            self.meldingen = list(alle.values())
            self.meldingen_tijd = dt_util.now()
            _LOGGER.debug("NDW: %d meldingen", len(self.meldingen))

    def _thuis(self) -> tuple[float, float] | None:
        for c in self._entries.values():
            if (p := c.thuis()) is not None:
                return p
        return None

    async def async_ververs_trajecten(self) -> None:
        """Meetlocatietabel van NDW (± 13 MB) ophalen en de reistijd-trajecten bewaren."""
        sessie = async_get_clientsession(self.hass)
        # Tijdelijke map aanmaken en opruimen buiten de event loop (blokkerende schijfacties).
        map_ = await self.hass.async_add_executor_job(tempfile.mkdtemp, "", f"{DOMAIN}_")
        try:
            pad = Path(map_) / "measurement.xml.gz"
            await ndw.download(sessie, ndw.MEETLOCATIES_URL, pad)
            trajecten = await self.hass.async_add_executor_job(
                ndw.lees_gz, pad, ndw.lees_meetlocaties, self._thuis(), 200
            )
        except Exception as err:  # noqa: BLE001 - open data mag nooit iets breken
            _LOGGER.warning("NDW-trajecten ophalen mislukt: %s", err)
            return
        finally:
            await self.hass.async_add_executor_job(shutil.rmtree, map_, True)
        if not trajecten:
            _LOGGER.warning("NDW-meetlocatietabel bevatte geen reistijd-trajecten")
            return
        self.trajecten = trajecten
        self.trajecten_datum = dt_util.now().date().isoformat()
        await self._store_ndw.async_save(
            {"datum": self.trajecten_datum, "trajecten": ndw.trajecten_als_lijst(trajecten)}
        )
        _LOGGER.debug("NDW: %d reistijd-trajecten bewaard", len(trajecten))

    async def async_ververs_flitsers(self) -> None:
        """Flitsers in Nederland uit OpenStreetMap."""
        try:
            flitsers = await osm.haal_flitsers(async_get_clientsession(self.hass))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Flitsers ophalen mislukt: %s", err)
            return
        self.flitsers = flitsers
        self.flitsers_datum = dt_util.now().date().isoformat()
        await self._store_flits.async_save({"datum": self.flitsers_datum, "flitsers": flitsers})

    async def async_reistijden(self) -> dict[str, float]:
        """Actuele NDW-reistijden, hooguit 4,5 min oud."""
        if self._reistijden and time.monotonic() - self._reistijden_tijd < NDW_LIVE_MAX_LEEFTIJD:
            return self._reistijden
        sessie = async_get_clientsession(self.hass)
        async with sessie.get(ndw.REISTIJDEN_URL, timeout=aiohttp.ClientTimeout(total=60)) as resp:
            resp.raise_for_status()
            data = await resp.read()  # ± 2,3 MB ingepakt: in het geheugen, niet op schijf
        self._reistijden = await self.hass.async_add_executor_job(ndw.lees_gz_data, data, ndw.lees_reistijden)
        self._reistijden_tijd = time.monotonic()
        return self._reistijden

    async def async_vergelijk(self, route: tomtom.Route) -> dict[str, Any] | None:
        """Gemeten reistijden naast de route: NDW (Nederland) en het meetnet van het Verkeerscentrum
        (Vlaamse snelwegen) samen; None als geen van beide iets heeft."""
        uitkomsten = [
            (bron, u)
            for bron, u in (
                ("NDW", await self._vergelijk_ndw(route)),
                ("Verkeerscentrum", await self._vergelijk_miv(route)),
            )
            if u and u.get("ok")
        ]
        if not uitkomsten:
            return None
        if len(uitkomsten) == 1:
            return {**uitkomsten[0][1], "bronnen": [uitkomsten[0][0]]}
        return {
            "ok": True,
            "extra": min(sum(u["extra"] for _, u in uitkomsten), 45),
            "km": sum(u["km"] for _, u in uitkomsten),
            "stukken": sorted((s for _, u in uitkomsten for s in u["stukken"]), key=lambda s: s["van"]),
            "bronnen": [b for b, _ in uitkomsten],
        }

    async def _vergelijk_ndw(self, route: tomtom.Route) -> dict[str, Any] | None:
        """NDW naast TomTom; None als NDW (nog) niet beschikbaar is."""
        if not self.trajecten:
            return None
        try:
            tijden = await self.async_reistijden()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("NDW-reistijden niet beschikbaar: %s", err)
            return None
        return await self.hass.async_add_executor_job(ndw.vergelijk, route, self.trajecten, tijden)

    async def _vergelijk_miv(self, route: tomtom.Route) -> dict[str, Any] | None:
        """De gemeten snelheden op de Vlaamse snelwegen naast de route, als die door Vlaanderen gaat.

        De meetpunten eens per dag, de snelheden hooguit eens per 4,5 minuut (± 1 MB ingepakt).
        """
        if not vlaanderen.route_door_vlaanderen(route.punten):
            return None
        sessie = async_get_clientsession(self.hass)
        try:
            async with self._miv_slot:
                if time.monotonic() - self._miv_config[0] > MIV_CONFIG_MAX_LEEFTIJD or not self._miv_config[1]:
                    ruw = await vlaanderen_miv.haal(sessie, vlaanderen_miv.CONFIG_URL)
                    if ruw is not None:
                        config = await self.hass.async_add_executor_job(vlaanderen_miv.lees_config, ruw)
                        if config:
                            self._miv_config = (time.monotonic(), config)
                if time.monotonic() - self._miv[0] > NDW_LIVE_MAX_LEEFTIJD:
                    ruw = await vlaanderen_miv.haal(sessie, vlaanderen_miv.DATA_URL)
                    if ruw is not None:
                        self._miv = (
                            time.monotonic(),
                            await self.hass.async_add_executor_job(vlaanderen_miv.lees_snelheden, ruw),
                        )
                        _LOGGER.debug("Verkeerscentrum: snelheden van %d meetpunten", len(self._miv[1]))
            if not self._miv_config[1] or not self._miv[1]:
                return None
            return await self.hass.async_add_executor_job(
                vlaanderen_miv.vergelijk, route, self._miv_config[1], self._miv[1]
            )
        except Exception:
            _LOGGER.warning("Gemeten snelheden van het Verkeerscentrum mislukt", exc_info=True)
            return None


def _agendasleutel(k: dict[str, Any]) -> tuple[str, str, str, str]:
    return (k.get("titel", ""), k.get("start", ""), k.get("locatie", ""), k.get("vervoer", AUTO))


class ReistijdCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Berekent de reistijd naar alle afspraken van één persoon."""

    config_entry: ConfigEntry
    ritten: RittenVolger

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, opendata: OpenData) -> None:
        interval = int(entry.options.get(CONF_INTERVAL, STANDAARD_INTERVAL))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=interval),
        )
        self.entry = entry
        self.opendata = opendata
        self._store = Store[dict[str, Any]](hass, OPSLAG_VERSIE, f"{DOMAIN}.{entry.entry_id}")
        self.details: dict[str, dict[str, Any]] = {}
        self._geo: dict[str, dict[str, Any]] = {}
        self._nacht: dict[str, dict[str, Any]] = {}
        self._tt_meldingen: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._palen: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._alt: dict[str, tuple[float, tomtom.Route]] = {}
        # Terugreizen die de kaart los opvroeg (afspraken verder weg): per afspraak bewaard.
        self._terug_los: dict[str, dict[str, Any]] = {}
        self._vertrektijden: dict[str, Any] = {}  # laatst gemelde stand per afspraak (vertrek verschoven)
        self._valhalla: dict[str, tuple[float, tomtom.Route]] = {}
        self._radar: dict[str, tuple[float, list[tuple[datetime, float]]]] = {}
        self._vorige: list[dict[str, Any]] = []
        self._forceer = False
        # Afspraken waarvoor je zelf op 'Route berekenen' drukte (ook als ze uitgesloten zijn,
        # dicht bij huis liggen of buiten de eerste 25 vallen).
        self._handmatig: set[str] = set()
        self._reden = ""
        self._zonder_adres: list[dict[str, Any]] = []
        self._handtekening: set[tuple[str, str, str, str]] | None = None
        self._gelezen: set[tuple[str, str, str, str]] | None = None
        self._rondeslot = asyncio.Lock()
        self.naar_huis = NaarHuis(self)

    # ---------- opslag ----------

    async def async_laden(self) -> None:
        if data := await self._store.async_load():
            self._vorige = data.get("afspraken", [])
            self.details = data.get("details", {})
            self._geo = data.get("geo", {})
            self._nacht = data.get("nacht", {})
            self._handmatig = set(data.get("handmatig", []))
            self.naar_huis.laden(data.get("naar_huis"))

    def _opslag(self) -> dict[str, Any]:
        afspraken = (self.data or {}).get("afspraken", self._vorige)
        bewaar = {sleutel(a["titel"], a["start"]) for a in afspraken}
        grens = (dt_util.now() - timedelta(days=GEO_CACHE_DAGEN)).isoformat()
        nacht_grens = (dt_util.now() - timedelta(days=NACHT_BEWAREN_DAGEN)).isoformat()
        return {
            "afspraken": afspraken,
            "details": {k: v for k, v in self.details.items() if k.removesuffix(TERUG) in bewaar},
            "geo": {k: v for k, v in self._geo.items() if v.get("t", "") >= grens},
            "nacht": {k: v for k, v in self._nacht.items() if v.get("t", "") >= nacht_grens},
            "handmatig": sorted(self._handmatig),
            "naar_huis": self.naar_huis.opslag(),
        }

    def bewaar_straks(self) -> None:
        self._store.async_delay_save(self._opslag, 5)

    async def async_opslaan_nu(self) -> None:
        await self._store.async_save(self._opslag())

    # ---------- instellingen ----------

    def _opt(self, sleutel_: str, standaard: Any = None) -> Any:
        return self.entry.options.get(sleutel_, standaard)

    optie = _opt  # voor de andere onderdelen van de integratie

    def thuis(self) -> tuple[float, float] | None:
        st = self.hass.states.get(self._opt(CONF_THUIS, "zone.home"))
        if st and st.attributes.get(ATTR_LATITUDE) is not None:
            return (float(st.attributes[ATTR_LATITUDE]), float(st.attributes[ATTR_LONGITUDE]))
        return None

    def huidige_plek(self) -> tuple[float, float] | None:
        st = self.hass.states.get(self._opt(CONF_PERSOON, ""))
        if st:
            lat, lon = st.attributes.get(ATTR_LATITUDE), st.attributes.get(ATTR_LONGITUDE)
            if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                return (float(lat), float(lon))
        return None

    def marge(self) -> int:
        if ent := self._opt(CONF_MARGE_ENTITEIT):
            st = self.hass.states.get(ent)
            try:
                return int(float(st.state))  # type: ignore[union-attr]
            except (AttributeError, TypeError, ValueError):
                pass
        return int(self._opt(CONF_MARGE, STANDAARD_MARGE))

    def gewenste_agendas(self) -> list[str]:
        """Ingestelde agenda's; werkagenda's alleen als de 'geen werk'-schakelaar niet aan staat."""
        lijst = list(self._opt(CONF_AGENDAS, []))
        geen_werk = self._opt(CONF_GEEN_WERK)
        if not geen_werk or not self.hass.states.is_state(geen_werk, STATE_ON):
            lijst += [a for a in self._opt(CONF_WERK_AGENDAS, []) if a not in lijst]
        return lijst

    def agendas(self) -> list[str]:
        """Ingestelde agenda's die nu beschikbaar zijn."""
        return [
            a
            for a in self.gewenste_agendas()
            if (st := self.hass.states.get(a)) and st.state not in ("unavailable", "unknown")
        ]

    def vensters(self) -> list[rekenen.Venster]:
        try:
            return rekenen.parse_spitstijden(self._opt(CONF_SPITSTIJDEN, STANDAARD_SPITSTIJDEN))
        except ValueError:
            return rekenen.parse_spitstijden(STANDAARD_SPITSTIJDEN)

    # ---------- berekenen ----------

    async def async_herbereken_alles(self) -> None:
        """Dienst: alles opnieuw berekenen, ook wat nog hergebruikt mocht worden."""
        self._forceer = True
        await self.async_refresh()
        await self.naar_huis.async_tik(forceer=True)

    async def vraag_route(
        self,
        van: tuple[float, float],
        naar: tuple[float, float],
        vervoer: str,
        aankomst: datetime | None = None,
        vertrek: datetime | None = None,
    ) -> tomtom.Route:
        """Route per vervoer: auto via TomTom (met verkeer) of, zonder sleutel, via Valhalla (zonder
        verkeer); fiets via Valhalla op OpenStreetMap (te ver: OSRM; terugval: TomTom), OV via Transitous.
        Fouten komen als TomTomFout terug."""
        sessie = async_get_clientsession(self.hass)
        sleutel_tt = self.tomtom_sleutel()
        zonder_veren = self.zonder_veren()
        if vervoer == OV:
            try:
                return await transitous.bereken_ov(sessie, van, naar, aankomst=aankomst, vertrek=vertrek)
            except transitous.TransitousFout as err:
                raise tomtom.TomTomFout(str(err)) from None
        if vervoer == FIETS or not sleutel_tt:
            fietstype = str(self._opt(CONF_FIETSTYPE, STANDAARD_FIETSTYPE))
            k = f"{vervoer}|{fietstype}|{van[0]:.3f},{van[1]:.3f}>{naar[0]:.3f},{naar[1]:.3f}"
            tijd, route = self._valhalla.get(k, (0.0, None))
            if route is not None and time.monotonic() - tijd < VALHALLA_MAX_LEEFTIJD:
                return route
            route = None
            try:
                if vervoer == FIETS:
                    route = await valhalla.bereken_fietsroute(
                        sessie, van, naar, fietstype=fietstype, zonder_veren=zonder_veren, taal=self.taal()
                    )
                else:
                    route = await valhalla.bereken_autoroute(
                        sessie, van, naar, zonder_veren=zonder_veren, taal=self.taal()
                    )
            except valhalla.ValhallaFout as err:
                fout = str(err)
                if vervoer == FIETS and err.te_ver:
                    # Langer dan Valhalla rekent (150 km): OSRM, ook over fietspaden, zonder sleutel.
                    try:
                        route = await osrm.bereken_fietsroute(sessie, van, naar, fietstype=fietstype)
                        # OSRM kan het niet; wel onthouden, anders rekenen we elke ronde opnieuw.
                        route.zonder_veren = zonder_veren
                    except osrm.OsrmFout as err_osrm:
                        fout = f"{err}; {err_osrm}"
                if route is None:
                    if not sleutel_tt:
                        raise tomtom.TomTomFout(fout) from None
                    _LOGGER.debug("Valhalla: %s; route via TomTom", fout)
            if route is not None:
                if len(self._valhalla) > 200:
                    self._valhalla.clear()
                self._valhalla[k] = (time.monotonic(), route)
                return route
        return await tomtom.bereken_route(
            sessie,
            sleutel_tt,
            van,
            naar,
            aankomst=aankomst,
            vertrek=vertrek,
            vervoer=vervoer,
            zonder_veren=zonder_veren,
            taal=self.taal(),
        )

    async def normale_route(
        self, van: tuple[float, float], naar: tuple[float, float], vertrek: datetime
    ) -> tomtom.Route:
        """De snelste autoroute zonder het verkeer van nu (alleen met TomTom-sleutel)."""
        sleutel_tt = self.tomtom_sleutel()
        if not sleutel_tt:
            raise tomtom.TomTomFout("geen TomTom-sleutel")
        return await tomtom.bereken_route(
            async_get_clientsession(self.hass),
            sleutel_tt,
            van,
            naar,
            vertrek=vertrek,
            verkeer=False,
            zonder_veren=self.zonder_veren(),
            taal=self.taal(),
        )

    def zonder_veren(self) -> bool:
        return bool(self._opt(CONF_VEREN_VERMIJDEN, False))

    def _veren_anders(self, reis: dict[str, Any]) -> bool:
        """Is 'Veren vermijden' omgezet sinds deze route berekend is?"""
        return reis.get("vervoer", AUTO) != OV and bool(reis.get("zonder_veren")) != self.zonder_veren()

    def taal(self) -> str:
        """Taal voor TomTom, Valhalla en Nominatim, uit de instellingen van Home Assistant."""
        return taalcode(self.hass.config.language)

    def tomtom_sleutel(self) -> str | None:
        """De TomTom-sleutel, of None (geen sleutel, of TomTom uitgezet): dan route via Valhalla en
        verkeer alleen van NDW en Autobahn."""
        if not self._opt(CONF_TOMTOM, True):
            return None
        return (self.entry.data.get(CONF_API_KEY) or "").strip() or None

    async def _lees_kandidaten(self, kalenders: list[str], nu: datetime) -> list[dict[str, Any]]:
        agenda = await self.hass.services.async_call(
            "calendar",
            "get_events",
            {"entity_id": kalenders, "duration": {"days": int(self._opt(CONF_DAGEN, STANDAARD_DAGEN))}},
            blocking=True,
            return_response=True,
        )
        # Agenda-items zonder adres: als vermelding in de lijst (optie), zonder route.
        self._zonder_adres = (
            rekenen.zonder_adres(
                agenda or {}, nu, str(self._opt(CONF_UITSLUITEN, STANDAARD_UITSLUITEN)).split(","), MAX_ZONDER_ADRES
            )
            if self._opt(CONF_ZONDER_ADRES, False)
            else []
        )
        return rekenen.kandidaten(
            agenda or {},
            nu,
            str(self._opt(CONF_UITSLUITEN, STANDAARD_UITSLUITEN)).split(","),
            None,
            str(self._opt(CONF_FIETS, STANDAARD_FIETS)).split(","),
            met_uitgesloten=True,
            ov_woorden=str(self._opt(CONF_OV, STANDAARD_OV)).split(","),
            hele_dag=rekenen.tijd_uit_tekst(self._opt(CONF_HELE_DAG, "")),
            agenda_vervoer={
                **{a: FIETS for a in self._opt(CONF_FIETS_AGENDAS, []) or []},
                **{a: OV for a in self._opt(CONF_OV_AGENDAS, []) or []},
            },
            auto_woorden=AUTO_WOORDEN,
        )

    async def async_kijk_agenda(self, _nu: datetime | None = None) -> None:
        """Elke minuut in de agenda kijken (lokaal, geen TomTom). Een nieuwe of verplaatste afspraak
        staat meteen in de lijst als 'nieuw'; de route volgt bij de gewone ronde. Een verwijderde
        afspraak verdwijnt meteen."""
        if not self.data or self._handtekening is None:
            return
        kalenders = self.agendas()
        if not kalenders or len(kalenders) < len(self.gewenste_agendas()):
            return
        nu = dt_util.now()
        try:
            kandidaten = await self._lees_kandidaten(kalenders, nu)
        except HomeAssistantError:
            return
        sleutels = {_agendasleutel(k) for k in kandidaten}
        if sleutels == self._handtekening:
            if self._zonder_adres != self.data.get("zonder_adres", []):
                self.async_set_updated_data({**self.data, "zonder_adres": self._zonder_adres})
            return
        self._handtekening = sleutels
        afspraken = [
            a
            for a in self.data.get("afspraken", [])
            if _agendasleutel(a) in sleutels or ((a.get("terug") or a.get("door_naar")) and rekenen.lopend(a, nu))
        ]
        zonder = [z for z in self.data.get("zonder_route", []) if _agendasleutel(z) in sleutels]
        bekend = {_agendasleutel(a) for a in afspraken + zonder}
        for k in kandidaten:
            if _agendasleutel(k) not in bekend:
                zonder.append(
                    {x: k[x] for x in ("titel", "start", "locatie", "vervoer")}
                    | {"reden": "uitgesloten" if k.get("uitgesloten") else "nieuw"}
                    | ({"hele_dag": True} if k.get("hele_dag") else {})
                )
        zonder.sort(key=lambda z: z["start"])
        self.async_set_updated_data(
            {
                **self.data,
                "afspraken": afspraken,
                "zonder_route": zonder[:MAX_ZONDER_ROUTE],
                "zonder_adres": self._zonder_adres,
            }
        )

    async def _async_update_data(self) -> dict[str, Any]:
        # Eén ronde tegelijk: de geplande ronde, 'herberekenen' en 'Route berekenen' kunnen samenvallen.
        async with self._rondeslot:
            uit = await self._ronde()
        self._meld_verschoven(uit["afspraken"])
        # Kwam er tijdens de ronde een afspraak bij (of verdween er een), dan heeft de minuutcontrole
        # die al gezien, maar deze uitkomst nog niet: zet de handtekening op wat deze ronde las,
        # zodat de volgende controle het verschil weer ziet.
        if self._gelezen is not None:
            self._handtekening, self._gelezen = self._gelezen, None
        return uit

    def _bereik(self, conf_vol: str, conf_sensor: str) -> tuple[float | None, float | None]:
        """Actieradius in km: (volle accu, wat de sensor nu zegt)."""
        vol = float(self._opt(conf_vol) or 0) or None
        st = self.hass.states.get(ent) if (ent := self._opt(conf_sensor)) else None
        try:
            stand = float(st.state)  # type: ignore[union-attr]
        except (AttributeError, TypeError, ValueError):
            return vol, None
        if not math.isfinite(stand) or stand < 0:
            return vol, None
        eenheid = st.attributes.get(ATTR_UNIT_OF_MEASUREMENT)  # type: ignore[union-attr]
        if eenheid == PERCENTAGE:  # alleen het accupercentage: dat deel van de volle actieradius
            return vol, vol * min(stand, 100) / 100 if vol else None
        if eenheid in DistanceConverter.VALID_UNITS:
            stand = DistanceConverter.convert(stand, eenheid, UnitOfLength.KILOMETERS)
        return vol, stand

    def _laadcheck(self, afspraken: list[dict[str, Any]], nu: datetime) -> None:
        """Haal je het zonder laden? Per vervoer, als er een actieradius bekend is."""
        rekenen.laadcheck(
            afspraken,
            {
                AUTO: self._bereik(CONF_AUTO_BEREIK, CONF_AUTO_BEREIK_SENSOR),
                FIETS: self._bereik(CONF_FIETS_BEREIK, CONF_FIETS_BEREIK_SENSOR),
            },
            nu,
            self.thuis(),
            dt_util.get_default_time_zone(),
        )

    def _laadtijd(self, reis: dict[str, Any], laden: Mapping[str, Any] | None, terug: bool = False) -> tuple[int, int]:
        """Minuten laden en aantal stops op deze autorit, als die optie aan staat."""
        if not self._opt(CONF_LAADTIJD, True) or reis.get("vervoer", AUTO) != AUTO:
            return 0, 0
        vermogen = float(self._opt(CONF_LAADVERMOGEN) or STANDAARD_LAADVERMOGEN)
        return rekenen.laadtijd(laden, float(reis.get("km") or 0), terug, vermogen)

    def _laadtijd_vast(self, vorige: list[dict[str, Any]], nu: datetime) -> dict[str, tuple[int, int]]:
        """Ben je al vertrokken, dan zegt de sensor niet meer wat je voor de hele rit moet laden (de
        kilometers van de rit staan er nog, de accu is al leger): dan blijft de laadtijd zoals hij was."""
        vast: dict[str, tuple[int, int]] = {}
        if not self._opt(CONF_LAADTIJD, True):
            return vast
        for a in vorige:
            k, terug = sleutel(a["titel"], a["start"]), a.get("terug")
            for deel, reis, weg in (
                ("", a, a["vertrek"] if a.get("vanaf_huis") else None),
                (TERUG, terug, a.get("eind")),
            ):
                if reis and weg and datetime.fromisoformat(weg) <= nu:
                    basis = reis.get("laad_basis") or {}
                    vast[k + deel] = (int(reis.get("laadtijd") or 0), int(basis.get("stops") or 0))
        return vast

    def _meld_verschoven(self, afspraken: list[dict[str, Any]]) -> None:
        """Event als de vertrektijd van een afspraak merkbaar eerder of later is geworden."""
        drempel = int(self._opt(CONF_VERSCHUIVING, STANDAARD_VERSCHUIVING))
        nu = dt_util.now()
        ijkpunten: dict[str, Any] = {}
        for a in afspraken:
            k = sleutel(a["titel"], a["start"])
            vorig = self._vertrektijden.get(k)
            ijkpunten[k], verschil = rekenen.vertrek_verschoven(vorig, a, nu, drempel)
            if not verschil or drempel <= 0:
                continue
            self.hass.bus.async_fire(
                EVENT_VERSCHOVEN,
                {
                    **{v: a.get(v) for v in EVENT_VELDEN},
                    "vorig_vertrek": vorig["vertrek"],
                    "vorige_minuten": vorig.get("minuten"),
                    "verschil": abs(verschil),
                    "richting": "eerder" if verschil < 0 else "later",
                    "persoon": self._opt(CONF_PERSOON),
                    "config_entry_id": self.entry.entry_id,
                },
            )
        self._vertrektijden = ijkpunten

    async def _ronde(self) -> dict[str, Any]:
        forceer, self._forceer = self._forceer, False
        nu = dt_util.now()
        vorige = (self.data or {}).get("afspraken", self._vorige)
        gewenst = self.gewenste_agendas()
        kalenders = self.agendas()
        thuis = self.thuis()
        zonder_vorig = (self.data or {}).get("zonder_route", [])
        adres_vorig = (self.data or {}).get("zonder_adres", [])
        if not gewenst:
            return {"afspraken": [], "zonder_route": [], "zonder_adres": [], "bijgewerkt": nu.isoformat()}
        # Tijdens het opstarten zijn agenda's of de thuislocatie vaak nog niet beschikbaar: dan de
        # vorige afspraken houden in plaats van ze te wissen. Na het opstarten volgt een nieuwe ronde.
        if thuis is None or not kalenders or (len(kalenders) < len(gewenst) and not self.hass.is_running):
            return {
                "afspraken": vorige,
                "zonder_route": zonder_vorig,
                "zonder_adres": adres_vorig,
                "bijgewerkt": (self.data or {}).get("bijgewerkt", nu.isoformat()),
            }

        try:
            kandidaten = await self._lees_kandidaten(kalenders, nu)
        except HomeAssistantError as err:
            _LOGGER.warning("Agenda's lezen mislukt: %s", err)
            return {
                "afspraken": vorige,
                "zonder_route": zonder_vorig,
                "zonder_adres": adres_vorig,
                "bijgewerkt": nu.isoformat(),
            }
        self._handtekening = self._gelezen = {_agendasleutel(k) for k in kandidaten}
        # Rekenen met de ritten zonder laadtijd; die komt er aan het eind (opnieuw) bij.
        laad_vast = self._laadtijd_vast(vorige, nu)
        met_laadtijd, vorige = vorige, [rekenen.zonder_laadtijd(a) for a in vorige]
        verwachting = await self._weer()
        marge = self.marge()
        vensters = self.vensters()
        factor = self.ritten.spitsfactor if hasattr(self, "ritten") else None
        herkomst = self.huidige_plek() or thuis
        sleutel_tt = self.tomtom_sleutel() or ""
        sessie = async_get_clientsession(self.hass)

        resultaten: list[dict[str, Any]] = []
        zonder: list[dict[str, Any]] = []
        self._handmatig &= {sleutel(k["titel"], k["start"]) for k in kandidaten}

        def zonder_route(k: dict[str, Any], reden: str) -> None:
            zonder.append(
                {x: k[x] for x in ("titel", "start", "locatie")}
                | {"vervoer": k["vervoer"], "reden": reden}
                | ({"hele_dag": True} if k.get("hele_dag") else {})
            )

        # Afspraken die bezig zijn staan niet meer in de agenda-lijst (die begint bij nu): houden tot
        # je thuis bent (met de terugreis) of tot je doorrijdt naar de volgende.
        gezien_k = {sleutel(k["titel"], k["start"]) for k in kandidaten}
        lopende = [
            a
            for a, oud in zip(vorige, met_laadtijd, strict=True)
            if (a.get("terug") or a.get("door_naar"))
            and rekenen.lopend(oud, nu)
            and sleutel(a["titel"], a["start"]) not in gezien_k
        ]
        eindtijden = {sleutel(k["titel"], k["start"]): k.get("eind") for k in kandidaten}
        keten_agendas = set(self._opt(CONF_KETEN_AGENDAS, []) or [])

        for k in kandidaten:
            hand = sleutel(k["titel"], k["start"]) in self._handmatig
            if k.get("uitgesloten") and not hand:
                zonder_route(k, "uitgesloten")
                continue
            if len(resultaten) >= MAX_AFSPRAKEN and not hand:
                zonder_route(k, "later")
                continue
            vorig = rekenen.zoek_vorige(vorige, k)
            # Extra marge voor deze afspraak: "+15" in de titel.
            extra = rekenen.extra_marge(k["titel"])
            # Afspraken achter elkaar: doorrijden vanaf de vorige afspraak (of tussendoor naar huis).
            keten = None
            if k.get("agenda") in keten_agendas:
                keten = await self._keten_voor(sessie, k, lopende + resultaten, thuis, marge + extra, vorig)
            keten_anders = vorig is not None and (
                vorig.get("vanaf"),
                vorig.get("vanaf_start"),
                vorig.get("vanaf_eind"),
            ) != ((keten["titel"], keten["start"], keten["eind"]) if keten else (None, None, None))
            # TomTom aan- of uitgezet: een autoroute van de andere bron niet hergebruiken.
            andere_bron = (
                vorig is not None
                and vorig.get("vervoer", "auto") == "auto"
                and (vorig.get("bron") == "TomTom") != bool(sleutel_tt)
            )
            # Pauzes aan- of uitgezet: een lange rit opnieuw rekenen.
            pauzes_anders = vorig is not None and bool(vorig.get("pauze_extra")) != bool(
                self._opt(CONF_PAUZES, True) and vorig.get("vervoer") != "ov" and vorig.get("minuten", 0) > 120
            )
            marge_anders = vorig is not None and vorig.get("marge_extra", 0) != extra
            if (
                not forceer
                and not andere_bron
                and not marge_anders
                and not pauzes_anders
                and not (vorig is not None and self._veren_anders(vorig))
                and not keten_anders
                and rekenen.mag_hergebruiken(vorig, nu)
            ):
                vorig["eind"] = eindtijden.get(sleutel(k["titel"], k["start"]))  # type: ignore[index]
                resultaten.append(vorig)  # type: ignore[arg-type]
                continue
            nieuw = await self._bereken(
                sessie,
                sleutel_tt,
                k,
                nu,
                thuis,
                herkomst,
                marge + extra,
                vensters,
                factor,
                verwachting,
                handmatig=hand,
                vanaf=keten,
                rijtijd=int((vorig or {}).get("minuten") or 0) + int((vorig or {}).get("laadtijd") or 0),
            )
            if nieuw is not None:
                nieuw["eind"] = eindtijden.get(sleutel(k["titel"], k["start"]))
            if nieuw is not None and k.get("hele_dag"):
                nieuw["hele_dag"] = True  # starttijd aangenomen; de kaart zegt dat
            if nieuw is not None:
                resultaten.append(nieuw)
            elif vorig is not None:
                resultaten.append(vorig)
            else:
                zonder_route(k, self._reden or "geen_route")
        # De eindtijd kan veranderen zonder dat de route anders wordt.
        for a in resultaten:
            if (eind := eindtijden.get(sleutel(a["titel"], a["start"]))) is not None:
                a["eind"] = eind
            else:
                a.pop("eind", None)

        # Doorrijden: niet eerder weg dan de vorige afspraak afgelopen is; die vorige zegt waar je heen gaat.
        resultaten = lopende + resultaten
        door = {sleutel(a["vanaf"], a["vanaf_start"]): a for a in resultaten if a.get("vanaf")}
        for a in resultaten:
            if (naar := door.get(sleutel(a["titel"], a["start"]))) is not None:
                a["door_naar"], a["door_naar_start"] = naar["titel"], naar["start"]
            else:
                a.pop("door_naar", None)
                a.pop("door_naar_start", None)
        # Laden onderweg: eerder weg. Eerst dat, dan pas kijken of het na de vorige afspraak krap wordt.
        self._laadcheck(resultaten, nu)
        for a in resultaten:
            vast = laad_vast.get(sleutel(a["titel"], a["start"]))
            rekenen.laadtijd_toepassen(a, *(vast or self._laadtijd(a, a.get("laden"))))
            rekenen.keten_toepassen(a)

        if self._opt(CONF_TERUGREIS, True):
            await self._terugreizen(resultaten, nu, thuis, vensters, factor, verwachting, forceer=forceer)
        else:
            for a in resultaten:
                a.pop("terug", None)
                a.pop("eind", None)  # dan ook geen Heen/Terug op de kaart

        # Nu de terugreis bekend is: de laadcheck compleet, en laden op de terugweg (later thuis).
        self._laadcheck(resultaten, nu)
        for a in resultaten:
            if terug := a.get("terug"):
                vast = laad_vast.get(sleutel(a["titel"], a["start"]) + TERUG)
                rekenen.laadtijd_toepassen(terug, *(vast or self._laadtijd(terug, a.get("laden"), True)), True)
        self._vorige = resultaten
        self._store.async_delay_save(self._opslag, 5)
        return {
            "afspraken": resultaten,
            "zonder_route": zonder[:MAX_ZONDER_ROUTE],
            "zonder_adres": self._zonder_adres,
            "bijgewerkt": nu.isoformat(),
        }

    async def _keten_voor(
        self,
        sessie: Any,
        k: dict[str, Any],
        eerder: list[dict[str, Any]],
        thuis: tuple[float, float],
        marge: int,
        vorig: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        """De vorige afspraak als je daarvandaan doorrijdt, of None als je tussendoor naar huis gaat."""
        p = rekenen.vorige_in_keten(eerder, k, dt_util.get_default_time_zone())
        if p is None:
            return None
        punt = (vorig or {}).get("naar") or await self._geocode(sessie, k["locatie"])
        if not punt or punt.get("lat") is None:
            return None
        vervoer = k.get("vervoer", AUTO)
        # Naar huis: zo lang als de rit naar de vorige afspraak (zonder verkeer), verder geschat.
        naar_huis = (
            int(p.get("minuten_tomtom") or p.get("minuten") or 0)
            if p.get("vanaf_huis") and not p.get("vanaf")
            else rekenen.schat_minuten(afstand_km((p["naar"]["lat"], p["naar"]["lon"]), thuis), vervoer)
        )
        huis_naar = rekenen.schat_minuten(afstand_km(thuis, (punt["lat"], punt["lon"])), vervoer)
        if not rekenen.doorrijden(p, datetime.fromisoformat(k["start"]), marge, naar_huis, huis_naar):
            return None
        return {x: p[x] for x in ("titel", "start", "eind", "naar")}

    async def _terugreizen(
        self,
        afspraken: list[dict[str, Any]],
        nu: datetime,
        thuis: tuple[float, float],
        vensters: list[rekenen.Venster],
        factor: float | None,
        verwachting: list[dict[str, Any]],
        *,
        forceer: bool = False,
    ) -> None:
        """De terugreis naar huis, alleen voor de afspraak die bezig is en de eerstvolgende (zuinig
        met TomTom). Ver vooruit eens per uur met de voorspelling; vanaf anderhalf uur voor het
        terugrijden elke ronde met het verkeer van nu, en het laatste uur ook met de metingen."""
        volgende = rekenen.volgende(afspraken, nu)
        # Rijd je na de eerstvolgende door naar een volgende afspraak, dan gaat het om de terugreis
        # na de laatste van die reeks.
        volgorde = {sleutel(a["vanaf"], a["vanaf_start"]): a for a in afspraken if a.get("vanaf")}
        laatste, gezien = volgende, set()
        while laatste and (s := sleutel(laatste["titel"], laatste["start"])) in volgorde and s not in gezien:
            gezien.add(s)
            laatste = volgorde[s]
        doelen = {
            sleutel(a["titel"], a["start"])
            for a in afspraken
            if a.get("eind")
            and (
                rekenen.lopend(a, nu) or (laatste and a["titel"] == laatste["titel"] and a["start"] == laatste["start"])
            )
        }
        for a in afspraken:
            k = sleutel(a["titel"], a["start"])
            if k not in doelen or not a.get("naar") or a.get("door_naar"):
                a.pop("terug", None)
                continue
            eind = datetime.fromisoformat(a["eind"])
            vertrek = rekenen.terug_vertrek(eind, nu)
            veren_anders = bool(a.get("terug")) and self._veren_anders(a["terug"])
            if not forceer and not veren_anders and not rekenen.terug_nodig(a.get("terug"), vertrek, nu):
                continue
            try:
                terug = await self._bereken_terug(a, eind, vertrek, nu, thuis, vensters, factor, verwachting)
            except tomtom.TomTomFout as err:
                _LOGGER.debug("Geen terugreis voor %s: %s", a["titel"], err)
                continue  # de vorige terugreis (als die er is) blijft staan
            a["terug"] = terug

    async def _bereken_terug(
        self,
        a: dict[str, Any],
        eind: datetime,
        vertrek: datetime,
        nu: datetime,
        thuis: tuple[float, float],
        vensters: list[rekenen.Venster],
        factor: float | None,
        verwachting: list[dict[str, Any]],
        *,
        vervoer: str | None = None,
        details_sleutel: str | None = None,
    ) -> dict[str, Any]:
        vervoer = vervoer or a.get("vervoer", AUTO)
        van = (a["naar"]["lat"], a["naar"]["lon"])
        # TomTom rekent vooruit vanaf de vertrektijd; is die al (bijna) nu, dan het verkeer van nu.
        route = await self.vraag_route(
            van,
            thuis,
            vervoer,
            vertrek=vertrek if vervoer == OV or vertrek - nu > timedelta(minutes=2) else None,
        )
        vergelijking = None
        if vervoer == AUTO and vertrek - nu <= timedelta(hours=1) and self._opt(CONF_NDW, True):
            vergelijking = await self.opendata.async_vergelijk(route)
        terug = rekenen.bouw_terug(
            route,
            eind=eind,
            vertrek=vertrek,
            nu=nu,
            vensters=vensters,
            spitsfactor=factor,
            vervoer=vervoer,
            ndw=vergelijking,
            tijdzone=dt_util.get_default_time_zone(),
            pauzes=bool(self._opt(CONF_PAUZES, True)),
        )
        terug["van"] = {"lat": round(van[0], 5), "lon": round(van[1], 5)}
        terug["naar"] = {"lat": round(thuis[0], 5), "lon": round(thuis[1], 5)}
        if vervoer == FIETS:
            terug = await self._fietsweer_terug(terug, route, verwachting, nu)
        fiets = vervoer != AUTO
        self.details[details_sleutel or sleutel(a["titel"], a["start"]) + TERUG] = {
            "punten": [[round(x, 5), round(y, 5)] for x, y in route.punten],
            "secties": route.secties,
            "voortgang": route.voortgang,
            "wegnummers": route.wegnummers,
            "ndw": (vergelijking or {}).get("stukken", []),
            "flitsers": osm.langs_route(self.opendata.flitsers, route.punten)
            if self._opt(CONF_FLITSERS, True) and not fiets
            else [],
        }
        return terug

    async def _fietsweer_terug(
        self, terug: dict[str, Any], route: tomtom.Route, verwachting: list[dict[str, Any]], nu: datetime
    ) -> dict[str, Any]:
        """Wind en regen op de fiets terug: tegenwind maakt de reis langer (je bent later thuis)."""
        vertrek = datetime.fromisoformat(terug["vertrek"])
        weer = self._opt(CONF_WEER)
        staat = self.hass.states.get(weer) if weer else None
        wind = fietsweer.wind_op(
            vertrek + timedelta(minutes=route.minuten / 2),
            verwachting,
            staat.attributes if staat else None,
            staat.attributes.get("wind_speed_unit") if staat else None,
            nu,
        )
        if wind and (
            w := fietsweer.wind_langs_route(route.punten, *wind, str(self._opt(CONF_FIETSTYPE, STANDAARD_FIETSTYPE)))
        ):
            w["extra"] = round(route.minuten * (w["factor"] - 1))
            terug["wind"] = w
            if w["extra"] > 0:
                terug["wind_extra"] = w["extra"]
                terug["minuten"] += w["extra"]
                terug["thuis"] = (vertrek + timedelta(minutes=terug["minuten"])).isoformat()
        radar: list[tuple[datetime, float]] = []
        if vertrek - nu < timedelta(hours=2):
            radar = await self._buienradar((terug["van"]["lat"], terug["van"]["lon"]), nu)
        if regen := fietsweer.regen_tijdens(vertrek, datetime.fromisoformat(terug["thuis"]), radar, verwachting):
            terug["regen"] = regen
        return terug

    async def fietsweer_terug(self, terug: dict[str, Any], route: tomtom.Route, nu: datetime) -> dict[str, Any]:
        return await self._fietsweer_terug(terug, route, await self._weer(), nu)

    async def async_terug_kaart(self, afspraak: dict[str, Any], vervoer: str | None = None) -> dict[str, Any] | None:
        """De terugreis voor de kaart (de wissel Heen/Terug): als afspraak met route en meldingen.
        Voor een afspraak verder weg (zonder terugreis in de lijst), of met ander vervoer dan de
        afspraak zelf (de vervoerwissel), rekent hij hem nu uit."""
        eigen = afspraak.get("vervoer", AUTO)
        vervoer = vervoer or eigen
        k = sleutel(afspraak["titel"], afspraak["start"]) + TERUG + ("" if vervoer == eigen else "|" + vervoer)
        terug = afspraak.get("terug") if vervoer == eigen else None
        if not terug:
            if not afspraak.get("eind") or not afspraak.get("naar") or not self._opt(CONF_TERUGREIS, True):
                return None
            thuis = self.thuis()
            if thuis is None:
                return None
            nu = dt_util.now()
            eind = datetime.fromisoformat(afspraak["eind"])
            vertrek = rekenen.terug_vertrek(eind, nu)
            terug = self._terug_los.get(k)
            if terug is None or rekenen.terug_nodig(terug, vertrek, nu) or k not in self.details:
                terug = await self._bereken_terug(
                    afspraak,
                    eind,
                    vertrek,
                    nu,
                    thuis,
                    self.vensters(),
                    self.ritten.spitsfactor if hasattr(self, "ritten") else None,
                    await self._weer() if vervoer == FIETS else [],
                    vervoer=vervoer,
                    details_sleutel=k,
                )
                # Alleen de afspraken die nu in de lijst staan bewaren (met elk vervoer).
                bekend = {sleutel(a["titel"], a["start"]) for a in (self.data or {}).get("afspraken", [])}
                self._terug_los = {x: v for x, v in self._terug_los.items() if x.split(TERUG)[0] in bekend}
                self._terug_los[k] = terug
            if vervoer == eigen:
                terug = dict(terug)
                rekenen.laadtijd_toepassen(terug, *self._laadtijd(terug, afspraak.get("laden"), True), True)
        details = self.details.get(k) or {}
        reis = {
            **{x: afspraak.get(x) for x in ("titel", "start", "eind", "locatie", "adres", "marge")},
            **terug,
            "aankomst": terug["thuis"],
            "richting": "terug",
            "vanaf_huis": True,  # niet "vanaf je huidige plek" zeggen
            **({"laden": afspraak["laden"]} if vervoer == eigen and afspraak.get("laden") else {}),
        }
        try:
            extra = await self.async_kaart(reis, details, k)
        except Exception:
            _LOGGER.exception("Drukte en meldingen voor de terugreis mislukt")
            extra = {}
        return {
            "afspraak": reis,
            **{x: v for x, v in details.items() if x not in ("voortgang", "wegnummers")},
            **extra,
        }

    async def async_bereken_handmatig(self, titel: str, start: str) -> dict[str, Any] | None:
        """'Route berekenen' op de kaart: deze afspraak voortaan meenemen en meteen rekenen."""
        self._handmatig.add(sleutel(titel, start))
        self._store.async_delay_save(self._opslag, 5)
        await self.async_refresh()
        afspraak = next(
            (a for a in (self.data or {}).get("afspraken", []) if a["titel"] == titel and a["start"] == start), None
        )
        if afspraak is None:
            reden = next(
                (
                    z["reden"]
                    for z in (self.data or {}).get("zonder_route", [])
                    if z["titel"] == titel and z["start"] == start
                ),
                "geen_route",
            )
            return {"afspraak": None, "reden": reden}
        return {"afspraak": afspraak}

    async def _weer(self) -> list[dict[str, Any]]:
        weer = self._opt(CONF_WEER)
        if not weer or self.hass.states.get(weer) is None:
            return []
        try:
            antwoord = await self.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": weer, "type": "hourly"},
                blocking=True,
                return_response=True,
            )
        except HomeAssistantError as err:
            _LOGGER.debug("Uurverwachting niet beschikbaar: %s", err)
            return []
        return list(((antwoord or {}).get(weer) or {}).get("forecast") or [])

    async def _fietsweer(
        self, afspraak: dict[str, Any], route: tomtom.Route, verwachting: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Wind langs de route (en de extra fietstijd bij tegenwind) en regen rond de rit."""
        nu = dt_util.now()
        vertrek = datetime.fromisoformat(afspraak["vertrek"])
        aankomst = datetime.fromisoformat(afspraak["aankomst"])
        weer = self._opt(CONF_WEER)
        staat = self.hass.states.get(weer) if weer else None
        wind = fietsweer.wind_op(
            vertrek + (aankomst - vertrek) / 2,
            verwachting,
            staat.attributes if staat else None,
            staat.attributes.get("wind_speed_unit") if staat else None,
            nu,
        )
        uit = dict(afspraak)
        if wind and (
            w := fietsweer.wind_langs_route(route.punten, *wind, str(self._opt(CONF_FIETSTYPE, STANDAARD_FIETSTYPE)))
        ):
            w["extra"] = round(route.minuten * (w["factor"] - 1))
            uit["wind"] = w
            if w["extra"] > 0:  # tegenwind: eerder weg; wind mee laten we als speling
                uit["wind_extra"] = w["extra"]
                # Met de tegenwind erbij kan de rit over een grens van 2 uur gaan: pauzes opnieuw.
                oud = int(afspraak.get("pauze_extra", 0))
                nieuw = (
                    rekenen.pauze_extra(afspraak["minuten"] - oud + w["extra"]) if self._opt(CONF_PAUZES, True) else 0
                )
                uit.pop("pauze_extra", None)
                if nieuw:
                    uit["pauze_extra"] = nieuw
                bij = w["extra"] + nieuw - oud
                uit["minuten"] = afspraak["minuten"] + bij
                uit["vertrek"] = (vertrek - timedelta(minutes=bij)).isoformat()
        radar: list[tuple[datetime, float]] = []
        if vertrek - nu < timedelta(hours=2):
            radar = await self._buienradar((afspraak["van"]["lat"], afspraak["van"]["lon"]), nu)
        if regen := fietsweer.regen_tijdens(datetime.fromisoformat(uit["vertrek"]), aankomst, radar, verwachting):
            uit["regen"] = regen
        return uit

    async def _buienradar(self, punt: tuple[float, float], nu: datetime) -> list[tuple[datetime, float]]:
        """Regen per 5 minuten voor de komende 2 uur (Buienradar), 5 minuten bewaard per plek."""
        k = f"{punt[0]:.2f},{punt[1]:.2f}"
        tijd, lijst = self._radar.get(k, (0.0, []))
        if time.monotonic() - tijd < 300:
            return lijst
        try:
            tekst = await fietsweer.haal_buienradar(async_get_clientsession(self.hass), punt)
            lijst = fietsweer.lees_buienradar(tekst, nu)
        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.debug("Buienradar niet bereikbaar: %s", err)
            lijst = []
        _begrens(self._radar)
        self._radar[k] = (time.monotonic(), lijst)
        return lijst

    async def _geocode(self, sessie: Any, adres: str) -> dict[str, Any] | None:
        schoon = pdok.schoon_adres(adres)
        # Zonder versie: opgezocht vóór 0.9, toen buitenlandse adressen een verkeerde
        # Nederlandse treffer kregen. Die zoeken we opnieuw op.
        if (hit := self._geo.get(schoon)) is not None and hit.get("v") == GEO_VERSIE:
            if hit.get("lat") is not None:
                return hit
            # Niet gevonden: na een dag opnieuw proberen (misschien is de afspraak aangepast), of
            # meteen als TomTom (Search) sindsdien aan- of uitgezet is.
            zelfde_tt = hit.get("tt", False) == bool(self.tomtom_sleutel())
            if zelfde_tt and hit.get("t", "") >= (dt_util.now() - timedelta(days=1)).isoformat():
                return None
        try:
            punt = await adres_zoeken(
                sessie,
                schoon,
                tomtom_sleutel=self.tomtom_sleutel(),
                taal=self.taal(),
                thuisland=self.hass.config.country,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Adres %r niet op te zoeken: %s", schoon, err)
            return None  # niet onthouden: volgende keer opnieuw proberen
        self._geo[schoon] = {
            **(punt or {"lat": None}),
            "t": dt_util.now().isoformat(),
            "v": GEO_VERSIE,
            "tt": bool(self.tomtom_sleutel()),
        }
        return punt

    async def _bereken(
        self,
        sessie: Any,
        sleutel_tt: str,
        k: dict[str, str],
        nu: datetime,
        thuis: tuple[float, float],
        herkomst: tuple[float, float],
        marge: int,
        vensters: list[rekenen.Venster],
        factor: float | None,
        verwachting: list[dict[str, Any]],
        *,
        handmatig: bool = False,
        vanaf: dict[str, Any] | None = None,
        rijtijd: int = 0,
    ) -> dict[str, Any] | None:
        start = datetime.fromisoformat(k["start"])
        van = herkomst if rekenen.vanaf_huidige_plek(start, nu) else thuis
        # Doorrijden vanaf de vorige afspraak; is die al voorbij en ben je onderweg, dan vanaf je
        # huidige plek.
        if vanaf is not None and not (
            nu >= datetime.fromisoformat(vanaf["eind"])
            and rekenen.vanaf_huidige_plek(start, nu)
            and self.huidige_plek()
        ):
            van = (vanaf["naar"]["lat"], vanaf["naar"]["lon"])
        else:
            vanaf = None
        punt = await self._geocode(sessie, k["locatie"])
        if punt is None:
            self._reden = "niet_gevonden"
            return None
        if afstand_km((punt["lat"], punt["lon"]), van) <= rekenen.DICHT_BIJ_HUIS_KM or (
            not handmatig and afstand_km((punt["lat"], punt["lon"]), thuis) <= rekenen.DICHT_BIJ_HUIS_KM
        ):
            self._reden = "dicht_bij_huis"
            return None
        live = rekenen.live_rekenen(start, marge, nu, rijtijd)
        vervoer = k.get("vervoer", AUTO)
        fiets = vervoer != AUTO  # fiets of OV: geen verkeer, NDW of flitsers
        try:
            route = await self.vraag_route(
                van,
                (punt["lat"], punt["lon"]),
                vervoer,
                aankomst=None if live and not fiets else start - timedelta(minutes=marge),
            )
        except tomtom.TomTomSleutelFout as err:
            raise ConfigEntryAuthFailed(str(err)) from None
        except tomtom.TomTomFout as err:
            _LOGGER.debug("Geen route voor %s: %s", k["titel"], err)
            self._reden = "geen_route"
            return None

        vergelijking = None
        if live and not fiets and self._opt(CONF_NDW, True):
            vergelijking = await self.opendata.async_vergelijk(route)

        afspraak = rekenen.bouw_afspraak(
            k,
            route,
            nu=nu,
            marge=marge,
            van=van,
            naar=punt,
            vensters=vensters,
            spitsfactor=factor,
            ndw=vergelijking,
            verwachting=verwachting,
            tijdzone=dt_util.get_default_time_zone(),
            vanaf_huis=afstand_km(van, thuis) <= rekenen.DICHT_BIJ_HUIS_KM,
            pauzes=bool(self._opt(CONF_PAUZES, True)),
        )
        if vanaf is not None:
            afspraak |= {"vanaf": vanaf["titel"], "vanaf_start": vanaf["start"], "vanaf_eind": vanaf["eind"]}
        if vervoer == FIETS:
            afspraak = await self._fietsweer(afspraak, route, verwachting)
        flitsers = (
            osm.langs_route(self.opendata.flitsers, route.punten)
            if self._opt(CONF_FLITSERS, True) and not fiets
            else []
        )
        self.details[sleutel(k["titel"], k["start"])] = {
            "punten": [[round(a, 5), round(b, 5)] for a, b in route.punten],
            "secties": route.secties,
            "voortgang": route.voortgang,
            "wegnummers": route.wegnummers,
            "ndw": (vergelijking or {}).get("stukken", []),
            "flitsers": flitsers,
        }
        return afspraak

    @staticmethod
    def _route_uit(details: dict[str, Any]) -> tomtom.Route:
        return tomtom.Route(
            0,
            0,
            0.0,
            [],
            [(float(a), float(b)) for a, b in details.get("punten", [])],
            [(int(i), int(t)) for i, t in details.get("voortgang", [])],
            details.get("secties", []),
            [(int(i), str(w)) for i, w in details.get("wegnummers", [])],
        )

    async def _nachtcurve(self, afspraak: dict[str, Any], route: tomtom.Route) -> list[tuple[float, float]] | None:
        """Tijdcurve van dezelfde route 's nachts (rustig); een week bewaard per van-naar."""
        van, naar = afspraak.get("van") or {}, afspraak.get("naar") or {}
        if van.get("lat") is None or naar.get("lat") is None:
            return None
        k = f"{van['lat']:.3f},{van['lon']:.3f}>{naar['lat']:.3f},{naar['lon']:.3f}"
        if self.zonder_veren():
            k += "|zonder veren"
        if (n := self._nacht.get(k)) is not None:
            return [(float(a), float(b)) for a, b in n["curve"]] or None
        if not self.tomtom_sleutel():
            return None  # zonder sleutel geen rijtijd met verkeer om tegen af te zetten
        nu = dt_util.now()
        nacht = nu.replace(hour=3, minute=30, second=0, microsecond=0)
        if nacht <= nu:
            nacht += timedelta(days=1)
        try:
            rt = await tomtom.bereken_route(
                async_get_clientsession(self.hass),
                self.tomtom_sleutel(),
                (van["lat"], van["lon"]),
                (naar["lat"], naar["lon"]),
                vertrek=nacht,
                zonder_veren=self.zonder_veren(),
                taal=self.taal(),
            )
        except tomtom.TomTomFout as err:
            _LOGGER.debug("Geen nachtroute: %s", err)
            return None
        curve = drukte.tijdcurve(rt)
        self._nacht[k] = {"t": nu.isoformat(), "curve": [[round(a), round(b)] for a, b in curve]}
        self._store.async_delay_save(self._opslag, 5)
        return curve or None

    async def _tomtom_meldingen(self, k: str, punten: list[tuple[float, float]]) -> list[dict[str, Any]]:
        tijd, lijst = self._tt_meldingen.get(k, (0.0, []))
        if time.monotonic() - tijd < TOMTOM_MELDINGEN_MAX_LEEFTIJD:
            return lijst
        vak = meldingen.vak_rond(punten)
        lijst = []
        if vak is not None and (sleutel_tt := self.tomtom_sleutel()):
            lijst = await meldingen.haal_tomtom(async_get_clientsession(self.hass), sleutel_tt, vak, taal=self.taal())
        _begrens(self._tt_meldingen)
        self._tt_meldingen[k] = (time.monotonic(), lijst)
        return lijst

    async def _zoek_laadpalen(self, punten: list[tuple[float, float]], bij_doel: bool) -> list[dict[str, Any]]:
        """NDW, dan de open data van de buurlanden, dan TomTom. Valt er één uit, dan blijft de rest."""
        sessie = async_get_clientsession(self.hass)
        # Terug naar huis: laadpalen in je eigen straat hoeven er niet op.
        lijn = await self.hass.async_add_executor_job(laadpalen.Lijn, punten, bij_doel)
        ruw = await self.opendata.laadpalen_ruw()
        palen, grens = await self.hass.async_add_executor_job(laadpalen.langs_route, ruw or b"", lijn)
        vragen = {
            land: laadpalen_eu.haal_land(
                sessie,
                land,
                grens.stuk,
                grens.doel,
                snel_kw=laadpalen.SNEL_KW,
                snel_km=laadpalen.SNEL_MAX_KM,
                doel_km=laadpalen.DOEL_MAX_KM,
            )
            for land in laadpalen_eu.landen([*grens.stuk, *([grens.doel] if grens.doel else [])])
        }
        if sleutel_tt := self.tomtom_sleutel():
            if stuk := laadpalen.buitenland(grens.buiten):
                vragen["TomTom"] = laadpalen.haal_tomtom(sessie, sleutel_tt, stuk)
            if grens.doel and grens.buiten and grens.buiten[-1][0] == grens.doel:
                vragen["TomTom bestemming"] = laadpalen.haal_tomtom_doel(sessie, sleutel_tt, grens.doel)
        for bron, uitkomst in zip(vragen, await asyncio.gather(*vragen.values(), return_exceptions=True), strict=True):
            if isinstance(uitkomst, Exception):
                # Alleen de tekst van onze eigen fout: die bevat de sleutel nooit.
                reden = uitkomst if isinstance(uitkomst, RuntimeError) else type(uitkomst).__name__
                _LOGGER.debug("Laadpalen van %s mislukt: %s", bron, reden)
            elif isinstance(uitkomst, BaseException):
                raise uitkomst
            else:
                _LOGGER.debug("Laadpalen van %s: %d", bron, len(uitkomst))
                palen += [p for rij in uitkomst if (p := lijn.plaats(rij))]
        return await self.hass.async_add_executor_job(laadpalen.kies, palen, lijn.km[-1])

    async def _laadpalen(
        self, k: str, afspraak: dict[str, Any], punten: list[tuple[float, float]]
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        """Laadpalen langs de route, en het laadplan: op welke afstand je het best kunt laden."""
        terug = afspraak.get("richting") == "terug"
        k = f"{k}|{len(punten)}|{punten[0]}|{punten[-1]}"
        tijd, palen = self._palen.get(k, (-1e9, []))
        if time.monotonic() - tijd > LAADPALEN_MAX_LEEFTIJD:
            palen = await self._zoek_laadpalen(punten, not terug)
            _begrens(self._palen, 20)
            self._palen[k] = (time.monotonic(), palen)
        zo = datetime.fromisoformat(afspraak["vertrek"]) - dt_util.now() < timedelta(hours=2)
        return laadpalen.markeer(palen, afspraak.get("laden"), float(afspraak.get("km") or 0), terug, zo)

    async def async_kaart(
        self, afspraak: dict[str, Any], details: dict[str, Any] | None = None, k: str | None = None
    ) -> dict[str, Any]:
        """Drukte per stuk route en meldingen langs de route (voor de kaart)."""
        k = k or sleutel(afspraak["titel"], afspraak["start"])
        if details is None:
            details = self.details.get(k) or {}
        leeg = {"stukken": [], "wegen": {}, "nacht": False}
        if len(details.get("punten", [])) < 2 or afspraak.get("vervoer", AUTO) == OV:
            return {"drukte": leeg, "meldingen": []}
        if afspraak.get("vervoer") == FIETS:
            # Fiets: geen drukte of wegwerk (dat gaat over de rijbaan), wel bruggen die open staan.
            bruggen = [m for m in self.opendata.meldingen if m.get("icoon") == meldingen.BRUG_ICOON]
            punten = [(float(a), float(b)) for a, b in details["punten"]]
            vertrek = datetime.fromisoformat(afspraak["vertrek"]).timestamp()
            aankomst = datetime.fromisoformat(afspraak.get("aankomst") or afspraak["start"]).timestamp()
            op = await self.hass.async_add_executor_job(
                meldingen.op_route, bruggen, punten, vertrek, aankomst, time.time(), None
            )
            velden = ("tekst", "niveau", "icoon", "werk", "begin", "eind", "van", "tot", "bron", "lijn", "nu")
            return {"drukte": leeg, "meldingen": [{v: m.get(v) for v in velden} for m in op[:20]]}
        route = self._route_uit(details)
        try:
            nacht = await self._nachtcurve(afspraak, route) if details.get("voortgang") else None
        except Exception:
            _LOGGER.warning("Nachtroute voor de drukte mislukt", exc_info=True)
            nacht = None
        samen = await self.hass.async_add_executor_job(drukte.samenvatting, route, nacht)
        palen: list[dict[str, Any]] = []
        plan: dict[str, Any] | None = None
        if self._opt(CONF_LAADPALEN, False):
            try:
                palen, plan = await self._laadpalen(k, afspraak, route.punten)
            except Exception:
                _LOGGER.warning("Laadpalen voor de kaart mislukt", exc_info=True)

        alle = list(self.opendata.meldingen) if self._opt(CONF_NDW, True) else []
        # Elke bron apart: valt er één uit, dan staan de andere er nog wel.
        for bron, haal in (
            ("TomTom", lambda: self._tomtom_meldingen(k, route.punten)),
            ("Autobahn", lambda: self.opendata.autobahn_meldingen(route)),
            ("Verkeerscentrum", lambda: self.opendata.vlaamse_meldingen(route)),
            ("Bison Futé", lambda: self.opendata.franse_meldingen(route)),
            ("Trafiroutes", lambda: self.opendata.waalse_meldingen(route)),
            ("Brussel Mobiliteit", lambda: self.opendata.brusselse_meldingen(route)),
            ("GIPOD", lambda: self.opendata.gipod_meldingen(route)),
        ):
            try:
                alle += await haal()
            except Exception:
                _LOGGER.warning("%s-meldingen voor de kaart mislukt", bron, exc_info=True)
        vertrek = datetime.fromisoformat(afspraak["vertrek"]).timestamp()
        aankomst = datetime.fromisoformat(afspraak.get("aankomst") or afspraak["start"]).timestamp()
        op = await self.hass.async_add_executor_job(
            meldingen.op_route, alle, route.punten, vertrek, aankomst, time.time(), route.weg_bij_index
        )
        # Wegen met een melding tijdens de rit tellen mee voor de drukte per weg.
        for m in op:
            if m.get("weg"):
                samen["wegen"][m["weg"]] = max(samen["wegen"].get(m["weg"], 0), min(3, m["niveau"]))
        velden = (
            "tekst",
            "niveau",
            "icoon",
            "werk",
            "begin",
            "eind",
            "van",
            "tot",
            "weg",
            "bron",
            "vertraging",
            "lijn",
            "nu",
        )
        return {
            "drukte": samen,
            "meldingen": [{v: m.get(v) for v in velden} for m in op[:30]],
            "laadpalen": palen,
            "laadplan": plan,
        }

    async def async_alternatief(self, afspraak: dict[str, Any], vervoer: str) -> dict[str, Any]:
        """Dezelfde afspraak met ander vervoer (de wisselknop op de kaart): route, rijtijd en
        vertrektijd, zonder de afspraak zelf te veranderen."""
        van, naar = afspraak["van"], afspraak["naar"]
        start = datetime.fromisoformat(afspraak["start"])
        marge = int(afspraak.get("marge", self.marge()))
        nu = dt_util.now()
        fiets = vervoer != AUTO  # fiets of OV
        rijtijd = int(afspraak.get("minuten") or 0) if afspraak.get("vervoer", AUTO) == AUTO else 0
        live = rekenen.live_rekenen(start, marge, nu, rijtijd)
        # Een fietsroute hangt niet van het verkeer of de tijd af: per van-naar een week bewaren.
        k = f"{vervoer}|{van['lat']:.4f},{van['lon']:.4f}>{naar['lat']:.4f},{naar['lon']:.4f}"
        if vervoer != FIETS:
            k += "|" + afspraak["start"]
        tijd, route = self._alt.get(k, (0.0, None))
        max_leeftijd = ALT_FIETS_MAX_LEEFTIJD if vervoer == FIETS else ALT_AUTO_MAX_LEEFTIJD
        if route is None or time.monotonic() - tijd > max_leeftijd:
            route = await self.vraag_route(
                (van["lat"], van["lon"]),
                (naar["lat"], naar["lon"]),
                vervoer,
                aankomst=None if live and not fiets else start - timedelta(minutes=marge),
            )
            _begrens(self._alt)
            self._alt[k] = (time.monotonic(), route)
        alt = rekenen.bouw_afspraak(
            {**{x: afspraak[x] for x in ("titel", "start", "locatie")}, "vervoer": vervoer},
            route,
            nu=nu,
            marge=marge,
            van=(van["lat"], van["lon"]),
            naar={**naar, "naam": afspraak.get("adres", "")},
            vensters=self.vensters(),
            spitsfactor=self.ritten.spitsfactor if hasattr(self, "ritten") else None,
            tijdzone=dt_util.get_default_time_zone(),
            vanaf_huis=afspraak.get("vanaf_huis"),
            pauzes=bool(self._opt(CONF_PAUZES, True)),
        )
        if vervoer == FIETS:
            alt = await self._fietsweer(alt, route, await self._weer())
        # Doorrijden vanaf de vorige afspraak geldt ook met ander vervoer (ook "te krap").
        for x in ("vanaf", "vanaf_start", "vanaf_eind", "door_naar", "door_naar_start", "eind"):
            if afspraak.get(x) is not None:
                alt[x] = afspraak[x]
        # De laadcheck met dit vervoer (met de andere afspraken erbij voor een reeks).
        anders = [
            dict(a)
            for a in (self.data or {}).get("afspraken", [])
            if (a["titel"], a["start"]) != (alt["titel"], alt["start"])
        ]
        self._laadcheck([*anders, alt], nu)
        rekenen.laadtijd_toepassen(alt, *self._laadtijd(alt, alt.get("laden")))
        rekenen.keten_toepassen(alt)
        details = {
            "punten": [[round(a, 5), round(b, 5)] for a, b in route.punten],
            "secties": [] if fiets else route.secties,
            "voortgang": route.voortgang,
            "wegnummers": route.wegnummers,
            "ndw": [],
            "flitsers": []
            if fiets or not self._opt(CONF_FLITSERS, True)
            else osm.langs_route(self.opendata.flitsers, route.punten),
        }
        extra = await self.async_kaart(alt, details, sleutel(alt["titel"], alt["start"]) + "|" + vervoer)
        return {
            "afspraak": alt,
            **{x: v for x, v in details.items() if x not in ("voortgang", "wegnummers")},
            **extra,
        }

    async def async_live(self, titel: str, start: str, vervoer: str | None = None) -> dict[str, Any] | None:
        """Live aankomst vanaf je huidige plek (voor de kaart, als je onderweg bent)."""
        afspraak = next(
            (a for a in (self.data or {}).get("afspraken", []) if a["titel"] == titel and a["start"] == start),
            None,
        )
        hier = self.huidige_plek()
        if afspraak is None or hier is None:
            return None
        route = await self.vraag_route(
            hier, (afspraak["naar"]["lat"], afspraak["naar"]["lon"]), vervoer or afspraak.get("vervoer", AUTO)
        )
        nu = dt_util.now()
        return {
            "minuten": route.minuten,
            "km": route.km,
            "aankomst": (route.aankomst or nu + timedelta(minutes=route.minuten)).isoformat(),
            "punten": [[round(a, 5), round(b, 5)] for a, b in route.punten],
            "secties": route.secties,
            **({"delen": route.delen} if route.delen else {}),
        }
