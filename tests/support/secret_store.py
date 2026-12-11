"""In-memory credential store for isolated tests. Defines no test cases."""

from __future__ import annotations

from typing import Mapping

from secret_store import SecretStore, _provider


class MemorySecretStore(SecretStore):
    """In-memory implementation for isolated repository and UI tests."""

    def __init__(self, values: Mapping[str, str] | None = None) -> None:
        self.values = {
            _provider(name): str(value) for name, value in (values or {}).items()
        }

    def get(self, provider: str) -> str | None:
        return self.values.get(_provider(provider))

    def set(self, provider: str, secret: str) -> None:
        name = _provider(provider)
        value = str(secret)
        if not value:
            raise ValueError("A non-empty credential is required")
        self.values[name] = value

    def delete(self, provider: str) -> None:
        self.values.pop(_provider(provider), None)
