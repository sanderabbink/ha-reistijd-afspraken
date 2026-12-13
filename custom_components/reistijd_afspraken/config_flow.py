"""Instellen via de UI: TomTom-sleutel (afgeschermd), daarna agenda's en marges."""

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
from homeassistant.const import ATTR_LATITUDE, ATTR_LONGITUDE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .bronnen import rekenen, tomtom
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
    CONF_RITTEN_IMPORT,
    CONF_SPITSTIJDEN,
    CONF_THUIS,
    CONF_UITSLUITEN,
    CONF_WEER,
    CONF_WERK_AGENDAS,
    DOMAIN,
    NAAM,
    STANDAARD_DAGEN,
    STANDAARD_INTERVAL,
    STANDAARD_MARGE,
    STANDAARD_SPITSTIJDEN,
    STANDAARD_UITSLUITEN,
)

SLEUTEL_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_KEY): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        )
    }
)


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


def _instellingen_schema(hass: HomeAssistant, huidig: Mapping[str, Any], eerste_keer: bool) -> vol.Schema:
    def voorstel(k: str, standaard: Any = None) -> dict[str, Any]:
        waarde = huidig.get(k, standaard)
        return {"suggested_value": waarde} if waarde not in (None, "", []) else {}

    velden: dict[Any, Any] = {
        vol.Required(CONF_PERSOON, description=voorstel(CONF_PERSOON)): _entiteit("person"),
        vol.Required(CONF_AGENDAS, default=huidig.get(CONF_AGENDAS, [])): _entiteit("calendar", True),
        vol.Optional(CONF_WERK_AGENDAS, description=voorstel(CONF_WERK_AGENDAS)): _entiteit("calendar", True),
        vol.Optional(CONF_GEEN_WERK, description=voorstel(CONF_GEEN_WERK)): _entiteit(
            ["input_boolean", "switch", "binary_sensor"]
        ),
        vol.Required(CONF_THUIS, default=huidig.get(CONF_THUIS, "zone.home")): _entiteit("zone"),
        vol.Required(CONF_MARGE, default=huidig.get(CONF_MARGE, STANDAARD_MARGE)): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0, max=120, step=1, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX
            )
        ),
        vol.Optional(CONF_MARGE_ENTITEIT, description=voorstel(CONF_MARGE_ENTITEIT)): _entiteit(
            ["input_number", "number"]
        ),
        vol.Required(
            CONF_SPITSTIJDEN, default=huidig.get(CONF_SPITSTIJDEN, STANDAARD_SPITSTIJDEN)
        ): selector.TextSelector(),
        vol.Optional(CONF_WEER, description=voorstel(CONF_WEER)): _entiteit("weather"),
        vol.Required(CONF_NDW, default=huidig.get(CONF_NDW, True)): selector.BooleanSelector(),
        vol.Required(CONF_FLITSERS, default=huidig.get(CONF_FLITSERS, True)): selector.BooleanSelector(),
        vol.Required(
            CONF_UITSLUITEN, default=huidig.get(CONF_UITSLUITEN, STANDAARD_UITSLUITEN)
        ): selector.TextSelector(),
        vol.Required(CONF_DAGEN, default=huidig.get(CONF_DAGEN, STANDAARD_DAGEN)): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=1, max=62, step=1, unit_of_measurement="d", mode=selector.NumberSelectorMode.BOX
            )
        ),
        vol.Required(CONF_INTERVAL, default=huidig.get(CONF_INTERVAL, STANDAARD_INTERVAL)): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=5, max=60, step=1, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX
            )
        ),
    }
    if eerste_keer:
        voorstel_rit = "sensor.rit_ervaring" if hass.states.get("sensor.rit_ervaring") else None
        velden[
            vol.Optional(
                CONF_RITTEN_IMPORT,
                description={"suggested_value": voorstel_rit} if voorstel_rit else {},
            )
        ] = _entiteit("sensor")
    return vol.Schema(velden)


def _controleer(invoer: dict[str, Any]) -> dict[str, str]:
    fouten: dict[str, str] = {}
    if not invoer.get(CONF_AGENDAS) and not invoer.get(CONF_WERK_AGENDAS):
        fouten[CONF_AGENDAS] = "geen_agendas"
    try:
        rekenen.parse_spitstijden(invoer.get(CONF_SPITSTIJDEN, ""))
    except ValueError:
        fouten[CONF_SPITSTIJDEN] = "spitstijden"
    return fouten


def _schoon(invoer: dict[str, Any]) -> dict[str, Any]:
    uit = dict(invoer)
    for k in (CONF_MARGE, CONF_DAGEN, CONF_INTERVAL):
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
            sleutel = user_input[CONF_API_KEY].strip()
            if fout := await _test_sleutel(self.hass, sleutel):
                fouten["base"] = fout
            else:
                self._sleutel = sleutel
                return await self.async_step_instellingen()
        return self.async_show_form(step_id="user", data_schema=SLEUTEL_SCHEMA, errors=fouten)

    async def async_step_instellingen(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            fouten = _controleer(user_input)
            if not fouten:
                await self.async_set_unique_id(user_input[CONF_PERSOON])
                self._abort_if_unique_id_configured()
                persoon = self.hass.states.get(user_input[CONF_PERSOON])
                naam = persoon.name if persoon else NAAM
                return self.async_create_entry(
                    title=f"{NAAM} ({naam})",
                    data={CONF_API_KEY: self._sleutel},
                    options=_schoon(user_input),
                )
        return self.async_show_form(
            step_id="instellingen",
            data_schema=_instellingen_schema(self.hass, user_input or {}, True),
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
            sleutel = user_input[CONF_API_KEY].strip()
            if fout := await _test_sleutel(self.hass, sleutel):
                fouten["base"] = fout
            else:
                return self.async_update_reload_and_abort(
                    self._get_reconfigure_entry(), data_updates={CONF_API_KEY: sleutel}
                )
        return self.async_show_form(step_id="reconfigure", data_schema=SLEUTEL_SCHEMA, errors=fouten)


class ReistijdOptionsFlow(OptionsFlow):
    """Alle instellingen behalve de sleutel later aanpassen."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            fouten = _controleer(user_input)
            if not fouten:
                # Velden die je leegmaakt, verdwijnen echt (geen oude waarde houden).
                bewaar = {k: v for k, v in self.config_entry.options.items() if k == CONF_RITTEN_IMPORT}
                return self.async_create_entry(data={**bewaar, **_schoon(user_input)})
        return self.async_show_form(
            step_id="init",
            data_schema=_instellingen_schema(self.hass, user_input or dict(self.config_entry.options), False),
            errors=fouten,
        )
