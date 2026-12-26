from dataclasses import replace
import unittest
import json
from unittest.mock import patch

from clarify_account import AccountError, merge_snippets
from dictionary_snippets import DictionaryEntry, Snippet
import tests.support.account as fixture


class AccountSnippetTests(unittest.TestCase):
    setUp = fixture.AccountFixture.setUp
    response = fixture.AccountFixture.response
    signed_in = fixture.AccountFixture.signed_in

    def test_account_cache_is_separate_from_guest_and_other_accounts(self):
        first = self.signed_in()
        self.service.reload()
        self.assertEqual(self.service.state.snippets, ())
        self.service.replace(
            replace(self.service.state, snippets=(Snippet("cloud", "account text"),))
        )
        self.assertEqual(self.local.load().snippets, (Snippet("sig", "signature"),))
        self.signed_in()
        self.service.reload()
        self.assertEqual(self.service.state.snippets, ())
        self.signed_in(first)
        self.service.reload()
        self.assertEqual(self.service.expand("cloud"), "account text")

    def test_sync_uploads_local_edits_and_downloads_remote_without_changing_guest(self):
        self.signed_in()
        self.service.reload()
        self.service.replace(
            replace(self.service.state, snippets=(Snippet("ours", "Ours"),))
        )
        remote = Snippet("theirs", "Theirs").to_mapping()
        merged = [remote, Snippet("ours", "Ours").to_mapping()]
        self.request.side_effect = [
            self.response({"revision": 3, "entries": [remote]}),
            self.response({"revision": 4, "entries": merged}),
        ]
        self.account.sync_snippets(self.service)
        self.assertEqual(
            [item.trigger for item in self.service.state.snippets], ["theirs", "ours"]
        )
        self.assertEqual(
            json.loads(self.request.call_args.kwargs["data"]),
            {"revision": 3, "entries": merged},
        )
        self.assertEqual(self.local.load().snippets[0].replacement, "signature")

    def test_conflict_does_not_overwrite_cache_or_server(self):
        before = Snippet("sig", "before").to_mapping()
        ours = Snippet("sig", "ours").to_mapping()
        theirs = Snippet("sig", "theirs").to_mapping()
        with self.assertRaises(AccountError):
            merge_snippets([before], [ours], [theirs])
        self.assertEqual(
            merge_snippets([before], [ours], [theirs], prefer="remote"), [theirs]
        )
        self.assertEqual(merge_snippets([before], [], [before]), [])

    def test_edits_during_sync_are_preserved(self):
        self.signed_in()
        self.service.reload()

        def respond(*args, **kwargs):
            self.service.replace(
                replace(self.service.state, snippets=(Snippet("new", "local edit"),))
            )
            return self.response({"revision": 0, "entries": []})

        self.request.side_effect = respond
        with self.assertRaises(AccountError):
            self.account.sync_snippets(self.service)
        self.assertEqual(self.service.state.snippets[0].replacement, "local edit")

    def test_retry_after_edit_keeps_other_device_additions_and_local_deletions(self):
        for section, sync, item in (
            ("dictionary", self.account.sync_dictionary, DictionaryEntry),
            ("snippets", self.account.sync_snippets, lambda key: Snippet(key, key)),
        ):
            with self.subTest(section=section):
                self.request.side_effect = None
                self.signed_in()
                self.service.reload()

                def edit(*keys):
                    values = tuple(item(key) for key in keys)
                    self.service.replace(
                        replace(self.service.state, **{section: values})
                    )

                edit("first")
                remote = [item("other").to_mapping()]
                writes = []

                def respond(method, url, **kwargs):
                    if method == "PUT":
                        body = (
                            kwargs["json"]
                            if "json" in kwargs
                            else json.loads(kwargs["data"])
                        )
                        self.assertEqual(body["revision"], len(writes))
                        writes.append(body["entries"])
                        remote[:] = body["entries"]
                        if len(writes) == 1:
                            edit("second")
                    return self.response(
                        {"revision": len(writes), "entries": list(remote)}
                    )

                self.request.side_effect = respond
                with self.assertRaises(AccountError):
                    sync(self.service)
                self.service.reload()
                sync(self.service)
                self.service.reload()
                self.assertCountEqual(
                    getattr(self.service.state, section),
                    [item("other"), item("second")],
                )
                self.assertCountEqual(
                    remote, [item(key).to_mapping() for key in ("other", "second")]
                )

    def test_incomplete_account_cache_cannot_publish_deletions(self):
        self.signed_in()
        self.service.reload()
        for sync, path, item in (
            (
                self.account.sync_dictionary,
                self.service.repository.path,
                DictionaryEntry("Local"),
            ),
            (
                self.account.sync_snippets,
                self.account.snippet_path(),
                Snippet("remote", "text"),
            ),
        ):
            self.request.return_value = self.response(
                {"revision": 1, "entries": [item.to_mapping()]}
            )
            sync(self.service)
            original = path.read_bytes()
            future = json.dumps(
                {**json.loads(original), "schema_version": 999}
            ).encode()
            for data in (b"{", b"{}", future, None):
                with self.subTest(cache=path.name, data=data):
                    if data is None:
                        path.unlink()
                    else:
                        path.write_bytes(data)
                    self.service.reload()
                    self.request.reset_mock()
                    try:
                        with self.assertRaises(AccountError):
                            sync(self.service)
                        self.request.assert_not_called()
                        with self.assertRaises(AccountError):
                            self.service.replace(
                                replace(
                                    self.service.state,
                                    dictionary=(DictionaryEntry("new"),),
                                    snippets=(Snippet("new", "text"),),
                                )
                            )
                        self.assertEqual(
                            path.read_bytes() if path.exists() else None, data
                        )
                    finally:
                        path.write_bytes(original)
                        self.service.reload()

    def test_invalid_server_library_preserves_local_edits(self):
        self.signed_in()
        self.service.reload()
        self.service.replace(
            replace(self.service.state, snippets=(Snippet("local", "Saved"),))
        )
        for remote in (
            {"revision": True, "entries": []},
            {"revision": -1, "entries": []},
            {
                "revision": 0,
                "entries": [{"trigger": "bad", "replacement": "x", "enabled": "yes"}],
            },
        ):
            self.request.return_value = self.response(remote)
            with self.assertRaises(AccountError):
                self.account.sync_snippets(self.service)
            self.assertEqual(self.service.state.snippets, (Snippet("local", "Saved"),))

    def test_same_user_on_another_endpoint_gets_a_separate_snippet_cache(self):
        identity = self.signed_in()
        self.service.reload()
        self.service.replace(
            replace(self.service.state, snippets=(Snippet("cloud", "first server"),))
        )
        self.request.return_value = self.response({}, 204)
        self.account.logout()
        self.account.configure("https://second.example")
        self.signed_in(identity)
        self.service.reload()
        self.assertEqual(self.service.state.snippets, ())
        self.assertEqual(self.local.load().snippets, (Snippet("sig", "signature"),))

    def test_revoked_session_during_sync_does_not_publish_into_guest_cache(self):
        self.signed_in()
        self.service.reload()
        self.service.replace(
            replace(self.service.state, snippets=(Snippet("local", "pending"),))
        )
        self.request.return_value = self.response({}, 403)
        with self.assertRaises(AccountError):
            self.account.sync_snippets(self.service)
        self.assertFalse(self.account.signed_in)
        self.assertEqual(self.local.load().snippets, (Snippet("sig", "signature"),))
        self.service.reload()
        self.assertEqual(self.service.state.snippets, (Snippet("sig", "signature"),))

    def test_account_transport_limit_preserves_previous_cache_and_guest_can_still_save(
        self,
    ):
        from dictionary_snippets import DictionarySnippetsError

        self.signed_in()
        self.service.reload()
        before = self.service.state
        oversized = tuple(Snippet(f"phrase {index}", "é" * 4096) for index in range(33))
        with self.assertRaises(DictionarySnippetsError):
            self.service.replace(replace(before, snippets=oversized))
        self.assertEqual(self.service.state, before)
        self.assertEqual(self.local.load().snippets, (Snippet("sig", "signature"),))
        self.local.save(replace(self.local.load(), snippets=oversized))
        self.assertEqual(len(self.local.load().snippets), 33)

    def test_snippet_sync_sends_utf8_json_without_ascii_expansion(self):
        self.signed_in()
        self.service.reload()
        entries = [Snippet("minha assinatura", "É" * 4096).to_mapping()]
        self.service.replace(
            replace(self.service.state, snippets=(Snippet.from_mapping(entries[0]),))
        )
        self.request.side_effect = [
            self.response({"revision": 0, "entries": []}),
            self.response({"revision": 1, "entries": entries}),
        ]
        self.account.sync_snippets(self.service)
        self.assertIn("É".encode("utf-8"), self.request.call_args.kwargs["data"])
        self.assertEqual(
            self.request.call_args.kwargs["headers"]["Content-Type"], "application/json"
        )

    def test_failed_snippet_write_rolls_back_simultaneous_dictionary_change(self):
        from dictionary_snippets import (
            DictionaryEntry,
            LocalDictionarySnippetsRepository,
        )

        self.signed_in()
        self.service.reload()
        before = self.service.state
        original_save = LocalDictionarySnippetsRepository.save

        def persist(repository, state):
            if repository.path.name == "snippets.json":
                raise OSError("isolated storage failure")
            return original_save(repository, state)

        with patch.object(LocalDictionarySnippetsRepository, "save", persist):
            with self.assertRaises(OSError):
                self.service.replace(
                    replace(
                        before,
                        dictionary=(DictionaryEntry("new"),),
                        snippets=(Snippet("sig", "saved"),),
                    )
                )
        self.assertEqual(self.service.state, before)
        self.assertEqual(self.service.repository.load(), before)
        self.assertEqual(self.local.load().snippets, (Snippet("sig", "signature"),))

    def test_snippet_only_save_does_not_rewrite_account_dictionary(self):
        from dictionary_snippets import LocalDictionarySnippetsRepository

        self.signed_in()
        self.service.reload()
        before = self.service.state
        writes = []
        original_save = LocalDictionarySnippetsRepository.save

        def persist(repository, state):
            writes.append(repository.path.name)
            return original_save(repository, state)

        with patch.object(LocalDictionarySnippetsRepository, "save", persist):
            self.service.replace(replace(before, snippets=(Snippet("sig", "saved"),)))
        self.assertEqual(writes, ["snippets.json"])

    def test_library_operations_acquire_owner_guard_before_service_lock(self):
        import threading

        for operation in ("replace", "reload", "import"):
            with self.subTest(operation=operation):
                self.signed_in()
                self.service.reload()
                target = replace(
                    self.service.state, snippets=(Snippet("new", "Account text"),)
                )
                attempted = threading.Event()
                errors = []
                original_transaction = self.service.repository.transaction

                def guarded(**kwargs):
                    if threading.current_thread() is worker:
                        attempted.set()
                    return original_transaction(**kwargs)

                def change():
                    try:
                        if operation == "replace":
                            self.service.replace(target)
                        elif operation == "reload":
                            self.service.reload()
                        else:
                            self.service.import_json(target.to_mapping())
                    except Exception as error:
                        errors.append(error)

                worker = threading.Thread(target=change)
                try:
                    with patch.object(
                        self.service.repository, "transaction", side_effect=guarded
                    ):
                        with self.account._lock:
                            worker.start()
                            self.assertTrue(attempted.wait(3))
                            acquired = self.service._lock.acquire(timeout=0.5)
                            try:
                                self.assertTrue(
                                    acquired,
                                    "Owner wait must not hold the service lock",
                                )
                            finally:
                                if acquired:
                                    self.service._lock.release()
                            self.service.reload()
                finally:
                    worker.join(3)
                self.assertFalse(worker.is_alive())
                self.assertEqual(errors, [])
