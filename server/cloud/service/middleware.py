import hashlib
import time
from datetime import timedelta

from django.conf import settings
from django.core.files.uploadhandler import FileUploadHandler, StopUpload
from django.db import connection
from django.http import JsonResponse
from django.utils import timezone


def take_rate(namespace, identity, limit, seconds=60):
    if limit <= 0:
        return False
    now = timezone.now()
    window = int(time.time()) // seconds
    key = hashlib.sha256(
        f"{settings.SECRET_KEY}:{namespace}:{identity}:{window}".encode()
    ).hexdigest()
    expires_at = connection.ops.adapt_datetimefield_value(
        now + timedelta(seconds=seconds * 2)
    )
    # One atomic statement. A full bucket fails the WHERE clause and returns no row.
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO service_ratebucket (key, count, expires_at)
            VALUES (%s, 1, %s)
            ON CONFLICT (key) DO UPDATE SET count = service_ratebucket.count + 1
            WHERE service_ratebucket.count < %s
            RETURNING count
            """,
            [key, expires_at, limit],
        )
        return cursor.fetchone() is not None


class MetricsPrivacy:
    """Strip network identifiers before any app middleware or logging hooks."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/v1/metrics/dictation":
            for key in (
                "REMOTE_ADDR",
                "REMOTE_HOST",
                "REMOTE_PORT",
                "HTTP_X_FORWARDED_FOR",
                "HTTP_X_REAL_IP",
                "HTTP_FORWARDED",
                "HTTP_CF_CONNECTING_IP",
                "HTTP_TRUE_CLIENT_IP",
                "HTTP_USER_AGENT",
                "HTTP_REFERER",
                "HTTP_ACCEPT_LANGUAGE",
            ):
                request.META.pop(key, None)
        return self.get_response(request)


class RequestLimits:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # Handle these counters before sessions and per-IP rate limits.
        if request.path == "/v1/metrics/dictation":
            from .usage_metrics import increment

            response = increment(request)
            response["Cache-Control"] = "no-store"
            return response

        def reject(code, status):
            response = JsonResponse({"code": code}, status=status)
            response["Cache-Control"] = "no-store"
            return response

        public_finance = request.path in {
            "/transparency",
            "/transparency/",
            "/v1/public/finances",
        }
        if public_finance:
            ip = request.META.get("REMOTE_ADDR", "unknown")
            if not take_rate("public_finance_global", "all", 600) or not take_rate(
                "public_finance", ip, 60
            ):
                return reject("rate_limited", 429)

        if not public_finance and request.path.startswith(
            ("/v1/", "/_allauth/", "/social/", "/accounts/")
        ):
            audio = request.path == "/v1/dictations"
            maximum = settings.CLARIFY_MAX_UPLOAD_BYTES + 65536 if audio else 512 * 1024
            try:
                length = int(request.META.get("CONTENT_LENGTH") or 0)
            except ValueError:
                return reject("invalid_length", 400)
            if length > maximum or length < 0:
                return reject("upload_too_large", 413)
            ip = request.META.get("REMOTE_ADDR", "unknown")
            social_poll = request.path in {
                "/_allauth/app/v1/auth/social/poll",
                "/_allauth/app/v1/auth/social/cancel",
            }
            auth = request.path.startswith("/_allauth/")
            if social_poll:
                if not take_rate("social_poll_global", "all", 2400) or not take_rate(
                    "social_poll", ip, 120
                ):
                    return reject("rate_limited", 429)
            elif auth and not take_rate("auth_global", "all", 200):
                return reject("rate_limited", 429)
            signaling = request.path == "/v1/account/signaling"
            if signaling and (
                not take_rate("signaling_global", "all", 2400)
                or not take_rate("signaling_ip", ip, 1200)
            ):
                return reject("rate_limited", 429)
            if (
                not social_poll
                and not signaling
                and not take_rate("auth" if auth else "api", ip, 20 if auth else 120)
            ):
                return reject("rate_limited", 429)
            if request.path.endswith("/auth/signup") and request.method == "POST":
                if not take_rate("signup", ip, 3, 3600) or not take_rate(
                    "signup_global", "all", 100, 3600
                ):
                    return reject("rate_limited", 429)
        response = self.get_response(request)
        if getattr(request, "clarify_email_limited", False):
            return reject("email_limit", 429)
        if request.path.startswith(("/v1/", "/_allauth/", "/social/", "/accounts/")):
            response["Cache-Control"] = "no-store"
        return response


class BoundedUpload(FileUploadHandler):
    def __init__(self, request=None):
        super().__init__(request)
        self.received = 0

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        if self.received > settings.CLARIFY_MAX_UPLOAD_BYTES:
            raise StopUpload(connection_reset=True)
        return raw_data

    def file_complete(self, file_size):
        return None
