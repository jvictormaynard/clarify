"""Issue expiring ICE credentials through the Cloudflare Realtime TURN API."""

import json
import re
from urllib.request import Request, build_opener

from .account import NoRedirect
from .control import Rejected

_STUN = "stun:stun.cloudflare.com:3478"
_TURN = {
    f"{scheme}:turn.cloudflare.com:{port}?transport={transport}"
    for scheme, transport, ports in (
        # The alternate UDP port 443 can keep ICE gathering past the app deadline.
        ("turn", "udp", (3478,)),
        ("turn", "tcp", (3478, 80)),
        ("turns", "tcp", (5349, 443)),
    )
    for port in ports
}


class CloudflareTurn:
    def __init__(self, key_id: str, token: str):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key_id):
            raise ValueError("Invalid Cloudflare TURN key ID")
        if not re.fullmatch(r"[!-~]{1,4096}", token):
            raise ValueError("Invalid Cloudflare TURN API token")
        self.url = (
            f"https://rtc.live.cloudflare.com/v1/turn/keys/{key_id}"
            "/credentials/generate-ice-servers"
        )
        self.token = token

    def __call__(self, ttl):
        request = Request(
            self.url,
            data=json.dumps({"ttl": ttl}).encode(),
            headers={
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
                # Cloudflare rejects the default Python urllib user agent.
                "User-Agent": "Clarify-Signaling/1.0",
            },
        )
        try:
            with build_opener(NoRedirect()).open(request, timeout=3) as response:
                body = response.read(8193)
                if response.status != 201 or len(body) > 8192:
                    raise ValueError()
            servers = json.loads(body)["iceServers"]
            result = []
            has_turn = False
            for server in servers:
                urls = server["urls"]
                if not isinstance(urls, list):
                    raise ValueError()
                if _STUN in urls:
                    result.append({"urls": [_STUN]})
                turn = [url for url in urls if isinstance(url, str) and url in _TURN]
                if turn:
                    username, credential = server["username"], server["credential"]
                    if not all(
                        isinstance(value, str) and 0 < len(value) <= 1024
                        for value in (username, credential)
                    ):
                        raise ValueError()
                    result.append(
                        dict(urls=turn, username=username, credential=credential)
                    )
                    has_turn = True
            if not has_turn:
                raise ValueError()
            return result
        except (OSError, ValueError, TypeError, KeyError):
            raise Rejected("turn_unavailable") from None
