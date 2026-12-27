"""MCP subprocess access to a temporary desktop profile."""

from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from clarify.desktop.meeting_store import MeetingStore
from clarify.mcp import MeetingTools


class ClarifyMcpTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="clarify-mcp-test-")
        self.addCleanup(directory.cleanup)
        self.profile = Path(directory.name) / "meeting profile #%"
        self.profile.mkdir()
        self.path = self.profile / "meetings.sqlite3"

    def start_server(self, *, generated_config=False, desktop_entry=False):
        checkout = Path(__file__).resolve().parents[2]
        command = [sys.executable, "-m", "clarify.mcp", "--profile", str(self.profile)]
        cwd, env = checkout, None
        if desktop_entry:
            command = [
                sys.executable,
                str(checkout / "clarify" / "desktop" / "qml_app.py"),
                "--meeting-mcp",
                "--profile",
                str(self.profile),
            ]
            cwd = self.profile
        if generated_config:
            raw = subprocess.check_output(
                [*command, "--setup", "json"], cwd=checkout, timeout=5
            )
            settings = json.loads(raw)["mcpServers"]["clarify"]
            command = [settings["command"], *settings["args"]]
            cwd, env = self.profile, os.environ | settings["env"]
            # A client can start in a different project with its own imports.
            (cwd / "version.py").write_text("raise RuntimeError('wrong project')")

        self.server = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )
        self.addCleanup(self.close_server)
        self.request_id = 0

    def close_server(self):
        try:
            self.server.stdin.close()
            self.assertEqual(self.server.wait(timeout=5), 0)
            self.assertEqual(self.server.stderr.read(), "")
        finally:
            if self.server.poll() is None:
                self.server.kill()
                self.server.wait()
            self.server.stdout.close()
            self.server.stderr.close()

    def send(self, message):
        self.server.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.server.stdin.flush()

    def exchange(self, method, **params):
        self.request_id += 1
        self.send({"method": method, "params": params, "id": self.request_id})
        response = json.loads(self.server.stdout.readline())
        self.assertEqual(response["id"], self.request_id)
        return response

    def request(self, method, **params):
        return self.exchange(method, **params)["result"]

    def initialize(self, protocol="2025-11-25", *, desktop_entry=False):
        self.start_server(desktop_entry=desktop_entry)
        result = self.request(
            "initialize",
            protocolVersion=protocol,
            capabilities={},
            clientInfo={"name": "clarify-test", "version": "1"},
        )
        self.assertEqual(result["protocolVersion"], protocol)
        self.assertIn("tools", result["capabilities"])
        self.send({"method": "notifications/initialized"})

    def call(self, tool, **arguments):
        result = self.request("tools/call", name=tool, arguments=arguments)
        payload = json.loads(result["content"][0]["text"])
        if "structuredContent" in result:
            self.assertEqual(payload, result["structuredContent"])
        self.assertEqual(result["isError"], "error_code" in payload)
        return payload

    def test_reads_desktop_meetings_without_writing(self):
        store = MeetingStore(self.path)
        newest = store.create()["id"]
        older = store.create()["id"]
        store.save(newest, {"title": "Plan", "notes": "Budget 10%", "summary": "Ship"})
        store.checkpoint(newest, 0, 3, "Original speech")
        store.name_speaker(newest, 2, "João")
        store.save_overlap(
            newest,
            {
                "turns": [
                    {"start": 1.25, "end": 2, "text": "Prévia approved", "speaker": 2}
                ],
                "blocks": {"0.0": []},
            },
        )
        store.capture_state(newest, "recording")
        with closing(store.connect()) as db, db:
            db.execute(
                "UPDATE meetings SET started_at = 1767312000000 WHERE id = ?", (newest,)
            )
            db.execute(
                "UPDATE meetings SET created_at = 1767225600000 WHERE id = ?", (older,)
            )
        before = self.path.read_bytes()

        self.initialize(desktop_entry=True)
        tools = self.request("tools/list")["tools"]
        self.assertEqual(
            {tool["name"] for tool in tools},
            {"search_meetings", "get_meeting", "get_meeting_transcript"},
        )
        self.assertTrue(all(tool["annotations"]["readOnlyHint"] for tool in tools))
        page = self.call("search_meetings", limit=1)
        self.assertEqual(page["meetings"][0]["meeting_id"], newest)
        self.assertEqual(page["next_offset"], 1)
        page = self.call("search_meetings", limit=1, offset=page["next_offset"])
        self.assertEqual(page["meetings"][0]["meeting_id"], older)
        self.assertFalse(page["has_more"])
        filtered = self.call(
            "search_meetings",
            since="2026-01-02T01:00:00+01:00",
            until="2026-01-03T00:00:00Z",
            query="PRÉVIA",
        )
        self.assertEqual([row["meeting_id"] for row in filtered["meetings"]], [newest])
        self.assertEqual(
            [
                row["meeting_id"]
                for row in self.call("search_meetings", query="%")["meetings"]
            ],
            [newest],
        )
        self.assertEqual(
            self.call("search_meetings", until="2026-01-02T00:00:00Z")["meetings"][0][
                "meeting_id"
            ],
            older,
        )
        detail = self.call("get_meeting", meeting_id=newest, char_limit=6)
        self.assertEqual(detail["meeting"]["status"], "recording")
        self.assertTrue(detail["meeting"]["has_transcript"])
        self.assertEqual(detail["summary"]["text"], "Ship")
        notes = self.call(
            "get_meeting",
            meeting_id=newest,
            section="notes",
            cursor=detail["notes"]["next_cursor"],
        )["notes"]
        self.assertEqual(detail["notes"]["text"] + notes["text"], "Budget 10%")
        first = self.call("get_meeting_transcript", meeting_id=newest, char_limit=19)[
            "transcript"
        ]
        remaining = self.call(
            "get_meeting_transcript", meeting_id=newest, cursor=first["next_cursor"]
        )["transcript"]
        self.assertEqual(
            first["text"] + remaining["text"],
            "[1.250s–2.000s] João: Prévia approved",
        )
        original = self.call("search_meetings", query="Original speech")
        self.assertEqual(original["meetings"][0]["meeting_id"], newest)
        transcript = self.call(
            "get_meeting_transcript", meeting_id=newest, view="original"
        )
        self.assertEqual(
            transcript["transcript"]["text"], "[0.000s–3.000s] Original speech"
        )
        self.assertEqual(self.path.read_bytes(), before)

        with closing(store.connect()) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            busy = self.call("search_meetings")
        self.assertEqual(busy["error_code"], "MEETING_STORE_READ_LIMIT")

        store.name_speaker(newest, 2, "João Silva")
        stale = self.call(
            "get_meeting_transcript", meeting_id=newest, cursor=first["next_cursor"]
        )
        self.assertEqual(stale["error_code"], "STALE_CURSOR")
        store.delete(newest)
        self.assertEqual(
            self.call("get_meeting", meeting_id=newest)["error_code"],
            "MEETING_NOT_FOUND",
        )

    def test_search_stops_after_filling_a_page(self):
        store = MeetingStore(self.path)
        with closing(store.connect()) as db, db:
            # Each pair has the same meeting time. The draft uses its creation time.
            db.executemany(
                """INSERT INTO meetings (id, title, created_at, updated_at, started_at)
                   VALUES (?, 'Plan', ?, 0, ?)""",
                ((str(i), i, i - 1 if i % 2 else None) for i in range(1000)),
            )

        tools = MeetingTools(self.path)
        db = tools.reader._connect()
        # A full scan exceeds this instruction budget even when every title matches.
        db.set_progress_handler(lambda: True, 5000)
        with patch.object(tools.reader, "_connect", return_value=db):
            page = tools.search_meetings("plan", limit=2, offset=1)
        self.assertEqual(
            [row["meeting_id"] for row in page["meetings"]], ["999", "996"]
        )
        self.assertEqual(page["next_offset"], 3)

    def test_modern_discovery_and_protocol_errors(self):
        MeetingStore(self.path)
        self.start_server(generated_config=True)
        meta = {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientCapabilities": {},
        }
        discovery = self.request("server/discover", _meta=meta)
        self.assertEqual(discovery["supportedVersions"], ["2026-07-28"])
        self.assertEqual(discovery["resultType"], "complete")
        listing = self.request("tools/list", _meta=meta)
        self.assertEqual(listing["cacheScope"], "public")
        empty = self.request("tools/call", _meta=meta, name="search_meetings")
        self.assertEqual(empty["structuredContent"]["meetings"], [])
        unknown = self.exchange("tools/call", _meta=meta, name="no_such_tool")
        self.assertEqual(unknown["error"]["code"], -32602)
        malformed = self.exchange(
            "tools/call", _meta=meta, name="search_meetings", arguments=[]
        )
        self.assertEqual(malformed["error"]["code"], -32602)

    def test_missing_profile_and_invalid_arguments(self):
        self.initialize("2024-11-05")
        self.assertEqual(
            self.call("search_meetings", limit=True)["error_code"], "INVALID_ARGUMENT"
        )
        self.assertEqual(
            self.call("search_meetings", since="2026-01-01")["error_code"],
            "INVALID_ARGUMENT",
        )
        self.assertEqual(
            self.call("search_meetings")["error_code"], "MEETING_STORE_UNAVAILABLE"
        )
        self.assertFalse(self.path.exists())
