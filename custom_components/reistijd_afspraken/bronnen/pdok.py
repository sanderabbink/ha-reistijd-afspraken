"""Adres naar coördinaten via de PDOK Locatieserver (open, zonder sleutel)."""

from __future__ import annotations

import re
from typing import Any

import aiohttp

PDOK_URL = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"
_POINT = re.compile(r"-?\d+(?:\.\d+)?")
_LAND_ACHTERAAN = re.compile(r",\s*(Nederland|Netherlands)\s*$", re.IGNORECASE)


def schoon_adres(adres: str) -> str:
    """Haal ', Nederland' achteraan weg; PDOK zoekt dan beter."""
    return _LAND_ACHTERAAN.sub("", adres.strip())


def lees_antwoord(data: Any) -> dict[str, Any] | None:
    """Eerste treffer uit een PDOK-antwoord als {'lat','lon','naam'}."""
    if not isinstance(data, dict):
        return None
    docs = (data.get("response") or {}).get("docs") or []
    if not docs or not docs[0].get("centroide_ll"):
        return None
    getallen = _POINT.findall(docs[0]["centroide_ll"])
    if len(getallen) < 2:
        return None
    treffer = {
        "lat": float(getallen[1]),
        "lon": float(getallen[0]),
        "naam": docs[0].get("weergavenaam", ""),
    }
    # Woonplaats en gemeente: om te controleren of PDOK wel de bedoelde plaats vond.
    plaatsen = [docs[0][v] for v in ("woonplaatsnaam", "gemeentenaam") if docs[0].get(v)]
    if plaatsen:
        treffer["plaatsen"] = plaatsen
    return treffer


async def zoek_adres(sessie: aiohttp.ClientSession, adres: str, timeout: float = 15) -> dict[str, Any] | None:
    """Zoek een adres op; None als er niets gevonden is."""
    params = {"q": schoon_adres(adres), "rows": "1", "fl": "weergavenaam,centroide_ll,woonplaatsnaam,gemeentenaam"}
    async with sessie.get(PDOK_URL, params=params, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
        resp.raise_for_status()
        return lees_antwoord(await resp.json(content_type=None))
