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

# Landnamen in het Nederlands, Engels en de eigen taal (zonder accenten, kleine letters) → ISO-code.
_LANDCODES = {
    "de": ("duitsland", "deutschland", "germany"),
    "be": ("belgie", "belgique", "belgien", "belgium"),
    "fr": ("frankrijk", "france"),
    "lu": ("luxemburg", "luxembourg"),
    "at": ("oostenrijk", "osterreich", "austria"),
    "ch": ("zwitserland", "schweiz", "suisse", "svizzera", "switzerland"),
    "es": ("spanje", "espana", "spain"),
    "pt": ("portugal",),
    "it": ("italie", "italia", "italy"),
    "dk": ("denemarken", "danmark", "denmark"),
    "se": ("zweden", "sverige", "sweden"),
    "no": ("noorwegen", "norge", "norway"),
    "pl": ("polen", "polska", "poland"),
    "cz": ("tsjechie", "cesko", "czechia", "czech republic"),
    "gb": ("verenigd koninkrijk", "united kingdom", "uk", "engeland", "england", "schotland", "scotland"),
    "ie": ("ierland", "ireland"),
    "gr": ("griekenland", "greece"),
    "hr": ("kroatie", "hrvatska", "croatia"),
    "hu": ("hongarije", "magyarorszag", "hungary"),
    "si": ("slovenie", "slovenija", "slovenia"),
    "us": ("verenigde staten", "united states", "usa"),
    "ca": ("canada",),
    "tr": ("turkije", "turkiye", "turkey"),
}
_LANDEN = {naam: code for code, namen in _LANDCODES.items() for naam in namen}
_NEDERLAND = {"nederland", "netherlands", "the netherlands", "holland", "nl"}
_POSTCODE_5 = re.compile(r"(?<![\d-])\d{5}(?![\d-])")
_POSTCODE_NL = re.compile(r"\b\d{4}\s?[A-Za-z]{2}\b")
_POSTCODE = re.compile(r"(?<![\d-])(\d{4,5})(?![\d-])")
_HUISNUMMER_REEKS = re.compile(r"(\d+[a-zA-Z]?)\s*[-/–]\s*\d+[a-zA-Z]?\b")  # '21-7', '12/14' → '21', '12'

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


def nederlands(adres: str) -> bool:
    """Noemt het adres zelf Nederland (als land of met een Nederlandse postcode)?"""
    stukken = [_plat(d) for d in delen(adres)]
    return bool(stukken and stukken[-1] in _NEDERLAND) or bool(_POSTCODE_NL.search(adres))


def buitenland(adres: str) -> bool:
    """Wijst het adres zelf op een ander land dan Nederland?"""
    stukken = [_plat(d) for d in delen(adres)]
    if stukken and stukken[-1] in _NEDERLAND:
        return False
    if any(s in _LANDEN for s in stukken):
        return True
    # Duitse, Franse, Italiaanse … postcode, en geen Nederlandse ernaast.
    return bool(_POSTCODE_5.search(adres)) and not _POSTCODE_NL.search(adres)


# Plaatsen die in de BAG anders heten dan in de volksmond.
_PLAATS_OOK = {"den haag": "'s-gravenhage", "den bosch": "'s-hertogenbosch"}


def plaats_klopt(adres: str, treffer: dict[str, Any]) -> bool:
    """Staat de woonplaats (of gemeente) van de PDOK-treffer in het adres?

    Zonder plaatsnaam in de treffer kunnen we niets controleren: dan vertrouwen we PDOK."""
    plaatsen = treffer.get("plaatsen") or []
    if not plaatsen:
        return True
    plat = _plat(adres)
    plat += "".join(f" {ook}" for naam, ook in _PLAATS_OOK.items() if naam in plat)
    return any(re.search(rf"(?<![a-z]){re.escape(_plat(p))}(?![a-z])", plat) for p in plaatsen)


def vaag(adres: str) -> bool:
    """Eén woord of naam zonder komma en zonder cijfers ('Thuis', 'Online', 'Jaarbeurs'):
    geen adres om wereldwijd naar te zoeken, hooguit een plek in het eigen land."""
    return len(delen(adres)) <= 1 and not re.search(r"\d", adres)


