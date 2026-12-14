"""Meeting assistant contracts with fake routes, fake streams and temporary data."""

from contextlib import closing
from dataclasses import replace
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from clarify.desktop.meeting_assistant import (
    AssistantRoute,
    build_prompt,
    configured_assistant,
)
from clarify.desktop.meeting_source_labels import LOCAL_MICROPHONE
from clarify.desktop.meeting_store import SCHEMA_VERSION, MeetingStore
from clarify.desktop.meetings import Capture, Meetings
from provider_adapters import OpenAICompatibleAdapter
from provider_http import (
    CancellationToken,
    NetworkError,
    ProviderCancelledError,
)
from provider_registry import build_provider_registry
from provider_types import (
    ProviderCapability,
    ProviderConnection,
    ProviderMetadata,
    RewriteRequest,
    RewriteResult,
)
from repositories import AppConfig
from tests.support.chatgpt_provider import Http, Response, Session, completed
from workflow_config import WorkflowRoute, WorkflowScope


class Stream:
    """A provider that sends the pieces the test releases."""

    def __init__(self):
        self.pieces = []
        self.release = threading.Semaphore(0)
        self.finished = threading.Event()
        self.requests = []
        self.cancelled = []

    def __call__(self, request, on_delta, cancel):
        self.requests.append(request)
        text = ""
        for piece in self.pieces:
            while not self.release.acquire(timeout=0.01):
                if cancel.cancelled:
                    self.cancelled.append(request)
                    raise ProviderCancelledError(provider="fake")
            on_delta(piece)
            text += piece
        self.finished.set()
        return RewriteResult(text, "fake", request.model)


def route(generate, *, local=False, key="openai|api.openai.com"):
    return AssistantRoute(
        "openai", "fake-model", key, local, "OpenAI", 128_000, generate
    )


class MeetingAssistantTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "meetings.sqlite3"
        self.route = None
        self.usage = []
        self.controller = Meetings(
            self.path,
            backend=lambda: None,
            language=lambda: "en",
            allowed=lambda: True,
            summary_provider=lambda: None,
            copy=lambda _: None,
            installer=SimpleNamespace(platform_supported=lambda: False),
            loopback=False,
            assistant_route=lambda: self.route,
            record_assistant_usage=lambda *args: self.usage.append(args),
        )
        self.addCleanup(self.controller.shutdown)
        self.meeting = self.controller.create()["id"]

    def call(self, method, *args):
        reply = self.controller.dispatch(
            {"id": 1, "method": method, "args": list(args)}
        )
        if "error" in reply:
            raise AssertionError(reply["error"])
        return reply["result"]

    def error(self, method, *args):
        return self.controller.dispatch(
            {"id": 1, "method": method, "args": list(args)}
        )["error"]

    def job(self):
        return self.controller.state()["assistant"]["job"]

    def wait_for(self, condition):
        deadline = time.monotonic() + 2
        while not condition():
            if time.monotonic() >= deadline:
                self.fail("Expected assistant state did not arrive")
            time.sleep(0.005)

    def test_streamed_answer_is_saved_and_counted_once(self):
        stream = Stream()
        stream.pieces = ["The launch ", "moved to Friday."]
        self.route = route(stream, local=True)
        self.call("save", self.meeting, {"notes": "Launch plan"})
        request = self.call("assistantAsk", self.meeting, "When is the launch?")[
            "requestId"
        ]
        stream.release.release()
        self.wait_for(lambda: self.job()["text"] == "The launch ")
        self.assertEqual(self.job()["status"], "streaming")
        stream.release.release()
        self.wait_for(lambda: self.job()["status"] == "done")
        self.assertEqual(self.job()["requestId"], request)
        self.assertEqual(self.job()["text"], "The launch moved to Friday.")
        history = self.call("assistantHistory", self.meeting)
        self.assertEqual(
            [(item["role"], item["text"], item["status"]) for item in history],
            [
                ("user", "When is the launch?", "done"),
                ("assistant", "The launch moved to Friday.", "done"),
            ],
        )
        self.assertEqual(len(self.usage), 1)
        self.assertIn("Launch plan", stream.requests[0].source_message)
        # A late Stop for a finished answer changes nothing.
        self.call("assistantStop", request)
        self.assertEqual(len(self.usage), 1)
        self.assertEqual(len(self.call("assistantHistory", self.meeting)), 2)

    def test_a_new_question_stops_the_old_answer_and_rejects_its_late_text(self):
        stream = Stream()
        stream.pieces = ["First part", " never shown"]
        self.route = route(stream, local=True)
        first = self.call("assistantAsk", self.meeting, "One?")["requestId"]
        stream.release.release()
        self.wait_for(lambda: self.job()["text"] == "First part")
        second = Stream()
        second.pieces = ["Two."]
        self.route = route(second, local=True)
        self.call("assistantAsk", self.meeting, "Two?")
        self.wait_for(lambda: stream.cancelled)
        second.release.release()
        self.wait_for(lambda: self.job()["status"] == "done")
        self.assertNotEqual(self.job()["requestId"], first)
        self.assertEqual(self.job()["text"], "Two.")
        history = self.call("assistantHistory", self.meeting)
        self.assertEqual(
            [(item["role"], item["text"], item["status"]) for item in history],
            [
                ("user", "One?", "done"),
                ("assistant", "First part", "stopped"),
                ("user", "Two?", "done"),
                ("assistant", "Two.", "done"),
            ],
        )
        self.assertEqual(len(self.usage), 2)

    def test_cloud_route_needs_consent_for_the_route_on_screen(self):
        stream = Stream()
        self.route = route(stream)
        self.assertFalse(self.controller.state()["assistant"]["route"]["consented"])
        self.assertEqual(
            self.error("assistantAsk", self.meeting, "Hi?"), "assistant_consent"
        )
        self.assertEqual(
            self.error("assistantConsent", "groq|api.groq.com"),
            "assistant_route_changed",
        )
        self.assertEqual(self.call("assistantHistory", self.meeting), [])
        self.call("assistantConsent", "openai|api.openai.com")
        self.assertTrue(self.controller.state()["assistant"]["route"]["consented"])
        stream.pieces = ["Hello."]
        stream.release.release()
        self.call("assistantAsk", self.meeting, "Hi?")
        self.wait_for(lambda: self.job()["status"] == "done")

    def test_saved_prompt_shows_its_name_and_a_shortcut_asks_only_while_recording(self):
        from meeting_prompts import DEFAULT_PROMPTS

        stream = Stream()
        stream.pieces = ["Say that Friday works."]
        self.route = route(stream, local=True)
        self.controller.assistant.prompts = lambda: (DEFAULT_PROMPTS, "pt")
        state = self.controller.state()["assistant"]
        self.assertEqual(
            state["prompts"][3], {"id": "next", "label": "O que devo dizer agora?"}
        )
        # No meeting records: the shortcut does nothing and asks nothing.
        self.assertFalse(self.controller.assistant.shortcut("next"))
        self.assertEqual(stream.requests, [])
        with self.controller.lock:
            self.controller.active = {
                "id": self.meeting,
                "status": "recording",
                "duration": 60,
            }
        try:
            self.assertTrue(self.controller.assistant.shortcut("next"))
        finally:
            with self.controller.lock:
                self.controller.active = None
        self.assertEqual(self.job()["origin"], "shortcut")
        self.assertEqual(self.job()["question"], "O que devo dizer agora?")
        stream.release.release()
        self.wait_for(lambda: self.job()["status"] == "done")
        self.assertIn("1 to 3 sentences", stream.requests[0].source_message)
        self.assertEqual(
            self.call("assistantHistory", self.meeting)[0]["text"],
            "O que devo dizer agora?",
        )
        # A click on a quick prompt is typed, not a shortcut.
        stream2 = Stream()
        stream2.pieces = ["Ok."]
        self.route = route(stream2, local=True)
        self.call("assistantPrompt", self.meeting, "summary")
        self.assertEqual(self.job()["origin"], "typed")
        self.assertEqual(
            self.error("assistantPrompt", self.meeting, "gone"),
            "meeting_prompt_missing",
        )

    def screen_shortcut(self, capture):
        from meeting_prompts import parse_prompts

        prompts = parse_prompts(
            [
                {
                    "id": "next",
                    "text": "Answer the question",
                    "shortcut": "Ctrl+Shift+N",
                    "includeScreen": True,
                }
            ]
        )
        assistant = self.controller.assistant
        assistant.prompts = lambda: (prompts, "en")
        assistant.capture_screen = capture
        self.controller.active = {
            "id": self.meeting,
            "status": "paused",
            "duration": 60,
        }
        self.addCleanup(setattr, self.controller, "active", None)
        return assistant

    def test_screen_requires_its_own_consent_and_never_enters_history(self):
        stream = Stream()
        self.route = route(stream)
        images = [b"private frame"]
        assistant = self.screen_shortcut(lambda cancel: images.pop())
        self.call("assistantConsent", self.route.key)
        assistant.shortcut("next")
        self.assertEqual(assistant.notice["code"], "assistant_screen_consent")
        self.assertEqual(images, [b"private frame"])
        self.assertEqual(stream.requests, [])
        self.call("assistantConsent", "screen|" + self.route.key)
        self.assertIsNone(assistant.notice)
        self.assertEqual(images, [b"private frame"])
        self.call("save", self.meeting, {"notes": "Agenda"})
        assistant.shortcut("next")
        self.wait_for(lambda: self.job()["status"] == "done")
        self.assertEqual(stream.requests[0].image_jpeg, b"private frame")
        self.assertIn("Agenda", stream.requests[0].source_message)
        self.assertNotIn("private frame", repr(stream.requests[0]))
        self.assertNotIn("private frame", str(self.usage))
        self.assertNotIn(
            "private frame", str(self.call("assistantHistory", self.meeting))
        )
        self.call("assistantPrompt", self.meeting, "next")
        self.wait_for(lambda: self.job()["status"] == "done")
        self.assertIsNone(stream.requests[1].image_jpeg)

    def test_screen_goes_only_to_the_final_answer_and_never_to_a_changed_route(self):
        stream = Stream()
        self.route = replace(route(stream, local=True), context_tokens=7500)
        self.long_meeting()
        assistant = self.screen_shortcut(lambda cancel: b"frame")
        assistant.shortcut("next")
        self.wait_for(lambda: self.job()["status"] == "done")
        self.assertGreater(len(stream.requests), 1)
        self.assertTrue(all(r.image_jpeg is None for r in stream.requests[:-1]))
        self.assertEqual(stream.requests[-1].image_jpeg, b"frame")
        self.assertIn("Line 399", stream.requests[-1].source_message)

        def changed(cancel):
            self.route = route(stream)
            return b"stale"

        assistant.capture_screen = changed
        count = len(stream.requests)
        assistant.shortcut("next")
        self.wait_for(lambda: self.job()["status"] != "streaming")
        self.assertEqual(self.job()["error"], "assistant_route_changed")
        self.assertEqual(len(stream.requests), count)

    def test_failed_or_superseded_capture_never_sends_a_request(self):
        stream = Stream()
        self.route = route(stream, local=True)
        assistant = self.screen_shortcut(lambda cancel: None)
        assistant.shortcut("next")
        self.wait_for(lambda: self.job()["status"] != "streaming")
        self.assertEqual(self.job()["error"], "assistant_screen_failed")
        self.assertEqual(self.usage, [])
        started, released = threading.Event(), threading.Event()

        def capture(cancel):
            started.set()
            cancel.wait(2)
            released.set()
            return b"late frame"

        assistant.capture_screen = capture
        assistant.shortcut("next")
        self.assertTrue(started.wait(1))
        self.call("assistantAsk", self.meeting, "New question")
        self.assertTrue(released.wait(1))
        self.wait_for(lambda: self.job()["status"] == "done")
        self.assertEqual([r.text for r in stream.requests], ["New question"])
        self.assertEqual(len(self.usage), 1)

    def test_a_shortcut_that_cannot_ask_leaves_a_notice_for_the_pill(self):
        from meeting_prompts import DEFAULT_PROMPTS

        self.route = route(Stream())
        self.controller.assistant.prompts = lambda: (DEFAULT_PROMPTS, "en")
        with self.controller.lock:
            self.controller.active = {
                "id": self.meeting,
                "status": "paused",
                "duration": 60,
            }
        try:
            self.assertTrue(self.controller.assistant.shortcut("next"))
        finally:
            with self.controller.lock:
                self.controller.active = None
        notice = self.controller.state()["assistant"]["notice"]
        self.assertEqual(
            notice,
            {
                "meetingId": self.meeting,
                "promptId": "next",
                "code": "assistant_consent",
            },
        )
        self.call("assistantDismiss")
        self.assertIsNone(self.controller.state()["assistant"]["notice"])

    def test_a_long_saved_prompt_and_long_instructions_reach_the_model_whole(self):
        from meeting_prompts import parse_prompts

        stream = Stream()
        stream.pieces = ["Answer."]
        stream.release.release()
        self.route = replace(route(stream, local=True), prompt="i" * 40_000 + " end")
        text = "p" * 30_000 + " end"
        prompts = parse_prompts([{"id": "c1", "name": "Long", "text": text}])
        self.controller.assistant.prompts = lambda: (prompts, "en")
        self.call("save", self.meeting, {"notes": "n" * 200_000 + " end"})
        self.call("assistantPrompt", self.meeting, "c1")
        self.wait_for(lambda: self.job()["status"] == "done")
        sent = stream.requests[0]
        self.assertTrue(sent.instruction.endswith("i end"))
        self.assertTrue(sent.source_message.endswith(text))
        self.assertIn("n end\n</notes>", sent.source_message)

    def test_a_question_that_cannot_fit_keeps_the_current_answer(self):
        stream = Stream()
        stream.pieces = ["Answer."]
        self.route = replace(route(stream, local=True), context_tokens=4000)
        self.call("assistantAsk", self.meeting, "Short?")
        self.assertEqual(
            self.error("assistantAsk", self.meeting, "q" * 5000),
            "assistant_context_limit",
        )
        self.assertEqual(self.job()["status"], "streaming")
        self.assertEqual(len(self.call("assistantHistory", self.meeting)), 1)
        stream.release.release()
        self.wait_for(lambda: self.job()["status"] == "done")

    def long_meeting(self, lines=400):
        with self.controller.lock:
            for index in range(lines):
                self.controller.store.checkpoint(
                    self.meeting,
                    index * 10,
                    index * 10 + 9,
                    f"Line {index}: the team discussed item number {index} in some detail.",
                )

    def test_a_long_meeting_sends_stored_summaries_and_the_newest_part(self):
        from clarify.desktop.meeting_assistant import DIGEST_INSTRUCTION

        requests = []
        release = threading.Event()

        def generate(request, on_delta, cancel):
            requests.append(request)
            if request.instruction == DIGEST_INSTRUCTION:
                if len(requests) == 2:
                    release.wait(2)
                return RewriteResult(f"Summary {len(requests)}.", "fake", "m")
            on_delta("Answer.")
            return RewriteResult("Answer.", "fake", "m")

        self.long_meeting()
        self.route = replace(route(generate, local=True), context_tokens=6000)
        self.call("assistantAsk", self.meeting, "What happened?")
        # Summaries come first, and the card can show how far they are.
        self.wait_for(lambda: len(requests) == 2)
        self.assertEqual(self.job()["phase"], "summarizing")
        self.assertEqual(self.job()["progress"][0], 2)
        release.set()
        self.wait_for(lambda: self.job()["status"] == "done")
        digests = [r for r in requests if r.instruction == DIGEST_INSTRUCTION]
        answer = requests[-1].source_message
        self.assertGreater(len(digests), 3)
        self.assertIn("(Earlier parts, summarized:)", answer)
        self.assertIn("Summary 1.", answer)
        self.assertIn("Line 399: the team discussed item number 399", answer)
        self.assertNotIn("Line 0: the team", answer)
        self.assertEqual(len(self.usage), len(digests) + 1)
        # A second question reuses every stored summary.
        requests.clear()
        self.call("assistantAsk", self.meeting, "And then?")
        self.wait_for(lambda: self.job()["status"] == "done" and requests)
        self.assertEqual(
            [r.instruction == DIGEST_INSTRUCTION for r in requests], [False]
        )

    def test_stop_while_summarizing_keeps_the_finished_summaries(self):
        from clarify.desktop.meeting_assistant import DIGEST_INSTRUCTION

        requests = []
        block = threading.Event()

        def generate(request, on_delta, cancel):
            requests.append(request)
            if len(requests) == 3:
                while not cancel.cancelled:
                    time.sleep(0.01)
                raise ProviderCancelledError(provider="fake")
            return RewriteResult(f"Summary {len(requests)}.", "fake", "m")

        self.long_meeting()
        self.route = replace(route(generate, local=True), context_tokens=6000)
        request_id = self.call("assistantAsk", self.meeting, "What happened?")[
            "requestId"
        ]
        self.wait_for(lambda: len(requests) == 3)
        self.call("assistantStop", request_id)
        self.assertEqual(self.job()["status"], "stopped")
        with closing(sqlite3.connect(self.path)) as db:
            saved = db.execute(
                "SELECT count(*) FROM meeting_assistant_digests"
            ).fetchone()[0]
        self.assertEqual(saved, 2)
        self.assertTrue(all(r.instruction == DIGEST_INSTRUCTION for r in requests))
        block.set()

    def test_failed_route_reports_an_error_and_uses_no_other_route(self):
        calls = []

        def failing(request, _on_delta, _cancel):
            calls.append(request)
            raise NetworkError(provider="openai", operation="text_generation")

        self.route = route(failing, local=True)
        self.call("assistantAsk", self.meeting, "Anything?")
        self.wait_for(lambda: self.job()["status"] == "error")
        self.assertEqual(self.job()["error"], "assistant_network")
        self.assertEqual(len(calls), 1)
        self.route = None
        self.assertEqual(
            self.error("assistantAsk", self.meeting, "Again?"), "assistant_setup"
        )

    def test_question_includes_the_block_still_being_transcribed(self):
        stream = Stream()
        stream.pieces = ["Ok."]
        self.route = route(stream, local=True)
        with self.controller.lock:
            self.controller.store.checkpoint(self.meeting, 0, 30, "We ship on Friday.")
            self.controller.capture = Capture(self.meeting, "en", 30.0, "draft")
            self.controller.active = {
                "id": self.meeting,
                "status": "recording",
                "duration": 95,
            }
            self.controller.partial_turns = [
                {
                    "start": 31.0,
                    "end": 34.0,
                    "text": "I can own it.",
                    "speaker": LOCAL_MICROPHONE,
                }
            ]
        try:
            self.call("assistantAsk", self.meeting, "What did I say?")
        finally:
            with self.controller.lock:
                self.controller.capture = self.controller.active = None
                self.controller.partial_turns = []
        stream.release.release()
        self.wait_for(lambda: self.job()["status"] == "done")
        message = stream.requests[0].source_message
        self.assertIn("[00:00] We ship on Friday.", message)
        self.assertIn("[00:31] You (in progress): I can own it.", message)
        self.assertIn("recording, 1 min recorded so far", message)
        self.assertLess(message.index("<transcript>"), message.index("Question:"))

    def test_deleting_the_meeting_stops_the_answer_and_removes_the_chat(self):
        stream = Stream()
        stream.pieces = ["Never."]
        self.route = route(stream, local=True)
        self.call("assistantAsk", self.meeting, "Delete?")
        self.call("delete", self.meeting)
        # The worker may stop before it calls the provider. Either way no
        # request stays open after the worker ends.
        for worker in threading.enumerate():
            if worker.name == "MeetingAssistant":
                worker.join(2)
        self.assertEqual(stream.requests, stream.cancelled)
        self.assertIsNone(self.job())
        # A request that reached the provider is counted once, never twice.
        self.assertEqual(len(self.usage), len(stream.requests))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM meeting_assistant_messages"
                ).fetchone()[0],
                0,
            )

    def test_chat_does_not_change_the_synchronized_meeting(self):
        stream = Stream()
        stream.pieces = ["Fine."]
        self.route = route(stream, local=True)

        def version():
            with closing(sqlite3.connect(self.path)) as db:
                return db.execute(
                    "SELECT content_version, updated_at FROM meetings WHERE id = ?",
                    (self.meeting,),
                ).fetchone()

        before = version()
        self.call("assistantAsk", self.meeting, "Sync?")
        stream.release.release()
        self.wait_for(lambda: self.job()["status"] == "done")
        self.call("assistantSetMe", self.meeting, 2)
        self.assertEqual(version(), before)
        self.assertEqual(self.call("get", self.meeting)["assistantMe"], 2)
        self.call("assistantSetMe", self.meeting, 0)
        self.assertIsNone(self.call("get", self.meeting)["assistantMe"])

    def test_newer_schema_opens_read_only(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        store = MeetingStore(self.path)
        self.assertTrue(store.read_only)
        self.assertIsNotNone(store.get(self.meeting))
        with self.assertRaises(sqlite3.OperationalError):
            store.save(self.meeting, {"title": "Changed"})


class ScreenFilterTests(unittest.TestCase):
    def test_only_other_apps_reach_the_mac_compositor(self):
        from clarify.desktop.meeting_screen import _other_apps

        def app(pid, bundle=""):
            return SimpleNamespace(
                processID=lambda: pid, bundleIdentifier=lambda: bundle
            )

        slide = app(5, "example.slides")
        apps = [
            app(1),
            app(2, "com.github.Electron"),
            app(3, "com.clarify.desktop"),
            app(4, "com.clarify.desktop.presentation.helper"),
            slide,
        ]
        self.assertEqual(_other_apps(apps, {1, 2}), [slide])


class PromptTests(unittest.TestCase):
    def test_interview_question_can_use_knowledge_outside_the_transcript(self):
        instruction, message = build_prompt(
            route(None),
            {
                "speakers": {},
                "segments": [
                    {"start": 122, "text": "What do HTTP status code ranges mean?"}
                ],
            },
            [],
            "recording",
            [],
            "Answer the last question from your own knowledge.",
            None,
        )
        self.assertIn("Use your general knowledge", instruction)
        self.assertIn("cite the lines that support it", instruction)
        self.assertIn("[02:02] What do HTTP status code ranges mean?", message)
        self.assertTrue(
            message.endswith(
                "Question: Answer the last question from your own knowledge."
            )
        )

    def test_long_transcript_keeps_the_newest_lines(self):
        meeting = {
            "title": "Planning",
            "notes": "",
            "speakers": {2: "Ana"},
            "source": "mic",
            "segments": [
                {"start": index * 10, "text": f"Line {index}.", "speaker": 2}
                for index in range(4000)
            ],
        }
        small = replace(route(None, local=True), context_tokens=4000)
        _instruction, message = build_prompt(
            small, meeting, [], "completed", [], "Q?", 2
        )
        self.assertIn("Line 3999.", message)
        self.assertNotIn("Line 0.", message)
        self.assertIn("is not included because of the model's context size", message)
        self.assertIn("Ana (the user): Line 3999.", message)
        self.assertLess(len(message), 4000 * 3)

    def test_long_notes_use_free_space_and_leave_half_to_a_long_transcript(self):
        meeting = {
            "notes": "n" * 60_000 + " last note",
            "speakers": {},
            "segments": [{"start": 0, "text": "Opening."}],
        }
        local = replace(route(None, local=True), context_tokens=32_000)

        def message():
            return build_prompt(local, meeting, [], "completed", [], "Q?", None)[1]

        self.assertIn("last note\n</notes>", message())
        meeting["segments"] = [
            {"start": index, "text": f"Line {index}. " + "t" * 80}
            for index in range(2000)
        ]
        answer = message()
        self.assertIn("The rest of the notes is not included", answer)
        self.assertIn("Line 1999.", answer)
        self.assertGreater(answer.count("n"), 35_000)
        self.assertIn("(Earlier parts, summarized:)", answer)
        self.assertLess(len(answer), 32_000 * 3)


class RouteTests(unittest.TestCase):
    def test_chatgpt_meeting_stream_uses_the_configured_speed(self):
        config = AppConfig.from_mapping(
            {
                "workflows": {
                    "meeting_assistant": {
                        "provider_id": "chatgpt",
                        "model_id": "available-model",
                        "enabled": True,
                        "independent": True,
                        "account_id": "synthetic-account",
                        "service_tier": "ultrafast",
                    },
                },
            }
        )
        http = Http(Response([completed("Meeting answer.")]))
        route = configured_assistant(
            config, build_provider_registry(http, chatgpt_session=Session())
        )
        result = route.generate(
            RewriteRequest(
                "Question",
                route.model_id,
                "auto",
                "Answer.",
                "Question",
                image_jpeg=b"abc",
            ),
            lambda _delta: None,
            CancellationToken(),
        )
        self.assertEqual(result.text, "Meeting answer.")
        body = http.calls[0][2]["json"]
        self.assertEqual(body["service_tier"], "ultrafast")
        self.assertEqual(
            body["input"][0]["content"],
            [
                {"type": "input_text", "text": "Question"},
                {"type": "input_image", "image_url": "data:image/jpeg;base64,YWJj"},
            ],
        )

    def test_default_is_the_local_summary_route_and_a_chosen_route_has_no_fallback(
        self,
    ):
        registry = build_provider_registry()
        config = AppConfig()
        self.assertIsNone(configured_assistant(config, registry))
        local = replace(
            config,
            workflows=config.workflows.with_route(
                WorkflowScope.REFINEMENT,
                WorkflowRoute(
                    model_id="llama", custom_endpoint="http://127.0.0.1:11434/v1"
                ),
            ),
        )
        resolved = configured_assistant(local, registry)
        self.assertTrue(resolved.local)
        self.assertEqual(resolved.model_id, "llama")
        # A chosen cloud route stays the route, even when a local one exists.
        chosen = replace(
            local,
            workflows=local.workflows.with_route(
                WorkflowScope.MEETING_ASSISTANT,
                WorkflowRoute(provider_id="groq", model_id="", independent=True),
            ),
        )
        resolved = configured_assistant(chosen, registry)
        self.assertFalse(resolved.local)
        self.assertEqual(resolved.provider_id, "groq")
        self.assertEqual(resolved.key, "groq|api.groq.com")
        # Turned off, the chosen route gives way to the local summary model.
        disabled = replace(
            chosen,
            workflows=chosen.workflows.with_route(
                WorkflowScope.MEETING_ASSISTANT,
                WorkflowRoute(provider_id="groq", enabled=False, independent=True),
            ),
        )
        self.assertTrue(configured_assistant(disabled, registry).local)
        no_local = replace(
            config,
            workflows=config.workflows.with_route(
                WorkflowScope.MEETING_ASSISTANT,
                WorkflowRoute(provider_id="groq", enabled=False, independent=True),
            ),
        )
        self.assertIsNone(configured_assistant(no_local, registry))

    def test_apple_on_device_is_only_a_developer_experiment(self):
        from unittest.mock import patch

        registry = build_provider_registry()
        config = AppConfig()
        apple = replace(
            config,
            workflows=config.workflows.with_route(
                WorkflowScope.MEETING_ASSISTANT,
                WorkflowRoute(
                    provider_id="apple_clarity",
                    model_id="apple-on-device",
                    independent=True,
                ),
            ),
        )
        with patch.dict("os.environ", {"CLARIFY_EXPERIMENTAL_APPLE_ASSISTANT": ""}):
            self.assertIsNone(configured_assistant(apple, registry))
        with patch.dict("os.environ", {"CLARIFY_EXPERIMENTAL_APPLE_ASSISTANT": "1"}):
            route = configured_assistant(apple, registry)
        self.assertEqual(
            (route.provider_id, route.local, route.label),
            ("apple_clarity", True, "Local"),
        )
        self.assertEqual(route.context_tokens, 4_000)


class StreamResponse:
    def __init__(self, chunks, block=None):
        self.chunks = chunks
        self.block = block
        self.closed = threading.Event()
        self.status_code = 200

    def iter_content(self, chunk_size=None):
        for chunk in self.chunks:
            yield chunk
        if self.block is not None:
            # A peer that stops sending. Only close() ends the read.
            self.closed.wait(2)
            raise ConnectionError("closed")

    def close(self):
        self.closed.set()


class GeminiStreamTests(unittest.TestCase):
    def test_gemini_streams_each_part_from_the_sse_endpoint(self):
        from provider_adapters import GeminiAdapter

        response = StreamResponse(
            [
                b'data: {"candidates":[{"content":{"parts":[{"text":"Fri"}]}}]}\n\n',
                b'data: {"candidates":[{"content":{"parts":[{"text":"day."}]},"finishReason":"STOP"}]}\n\n',
            ]
        )
        sent = []

        def request(method, url, **kwargs):
            sent.append((url, kwargs))
            return response

        metadata = ProviderMetadata(
            "gemini",
            "Gemini",
            frozenset({ProviderCapability.TEXT_GENERATION}),
            "https://generativelanguage.googleapis.com/v1beta",
            "",
            "",
            "",
            "gemini-2.5-flash",
        )
        adapter = GeminiAdapter(metadata, SimpleNamespace(request=request))
        pieces = []
        result = adapter.stream_text(
            RewriteRequest(
                "q", "gemini-2.5-flash", "auto", "system", "user", image_jpeg=b"abc"
            ),
            ProviderConnection(
                "key", "https://generativelanguage.googleapis.com/v1beta"
            ),
            pieces.append,
            CancellationToken(),
        )
        self.assertEqual(pieces, ["Fri", "day."])
        self.assertEqual(result.text, "Friday.")
        self.assertTrue(
            sent[0][0].endswith("models/gemini-2.5-flash:streamGenerateContent?alt=sse")
        )
        self.assertTrue(sent[0][1]["stream"])
        self.assertEqual(
            sent[0][1]["json"]["contents"][0]["parts"],
            [
                {"text": "user"},
                {"inlineData": {"mimeType": "image/jpeg", "data": "YWJj"}},
            ],
        )
        self.assertTrue(response.closed.is_set())


class StreamTextTests(unittest.TestCase):
    def adapter(self, response):
        self.sent = []

        def request(method, url, **kwargs):
            self.sent.append((method, url, kwargs))
            return response

        metadata = ProviderMetadata(
            "openai",
            "OpenAI",
            frozenset({ProviderCapability.TEXT_GENERATION}),
            "https://api.openai.com/v1",
            "",
            "",
            "",
            "gpt",
        )
        return OpenAICompatibleAdapter(metadata, SimpleNamespace(request=request))

    def test_pieces_arrive_in_order_and_end_at_done(self):
        response = StreamResponse(
            [
                b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n',
                b'data: {"choices":[{"delta":{"content":"Fri"}}]}\n',
                b'\ndata: {"choices":[{"delta":{"content":"day."}}]}\n\ndata: [DONE]\n\n',
            ]
        )
        adapter = self.adapter(response)
        pieces = []
        result = adapter.stream_text(
            RewriteRequest("q", "gpt", "auto", "system", "user", image_jpeg=b"abc"),
            ProviderConnection("sk-test", "https://api.openai.com/v1"),
            pieces.append,
            CancellationToken(),
        )
        self.assertEqual(pieces, ["Fri", "day."])
        self.assertEqual(result.text, "Friday.")
        self.assertTrue(response.closed.is_set())
        _method, url, kwargs = self.sent[0]
        self.assertTrue(url.endswith("/v1/chat/completions"))
        self.assertTrue(kwargs["stream"])
        self.assertTrue(kwargs["json"]["stream"])
        self.assertEqual(
            kwargs["json"]["messages"][1]["content"],
            [
                {"type": "text", "text": "user"},
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64,YWJj"},
                },
            ],
        )

    def test_stop_closes_a_waiting_stream(self):
        response = StreamResponse(
            [b'data: {"choices":[{"delta":{"content":"Partial"}}]}\n\n'], block=True
        )
        adapter = self.adapter(response)
        cancel = CancellationToken()
        pieces = []

        def on_delta(piece):
            pieces.append(piece)
            threading.Timer(0.1, cancel.cancel).start()

        started = time.monotonic()
        with self.assertRaises(ProviderCancelledError):
            adapter.stream_text(
                RewriteRequest("q", "gpt", "auto", "system", "user"),
                ProviderConnection("sk-test", "https://api.openai.com/v1"),
                on_delta,
                cancel,
            )
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(pieces, ["Partial"])
        self.assertTrue(response.closed.is_set())


if __name__ == "__main__":
    unittest.main()
