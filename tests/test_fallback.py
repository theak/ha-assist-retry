"""Retries, fallback agents and the timed switch."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import intent

from custom_components.assist_retry.const import DOMAIN, EVENT_RETRIED, EVENT_SWITCHED


async def _setup(hass: HomeAssistant, **options) -> str:
    data = {"agent": "primary", "retries": 1, **options}
    entry = MockConfigEntry(domain=DOMAIN, data=data, title="Test (with retry)")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return next(e for e in hass.states.async_entity_ids("conversation") if e != "conversation.home_assistant")


async def _ask(hass: HomeAssistant, entity_id: str) -> str:
    result = await conversation.async_converse(hass, "hi", None, Context(), agent_id=entity_id)
    speech = result.response.speech["plain"]["speech"]
    return ("ERROR " if result.response.response_type == intent.IntentResponseType.ERROR else "") + speech


async def test_retry_only_unchanged(hass: HomeAssistant, agents) -> None:
    """Without fallbacks it behaves as before: one retry on the same agent."""
    entity_id = await _setup(hass)
    events = async_capture_events(hass, EVENT_RETRIED)
    agents["primary"].fail = 1
    assert await _ask(hass, entity_id) == "answer from primary"
    assert agents["primary"].calls == 2
    assert events[0].data["recovered"] and events[0].data["answered_by"] == "primary"


async def test_falls_back_in_order(hass: HomeAssistant, agents) -> None:
    entity_id = await _setup(hass, fallback_agents=["backup", "last"])
    agents["primary"].fail = 2
    agents["backup"].fail = 1
    assert await _ask(hass, entity_id) == "answer from last"
    assert (agents["primary"].calls, agents["backup"].calls, agents["last"].calls) == (2, 1, 1)


async def test_all_fail_returns_error(hass: HomeAssistant, agents) -> None:
    entity_id = await _setup(hass, fallback_agents=["backup"])
    agents["primary"].fail = 9
    agents["backup"].fail = 9
    assert (await _ask(hass, entity_id)).startswith("ERROR")


async def test_switch_and_return(hass: HomeAssistant, agents, freezer: FrozenDateTimeFactory) -> None:
    entity_id = await _setup(hass, fallback_agents=["backup"], switch_after=2, switch_hours=24)
    switched = async_capture_events(hass, EVENT_SWITCHED)
    agents["primary"].fail = 4  # two requests, two attempts each
    assert await _ask(hass, entity_id) == "answer from backup"
    assert not switched
    assert await _ask(hass, entity_id) == "answer from backup"
    assert len(switched) == 1 and switched[0].data["failures_in_a_row"] == 2
    assert hass.states.get(entity_id).attributes["switched_until"]

    # While switched, the primary isn't asked at all.
    calls = agents["primary"].calls
    assert await _ask(hass, entity_id) == "answer from backup"
    assert agents["primary"].calls == calls

    # After the switch ends, the primary goes first again.
    freezer.tick(timedelta(hours=25))
    assert await _ask(hass, entity_id) == "answer from primary"
    assert hass.states.get(entity_id).attributes["switched_until"] is None


async def test_switched_primary_is_last_resort(hass: HomeAssistant, agents) -> None:
    entity_id = await _setup(hass, fallback_agents=["backup"], switch_after=1, switch_hours=1)
    agents["primary"].fail = 2
    assert await _ask(hass, entity_id) == "answer from backup"
    agents["backup"].fail = 1
    assert await _ask(hass, entity_id) == "answer from primary"


async def test_use_wrapped_agent_action(hass: HomeAssistant, agents) -> None:
    entity_id = await _setup(hass, fallback_agents=["backup"], switch_after=1, switch_hours=24)
    agents["primary"].fail = 2
    await _ask(hass, entity_id)
    assert hass.states.get(entity_id).attributes["switched_until"]
    await hass.services.async_call(DOMAIN, "use_wrapped_agent", {"entity_id": entity_id}, blocking=True)
    assert hass.states.get(entity_id).attributes["switched_until"] is None
    assert await _ask(hass, entity_id) == "answer from primary"


async def test_switching_off_by_default(hass: HomeAssistant, agents) -> None:
    entity_id = await _setup(hass, fallback_agents=["backup"])
    agents["primary"].fail = 20
    for _ in range(5):
        assert await _ask(hass, entity_id) == "answer from backup"
    assert hass.states.get(entity_id).attributes["switched_until"] is None


async def test_simulate_failure_reaches_fallback(hass: HomeAssistant, agents) -> None:
    entity_id = await _setup(hass, fallback_agents=["backup"])
    await hass.services.async_call(DOMAIN, "simulate_failure", {"count": 2}, blocking=True)
    assert await _ask(hass, entity_id) == "answer from backup"
    assert agents["primary"].calls == 0
