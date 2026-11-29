"""Read-only validation against the existing Clarify account endpoint."""

import json
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID
from .control import Rejected


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class AccountValidator:
    def __init__(self, origin, allowed_ids=None, *, signaling_quota=False):
        parsed = urlsplit(origin)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise ValueError("Account origin must be a fixed HTTPS origin")
        self.origin = origin.rstrip("/")
        self.path = "/v1/account/signaling" if signaling_quota else "/v1/account"
        self.allowed_ids = (
            None
            if allowed_ids is None
            else frozenset(str(UUID(value)) for value in allowed_ids)
        )

    def __call__(self, authorization):
        if not isinstance(authorization, str) or not authorization.startswith(
            "Bearer "
        ):
            raise Rejected("unauthorized")
        token = authorization[7:]
        if not 1 <= len(token) <= 4096 or any(
            ord(c) < 33 or ord(c) > 126 for c in token
        ):
            raise Rejected("unauthorized")
        request = Request(
            self.origin + self.path,
            headers={"X-Session-Token": token, "Accept": "application/json"},
        )
        try:
            # No redirect can forward the account credential to another origin.
            with build_opener(NoRedirect()).open(request, timeout=5) as response:
                if response.status != 200:
                    raise ValueError()
                body = response.read(131073)
                if len(body) > 131072:
                    raise ValueError()
                identity = str(UUID(json.loads(body)["id"]))
        except Exception:
            raise Rejected("unauthorized") from None
        if self.allowed_ids is not None and identity not in self.allowed_ids:
            raise Rejected("unauthorized")
        return self.origin + "/" + identity