def _eigen_land(punt: dict[str, Any] | None, thuisland: str | None) -> bool:
    land = str((punt or {}).get("land") or "").lower()
    return land in ("", "nl", str(thuisland or "nl").lower())


_TITELS = {
    "sint",
    "burgemeester",
    "meester",
    "dokter",
    "doctor",
    "professor",
    "prins",
    "prinses",
    "koning",
    "koningin",
    "graaf",
    "gravin",
    "jonkheer",
    "generaal",
    "kapitein",
    "pastoor",
    "president",
}
_KLEINE_WOORDEN = {"van", "de", "den", "der", "het", "aan", "op", "bij", "ter", "ten", "in", "en", "the", "gemeente"}


def naam_klopt(adres: str, treffer: dict[str, Any]) -> bool:
    """Lijkt de naam van de PDOK-treffer (straat of plaats, vóór de eerste komma) op het adres?

    PDOK zoekt vaag: 'Hart van Holland' geeft 'Hoek van Holland'. Elk betekenisvol woord van de
    treffer moet in het adres staan; een afkorting telt mee ('Burg.' voor 'Burgemeester')."""
    naam = _plat(str(treffer.get("naam") or "").split(",")[0])
    # Titels in straatnamen worden vaak afgekort of weggelaten ('St.', 'Bgm.', 'Dr.'): niet verplicht.
    woorden = [w for w in re.findall(r"[a-z]{3,}", naam) if w not in _KLEINE_WOORDEN | _TITELS]
    if not woorden:
        return True
    plat = _plat(adres)
    eigen = [e for e in re.findall(r"[a-z]{4,}", plat) if e not in _KLEINE_WOORDEN]
    return all(re.search(rf"(?<![a-z]){w}", plat) or any(w.startswith(e) for e in eigen) for w in woorden)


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


def nominatim_vragen(adres: str) -> tuple[list[dict[str, str]], dict[str, str] | None]:
    """Vragen voor Nominatim, van precies naar grof, plus een laatste redmiddel (alleen postcode).

    Nominatim zoekt vrije tekst streng: één woord dat OpenStreetMap niet kent ('21-7',
    'Frankfurt am Main-Innenstadt II', een restaurantnaam vooraan) en er komt niets. Daarom ook
    gestructureerd: straat met huisnummer, postcode en land los."""
    stukken = delen(adres)
    land = _LANDEN.get(_plat(stukken[-1])) if stukken else None
    landfilter = {"countrycodes": land} if land else {}
    vragen = [{"q": ", ".join(stukken[i:]), **landfilter} for i in range(min(2, max(1, len(stukken) - 1)))]
    if not vragen:
        vragen = [{"q": adres}]
    postcode_i, postcode = next(
        ((i, m.group(1)) for i, d in enumerate(stukken) if (m := _POSTCODE.search(d)) and not _POSTCODE_NL.search(d)),
        (None, None),
    )
    if postcode_i is None:
        return vragen, None
    # De straat is het stuk vóór de postcode met letters én een cijfer, of de postcode staat er zelf in.
    straat = None
    for i in range(postcode_i, -1, -1):
        tekst = _POSTCODE.sub("", stukken[i]).strip() if i == postcode_i else stukken[i]
        if re.search(r"[^\W\d_]", tekst) and re.search(r"\d", tekst):
            straat = _HUISNUMMER_REEKS.sub(r"\1", tekst)
            break
    if straat:
        vragen.append({"street": straat, "postalcode": postcode, **landfilter})
    return vragen, {"postalcode": postcode, **landfilter}


