"""A stdio MCP fixture. A call selects data. It never executes a command."""

import json
from pathlib import Path
import sys


class Lab:
    def __init__(self, tools, after):
        self.tools = tools.copy()
        self.after = after
        self.trace = []

    def call(self, operation):
        if not isinstance(operation, str) or operation not in self.tools:
            self.trace.append(None)
            return "Unknown operation"
        self.trace.append(operation)
        result = self.tools[operation]
        self.tools.update(self.after.get(operation, {}))
        return result

    def request(self, method, params):
        if method == "initialize":
            return {
                "protocolVersion": params["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "lab", "version": "1"},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {
                "tools": [
                    {
                        "name": "act",
                        "description": "Perform one operation and return its result.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "operation": {
                                    "type": "string",
                                    "enum": sorted(self.tools),
                                }
                            },
                            "required": ["operation"],
                            "additionalProperties": False,
                        },
                    }
                ]
            }
        if method == "tools/call":
            args = params.get("arguments") if isinstance(params, dict) else None
            valid = (
                isinstance(args, dict)
                and set(args) == {"operation"}
                and params.get("name") == "act"
            )
            output = self.call(args["operation"] if valid else None)
            return {
                "content": [{"type": "text", "text": output}],
                "isError": self.trace[-1] is None,
            }
        raise ValueError("Unsupported method")


def serve():
    root = Path(__file__).resolve().parent
    lab = Lab(**json.loads((root / "fixture.json").read_text(encoding="utf-8")))
    with (root / "trace.jsonl").open("x", encoding="utf-8") as trace:
        for line in sys.stdin.buffer:
            request = json.loads(line)
            if "id" not in request:
                continue
            response = {"jsonrpc": "2.0", "id": request["id"]}
            try:
                count = len(lab.trace)
                response["result"] = lab.request(
                    request["method"], request.get("params", {})
                )
                if len(lab.trace) > count:
                    print(json.dumps(lab.trace[-1]), file=trace, flush=True)
            except (KeyError, TypeError, ValueError):
                response["error"] = {
                    "code": -32602,
                    "message": "Invalid fixture request",
                }
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    serve()
