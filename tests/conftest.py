"""Fixtures: fake conversation agents that fail or answer on demand."""

from __future__ import annotations

import pytest

from homeassistant.components import conversation
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent
from homeassistant.setup import async_setup_component


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/ from the repo."""
    yield


class FakeAgent(conversation.AbstractConversationAgent):
    """Answers with its name, or fails while `fail` is above zero."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.fail = 0
        self.calls = 0

    @property
    def supported_languages(self):
        return "*"

    async def async_process(self, user_input: conversation.ConversationInput) -> conversation.ConversationResult:
        self.calls += 1
        response = intent.IntentResponse(language=user_input.language)
        if self.fail > 0:
            self.fail -= 1
            response.async_set_error(intent.IntentResponseErrorCode.UNKNOWN, f"{self.name} failed")
        else:
            response.async_set_speech(f"answer from {self.name}")
        return conversation.ConversationResult(response=response, conversation_id=user_input.conversation_id)


@pytest.fixture
async def agents(hass: HomeAssistant) -> dict[str, FakeAgent]:
    """Register three fake agents under config-entry-style ids."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    made = {}
    for name in ("primary", "backup", "last"):
        agent = FakeAgent(name)
        conversation.async_set_agent(hass, _Entry(name), agent)
        made[name] = agent
    return made


class _Entry:
    """Just enough of a config entry for async_set_agent."""

    def __init__(self, entry_id: str) -> None:
        self.entry_id = entry_id
