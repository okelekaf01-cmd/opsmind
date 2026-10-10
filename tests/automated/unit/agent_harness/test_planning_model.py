from types import SimpleNamespace

import pytest

from src.agent_harness.model_planner import ModelPlanRequest
from src.agent_harness.planning_model import OpenAIPlanningModel


class ProviderClient:
    def __init__(self, content='{"clarification":{"question":"Which period?"}}'):
        self.options = None
        self.calls = []
        self.closed = False
        self.content = content
        self.chat = SimpleNamespace(completions=self)

    def with_options(self, **options):
        self.options = options
        return self

    def create(self, **options):
        self.calls.append(options)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content))],
            usage=SimpleNamespace(prompt_tokens=42, completion_tokens=12),
        )

    def close(self):
        self.closed = True


def test_provider_boundary_disables_hidden_retries_and_returns_usage():
    client = ProviderClient()
    model = OpenAIPlanningModel(client, model="local-test", timeout=8)
    response = model(ModelPlanRequest(prompt="Plan with metadata", max_output_bytes=1024, max_output_items=64))
    assert client.options == {"max_retries": 0, "timeout": 8}
    assert len(client.calls) == 1
    assert client.calls[0]["response_format"] == {"type": "json_object"}
    assert (response.input_tokens, response.output_tokens) == (42, 12)
    model.close()
    assert client.closed


def test_provider_boundary_rejects_empty_content_without_retrying():
    client = ProviderClient(content=None)
    model = OpenAIPlanningModel(client, model="local-test")
    with pytest.raises(ValueError, match="no structured content"):
        model(ModelPlanRequest(prompt="Plan", max_output_bytes=1024, max_output_items=64))
    assert len(client.calls) == 1
