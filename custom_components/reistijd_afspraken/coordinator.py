"""Coordinator: agenda's -> PDOK -> TomTom (+ spits, NDW, regen) -> afspraken."""

from __future__ import annotations

import gzip
import logging
import shutil
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_LATITUDE, ATTR_LONGITUDE, STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .bronnen import drukte, meldingen, ndw, osm, pdok, rekenen, tomtom
from .bronnen.geo import afstand_km
from .const import (
    CONF_AGENDAS,
    CONF_API_KEY,
    CONF_DAGEN,
    CONF_FLITSERS,
    CONF_GEEN_WERK,
    CONF_INTERVAL,
    CONF_MARGE,
    CONF_MARGE_ENTITEIT,
    CONF_NDW,
    CONF_PERSOON,
    CONF_SPITSTIJDEN,
    CONF_THUIS,
    CONF_UITSLUITEN,
    CONF_WEER,
    CONF_WERK_AGENDAS,
    DOMAIN,
    MAX_AFSPRAKEN,
    STANDAARD_DAGEN,
    STANDAARD_INTERVAL,
    STANDAARD_MARGE,
    STANDAARD_SPITSTIJDEN,
    STANDAARD_UITSLUITEN,
)

if TYPE_CHECKING:
    from .ritten_volger import RittenVolger

