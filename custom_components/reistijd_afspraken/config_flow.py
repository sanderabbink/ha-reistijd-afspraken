"""Instellen via de UI: TomTom-sleutel (optioneel, afgeschermd), daarna agenda's en marges."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import ATTR_LATITUDE, ATTR_LONGITUDE, ATTR_UNIT_OF_MEASUREMENT, PERCENTAGE
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .bronnen import rekenen, tomtom
from .const import (
    AUTO,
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
    CONF_NAAR_HUIS,
    CONF_NAAR_HUIS_DAGEN,
    CONF_NAAR_HUIS_INTERVAL,
    CONF_NAAR_HUIS_PERCENTAGE,
    CONF_NAAR_HUIS_TOT,
    CONF_NAAR_HUIS_VAN,
    CONF_NAAR_HUIS_VERTRAGING,
    CONF_NAAR_HUIS_VERVOER,
    CONF_NDW,
    CONF_OV,
    CONF_OV_AGENDAS,
    CONF_PAUZES,
    CONF_PERSOON,
    CONF_RITTEN_IMPORT,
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
    FIETSTYPES,
    NAAM,
    STANDAARD_DAGEN,
    STANDAARD_FIETS,
    STANDAARD_FIETSTYPE,
    STANDAARD_INTERVAL,
    STANDAARD_LAADVERMOGEN,
    STANDAARD_MARGE,
    STANDAARD_NAAR_HUIS_INTERVAL,
    STANDAARD_NAAR_HUIS_TOT,
    STANDAARD_NAAR_HUIS_VAN,
    STANDAARD_NAAR_HUIS_VERTRAGING,
    STANDAARD_OV,
    STANDAARD_SPITSTIJDEN,
    STANDAARD_UITSLUITEN,
    STANDAARD_VERSCHUIVING,
    VERVOER,
    WEEKDAGEN,
    WERKDAGEN,
)

_WACHTWOORD = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
SLEUTEL_SCHEMA = vol.Schema({vol.Required(CONF_API_KEY): _WACHTWOORD})
# Bij het instellen en wijzigen mag de sleutel leeg: dan route via OpenStreetMap, verkeer van NDW.
SLEUTEL_OPTIONEEL = vol.Schema({vol.Optional(CONF_API_KEY, default=""): _WACHTWOORD})


async def _test_optioneel(hass: HomeAssistant, sleutel: str) -> str | None:
    return await _test_sleutel(hass, sleutel) if sleutel else None


async def _test_sleutel(hass: HomeAssistant, sleutel: str) -> str | None:
    """Korte testroute rond thuis; geeft een foutcode of None."""
    thuis = hass.states.get("zone.home")
    lat = float(thuis.attributes[ATTR_LATITUDE]) if thuis else 52.0907
    lon = float(thuis.attributes[ATTR_LONGITUDE]) if thuis else 5.1214
    try:
        await tomtom.bereken_route(async_get_clientsession(hass), sleutel, (lat, lon), (lat + 0.01, lon + 0.01))
    except tomtom.TomTomSleutelFout:
        return "invalid_auth"
    except tomtom.TomTomFout:
        return "cannot_connect"
    return None


def _entiteit(domein: str | list[str], meerdere: bool = False) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domein, multiple=meerdere))


def _getal(minimum: int, maximum: int, eenheid: str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum, max=maximum, step=1, unit_of_measurement=eenheid, mode=selector.NumberSelectorMode.BOX
        )
    )


# Velden per inklapbaar blok; wat niet in een blok staat, staat bovenaan (het minimum om te beginnen).
WERK = "werk"
LADEN = "laden"
NAAR_HUIS = "naar_huis"
EXTRA = "extra"
BLOKKEN = {
    WERK: (CONF_WERK_AGENDAS, CONF_GEEN_WERK),
    LADEN: (
        CONF_AUTO_BEREIK,
        CONF_AUTO_BEREIK_SENSOR,
        CONF_LAADTIJD,
        CONF_LAADVERMOGEN,
        CONF_LAADPALEN,
        CONF_FIETS_BEREIK,
        CONF_FIETS_BEREIK_SENSOR,
    ),
    NAAR_HUIS: (
        CONF_NAAR_HUIS,
        CONF_NAAR_HUIS_DAGEN,
        CONF_NAAR_HUIS_VAN,
        CONF_NAAR_HUIS_TOT,
        CONF_NAAR_HUIS_INTERVAL,
        CONF_NAAR_HUIS_VERTRAGING,
        CONF_NAAR_HUIS_PERCENTAGE,
        CONF_NAAR_HUIS_VERVOER,
    ),
    EXTRA: (
        CONF_TOMTOM,
        CONF_PAUZES,
        CONF_TERUGREIS,
        CONF_VEREN_VERMIJDEN,
        CONF_ZONDER_ADRES,
        CONF_VERSCHUIVING,
        CONF_MARGE_ENTITEIT,
        CONF_SPITSTIJDEN,
        CONF_WEER,
        CONF_NDW,
        CONF_FLITSERS,
        CONF_UITSLUITEN,
        CONF_HELE_DAG,
        CONF_FIETS,
        CONF_FIETSTYPE,
        CONF_FIETS_AGENDAS,
        CONF_OV,
        CONF_OV_AGENDAS,
        CONF_KETEN_AGENDAS,
        CONF_DAGEN,
        CONF_INTERVAL,
        CONF_RITTEN_IMPORT,
    ),
}


def _plat(invoer: Mapping[str, Any]) -> dict[str, Any]:
    """Formulier met blokken → platte opties (zo staan ze in de config entry)."""
    uit = {k: v for k, v in invoer.items() if k not in BLOKKEN}
    for blok in BLOKKEN:
        uit.update(invoer.get(blok) or {})
    return uit


def _voorstel_persoon(hass: HomeAssistant, user_id: str | None) -> str | None:
    """De persoon van wie instelt, of de enige persoon."""
    personen = hass.states.async_all("person")
    for p in personen:
        if user_id and p.attributes.get("user_id") == user_id:
            return p.entity_id
    return personen[0].entity_id if len(personen) == 1 else None


def _instellingen_schema(
    hass: HomeAssistant, huidig: Mapping[str, Any], eerste_keer: bool, user_id: str | None = None
) -> vol.Schema:
    def voorstel(k: str, standaard: Any = None) -> dict[str, Any]:
        waarde = huidig.get(k, standaard)
        return {"suggested_value": waarde} if waarde not in (None, "", []) else {}

    persoon = huidig.get(CONF_PERSOON) or (_voorstel_persoon(hass, user_id) if eerste_keer else None)
    basis: dict[Any, Any] = {
        vol.Required(CONF_PERSOON, description={"suggested_value": persoon} if persoon else {}): _entiteit("person"),
        vol.Required(CONF_AGENDAS, default=huidig.get(CONF_AGENDAS, [])): _entiteit("calendar", True),
        vol.Required(CONF_THUIS, default=huidig.get(CONF_THUIS, "zone.home")): _entiteit("zone"),
        vol.Required(CONF_MARGE, default=huidig.get(CONF_MARGE, STANDAARD_MARGE)): _getal(0, 120, "min"),
    }
    werk: dict[Any, Any] = {
        vol.Optional(CONF_WERK_AGENDAS, description=voorstel(CONF_WERK_AGENDAS)): _entiteit("calendar", True),
        vol.Optional(CONF_GEEN_WERK, description=voorstel(CONF_GEEN_WERK)): _entiteit(
            ["input_boolean", "switch", "binary_sensor"]
        ),
    }
    meters = ["sensor", "input_number", "number"]
    laden: dict[Any, Any] = {
        vol.Optional(CONF_AUTO_BEREIK, description=voorstel(CONF_AUTO_BEREIK)): _getal(0, 1500, "km"),
        vol.Optional(CONF_AUTO_BEREIK_SENSOR, description=voorstel(CONF_AUTO_BEREIK_SENSOR)): _entiteit(meters),
        vol.Required(CONF_LAADTIJD, default=huidig.get(CONF_LAADTIJD, True)): selector.BooleanSelector(),
        vol.Required(CONF_LAADVERMOGEN, default=huidig.get(CONF_LAADVERMOGEN, STANDAARD_LAADVERMOGEN)): _getal(
            10, 400, "kW"
        ),
        vol.Required(CONF_LAADPALEN, default=huidig.get(CONF_LAADPALEN, False)): selector.BooleanSelector(),
        vol.Optional(CONF_FIETS_BEREIK, description=voorstel(CONF_FIETS_BEREIK)): _getal(0, 500, "km"),
        vol.Optional(CONF_FIETS_BEREIK_SENSOR, description=voorstel(CONF_FIETS_BEREIK_SENSOR)): _entiteit(meters),
    }
    naar_huis = {
        vol.Required(CONF_NAAR_HUIS, default=huidig.get(CONF_NAAR_HUIS, False)): selector.BooleanSelector(),
        vol.Required(CONF_NAAR_HUIS_DAGEN, default=huidig.get(CONF_NAAR_HUIS_DAGEN, WERKDAGEN)): (
            selector.SelectSelector(
                selector.SelectSelectorConfig(options=WEEKDAGEN, translation_key="dagen", multiple=True)
            )
        ),
        vol.Required(
            CONF_NAAR_HUIS_VAN, default=huidig.get(CONF_NAAR_HUIS_VAN, STANDAARD_NAAR_HUIS_VAN)
        ): selector.TimeSelector(),
        vol.Required(
            CONF_NAAR_HUIS_TOT, default=huidig.get(CONF_NAAR_HUIS_TOT, STANDAARD_NAAR_HUIS_TOT)
        ): selector.TimeSelector(),
        vol.Required(
            CONF_NAAR_HUIS_INTERVAL, default=huidig.get(CONF_NAAR_HUIS_INTERVAL, STANDAARD_NAAR_HUIS_INTERVAL)
        ): _getal(5, 60, "min"),
        vol.Required(
            CONF_NAAR_HUIS_VERTRAGING, default=huidig.get(CONF_NAAR_HUIS_VERTRAGING, STANDAARD_NAAR_HUIS_VERTRAGING)
        ): _getal(0, 120, "min"),
        vol.Optional(CONF_NAAR_HUIS_PERCENTAGE, description=voorstel(CONF_NAAR_HUIS_PERCENTAGE)): _getal(0, 200, "%"),
        vol.Required(CONF_NAAR_HUIS_VERVOER, default=huidig.get(CONF_NAAR_HUIS_VERVOER, AUTO)): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=VERVOER, translation_key="vervoer", mode=selector.SelectSelectorMode.DROPDOWN
            )
        ),
    }
    extra: dict[Any, Any] = {
        vol.Required(CONF_TOMTOM, default=huidig.get(CONF_TOMTOM, True)): selector.BooleanSelector(),
        vol.Required(CONF_PAUZES, default=huidig.get(CONF_PAUZES, True)): selector.BooleanSelector(),
        vol.Required(CONF_TERUGREIS, default=huidig.get(CONF_TERUGREIS, True)): selector.BooleanSelector(),
        vol.Required(CONF_VEREN_VERMIJDEN, default=huidig.get(CONF_VEREN_VERMIJDEN, False)): selector.BooleanSelector(),
        vol.Required(CONF_ZONDER_ADRES, default=huidig.get(CONF_ZONDER_ADRES, False)): selector.BooleanSelector(),
        vol.Required(CONF_VERSCHUIVING, default=huidig.get(CONF_VERSCHUIVING, STANDAARD_VERSCHUIVING)): _getal(
            0, 60, "min"
        ),
        vol.Optional(CONF_WEER, description=voorstel(CONF_WEER)): _entiteit("weather"),
        vol.Required(
            CONF_SPITSTIJDEN, default=huidig.get(CONF_SPITSTIJDEN, STANDAARD_SPITSTIJDEN)
        ): selector.TextSelector(),
        vol.Optional(CONF_MARGE_ENTITEIT, description=voorstel(CONF_MARGE_ENTITEIT)): _entiteit(
            ["input_number", "number"]
        ),
        vol.Required(CONF_NDW, default=huidig.get(CONF_NDW, True)): selector.BooleanSelector(),
        vol.Required(CONF_FLITSERS, default=huidig.get(CONF_FLITSERS, True)): selector.BooleanSelector(),
        vol.Required(
            CONF_UITSLUITEN, default=huidig.get(CONF_UITSLUITEN, STANDAARD_UITSLUITEN)
        ): selector.TextSelector(),
        vol.Optional(CONF_HELE_DAG, description=voorstel(CONF_HELE_DAG)): selector.TimeSelector(),
        vol.Required(CONF_FIETS, default=huidig.get(CONF_FIETS, STANDAARD_FIETS)): selector.TextSelector(),
        vol.Required(CONF_FIETSTYPE, default=huidig.get(CONF_FIETSTYPE, STANDAARD_FIETSTYPE)): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=FIETSTYPES, translation_key=CONF_FIETSTYPE, mode=selector.SelectSelectorMode.DROPDOWN
            )
        ),
        vol.Optional(CONF_FIETS_AGENDAS, description=voorstel(CONF_FIETS_AGENDAS)): _entiteit("calendar", True),
        vol.Required(CONF_OV, default=huidig.get(CONF_OV, STANDAARD_OV)): selector.TextSelector(),
        vol.Optional(CONF_OV_AGENDAS, description=voorstel(CONF_OV_AGENDAS)): _entiteit("calendar", True),
        vol.Optional(CONF_KETEN_AGENDAS, description=voorstel(CONF_KETEN_AGENDAS)): _entiteit("calendar", True),
        vol.Required(CONF_DAGEN, default=huidig.get(CONF_DAGEN, STANDAARD_DAGEN)): _getal(1, 62, "d"),
        vol.Required(CONF_INTERVAL, default=huidig.get(CONF_INTERVAL, STANDAARD_INTERVAL)): _getal(5, 60, "min"),
    }
    if eerste_keer:
        voorstel_rit = "sensor.rit_ervaring" if hass.states.get("sensor.rit_ervaring") else None
        extra[
            vol.Optional(
                CONF_RITTEN_IMPORT,
                description={"suggested_value": voorstel_rit} if voorstel_rit else {},
            )
        ] = _entiteit("sensor")
    # Blokken staan dicht, behalve als er al iets in staat (dan zie je meteen wat afwijkt).
    werk_open = any(huidig.get(k) for k in BLOKKEN[WERK])
    laden_open = any(huidig.get(k) for k in BLOKKEN[LADEN] if k not in (CONF_LAADTIJD, CONF_LAADVERMOGEN))
    return vol.Schema(
        {
            **basis,
            vol.Required(WERK): section(vol.Schema(werk), {"collapsed": not werk_open}),
            vol.Optional(LADEN): section(vol.Schema(laden), {"collapsed": not laden_open}),
            vol.Optional(NAAR_HUIS): section(vol.Schema(naar_huis), {"collapsed": not huidig.get(CONF_NAAR_HUIS)}),
            vol.Required(EXTRA): section(vol.Schema(extra), {"collapsed": True}),
        }
    )


def _controleer(hass: HomeAssistant, invoer: dict[str, Any]) -> dict[str, str]:
    fouten: dict[str, str] = {}
    if not invoer.get(CONF_AGENDAS) and not invoer.get(CONF_WERK_AGENDAS):
        fouten[CONF_AGENDAS] = "geen_agendas"
    try:
        rekenen.parse_spitstijden(invoer.get(CONF_SPITSTIJDEN, ""))
    except ValueError:
        fouten["base"] = "spitstijden"
    if invoer.get(CONF_NAAR_HUIS) and not invoer.get(CONF_NAAR_HUIS_DAGEN):
        fouten["base"] = "naar_huis_dagen"
    elif invoer.get(CONF_NAAR_HUIS) and invoer.get(CONF_NAAR_HUIS_VAN) == invoer.get(CONF_NAAR_HUIS_TOT):
        fouten["base"] = "naar_huis_tijden"
    # Een accu in % zegt pas iets met de actieradius bij een volle accu erbij.
    for km, sensor in ((CONF_AUTO_BEREIK, CONF_AUTO_BEREIK_SENSOR), (CONF_FIETS_BEREIK, CONF_FIETS_BEREIK_SENSOR)):
        st = hass.states.get(invoer[sensor]) if invoer.get(sensor) else None
        if st and st.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == PERCENTAGE and not invoer.get(km):
            fouten["base"] = "bereik_nodig"
    return fouten


def _schoon(invoer: dict[str, Any]) -> dict[str, Any]:
    uit = dict(invoer)
    for k in (
        CONF_MARGE,
        CONF_VERSCHUIVING,
        CONF_DAGEN,
        CONF_INTERVAL,
        CONF_AUTO_BEREIK,
        CONF_LAADVERMOGEN,
        CONF_FIETS_BEREIK,
        CONF_NAAR_HUIS_INTERVAL,
        CONF_NAAR_HUIS_VERTRAGING,
        CONF_NAAR_HUIS_PERCENTAGE,
    ):
        if k in uit:
            uit[k] = int(uit[k])
    return uit


class ReistijdConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._sleutel: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ReistijdOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            sleutel = (user_input.get(CONF_API_KEY) or "").strip()
            if fout := await _test_optioneel(self.hass, sleutel):
                fouten["base"] = fout
            else:
                self._sleutel = sleutel
                return await self.async_step_instellingen()
        return self.async_show_form(
            step_id="user",
            data_schema=SLEUTEL_OPTIONEEL,
            errors=fouten,
            description_placeholders={"tomtom": "https://my.tomtom.com"},
        )

    async def async_step_instellingen(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            user_input = _plat(user_input)
            fouten = _controleer(self.hass, user_input)
            if not fouten:
                await self.async_set_unique_id(user_input[CONF_PERSOON])
                self._abort_if_unique_id_configured()
                persoon = self.hass.states.get(user_input[CONF_PERSOON])
                naam = persoon.name if persoon else NAAM
                return self.async_create_entry(
                    title=f"{NAAM} ({naam})",
                    data={CONF_API_KEY: self._sleutel or ""},
                    options=_schoon(user_input),
                )
        return self.async_show_form(
            step_id="instellingen",
            data_schema=_instellingen_schema(self.hass, user_input or {}, True, self.context.get("user_id")),
            errors=fouten,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            sleutel = user_input[CONF_API_KEY].strip()
            if fout := await _test_sleutel(self.hass, sleutel):
                fouten["base"] = fout
            else:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(), data_updates={CONF_API_KEY: sleutel}
                )
        return self.async_show_form(step_id="reauth_confirm", data_schema=SLEUTEL_SCHEMA, errors=fouten)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            sleutel = (user_input.get(CONF_API_KEY) or "").strip()
            if fout := await _test_optioneel(self.hass, sleutel):
                fouten["base"] = fout
            else:
                return self.async_update_reload_and_abort(
                    self._get_reconfigure_entry(), data_updates={CONF_API_KEY: sleutel}
                )
        return self.async_show_form(step_id="reconfigure", data_schema=SLEUTEL_OPTIONEEL, errors=fouten)


class ReistijdOptionsFlow(OptionsFlow):
    """Alle instellingen behalve de sleutel later aanpassen."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            user_input = _plat(user_input)
            fouten = _controleer(self.hass, user_input)
            nieuw = user_input.get(CONF_PERSOON)
            if not fouten and nieuw and nieuw != self.config_entry.unique_id:
                if any(
                    e.unique_id == nieuw and e.entry_id != self.config_entry.entry_id
                    for e in self.hass.config_entries.async_entries(DOMAIN)
                ):
                    fouten[CONF_PERSOON] = "persoon_bestaat"
                else:
                    self.hass.config_entries.async_update_entry(self.config_entry, unique_id=nieuw)
            if not fouten:
                # Velden die je leegmaakt, verdwijnen echt (geen oude waarde houden).
                bewaar = {k: v for k, v in self.config_entry.options.items() if k == CONF_RITTEN_IMPORT}
                return self.async_create_entry(data={**bewaar, **_schoon(user_input)})
        return self.async_show_form(
            step_id="init",
            data_schema=_instellingen_schema(self.hass, user_input or dict(self.config_entry.options), False),
            errors=fouten,
        )
