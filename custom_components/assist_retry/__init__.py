"""Assist Retry: a conversation agent that retries another agent when it fails before speaking."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN

PLATFORMS = [Platform.CONVERSATION]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions: one makes the next attempts fail (to test), one ends a switch to the fallbacks."""
    hass.data[DOMAIN] = {"simulated_failures": 0}

    async def simulate_failure(call: ServiceCall) -> None:
        hass.data[DOMAIN]["simulated_failures"] = call.data["count"]

    hass.services.async_register(
        DOMAIN,
        "simulate_failure",
        simulate_failure,
        schema=vol.Schema({vol.Optional("count", default=1): vol.All(int, vol.Range(min=0, max=10))}),
    )

    async def use_wrapped_agent(call: ServiceCall) -> None:
        """Go back to the wrapped agent now, instead of waiting out a switch to the fallbacks."""
        wanted = call.data.get("entity_id")
        for agent in hass.data[DOMAIN].get("agents", set()):
            if not wanted or agent.entity_id in wanted:
                agent.use_wrapped_agent()

    hass.services.async_register(
        DOMAIN,
        "use_wrapped_agent",
        use_wrapped_agent,
        schema=vol.Schema({vol.Optional("entity_id"): cv.entity_ids}),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the agent."""
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove the agent."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
