import json
import os
import time
from typing import Literal, Protocol, Self, runtime_checkable

import httpx
from pydantic import BaseModel, Field, ValidationError, model_validator

from core import wire


class ModelError(RuntimeError):
    """Only public error codes cross this boundary."""


class Function(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    arguments: str = Field(max_length=8192)


class Call(BaseModel):
    id: str = Field(min_length=1, max_length=256)
    type: Literal["function"]
    function: Function


class Reply(BaseModel):
    input_tokens: int | None = Field(None, ge=0, strict=True, exclude=True)
    output_tokens: int | None = Field(None, ge=0, strict=True, exclude=True)
    total_tokens: int | None = Field(None, ge=0, strict=True, exclude=True)
    attempts: int = Field(1, exclude=True)
    role: Literal["assistant"]
    content: str | None = Field(default=None, max_length=16000)
    tool_calls: list[Call] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def check(self) -> Self:
        if not (self.content or "").strip() and not self.tool_calls:
            raise ValueError("empty")
        if len({c.id for c in self.tool_calls}) != len(self.tool_calls):
            raise ValueError("duplicate")
        return self


class Model(Protocol):
    def complete(self, messages: list[dict], tools: list[dict]) -> Reply: ...


@runtime_checkable
class IncrementalModel(Model, Protocol):
    def infer(self, messages, tools, *, deadline, delta) -> Reply: ...


class ModelClient:
    def __init__(
        self,
        model: str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        protocol="openai",
        stream=False,
        timeout=30,
        retries=1,
        before_request=None,
    ):
        if protocol not in ("openai", "anthropic"):
            raise ValueError("invalid_protocol")
        self.anthropic = protocol == "anthropic"
        self.stream = stream
        self.before_request = before_request
        self.timeout = timeout
        self.retries = min(2, max(0, retries))
        self.api_key = os.getenv(
            "ANTHROPIC_AUTH_TOKEN" if self.anthropic else "API_KEY", ""
        ).strip()
        self.bearer = bool(self.api_key)
        if self.anthropic and not self.api_key:
            self.api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        self.base_url = (
            os.getenv("ANTHROPIC_BASE_URL" if self.anthropic else "BASE_URL", "")
            .strip()
            .rstrip("/")
        )
        self.model = (model if model is not None else os.getenv("MODEL", "")).strip()
        self.transport = transport
        if not self.api_key or not self.model:
            raise ValueError("missing_key_or_model")
        try:
            url = httpx.URL(self.base_url)
            if (
                not url.host
                or url.userinfo
                or url.query
                or url.fragment
                or not (
                    url.scheme == "https"
                    or (
                        url.scheme == "http"
                        and url.host in {"localhost", "127.0.0.1", "::1"}
                    )
                )
            ):
                raise ValueError("invalid_base_url")
        except httpx.InvalidURL:
            raise ValueError("invalid_base_url") from None

    def complete(self, messages, tools):
        return self.infer(messages, tools)

    def infer(self, messages, tools, *, deadline=None, delta=lambda text: None):
        end = min(
            deadline if deadline is not None else float("inf"),
            time.monotonic() + self.timeout,
        )
        headers = (
            {"Authorization": f"Bearer {self.api_key}"}
            if self.bearer
            else {"x-api-key": self.api_key}
        )
        path = "/chat/completions"
        if self.anthropic:
            headers["anthropic-version"] = "2023-06-01"
            path = "/messages" if self.base_url.endswith("/v1") else "/v1/messages"
        try:
            body = wire.request_body(
                self.model, messages, tools, self.anthropic, self.stream
            )
            with httpx.Client(transport=self.transport, trust_env=False) as client:
                for attempt in range(self.retries + 1):
                    remaining = end - time.monotonic()
                    if remaining <= 0:
                        raise ModelError("model_timeout")
                    if self.before_request:
                        self.before_request()
                    started = False
                    try:
                        with client.stream(
                            "POST",
                            self.base_url + path,
                            headers=headers,
                            json=body,
                            timeout=remaining,
                        ) as response:
                            started = True
                            if response.status_code == 429 and attempt < self.retries:
                                wait = response.headers.get("Retry-After", "")
                                if wait and (not wait.isdigit() or int(wait) > 3):
                                    response.raise_for_status()
                                time.sleep(
                                    min(
                                        remaining,
                                        float(wait) if wait else 0.25 * 2**attempt,
                                    )
                                )
                                continue
                            response.raise_for_status()

                            def chunks():
                                size = 0
                                for chunk in response.iter_bytes():
                                    if time.monotonic() >= end:
                                        raise ModelError("model_timeout")
                                    size += len(chunk)
                                    if size > 524288:
                                        raise ModelError("response_limit")
                                    yield chunk

                            data = (
                                wire.stream_reply(chunks(), self.anthropic, delta)
                                if self.stream
                                else wire.parse(
                                    json.loads(b"".join(chunks())), self.anthropic
                                )
                            )
                            return Reply.model_validate(
                                {**data, "attempts": attempt + 1}
                            )
                    except httpx.ConnectError:
                        if started or attempt >= self.retries:
                            raise
                        time.sleep(min(remaining, 0.25 * 2**attempt))
        except httpx.TimeoutException:
            raise ModelError("model_timeout") from None
        except httpx.HTTPStatusError as exc:
            raise ModelError(f"model_http_{exc.response.status_code}") from None
        except httpx.ConnectError:
            raise ModelError(
                "model_connect" if getattr(self, "durable", False) else "model_network"
            ) from None
        except httpx.RequestError:
            raise ModelError("model_network") from None
        except (
            KeyError,
            IndexError,
            AttributeError,
            TypeError,
            ValueError,
            ValidationError,
            RecursionError,
        ):
            raise ModelError("invalid_reply") from None
        raise ModelError("model_network")

    def generate(self, prompt: str) -> str:
        reply = self.complete([{"role": "user", "content": prompt}], [])
        if reply.tool_calls or not reply.content:
            raise ModelError("unexpected_call")
        return reply.content
