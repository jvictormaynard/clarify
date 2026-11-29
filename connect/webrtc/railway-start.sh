#!/usr/bin/env bash
set -euo pipefail

: "${CLARIFY_WEBRTC_ACCOUNT_ORIGIN:?Set the Clarify account HTTPS origin}"
: "${CLARIFY_CLOUDFLARE_TURN_KEY_ID:?Set the Cloudflare TURN key ID}"
: "${CLARIFY_WEBRTC_ACCOUNT_IDS:?Set the allowed Clarify account UUIDs}"
: "${RAILWAY_VOLUME_MOUNT_PATH:?Attach the signaling database volume}"

database_dir="$RAILWAY_VOLUME_MOUNT_PATH/clarify"
install -d -m 0700 -o 10001 -g 10001 "$database_dir"

gosu 10001:10001 python -m connect.webrtc --account-origin "$CLARIFY_WEBRTC_ACCOUNT_ORIGIN" \
    --signaling-account-quota \
    --cloudflare-turn-key-id "$CLARIFY_CLOUDFLARE_TURN_KEY_ID" \
    --database "$database_dir/signaling.sqlite3" --port 48763 &
signaling_pid=$!
gosu 10001:10001 nginx -c /app/nginx.conf -g 'daemon off;' &
proxy_pid=$!
trap 'kill "$signaling_pid" "$proxy_pid" 2>/dev/null || true; wait || true' EXIT
trap 'exit 0' TERM INT
wait -n "$signaling_pid" "$proxy_pid"
