"""Config flow for Assist Retry: pick the agent to wrap, how many times to retry it, and fallbacks."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_AGENT,
    CONF_FALLBACK_AGENTS,
    CONF_RETRIES,
    CONF_SWITCH_AFTER,
    CONF_SWITCH_HOURS,
    DEFAULT_RETRIES,
    DEFAULT_SWITCH_AFTER,
    DEFAULT_SWITCH_HOURS,
    DOMAIN,
)


def _schema(current: dict[str, Any] | None = None) -> vol.Schema:
    current = current or {}
    return vol.Schema(
        {
            vol.Required(CONF_AGENT, default=current.get(CONF_AGENT) or vol.UNDEFINED): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="conversation")
            ),
            vol.Required(CONF_RETRIES, default=current.get(CONF_RETRIES, DEFAULT_RETRIES)): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=3, step=1, mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Optional(CONF_FALLBACK_AGENTS, default=current.get(CONF_FALLBACK_AGENTS, [])): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="conversation", multiple=True)
            ),
            vol.Required(
                CONF_SWITCH_AFTER, default=current.get(CONF_SWITCH_AFTER, DEFAULT_SWITCH_AFTER)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=10, step=1, mode=selector.NumberSelectorMode.BOX)
            ),
            vol.Required(
                CONF_SWITCH_HOURS, default=current.get(CONF_SWITCH_HOURS, DEFAULT_SWITCH_HOURS)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=72, step=0.5, unit_of_measurement="h", mode=selector.NumberSelectorMode.BOX
                )
            ),
        }
    )


def _data(user_input: dict[str, Any]) -> dict[str, Any]:
    agent = user_input[CONF_AGENT]
    return {
        CONF_AGENT: agent,
        CONF_RETRIES: int(user_input[CONF_RETRIES]),
        CONF_FALLBACK_AGENTS: [a for a in user_input.get(CONF_FALLBACK_AGENTS, []) if a != agent],
        CONF_SWITCH_AFTER: int(user_input.get(CONF_SWITCH_AFTER, DEFAULT_SWITCH_AFTER)),
        CONF_SWITCH_HOURS: float(user_input.get(CONF_SWITCH_HOURS, DEFAULT_SWITCH_HOURS)),
    }


def _title(hass, agent: str) -> str:
    state = hass.states.get(agent)
    name = state.name if state else agent
    return f"{name} (with retry)"


class AssistRetryConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a retrying wrapper around a conversation agent."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            data = _data(user_input)
            await self.async_set_unique_id(data[CONF_AGENT])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=_title(self.hass, data[CONF_AGENT]), data=data)
        return self.async_show_form(step_id="user", data_schema=_schema())

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AssistRetryOptionsFlow:
        return AssistRetryOptionsFlow()


class AssistRetryOptionsFlow(OptionsFlowWithReload):
    """Change the wrapped agent or the number of retries."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=_data(user_input))
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(step_id="init", data_schema=_schema(current))
