import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from openai import AsyncOpenAI

from docksight.bootstrap import Settings, build_components
from docksight.main import create_app
from tests.fakes import FakeRuntime, ScriptedModel


def test_provider_catalog_is_private_safe_and_keeps_default_without_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    """Injected adapters retain the default path and never allocate provider clients implicitly."""
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DOCKSIGHT_DEEPSEEK_API_KEY", raising=False)
    token = "test-token-at-least-24-characters"
    settings = Settings(
        state_backend="memory",
        api_token=token,
        model_base_url="http://private-endpoint",
        model_api_key="private-key",
        _env_file=None,
    )
    runtime, model = FakeRuntime(), ScriptedModel([])
    components = build_components(settings, reader=runtime, writer=runtime, model=model)
    with TestClient(create_app(settings, components)) as api:
        assert api.get("/api/v1/model-providers").status_code == 401
        headers = {"Authorization": f"Bearer {token}"}
        response = api.get("/api/v1/model-providers", headers=headers)
        assert response.status_code == 200
        assert response.json()["default"] == {"provider": "ollama", "model": "qwen3.5:9b"}
        providers = response.json()["providers"]
        assert len(providers) == 6
        assert next(row for row in providers if row["id"] == "deepseek")["configured"] is False
        assert "private-" not in response.text
        assert token not in response.text
        catalog = api.get("/api/v1/model-providers/ollama/models", headers=headers)
        assert catalog.status_code == 200
        assert catalog.json()["models"] == [{"id": "qwen3.5:9b"}]
        assert catalog.json()["state"] == "unavailable"
        assert catalog.json()["code"] == "unsupported"
        assert api.get("/api/v1/model-providers/unknown/models", headers=headers).status_code == 422
        selected = api.get("/api/v1/system/status?provider=ollama&model=qwen3.5:9b", headers=headers)
        assert selected.status_code == 200
        assert selected.json()["provider"] == "ollama"
        assert selected.json()["model"] == "qwen3.5:9b"
        assert api.get("/api/v1/system/status?provider=ollama", headers=headers).status_code == 422
        assert api.get("/api/v1/system/status?provider=unknown&model=x", headers=headers).status_code == 422
        assert api.get("/api/v1/system/status?provider=ollama&model=unlisted", headers=headers).status_code == 422
    assert model.requests == []
    assert runtime.mutations == []


def test_deepseek_catalog_status_and_diagnosis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run catalog, status, and a Docker diagnosis through the real adapters with mocked DeepSeek HTTP."""
    runtime = FakeRuntime()
    model = "deepseek-flash"
    key = "test-deepseek-credential"
    metadata_calls: list[str] = []
    generation = _deepseek_generation(model, key, runtime.item.id)

    def metadata(request: httpx.Request) -> httpx.Response:
        """Serve the model list to both catalog and status on DeepSeek's own connection."""
        assert request.url == httpx.URL("https://api.deepseek.com/models")
        assert request.headers["authorization"] == f"Bearer {key}"
        assert "openai-organization" not in request.headers and "openai-project" not in request.headers
        metadata_calls.append(request.method)
        return httpx.Response(200, json={"object": "list", "data": [{"id": model, "object": "model"}]})

    def mock_metadata(**options: object) -> httpx.AsyncClient:
        """Keep the production metadata configuration and replace its transport."""
        return httpx.AsyncClient(**options, transport=httpx.MockTransport(metadata))

    def mock_generation(**options: object) -> AsyncOpenAI:
        """Keep the production SDK configuration and replace its transport."""
        return AsyncOpenAI(**options, http_client=httpx2.AsyncClient(transport=generation))

    monkeypatch.setattr(
        "docksight.bootstrap.httpx", SimpleNamespace(AsyncClient=mock_metadata, Limits=httpx.Limits, URL=httpx.URL)
    )
    monkeypatch.setattr("docksight.bootstrap.AsyncOpenAI", mock_generation)
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-openai-credential")
    monkeypatch.setenv("OPENAI_ORG_ID", "unrelated-organization")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "unrelated-project")
    token = "test-token-at-least-24-characters"
    settings = Settings(state_backend="memory", api_token=token, deepseek_api_key=key, _env_file=None)
    components = build_components(settings, reader=runtime, writer=runtime, model=ScriptedModel([]))
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(create_app(settings, components)) as api:
        providers = api.get("/api/v1/model-providers", headers=headers).json()["providers"]
        assert next(row for row in providers if row["id"] == "deepseek")["configured"] is True
        assert metadata_calls == []
        catalog = api.get("/api/v1/model-providers/deepseek/models", headers=headers).json()
        assert (catalog["state"], catalog["models"]) == ("ready", [{"id": model}])
        selection = {"provider": "deepseek", "model": model}
        status = api.get("/api/v1/system/status", headers=headers, params=selection).json()
        assert (status["provider"], status["model_check"]["state"]) == ("deepseek", "available")
        response = api.post(
            "/api/v1/chat/turns",
            headers=headers,
            json={"host": "local", "query": "Inspect worker", "model_selection": selection},
        )
    assert key not in response.text
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "turn.completed", events[-1]
    answer = next(event["answer"] for event in events if event["type"] == "answer.ready")
    assert answer["widgets"][0]["snapshot"]["id"] == runtime.item.id
    assert metadata_calls == ["GET", "GET"]
    assert runtime.mutations == []


