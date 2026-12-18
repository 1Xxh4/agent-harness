import httpx
import pytest

from core.model import ModelClient, ModelError


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("BASE_URL", "https://example.org/v1/")
    monkeypatch.setenv("API_KEY", "secret")
    return lambda handler: ModelClient("x", transport=httpx.MockTransport(handler))


def test_generate(client):
    def respond(r):
        assert (
            r.url.path == "/v1/chat/completions"
            and r.headers["authorization"] == "Bearer secret"
        )
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]}
        )

    assert client(respond).generate("hi") == "ok"


@pytest.mark.parametrize(
    "response,error",
    [
        (httpx.Response(200, json={}), "invalid_reply"),
        (httpx.Response(401, text="secret"), "model_http_401"),
        (httpx.ReadTimeout("secret"), "model_timeout"),
        (httpx.ConnectError("secret"), "model_network"),
    ],
)
def test_fail(client, response, error):
    def respond(r):
        if isinstance(response, Exception):
            raise response
        return response

    with pytest.raises(ModelError) as e:
        client(respond).generate("hi")
    assert str(e.value) == error


@pytest.mark.parametrize(
    "message",
    [
        {"role": "assistant", "content": " "},
        {"role": "assistant", "content": 123},
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "type": "function",
                    "id": "same",
                    "function": {"name": "add", "arguments": "{}"},
                }
            ]
            * 2,
        },
    ],
)
def test_malformed(client, message):
    with pytest.raises(ModelError, match="invalid_reply"):
        client(
            lambda r: httpx.Response(200, json={"choices": [{"message": message}]})
        ).generate("hello")


def test_config(client, monkeypatch):
    monkeypatch.setenv("BASE_URL", "http://example.com")
    with pytest.raises(ValueError, match="invalid_base_url"):
        client(None)
    monkeypatch.delenv("API_KEY")
    with pytest.raises(ValueError, match="missing_key_or_model"):
        client(None)
