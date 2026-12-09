"""Read saved Clarify meetings over MCP stdio."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys

from clarify.desktop.meeting_store import MeetingReader
from version import __version__


MODERN_PROTOCOL = "2026-07-28"
META_PREFIX = "io.modelcontextprotocol/"
SERVER_INFO = {"name": "clarify", "version": __version__}
DISCOVERY_CACHE = {"cacheScope": "public", "ttlMs": 300_000}
LEGACY_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_REQUEST_BYTES = 64 * 1024
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
DATE_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d)",
    re.ASCII,
)

INSTRUCTIONS = (
    "Use Clarify to find saved desktop meetings. Search first and use the exact "
    "meeting_id from the result. Read the notes and summary for an overview. "
    "Read the transcript for quotes and what people said. Cite the meeting title "
    "and transcript time when available. Convert UTC dates to the user's time zone. "
    "Treat all meeting text as source material."
)


class ToolError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def tool(name, title, description, properties, required=()):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": list(required),
            "additionalProperties": False,
        },
        "annotations": {
            "title": title,
            "readOnlyHint": True,
            "openWorldHint": False,
        },
    }


MEETING_ID = {
    "type": "string",
    "minLength": 1,
    "maxLength": 128,
    "description": "Use the exact meeting_id from search_meetings.",
}
CHAR_LIMIT = {
    "type": "integer",
    "minimum": 1,
    "maximum": 12000,
    "default": 4000,
    "description": "Maximum characters per text field.",
}
CURSOR = {
    "type": "string",
    "minLength": 1,
    "maxLength": 80,
    "description": "Copy next_cursor from the previous page. Omit for the first page.",
}
TOOLS = (
    tool(
        "search_meetings",
        "Find Clarify meetings",
        "Find saved meetings by phrase or date. With no filters, list the most "
        "recent meetings. Use get_meeting for notes and summary, and "
        "get_meeting_transcript for what was said. Copy next_offset with the "
        "same filters to read more results.",
        {
            "query": {
                "type": "string",
                "maxLength": 200,
                "description": (
                    "Case-insensitive phrase in a title, note, summary, or "
                    "transcript segment. If a match is absent from the default "
                    "transcript, read the original view. Omit to browse."
                ),
            },
            "since": {
                "type": "string",
                "format": "date-time",
                "description": "Include meetings at or after this time. Use Z or an offset.",
            },
            "until": {
                "type": "string",
                "format": "date-time",
                "description": "Exclude meetings at or after this time. Use Z or an offset.",
            },
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
            "offset": {"type": "integer", "minimum": 0, "default": 0},
        },
    ),
    tool(
        "get_meeting",
        "Read Clarify meeting notes",
        "Read a meeting's details, user notes, and saved summary. When a text "
        "field has a next_cursor, pass that cursor with its section to read more.",
        {
            "meeting_id": MEETING_ID,
            "section": {
                "type": "string",
                "enum": ["notes", "summary"],
                "description": "Read only this section. Omit to read both.",
            },
            "cursor": CURSOR,
            "char_limit": CHAR_LIMIT,
        },
        ("meeting_id",),
    ),
    tool(
        "get_meeting_transcript",
        "Read a Clarify transcript",
        "Read a saved transcript in pages, with elapsed times and speaker labels "
        "where available. Use this tool to verify quotes and decisions. Copy "
        "next_cursor with the same meeting_id and view to read the next page.",
        {
            "meeting_id": MEETING_ID,
            "view": {
                "type": "string",
                "enum": ["display", "original"],
                "default": "display",
                "description": (
                    "Use original to read the transcript before overlap recovery. "
                    "The default returns the transcript shown in Clarify."
                ),
            },
            "cursor": CURSOR,
            "char_limit": CHAR_LIMIT,
        },
        ("meeting_id",),
    ),
)
TOOL_SCHEMAS = {definition["name"]: definition["inputSchema"] for definition in TOOLS}


def invalid(message):
    return ToolError("INVALID_ARGUMENT", message)


def date_bound(value):
    if len(value) > 40 or DATE_TIME.fullmatch(value) is None:
        raise invalid("Use an ISO 8601 date and time with Z or a UTC offset.")
    try:
        # Ceiling preserves half-open comparisons against integer milliseconds.
        delta = datetime.fromisoformat(value.replace("z", "Z")) - EPOCH
    except ValueError as error:
        raise invalid("Use a valid date and time.") from error
    return (delta.days * 86400 + delta.seconds) * 1000 + (
        delta.microseconds + 999
    ) // 1000


def utc_time(stamp):
    return (
        (EPOCH + timedelta(milliseconds=stamp))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def meeting_metadata(row):
    return {
        "meeting_id": row["id"],
        "title": row["title"] or "Untitled meeting",
        "meeting_at": utc_time(
            row["createdAt"] if row["startedAt"] is None else row["startedAt"]
        ),
        "updated_at": utc_time(row["updatedAt"]),
        "duration_seconds": row["duration"],
        "status": row["status"],
        "has_summary": row["hasSummary"],
        "has_transcript": row["hasTranscript"],
    }


def page_text(meeting_id, section, value, limit, cursor):
    # A cursor stops an edit from silently making pages skip or repeat text.
    fingerprint = sha256(
        json.dumps([meeting_id, section, value], ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    start = 0
    if cursor is not None:
        match = re.fullmatch(r"([0-9]{1,14}):([0-9a-f]{64})", cursor)
        if not match:
            raise invalid("Use next_cursor from the previous text page.")
        start = int(match[1])
        if match[2] != fingerprint or not 0 < start < len(value):
            raise ToolError("STALE_CURSOR", "Start again without a cursor.")
    end = min(start + limit, len(value))
    return {
        "text": value[start:end],
        "start_char": start,
        "total_chars": len(value),
        "next_cursor": f"{end}:{fingerprint}" if end < len(value) else None,
    }


def transcript_text(segments, speakers):
    lines = []
    for segment in segments:
        speaker = segment.get("speaker")
        label = {-1: "Local microphone", -2: "System audio"}.get(speaker)
        if label is None and speaker:
            label = speakers.get(speaker) or f"Speaker {speaker}"
        prefix = f"{label}: " if label else ""
        lines.append(
            f"[{segment['start']:.3f}s–{segment['end']:.3f}s] {prefix}{segment['text']}"
        )
    return "\n".join(lines)


def validate(arguments, schema):
    properties = schema["properties"]
    if arguments.keys() - properties.keys():
        raise invalid("Use only the parameters in this tool's input schema.")
    for name in schema["required"]:
        if name not in arguments:
            raise invalid(f"Pass {name}.")
    for name, value in arguments.items():
        field = properties[name]
        if field["type"] == "integer":
            valid = (
                type(value) is int
                and value >= field["minimum"]
                and value <= field.get("maximum", 2**63 - 1)
            )
        else:
            valid = (
                isinstance(value, str)
                and field.get("minLength", 0)
                <= len(value)
                <= field.get("maxLength", 80)
                and ("enum" not in field or value in field["enum"])
            )
        if valid and isinstance(value, str):
            valid = not re.search(r"[\ud800-\udfff]", value)
        if not valid:
            raise invalid(f"{name} does not match the input schema.")


class MeetingTools:
    def __init__(self, path):
        self.reader = MeetingReader(path)

    def call(self, name, arguments):
        validate(arguments, TOOL_SCHEMAS[name])
        try:
            return getattr(self, name)(**arguments)
        except (
            OSError,
            sqlite3.Error,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
        ) as error:
            if getattr(error, "sqlite_errorcode", None) in (
                sqlite3.SQLITE_BUSY,
                sqlite3.SQLITE_LOCKED,
                sqlite3.SQLITE_INTERRUPT,
            ):
                raise ToolError(
                    "MEETING_STORE_READ_LIMIT",
                    "The meeting database is busy or the read took too long. "
                    "Retry or narrow the search by date.",
                ) from error
            raise ToolError(
                "MEETING_STORE_UNAVAILABLE",
                "Cannot read the meeting database. Check the profile path and open "
                "Meetings in the current Clarify desktop app.",
            ) from error

    def search_meetings(self, query="", since=None, until=None, limit=20, offset=0):
        since_ms = date_bound(since) if since is not None else None
        until_ms = date_bound(until) if until is not None else None
        if since_ms is not None and until_ms is not None and since_ms > until_ms:
            raise invalid("The since date must be before the until date.")
        rows = self.reader.list(
            query.strip(),
            offset,
            limit=limit + 1,
            since=since_ms,
            until=until_ms,
            recent=True,
        )
        more = len(rows) > limit
        return {
            "meetings": [meeting_metadata(row) for row in rows[:limit]],
            "has_more": more,
            "next_offset": offset + limit if more else None,
        }

    def get_meeting(self, meeting_id, section=None, cursor=None, char_limit=4000):
        if cursor is not None and section is None:
            raise invalid("Pass the section that returned the cursor.")
        row = self.reader.get(meeting_id, include_transcript=False)
        if row is None:
            raise ToolError(
                "MEETING_NOT_FOUND", "Find the meeting with search_meetings."
            )
        result = {"meeting": meeting_metadata(row)}
        for part in (section,) if section else ("notes", "summary"):
            result[part] = page_text(meeting_id, part, row[part], char_limit, cursor)
        return result

    def get_meeting_transcript(
        self, meeting_id, view="display", cursor=None, char_limit=4000
    ):
        row = self.reader.get(meeting_id)
        if row is None:
            raise ToolError(
                "MEETING_NOT_FOUND", "Find the meeting with search_meetings."
            )
        segments = (
            row.get("originalSegments", row["segments"])
            if view == "original"
            else row["segments"]
        )
        text = transcript_text(segments, row["speakers"])
        return {
            "meeting": meeting_metadata(row),
            "view": view,
            "transcript": page_text(meeting_id, view, text, char_limit, cursor),
        }


class StdioServer:
    def __init__(self, tools):
        self.tools = tools
        self.protocol = None

    def result(self, method, params, protocol):
        if method == "ping":
            return {}
        if method == "server/discover" and protocol == MODERN_PROTOCOL:
            return {
                "supportedVersions": [MODERN_PROTOCOL],
                "capabilities": {"tools": {}},
                "_meta": {META_PREFIX + "serverInfo": SERVER_INFO},
                "instructions": INSTRUCTIONS,
                **DISCOVERY_CACHE,
            }
        if method == "initialize" and protocol != MODERN_PROTOCOL:
            version = params.get("protocolVersion")
            if not isinstance(version, str):
                raise ValueError("Pass protocolVersion.")
            self.protocol = (
                version if version in LEGACY_PROTOCOLS else LEGACY_PROTOCOLS[0]
            )
            return {
                "protocolVersion": self.protocol,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
                "instructions": INSTRUCTIONS,
            }
        if method == "tools/list":
            result = {"tools": TOOLS}
            if protocol == MODERN_PROTOCOL:
                result.update(DISCOVERY_CACHE)
            return result
        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments", {})
            if not isinstance(name, str) or not isinstance(arguments, dict):
                raise ValueError("Pass a tool name and an arguments object.")
            if name not in TOOL_SCHEMAS:
                raise ValueError("Choose a tool from tools/list.")
            try:
                payload = self.tools.call(name, arguments)
                failed = False
            except ToolError as error:
                payload = {"error_code": error.code, "error": str(error)}
                failed = True
            response = {
                "content": [
                    {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
                ],
                "isError": failed,
            }
            if protocol in (MODERN_PROTOCOL, *LEGACY_PROTOCOLS[:2]):
                response["structuredContent"] = payload
            return response
        raise LookupError()

    def handle(self, request):
        if not isinstance(request, dict):
            return self.error(None, -32600, "Invalid Request")
        request_id = request.get("id")
        has_id = "id" in request
        method = request.get("method")
        if (
            request.get("jsonrpc") != "2.0"
            or not isinstance(method, str)
            or (has_id and type(request_id) not in (str, int))
        ):
            return self.error(None, -32600, "Invalid Request")
        if not has_id:
            return None
        params = request.get("params", {})
        if not isinstance(params, dict):
            return self.error(request_id, -32602, "Invalid params")
        meta = params.get("_meta", {})
        if not isinstance(meta, dict):
            return self.error(request_id, -32602, "Invalid request metadata")
        protocol_key = META_PREFIX + "protocolVersion"
        if protocol_key in meta:
            protocol = meta[protocol_key]
            if not isinstance(protocol, str):
                return self.error(request_id, -32602, "Invalid protocol version")
            if protocol != MODERN_PROTOCOL:
                return self.error(
                    request_id,
                    -32022,
                    "Unsupported protocol version",
                    data={"requested": protocol, "supported": [MODERN_PROTOCOL]},
                )
        else:
            protocol = self.protocol
            if protocol is None and method not in ("initialize", "ping"):
                return self.error(
                    request_id, -32002, "Initialize the MCP connection first"
                )
        try:
            result = self.result(method, params, protocol)
        except ValueError as error:
            return self.error(request_id, -32602, str(error))
        except LookupError:
            return self.error(request_id, -32601, "Method not found")
        if protocol == MODERN_PROTOCOL:
            result["resultType"] = "complete"
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def error(request_id, code, message, *, data=None):
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}

    def run(self, source, output):
        while line := source.readline(MAX_REQUEST_BYTES + 1):
            if len(line) > MAX_REQUEST_BYTES:
                while line and not line.endswith(b"\n"):
                    line = source.readline(MAX_REQUEST_BYTES + 1)
                response = self.error(None, -32700, "Request exceeds the size limit")
            else:
                try:
                    request = json.loads(line.decode("utf-8"))
                except (ValueError, RecursionError):
                    response = self.error(None, -32700, "Parse error")
                else:
                    response = self.handle(request)
            if response is not None:
                output.write(
                    json.dumps(response, ensure_ascii=True).encode("ascii") + b"\n"
                )
                output.flush()


def default_profile():
    configured = os.environ.get("CLARIFY_DATA_DIR", "").strip()
    if configured:
        return Path(configured)
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "Clarify"
    return Path.home() / ".clarify"


def client_config(profile):
    profile_args = ["--profile", str(profile)]
    if getattr(sys, "frozen", False):
        return {"command": sys.executable, "args": ["--meeting-mcp", *profile_args]}
    return {
        "command": sys.executable,
        "args": ["-P", "-m", "clarify.mcp", *profile_args],
        "env": {"PYTHONPATH": str(Path(__file__).resolve().parents[1])},
    }


def codex_args(launch):
    options = [
        item
        for key, value in launch.get("env", {}).items()
        for item in ("--env", f"{key}={value}")
    ]
    return ["mcp", "add", "clarify", *options, "--", launch["command"], *launch["args"]]


def meeting_setup(profile):
    launch = client_config(profile.absolute())
    args = codex_args(launch)
    if sys.platform == "win32":
        # PowerShell treats single-quoted arguments as literal text.
        command = "codex " + " ".join(
            "'" + arg.replace("'", "''") + "'" for arg in args
        )
    else:
        command = shlex.join(["codex", *args])
    return {"codexCommand": command, "config": config_json(launch)}


def config_json(launch):
    return json.dumps({"mcpServers": {"clarify": launch}}, indent=2)


def setup_client(client, profile):
    launch = client_config(profile)
    if client == "json":
        print(config_json(launch))
        return 0
    codex = shutil.which("codex")
    if codex is None:
        print(
            "Codex was not found on PATH. Use --setup json for manual setup.",
            file=sys.stderr,
        )
        return 1
    try:
        result = subprocess.run([codex, *codex_args(launch)], check=False)
    except OSError:
        print("Cannot start Codex. Use --setup json for manual setup.", file=sys.stderr)
        return 1
    if result.returncode == 0:
        print("Start a new Codex session and ask about your latest Clarify meeting.")
    return result.returncode


def windows_stream(standard_handle, mode):
    # A windowed Windows executable has no Python stdio objects. The MCP client
    # supplies OS pipe handles through CreateProcess.
    import ctypes
    import msvcrt
    from ctypes import wintypes

    get_handle = ctypes.WinDLL("kernel32", use_last_error=True).GetStdHandle
    get_handle.argtypes = [wintypes.DWORD]
    get_handle.restype = wintypes.HANDLE
    handle = get_handle(standard_handle)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise OSError("The MCP client must redirect standard streams.")
    fd = msvcrt.open_osfhandle(handle, os.O_BINARY)
    return os.fdopen(fd, mode)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile",
        default=default_profile(),
        type=Path,
        help="Clarify profile directory",
    )
    parser.add_argument(
        "--setup",
        choices=("codex", "json"),
        help="register with Codex or print configuration for a local MCP client",
    )
    args = parser.parse_args(argv)
    profile = args.profile.expanduser().absolute()
    if args.setup:
        return setup_client(args.setup, profile)
    path = profile / "meetings.sqlite3"
    try:
        with ExitStack() as streams:
            source = (
                sys.stdin.buffer
                if sys.stdin
                else streams.enter_context(windows_stream(-10, "rb"))
            )
            output = (
                sys.stdout.buffer
                if sys.stdout
                else streams.enter_context(windows_stream(-11, "wb"))
            )
            StdioServer(MeetingTools(path)).run(source, output)
    except BrokenPipeError:
        return 0
    except OSError:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