_LOGGER = logging.getLogger(__name__)
OPSLAG_VERSIE = 1
GEO_CACHE_DAGEN = 30
NDW_LIVE_MAX_LEEFTIJD = 270  # s; NDW ververst elke minuut, wij hooguit elke 4,5 min
NACHT_BEWAREN_DAGEN = 7  # de nachtroute (rustig) verandert zelden
TOMTOM_MELDINGEN_MAX_LEEFTIJD = 600  # s per afspraak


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
        self._afmelden: list[Any] = []
        self._bezig: set[str] = set()

    async def async_laden(self) -> None:
        if data := await self._store_ndw.async_load():
            self.trajecten = ndw.trajecten_uit_lijst(data.get("trajecten", []))
            self.trajecten_datum = data.get("datum")
        if data := await self._store_flits.async_load():
            self.flitsers = data.get("flitsers", [])
            self.flitsers_datum = data.get("datum")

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
        """NDW naast TomTom; None als NDW (nog) niet beschikbaar is."""
        if not self.trajecten:
            return None
        try:
            tijden = await self.async_reistijden()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("NDW-reistijden niet beschikbaar: %s", err)
            return None
        return await self.hass.async_add_executor_job(ndw.vergelijk, route, self.trajecten, tijden)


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
        self._vorige: list[dict[str, Any]] = []
        self._forceer = False

    # ---------- opslag ----------

    async def async_laden(self) -> None:
        if data := await self._store.async_load():
            self._vorige = data.get("afspraken", [])
            self.details = data.get("details", {})
            self._geo = data.get("geo", {})
            self._nacht = data.get("nacht", {})

    def _opslag(self) -> dict[str, Any]:
        afspraken = (self.data or {}).get("afspraken", self._vorige)
        bewaar = {sleutel(a["titel"], a["start"]) for a in afspraken}
        grens = (dt_util.now() - timedelta(days=GEO_CACHE_DAGEN)).isoformat()
        nacht_grens = (dt_util.now() - timedelta(days=NACHT_BEWAREN_DAGEN)).isoformat()
        return {
            "afspraken": afspraken,
            "details": {k: v for k, v in self.details.items() if k in bewaar},
            "geo": {k: v for k, v in self._geo.items() if v.get("t", "") >= grens},
            "nacht": {k: v for k, v in self._nacht.items() if v.get("t", "") >= nacht_grens},
        }

    async def async_opslaan_nu(self) -> None:
        await self._store.async_save(self._opslag())

    # ---------- instellingen ----------

    def _opt(self, sleutel_: str, standaard: Any = None) -> Any:
        return self.entry.options.get(sleutel_, standaard)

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

    async def _async_update_data(self) -> dict[str, Any]:
        forceer, self._forceer = self._forceer, False
        nu = dt_util.now()
        vorige = (self.data or {}).get("afspraken", self._vorige)
        gewenst = self.gewenste_agendas()
        kalenders = self.agendas()
        thuis = self.thuis()
        if not gewenst:
            return {"afspraken": [], "bijgewerkt": nu.isoformat()}
        # Tijdens het opstarten zijn agenda's of de thuislocatie vaak nog niet beschikbaar: dan de
        # vorige afspraken houden in plaats van ze te wissen. Na het opstarten volgt een nieuwe ronde.
        if thuis is None or not kalenders or (len(kalenders) < len(gewenst) and not self.hass.is_running):
            return {"afspraken": vorige, "bijgewerkt": (self.data or {}).get("bijgewerkt", nu.isoformat())}

        try:
            agenda = await self.hass.services.async_call(
                "calendar",
                "get_events",
                {
                    "entity_id": kalenders,
                    "duration": {"days": int(self._opt(CONF_DAGEN, STANDAARD_DAGEN))},
                },
                blocking=True,
                return_response=True,
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Agenda's lezen mislukt: %s", err)
            return {"afspraken": vorige, "bijgewerkt": nu.isoformat()}

        kandidaten = rekenen.kandidaten(
            agenda or {},
            nu,
            str(self._opt(CONF_UITSLUITEN, STANDAARD_UITSLUITEN)).split(","),
            MAX_AFSPRAKEN,
        )
        verwachting = await self._weer()
        marge = self.marge()
        vensters = self.vensters()
        factor = self.ritten.spitsfactor if hasattr(self, "ritten") else None
        herkomst = self.huidige_plek() or thuis
        sleutel_tt = self.entry.data[CONF_API_KEY]
        sessie = async_get_clientsession(self.hass)

        resultaten: list[dict[str, Any]] = []
        for k in kandidaten:
            vorig = rekenen.zoek_vorige(vorige, k)
            if not forceer and rekenen.mag_hergebruiken(vorig, nu):
                resultaten.append(vorig)  # type: ignore[arg-type]
                continue
            nieuw = await self._bereken(
                sessie, sleutel_tt, k, nu, thuis, herkomst, marge, vensters, factor, verwachting
            )
            if nieuw is not None:
                resultaten.append(nieuw)
            elif vorig is not None:
                resultaten.append(vorig)

        self._vorige = resultaten
        self._store.async_delay_save(self._opslag, 5)
        return {"afspraken": resultaten, "bijgewerkt": nu.isoformat()}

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

    async def _geocode(self, sessie: Any, adres: str) -> dict[str, Any] | None:
        schoon = pdok.schoon_adres(adres)
        if (hit := self._geo.get(schoon)) is not None:
            if hit.get("lat") is not None:
                return hit
            # Niet gevonden: na een dag opnieuw proberen (misschien is de afspraak aangepast).
            if hit.get("t", "") >= (dt_util.now() - timedelta(days=1)).isoformat():
                return None
        try:
            punt = await pdok.zoek_adres(sessie, schoon)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("PDOK kon %r niet opzoeken: %s", schoon, err)
            return None  # niet onthouden: volgende keer opnieuw proberen
        self._geo[schoon] = {**(punt or {"lat": None}), "t": dt_util.now().isoformat()}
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
    ) -> dict[str, Any] | None:
        start = datetime.fromisoformat(k["start"])
        van = herkomst if rekenen.vanaf_huidige_plek(start, nu) else thuis
        punt = await self._geocode(sessie, k["locatie"])
        if punt is None or afstand_km((punt["lat"], punt["lon"]), thuis) <= rekenen.DICHT_BIJ_HUIS_KM:
            return None
        live = rekenen.live_rekenen(start, marge, nu)
        try:
            route = await tomtom.bereken_route(
                sessie,
                sleutel_tt,
                van,
                (punt["lat"], punt["lon"]),
                aankomst=None if live else start - timedelta(minutes=marge),
            )
        except tomtom.TomTomSleutelFout as err:
            raise ConfigEntryAuthFailed(str(err)) from None
        except tomtom.TomTomFout as err:
            _LOGGER.debug("Geen route voor %s: %s", k["titel"], err)
            return None

        vergelijking = None
        if live and self._opt(CONF_NDW, True):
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
        )
        flitsers = osm.langs_route(self.opendata.flitsers, route.punten) if self._opt(CONF_FLITSERS, True) else []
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
        if (n := self._nacht.get(k)) is not None:
            return [(float(a), float(b)) for a, b in n["curve"]] or None
        nu = dt_util.now()
        nacht = nu.replace(hour=3, minute=30, second=0, microsecond=0)
        if nacht <= nu:
            nacht += timedelta(days=1)
        try:
            rt = await tomtom.bereken_route(
                async_get_clientsession(self.hass),
                self.entry.data[CONF_API_KEY],
                (van["lat"], van["lon"]),
                (naar["lat"], naar["lon"]),
                vertrek=nacht,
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
        if vak is not None:
            lijst = await meldingen.haal_tomtom(async_get_clientsession(self.hass), self.entry.data[CONF_API_KEY], vak)
        self._tt_meldingen[k] = (time.monotonic(), lijst)
        return lijst

    async def async_kaart(self, afspraak: dict[str, Any]) -> dict[str, Any]:
        """Drukte per stuk route en meldingen langs de route (voor de kaart)."""
        k = sleutel(afspraak["titel"], afspraak["start"])
        details = self.details.get(k) or {}
        if len(details.get("punten", [])) < 2:
            return {"drukte": {"stukken": [], "wegen": {}, "nacht": False}, "meldingen": []}
        route = self._route_uit(details)
        nacht = await self._nachtcurve(afspraak, route) if details.get("voortgang") else None
        extra = None
        if afspraak.get("minuten_tomtom") is not None and afspraak.get("minuten_rustig") is not None:
            extra = float(afspraak["minuten_tomtom"]) - float(afspraak["minuten_rustig"])
        samen = await self.hass.async_add_executor_job(drukte.samenvatting, route, nacht, extra)

        alle = list(self.opendata.meldingen) if self._opt(CONF_NDW, True) else []
        alle += await self._tomtom_meldingen(k, route.punten)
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
        )
        return {"drukte": samen, "meldingen": [{v: m.get(v) for v in velden} for m in op[:30]]}

    async def async_live(self, titel: str, start: str) -> dict[str, Any] | None:
        """Live aankomst vanaf je huidige plek (voor de kaart, als je onderweg bent)."""
        afspraak = next(
            (a for a in (self.data or {}).get("afspraken", []) if a["titel"] == titel and a["start"] == start),
            None,
        )
        hier = self.huidige_plek()
        if afspraak is None or hier is None:
            return None
        route = await tomtom.bereken_route(
            async_get_clientsession(self.hass),
            self.entry.data[CONF_API_KEY],
            hier,
            (afspraak["naar"]["lat"], afspraak["naar"]["lon"]),
        )
        nu = dt_util.now()
        return {
            "minuten": route.minuten,
            "km": route.km,
            "aankomst": (nu + timedelta(minutes=route.minuten)).isoformat(),
            "punten": [[round(a, 5), round(b, 5)] for a, b in route.punten],
            "secties": route.secties,
        }