async def _nominatim(
    sessie: aiohttp.ClientSession, vraag: dict[str, str], taal: str, timeout: float
) -> dict[str, Any] | None:
    global _nominatim_vorige
    async with _nominatim_slot:
        wacht = _nominatim_vorige + NOMINATIM_PAUZE - time.monotonic()
        if wacht > 0:
            await asyncio.sleep(wacht)
        try:
            params = {**vraag, "format": "jsonv2", "limit": "1", "addressdetails": "1", "accept-language": taal}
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
    """Wereldwijd zoeken: Nominatim (zie nominatim_vragen), dan TomTom Search, en als laatste
    het midden van de postcode. AdresFout als geen enkele vraag beantwoord werd."""
    vragen, alleen_postcode = nominatim_vragen(adres)
    nom_taal = taal.split("-")[0]
    beantwoord = False

    async def nominatim(vraag: dict[str, str]) -> dict[str, Any] | None:
        nonlocal beantwoord
        try:
            treffer = await _nominatim(sessie, vraag, nom_taal, timeout)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            _LOGGER.debug("Nominatim kon %r niet opzoeken: %s", vraag, err)
            return None
        beantwoord = True
        return treffer

    for vraag in vragen:
        if treffer := await nominatim(vraag):
            return treffer
    if tomtom_sleutel:
        try:
            if treffer := await _tomtom(sessie, adres, tomtom_sleutel, taal, timeout):
                return treffer
            beantwoord = True
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            # Nooit de fout zelf: daar staat het adres van de vraag in, met de sleutel.
            reden = f"HTTP {err.status}" if isinstance(err, aiohttp.ClientResponseError) else type(err).__name__
            _LOGGER.debug("TomTom Search kon %r niet opzoeken: %s", adres, reden)
    if alleen_postcode and (treffer := await nominatim(alleen_postcode)):
        return {**treffer, "grof": True}
    if not beantwoord:
        raise AdresFout("geen adresdienst bereikbaar")
    return None


async def zoek_adres(
    sessie: aiohttp.ClientSession,
    adres: str,
    *,
    tomtom_sleutel: str | None = None,
    taal: str = "nl-NL",
    thuisland: str | None = None,
) -> dict[str, Any] | None:
    """Zoek een adres op, in Nederland via PDOK en daarbuiten wereldwijd; None als niets past.

    Staat Home Assistant buiten Nederland (thuisland), dan is een adres zonder land meestal ook
    buitenlands: dan alleen wereldwijd, tenzij het adres zelf Nederland noemt."""
    schoon = pdok.schoon_adres(adres)
    stukken = delen(schoon)
    elders_thuis = bool(thuisland) and str(thuisland).upper() != "NL" and not nederlands(schoon)
    if elders_thuis or buitenland(schoon):
        punt = await zoek_wereld(sessie, schoon, tomtom_sleutel=tomtom_sleutel, taal=taal)
        # 'Thuis' of 'Online' zonder land: geen café met die naam in een ander land.
        return None if vaag(schoon) and not buitenland(schoon) and not _eigen_land(punt, thuisland) else punt
    treffer = await pdok.zoek_adres(sessie, schoon)
    naam_goed = treffer is not None and naam_klopt(schoon, treffer)
    if naam_goed and plaats_klopt(schoon, treffer):  # type: ignore[arg-type]
        return treffer
    # Een treffer met een andere naam (vaag gevonden) is geen kandidaat meer, en een treffer in een
    # andere plaats dan het adres noemt ook niet. Alleen als het adres geen plaats noemt (één
    # deel, zoals 'Kerkstraat 5') kan PDOK's keuze kloppen.
    twijfel = treffer if naam_goed and len(stukken) <= 1 else None
    try:
        elders = await zoek_wereld(sessie, schoon, tomtom_sleutel=tomtom_sleutel, taal=taal)
    except AdresFout:
        if twijfel is None:
            raise
        return twijfel
    if elders is not None and vaag(schoon) and not _eigen_land(elders, thuisland):
        elders = None
    if elders is not None:
        # Adres zonder plaats en ook de wereld zegt Nederland: PDOK is dan preciezer.
        if twijfel is not None and elders.get("land") in ("", "nl"):
            return twijfel
        return elders
    if twijfel is not None:
        return twijfel
    # Naam vooraan (zaal, bedrijf) of straat die PDOK niet kent: zoek op de rest, bijv. de plaats.
    if treffer is not None and len(stukken) > 1:
        rest = ", ".join(stukken[1:])
        tweede = await pdok.zoek_adres(sessie, rest)
        if tweede is not None and naam_klopt(rest, tweede) and plaats_klopt(rest, tweede):
            return {**tweede, "grof": True}
    return None
