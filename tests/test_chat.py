from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import APITimeoutError

from backend import chat
from backend.api import app


def article_url(number):
    return f"https://support.optisigns.com/hc/en-us/articles/{number}"


def mock_answer(provider, text, file_ids, metadata):
    annotations = [
        SimpleNamespace(type="file_citation", file_id=file_id)
        for file_id in file_ids
    ]
    content = SimpleNamespace(type="output_text", annotations=annotations)
    provider.responses.create.return_value = SimpleNamespace(
        status="completed",
        output_text=text,
        output=[SimpleNamespace(type="message", content=[content])],
    )
    provider.vector_stores.files.retrieve.side_effect = (
        lambda file_id, *, vector_store_id: SimpleNamespace(
            status="completed",
            attributes={"title": f"Article {file_id}", "url": metadata[file_id]},
        )
    )


@pytest.fixture
def client(request):
    return TestClient(app, client=(request.node.name, 50000))


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_VECTOR_STORE_ID", "vs_test")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    factory = MagicMock()
    monkeypatch.setattr(chat, "OpenAI", factory)
    return factory.return_value.__enter__.return_value


@pytest.mark.parametrize("message", ["", "  \n  ", "a" * 2001])
def test_rejects_invalid_message(client, message):
    assert client.post("/api/chat", json={"message": message}).status_code == 422


@pytest.mark.parametrize("message", [
    "hello", "Hello!", "hello OptiBot", "Hi there.", "good morning",
])
def test_greetings_get_a_direct_reply_without_file_search(client, provider, message):
    response = client.post("/api/chat", json={"message": message})
    assert response.status_code == 200
    assert response.json() == {"answer": chat.GREETING_REPLY, "citations": []}
    provider.responses.create.assert_not_called()


def test_verifies_and_limits_citations(client, provider):
    mock_answer(
        provider,
        "Open the [YouTube app](https://fake.example/).\nArticle URL: https://fake.example/",
        ["outside", "1", "1", "1-copy", "2", "3", "4"],
        {
            "outside": "https://support.optisigns.com.evil.example/article",
            "1": article_url(1),
            "1-copy": article_url(1),
            "2": article_url(2),
            "3": article_url(3),
            "4": article_url(4),
        },
    )
    response = client.post("/api/chat", json={"message": "  How do I add YouTube?  "})
    assert response.status_code == 200
    assert response.json() == {
        "answer": "Open the YouTube app.",
        "citations": [
            {"title": f"Article {number}", "url": article_url(number)}
            for number in range(1, 4)
        ],
    }
    create_args = provider.responses.create.call_args.kwargs
    assert create_args["input"][-1] == {"role": "user", "content": "How do I add YouTube?"}
    assert create_args["instructions"] == chat.PROMPT
    assert create_args["model"] == "gpt-4.1-mini"
    assert create_args["tool_choice"] == {"type": "file_search"}
    assert create_args["tools"][0]["vector_store_ids"] == ["vs_test"]
    calls = provider.vector_stores.files.retrieve.call_args_list
    assert [call.args[0] for call in calls] == ["outside", "1", "1-copy", "2", "3"]
    assert all(call.kwargs == {"vector_store_id": "vs_test"} for call in calls)


@pytest.mark.parametrize("file_ids", [[], ["bad"]])
def test_answers_without_verified_sources_use_fallback(client, provider, file_ids):
    mock_answer(provider, "Unverified answer", file_ids, {"bad": "http://support.optisigns.com/"})
    response = client.post("/api/chat", json={"message": "What is the weather?"})
    assert response.json() == {"answer": chat.NO_SOURCE, "citations": []}


def test_long_list_points_to_source(client, provider):
    mock_answer(provider, "\n".join(f"- Step {n}" for n in range(6)), ["1"], {"1": article_url(1)})
    response = client.post("/api/chat", json={"message": "How do I get started?"})
    assert response.json() == {
        "answer": chat.SEE_ARTICLE,
        "citations": [{"title": "Article 1", "url": article_url(1)}],
    }


@pytest.mark.parametrize("number", [1, 10])
def test_literal_source_must_match_retrieved_metadata(client, provider, number):
    mock_answer(provider, f"Open Apps.\nArticle URL: {article_url(number)}", [], {})
    hit = SimpleNamespace(file_id="file1", attributes={"url": article_url(1), "title": "Apps"})
    provider.responses.create.return_value.output.append(
        SimpleNamespace(type="file_search_call", results=[hit]))
    response = client.post("/api/chat", json={"message": "How do I add a video?"})
    assert response.json()["citations"] == ([hit.attributes] if number == 1 else [])
    assert provider.responses.create.call_args.kwargs["include"] == ["file_search_call.results"]


@pytest.mark.parametrize("missing", ["API_KEY", "OPENAI_VECTOR_STORE_ID"])
def test_missing_configuration_returns_friendly_503(client, provider, monkeypatch, missing):
    monkeypatch.delenv(missing)
    response = client.post("/api/chat", json={"message": "How do I get started?"})
    assert response.status_code == 503
    assert response.json()["detail"] == "OptiBot is unavailable right now. Please try again later."
    provider.responses.create.assert_not_called()


def test_timeout_returns_friendly_503(client, provider):
    provider.responses.create.side_effect = APITimeoutError(
        request=httpx.Request("POST", "https://api.openai.com/v1/responses")
    )
    response = client.post("/api/chat", json={"message": "How do I get started?"})
    assert response.status_code == 503
    assert "try again" in response.json()["detail"]


def test_chat_rate_limit(client, provider):
    mock_answer(provider, "Unverified answer", [], {})
    for _ in range(10):
        assert client.post("/api/chat", json={"message": "What is supported?"}).status_code == 200
    response = client.post("/api/chat", json={"message": "What is supported?"})
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert provider.responses.create.call_count == 10
