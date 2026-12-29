"""Provider boundary for chat, vision, speech, embeddings and reranking."""

from typing import Protocol

import httpx

from .core.config import cfg


class Provider(Protocol):
    def request(self, kind: str, **kwargs) -> dict: ...


class OpenAICompatible:
    def __init__(self, client: httpx.Client):
        self.client = client

    def request(self, kind, **kwargs):
        key = cfg(kind + "_KEY")
        response = self.client.post(
            cfg(kind + "_URL"),
            headers={"Authorization": "Bearer " + key} if key else {},
            **kwargs,
        )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Invalid provider response")
        return result


providers: dict[str, Provider] = {}


def register(kind: str, provider: Provider):
    providers[kind] = provider
