import os
import tempfile
import unittest
from pathlib import Path

from secret_store import (
    DpapiSecretStore,
    SecretStoreUnavailableError,
    create_secret_store,
)


class SecretStoreContractTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "requires the real Windows DPAPI")
    def test_real_windows_dpapi_round_trip_all_providers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "secrets.dpapi.json"
            first = DpapiSecretStore(path)
            expected = {
                provider: f"non-production-{provider}-credential"
                for provider in (
                    "gemini",
                    "openai",
                    "groq",
                    "chatgpt",
                    "clarify_computer",
                )
            }
            for provider, value in expected.items():
                first.set(provider, value)

            second = DpapiSecretStore(path)
            self.assertEqual(
                {provider: second.get(provider) for provider in expected},
                expected,
            )
            for provider in expected:
                second.delete(provider)

            self.assertFalse(path.exists())

    @unittest.skipUnless(os.name == "nt", "requires the real Windows DPAPI")
    def test_config_uses_dpapi_across_restart_and_verified_deletion(self):
        from dataclasses import replace
        from provider_registry import PROVIDER_REGISTRY, configured_connection
        from repositories import LocalConfigRepository, PROVIDER_SECRET_KEYS

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"

            def reopen():
                return LocalConfigRepository(
                    path,
                    defaults={},
                    environment={},
                    secret_store=create_secret_store(directory),
                )

            def credentials(config, values):
                return replace(
                    config,
                    **{
                        name: replace(getattr(config, name), api_key=value)
                        for name, value in values.items()
                    },
                )

            values = {name: f"fixture-{name}" for name in PROVIDER_SECRET_KEYS}
            first = reopen()
            first.apply(credentials(first.load(), values))
            restarted = reopen()
            loaded = restarted.load()
            for name, value in values.items():
                connection = configured_connection(
                    loaded, name, registry=PROVIDER_REGISTRY
                )
                self.assertEqual(connection.api_key, value)

            def assert_no_plaintext():
                text = path.read_text(encoding="utf-8")
                for name, value in values.items():
                    self.assertNotIn(value, text)
                    self.assertNotIn(PROVIDER_SECRET_KEYS[name], text)

            assert_no_plaintext()
            restarted.apply(credentials(loaded, dict.fromkeys(values, "")))
            assert_no_plaintext()
            cleared = reopen().load()
            for name in values:
                self.assertFalse(getattr(cleared, name).api_key)

    def test_windows_factory_is_lazy_when_dpapi_is_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            store = create_secret_store(directory, system="Windows")

            self.assertIsInstance(store, DpapiSecretStore)
            self.assertIsNone(store.get("openai"))
            if os.name == "nt":
                store.set("openai", "test-openai-credential")
                self.assertEqual(store.get("openai"), "test-openai-credential")
            else:
                with self.assertRaises(SecretStoreUnavailableError):
                    store.set("openai", "test-openai-credential")


if __name__ == "__main__":
    unittest.main()
