"""Explicit operator entry point; there is no default deployment or secret."""

import argparse
import os
from pathlib import Path
from .account import AccountValidator
from .control import Control
from .cloudflare_turn import CloudflareTurn
from .server import signaling_server


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--account-origin", required=True)
    parser.add_argument("--signaling-account-quota", action="store_true")
    turn = parser.add_mutually_exclusive_group(required=True)
    turn.add_argument("--turn-secret-file")
    turn.add_argument("--cloudflare-turn-key-id")
    parser.add_argument("--turn-url", action="append")
    parser.add_argument("--database", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if args.cloudflare_turn_key_id:
        if args.turn_url:
            parser.error("--turn-url is only used with --turn-secret-file")
        token = os.environ.get("CLARIFY_CLOUDFLARE_TURN_TOKEN", "")
        if not token:
            parser.error("CLARIFY_CLOUDFLARE_TURN_TOKEN is required")
        turn_options = {
            "turn_issuer": CloudflareTurn(args.cloudflare_turn_key_id, token)
        }
    else:
        if not args.turn_url:
            parser.error("--turn-url is required with --turn-secret-file")
        turn_options = {
            "turn_secret": Path(args.turn_secret_file).read_bytes().strip(),
            "turn_urls": args.turn_url,
        }
    allowed_ids = os.environ.get("CLARIFY_WEBRTC_ACCOUNT_IDS")
    control = Control(
        AccountValidator(
            args.account_origin,
            allowed_ids.split(",") if allowed_ids is not None else None,
            signaling_quota=args.signaling_account_quota,
        ),
        database=args.database,
        **turn_options,
    )
    server = signaling_server(("127.0.0.1", args.port), control)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
