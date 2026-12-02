"""The retrying conversation agent.

It runs inside the caller's chat log, so the wrapped agent's streamed text still reaches the
voice pipeline as it arrives. An attempt is retried only if it failed before producing any
text: once text has reached the listener it may already be playing, and can't be taken back.

When the wrapped agent still fails after its retries, the request goes to each fallback agent in
turn (one attempt each). After the wrapped agent has failed a set number of requests in a row, the
wrapper can skip it for a set number of hours and start with the fallbacks.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Literal

from homeassistant.components import conversation
from homeassistant.components.conversation import ChatLog, ConversationEntity, ConversationInput, ConversationResult
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import chat_session, intent
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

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
    EVENT_RETRIED,
    EVENT_SWITCHED,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([RetryAgent(entry)])


class SimulatedFailure(Exception):
    """Raised in place of an attempt by the simulate_failure service."""


class RetryAgent(ConversationEntity):
    """Pass each request to another agent, and retry it if it fails before saying anything."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_supports_streaming = True

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}, "name": entry.title}
        self._failures_in_a_row = 0
        self._switched_until: datetime | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.hass.data[DOMAIN].setdefault("agents", set()).add(self)

    async def async_will_remove_from_hass(self) -> None:
        self.hass.data[DOMAIN].get("agents", set()).discard(self)

    @property
    def supported_languages(self) -> list[str] | Literal["*"]:
        return "*"

    @property
    def _target(self) -> str:
        return self._entry.options.get(CONF_AGENT, self._entry.data[CONF_AGENT])

    @property
    def _retries(self) -> int:
        return int(self._option(CONF_RETRIES, DEFAULT_RETRIES))

    @property
    def _fallbacks(self) -> list[str]:
        return [a for a in self._option(CONF_FALLBACK_AGENTS, []) if a not in (self._target, self.entity_id)]

    def _option(self, key: str, default: Any) -> Any:
        return self._entry.options.get(key, self._entry.data.get(key, default))

    @property
    def _switched(self) -> bool:
        """Whether the wrapped agent is being skipped for now."""
        if self._switched_until is not None and dt_util.utcnow() >= self._switched_until:
            self._switched_until = None
        return self._switched_until is not None and bool(self._fallbacks)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "agent": self._target,
            "fallback_agents": self._fallbacks,
            "failures_in_a_row": self._failures_in_a_row,
            "switched_until": self._switched_until.isoformat() if self._switched else None,
        }

    def use_wrapped_agent(self) -> None:
        """Stop skipping the wrapped agent (the use_wrapped_agent action)."""
        self._switched_until = None
        self._failures_in_a_row = 0
        self.async_write_ha_state()

    def _plan(self) -> list[tuple[str, int]]:
        """The agents to try, in order, with how many attempts each gets."""
        primary = (self._target, self._retries + 1)
        fallbacks = [(agent, 1) for agent in self._fallbacks]
        if self._switched:
            return [*fallbacks, (self._target, 1)]
        return [primary, *fallbacks]

    async def async_process(self, user_input: ConversationInput) -> ConversationResult:
        # Opening the chat log here makes it the active one, so the target agent works in it too
        # and its deltas go to the pipeline's listener.
        with (
            chat_session.async_get_chat_session(self.hass, user_input.conversation_id) as session,
            conversation.async_get_chat_log(self.hass, session, user_input) as chat_log,
        ):
            plan = self._plan()
            total = sum(attempts for _, attempts in plan)
            done = 0
            simulated = False
            result: ConversationResult | None = None
            error: Exception | None = None
            for agent_id, attempts in plan:
                for _ in range(attempts):
                    spoke, result, error = await self._attempt(
                        user_input, session.conversation_id, chat_log, agent_id
                    )
                    done += 1
                    failed = error is not None or result.response.response_type == intent.IntentResponseType.ERROR
                    if not failed or spoke or done == total:
                        self._finish(user_input, agent_id, done - 1, failed, simulated)
                        if error is not None:
                            raise error
                        return result
                    simulated = simulated or isinstance(error, SimulatedFailure)
                    _LOGGER.warning(
                        "%s failed before answering (%s), trying again (%d of %d)",
                        agent_id,
                        error or result.response.speech.get("plain", {}).get("speech"),
                        done,
                        total - 1,
                    )
                if agent_id == self._target and not self._switched:
                    self._failures_in_a_row += 1
                    self._maybe_switch(user_input)
        raise HomeAssistantError("unreachable")

    def _finish(
        self, user_input: ConversationInput, answered_by: str, retries: int, failed: bool, simulated: bool
    ) -> None:
        """Record how the request ended."""
        if answered_by == self._target and not failed:
            self._failures_in_a_row = 0
        if retries:
            self._fire_retried(user_input, retries, recovered=not failed, simulated=simulated, answered_by=answered_by)
        self.async_write_ha_state()

    def _maybe_switch(self, user_input: ConversationInput) -> None:
        """Skip the wrapped agent for a while once it has failed enough requests in a row."""
        hours = float(self._option(CONF_SWITCH_HOURS, DEFAULT_SWITCH_HOURS))
        if not hours or not self._fallbacks:
            return
        if self._failures_in_a_row < int(self._option(CONF_SWITCH_AFTER, DEFAULT_SWITCH_AFTER)):
            return
        self._switched_until = dt_util.utcnow() + timedelta(hours=hours)
        _LOGGER.warning(
            "%s failed %d requests in a row, using %s until %s",
            self._target,
            self._failures_in_a_row,
            ", ".join(self._fallbacks),
            self._switched_until,
        )
        self.hass.bus.async_fire(
            EVENT_SWITCHED,
            {
                "entity_id": self.entity_id,
                "agent": self._target,
                "fallback_agents": self._fallbacks,
                "failures_in_a_row": self._failures_in_a_row,
                "until": self._switched_until.isoformat(),
            },
            context=user_input.context,
        )

    def _fire_retried(
        self, user_input: ConversationInput, retries: int, recovered: bool, simulated: bool, answered_by: str
    ) -> None:
        """Report a request that needed retrying, and whether a retry answered it."""
        self.hass.bus.async_fire(
            EVENT_RETRIED,
            {
                "entity_id": self.entity_id,
                "agent": self._target,
                "retries": retries,
                "recovered": recovered,
                "simulated": simulated,
                "answered_by": answered_by,
            },
            context=user_input.context,
        )

    async def _attempt(
        self, user_input: ConversationInput, conversation_id: str, chat_log: ChatLog, agent_id: str
    ) -> tuple[bool, ConversationResult | None, Exception | None]:
        """Run an agent once. Returns whether it produced any text, and its result or error."""
        spoke = False
        listener = chat_log.delta_listener

        def watch(log: ChatLog, delta: dict) -> None:
            nonlocal spoke
            if delta.get("content"):
                spoke = True
            if listener is not None:
                listener(log, delta)

        chat_log.delta_listener = watch
        try:
            state = self.hass.data[DOMAIN]
            if state["simulated_failures"] > 0:
                state["simulated_failures"] -= 1
                raise SimulatedFailure("simulated failure")
            result = await conversation.async_converse(
                self.hass,
                text=user_input.text,
                conversation_id=conversation_id,
                context=user_input.context,
                language=user_input.language,
                agent_id=agent_id,
                device_id=user_input.device_id,
                satellite_id=user_input.satellite_id,
                extra_system_prompt=user_input.extra_system_prompt,
            )
            return spoke, result, None
        except Exception as err:  # noqa: BLE001 - any failure before speaking is worth one more try
            return spoke, None, err
        finally:
            chat_log.delta_listener = listener