def _deepseek_generation(model: str, key: str, container_id: str) -> httpx2.MockTransport:
    """Create a DeepSeek transport that inspects a container before submitting a diagnosis."""
    first_request = True

    def complete(request: httpx2.Request) -> httpx2.Response:
        """Check DeepSeek options and return the expected assistant message for this step."""
        nonlocal first_request
        assert request.url == httpx2.URL("https://api.deepseek.com/chat/completions")
        assert request.headers["authorization"] == f"Bearer {key}"
        assert "openai-organization" not in request.headers and "openai-project" not in request.headers
        payload = json.loads(request.content)
        assert payload["model"] == model and payload["thinking"] == {"type": "disabled"}
        assert payload["response_format"] == {"type": "text"}
        assert all("strict" not in tool["function"] for tool in payload["tools"])
        if isinstance(payload["tool_choice"], dict):
            message = _deepseek_diagnosis(payload, container_id)
        elif first_request:
            assert payload["tool_choice"] == "auto"
            message = _deepseek_tool_call("deepseek-inspect", "inspect_container", {"container_id": container_id})
        else:
            message = {"role": "assistant", "content": "Ready"}
        first_request = False
        return _deepseek_completion(model, message)

    return httpx2.MockTransport(complete)


def _deepseek_diagnosis(payload: dict, container_id: str) -> dict[str, object]:
    """Return a structured diagnosis after the inspection result reached the final request."""
    assert payload["tool_choice"]["function"]["name"] == "submit_diagnosis"
    observations = [row for row in payload["messages"] if row.get("tool_call_id") == "deepseek-inspect"]
    assert len(observations) == 1 and container_id in observations[0]["content"]
    arguments = {
        "summary": "Worker exited",
        "uncertain": False,
        "evidence_ids": ["e1"],
        "widgets": [{"widget_type": "container_status", "evidence_ids": ["e1"]}],
    }
    return _deepseek_tool_call("diagnosis", "submit_diagnosis", arguments)


def _deepseek_completion(model: str, message: dict[str, object]) -> httpx2.Response:
    """Wrap an assistant message as a DeepSeek Chat Completions response."""
    return httpx2.Response(
        200,
        json={
            "id": "test-completion",
            "object": "chat.completion",
            "created": 1,
            "model": model,
            "choices": [
                {"index": 0, "finish_reason": "tool_calls" if "tool_calls" in message else "stop", "message": message}
            ],
        },
    )


def _deepseek_tool_call(call_id: str, name: str, arguments: dict[str, object]) -> dict[str, object]:
    """Encode a provider assistant message containing one function call."""
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
        ],
    }


def test_turn_selection_is_validated_before_streaming() -> None:
    """Unknown identities and private connection fields cannot reach model generation."""
    token = "test-token-at-least-24-characters"
    settings = Settings(state_backend="memory", api_token=token, _env_file=None)
    runtime, model = FakeRuntime(), ScriptedModel([])
    components = build_components(settings, reader=runtime, writer=runtime, model=model)
    selections = [
        {"provider": "unknown", "model": "x"},
        {"provider": "ollama", "model": "unlisted"},
        {"provider": "ollama", "model": "x", "base_url": "http://private"},
        {"provider": "ollama", "model": "x" * 257},
    ]
    with TestClient(create_app(settings, components)) as api:
        for selection in selections:
            response = api.post(
                "/api/v1/chat/turns",
                headers={"Authorization": f"Bearer {token}"},
                json={"host": "local", "query": "Inspect worker", "model_selection": selection},
            )
            assert response.status_code == 422
            assert "text/event-stream" not in response.headers["content-type"]
    assert model.requests == []


def test_unknown_status_host_is_rejected_before_selected_provider_work() -> None:
    """A caller cannot trigger provider metadata checks through an unconfigured Docker scope."""
    token = "test-token-at-least-24-characters"
    settings = Settings(state_backend="memory", api_token=token, _env_file=None)
    runtime = FakeRuntime()
    components = build_components(settings, reader=runtime, writer=runtime, model=ScriptedModel([]))
    assert components.models is not None
    selected = AsyncMock(side_effect=AssertionError("Provider work must follow host validation"))
    components.models.select = selected
    with TestClient(create_app(settings, components)) as api:
        response = api.get(
            "/api/v1/system/status?host=unknown&provider=ollama&model=unlisted",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 404
        assert response.json()["code"] == "host_not_found"
    selected.assert_not_called()
