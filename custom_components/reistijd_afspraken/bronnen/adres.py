"""Adres naar coördinaten, ook over de grens.

PDOK kent alleen Nederland en geeft bij een buitenlands adres geen lege lijst, maar de
best passende Nederlandse straat ('Königsallee 1, Düsseldorf' → '1 Novemberstraat, Sluis').
Daarom:

1. Noemt het adres een ander land of een buitenlandse postcode (5 cijfers)? Dan PDOK overslaan.
2. Anders PDOK; klopt de gevonden woonplaats met het adres, dan is dat het antwoord.
3. Anders zoeken we wereldwijd: Nominatim (OpenStreetMap, zonder sleutel), daarna TomTom
   Search als er een sleutel is. Ligt die treffer buiten Nederland, dan wint hij; ligt hij in
   Nederland, dan houden we PDOK (dat kent Nederlandse adressen het best).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import unicodedata
from typing import Any
from urllib.parse import quote

import aiohttp

from . import pdok

_LOGGER = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
TOMTOM_URL = "https://api.tomtom.com/search/2/search/{q}.json"
KOP = {"User-Agent": "ha-reistijd-afspraken (https://github.com/sanderabbink/ha-reistijd-afspraken)"}
NOMINATIM_PAUZE = 1.1  # gebruiksregels van Nominatim: hooguit één vraag per seconde

# Landnamen in het Nederlands, Engels en de eigen taal (zonder accenten, kleine letters).
_LANDEN = {
    "duitsland", "deutschland", "germany",
    "belgie", "belgique", "belgien", "belgium",
    "frankrijk", "france", "luxemburg", "luxembourg",
    "oostenrijk", "osterreich", "austria", "zwitserland", "schweiz", "suisse", "svizzera", "switzerland",
    "spanje", "espana", "spain", "portugal", "italie", "italia", "italy",
    "denemarken", "danmark", "denmark", "zweden", "sverige", "sweden", "noorwegen", "norge", "norway",
    "polen", "polska", "poland", "tsjechie", "cesko", "czechia", "czech republic",
    "verenigd koninkrijk", "united kingdom", "uk", "engeland", "england", "schotland", "scotland",
    "ierland", "ireland", "griekenland", "greece", "kroatie", "hrvatska", "croatia",
    "hongarije", "magyarorszag", "hungary", "slovenie", "slovenija", "slovenia",
    "verenigde staten", "united states", "usa", "canada", "turkije", "turkiye", "turkey",
}
_NEDERLAND = {"nederland", "netherlands", "the netherlands", "holland", "nl"}
_POSTCODE_5 = re.compile(r"(?<![\d-])\d{5}(?![\d-])")
_POSTCODE_NL = re.compile(r"\b\d{4}\s?[A-Za-z]{2}\b")

_nominatim_slot = asyncio.Lock()
_nominatim_vorige = 0.0


# Taal van Home Assistant → taalcode voor TomTom, Valhalla en Nominatim. Onbekend: Engels.
_TAALCODES = {"nl": "nl-NL", "en": "en-GB", "de": "de-DE", "fr": "fr-FR", "es": "es-ES", "it": "it-IT"}


def taalcode(taal: str | None) -> str:
    """'nl' → 'nl-NL', 'en-GB' blijft 'en-GB', 'de' → 'de-DE'; anders Engels."""
    taal = (taal or "").strip()
    if "-" in taal and len(taal) == 5:
        return taal
    return _TAALCODES.get(taal.lower()[:2], "en-GB")


class AdresFout(Exception):
    """Geen enkele bron kon antwoorden (niet bewaren: later opnieuw proberen)."""


def _plat(tekst: str) -> str:
    """Kleine letters zonder accenten: 'België' → 'belgie', 'Österreich' → 'osterreich'."""
    zonder = unicodedata.normalize("NFKD", tekst).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", zonder).strip().lower()


def delen(adres: str) -> list[str]:
    return [d.strip() for d in adres.split(",") if d.strip()]


def buitenland(adres: str) -> bool:
    """Wijst het adres zelf op een ander land dan Nederland?"""
    stukken = [_plat(d) for d in delen(adres)]
    if stukken and stukken[-1] in _NEDERLAND:
        return False
    if any(s in _LANDEN for s in stukken):
        return True
    # Duitse, Franse, Italiaanse … postcode, en geen Nederlandse ernaast.
    return bool(_POSTCODE_5.search(adres)) and not _POSTCODE_NL.search(adres)


def plaats_klopt(adres: str, treffer: dict[str, Any]) -> bool:
    """Staat de woonplaats (of gemeente) van de PDOK-treffer in het adres?

    Zonder plaatsnaam in de treffer kunnen we niets controleren: dan vertrouwen we PDOK."""
    plaatsen = treffer.get("plaatsen") or []
    if not plaatsen:
        return True
    plat = _plat(adres)
    return any(re.search(rf"(?<![a-z]){re.escape(_plat(p))}(?![a-z])", plat) for p in plaatsen)


def lees_nominatim(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return None
    eerste = data[0]
    try:
        lat, lon = float(eerste["lat"]), float(eerste["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    land = ((eerste.get("address") or {}).get("country_code") or "").lower()
    return {"lat": lat, "lon": lon, "naam": eerste.get("display_name", ""), "land": land, "bron": "nominatim"}


def lees_tomtom(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    resultaten = data.get("results") or []
    if not resultaten:
        return None
    eerste = resultaten[0]
    positie = eerste.get("position") or {}
    try:
        lat, lon = float(positie["lat"]), float(positie["lon"])
    except (KeyError, TypeError, ValueError):
        return None
    adres = eerste.get("address") or {}
    naam = ", ".join(x for x in ((eerste.get("poi") or {}).get("name"), adres.get("freeformAddress")) if x)
    return {"lat": lat, "lon": lon, "naam": naam, "land": (adres.get("countryCode") or "").lower(), "bron": "tomtom"}


async def _nominatim(sessie: aiohttp.ClientSession, q: str, taal: str, timeout: float) -> dict[str, Any] | None:
    global _nominatim_vorige
    async with _nominatim_slot:
        wacht = _nominatim_vorige + NOMINATIM_PAUZE - time.monotonic()
        if wacht > 0:
            await asyncio.sleep(wacht)
        try:
            params = {"q": q, "format": "jsonv2", "limit": "1", "addressdetails": "1", "accept-language": taal}
            async with sessie.get(
                NOMINATIM_URL, params=params, headers=KOP, timeout=aiohttp.ClientTimeout(total=timeout)
            ) as resp:
                resp.raise_for_status()
                return lees_nominatim(await resp.json(content_type=None))
        finally:
            _nominatim_vorige = time.monotonic()


async def _tomtom(
    sessie: aiohttp.ClientSession, q: str, sleutel: str, taal: str, timeout: float
) -> dict[str, Any] | None:
    params = {"key": sleutel, "limit": "1", "language": taal}
    async with sessie.get(
        TOMTOM_URL.format(q=quote(q, safe="")), params=params, timeout=aiohttp.ClientTimeout(total=timeout)
    ) as resp:
        if resp.status in (401, 403):
            # Sleutel zonder Search API: geen fout, gewoon geen antwoord van TomTom.
            _LOGGER.debug("TomTom Search weigert de sleutel (HTTP %s)", resp.status)
            return None
        resp.raise_for_status()
        return lees_tomtom(await resp.json(content_type=None))


async def zoek_wereld(
    sessie: aiohttp.ClientSession,
    adres: str,
    *,
    tomtom_sleutel: str | None = None,
    taal: str = "nl-NL",
    timeout: float = 15,
) -> dict[str, Any] | None:
    """Wereldwijd zoeken. Nominatim struikelt over een naam vooraan ('Restaurant X, Straat 2,
    Plaats'): lukt het niet, dan proberen we het zonder het eerste stuk. AdresFout als geen
    enkele vraag beantwoord werd."""
    stukken = delen(adres)
    pogingen = [", ".join(stukken[i:]) for i in range(min(2, max(1, len(stukken) - 1)))] or [adres]
    beantwoord = False
    for q in pogingen:
        try:
            if treffer := await _nominatim(sessie, q, taal.split("-")[0], timeout):
                return treffer
            beantwoord = True
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("Nominatim kon %r niet opzoeken: %s", q, err)
    if tomtom_sleutel:
        try:
            if treffer := await _tomtom(sessie, adres, tomtom_sleutel, taal, timeout):
                return treffer
            beantwoord = True
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("TomTom Search kon %r niet opzoeken: %s", adres, err)
    if not beantwoord:
        raise AdresFout("geen adresdienst bereikbaar")
    return None


async def zoek_adres(
    sessie: aiohttp.ClientSession,
    adres: str,
    *,
    tomtom_sleutel: str | None = None,
    taal: str = "nl-NL",
) -> dict[str, Any] | None:
    """Zoek een adres op, in Nederland via PDOK en daarbuiten wereldwijd; None als niets past."""
    schoon = pdok.schoon_adres(adres)
    if buitenland(schoon):
        return await zoek_wereld(sessie, schoon, tomtom_sleutel=tomtom_sleutel, taal=taal)
    treffer = await pdok.zoek_adres(sessie, schoon)
    if treffer is not None and plaats_klopt(schoon, treffer):
        return treffer
    try:
        elders = await zoek_wereld(sessie, schoon, tomtom_sleutel=tomtom_sleutel, taal=taal)
    except AdresFout:
        if treffer is None:
            raise
        return treffer
    if elders is None:
        return treffer
    if treffer is None or elders.get("land") not in ("", "nl"):
        return elders
    return treffer
