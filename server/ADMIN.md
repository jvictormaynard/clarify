# Clarify business administration

The read-only dashboard keeps account operations separate from opt-in dictation
counts. Analytics exclude transcripts, dictionary contents, audio, provider keys
and session tokens.

## Dictations

Open `/admin/#dictations` on the admin host. Choose 7, 14 or 30 days to see
daily activity and counts by platform and model. The two installation figures
use today and the current calendar month in UTC, independent of the filter.
For a JSON report, run `python server/manage.py usage_metrics`.

After opt-in, each app groups up to 64 results per model in memory. It sends
one POST per group after about a minute. The iPhone can also flush when it
goes into the background. The server accepts only fixed counters and model
groups. Desktop practice, meetings and text actions do not count. An iPhone
reports the processing mode once. A paired computer does not count it again.
See the [privacy notice](../PRIVACY.md#optional-dictation-counts).

Count installations as estimates. People can use multiple devices. Reinstalls
and lost acknowledgements can increase counts. Offline use, closing the app
and opting out reduce coverage. The endpoint accepts unauthenticated reports,
so anyone can submit false counts. Do not use them for billing or quotas.

The response-time table measures the wait from the end of recording until
the result is available, including any rewrite and delivery. A success with
no timing contributes only to the overall total. Installation results cover
speech models on desktop. The dashboard calculates warnings when it loads
or refreshes. The window covers the last 15 complete UTC minutes, regardless
of the selected reporting period.

| Warning | Minimum sample | Trigger |
| --- | --- | --- |
| Slow results | 20 timed dictations | More than 25% take at least 3 seconds |
| Dictation errors | 20 finished attempts | More than 10% fail |
| Installation errors | 10 finished attempts | More than 20% fail |

Canceled attempts are excluded from these rates. The server discards minute
totals after about 30 minutes.

### Direct reporting to Railway

The desktop and iPhone apps send opt-in batches directly to
`https://clarify-api.victormaynard.com/v1/metrics/dictation`. The endpoint uses
the existing API deployment. It needs no separate DNS record, proxy or
Datadog account. Test builds that used the former relay require fresh consent.

[Railway logs the source IP and request metadata for up to 90 days](https://station.railway.com/questions/can-http-request-logging-be-disabled-or-30c1f581)
before Django receives a request. Restrict access to these logs. Do not join
them to usage totals or accounts. Keep tracing and application access logs off.
The metrics middleware strips network identifiers before session handling.
The request has no account credentials. Only aggregate counters reach storage.

Verify `migrate --check` and `/health` after server changes. A POST of an empty
JSON object must return 400 with `Cache-Control: no-store`, no redirect and no
session cookie. Use an isolated database to test accepted batches (204),
rejected requests and retention. Check the privacy notice and store
disclosures before distributing clients.

## Private configuration

Set `CLARIFY_ADMIN_HOST` to `clarify-admin.victormaynard.com` and include that
host in the existing explicit `ALLOWED_HOSTS` list. Set `CLARIFY_ADMIN_EMAILS`
to the operator's verified account email in the hosting secret store. An empty
host or owner list grants no administrative access. Staff and superuser flags
alone do not grant access. Do not commit actual operator configuration.

Attach the subdomain to the existing service at port 8080. Add the exact CNAME
and ownership TXT records returned by the hosting provider, then verify HTTPS.
The dashboard is `/admin/`; `/` redirects there on this host. Administrative
routes are unavailable on the native API host. Native API routes are unavailable
on the administrative host, except the database health probe `/health`.

Browser authentication reuses allauth email codes, with eight digits for the
admin host. Native clients retain six-digit codes. Admin requests are limited
to three codes per email per ten-minute rate window, in addition to existing
global, IP, email and daily sending limits. Each challenge has five atomic
confirmation attempts across workers and expires after ten minutes. The
challenge proof binds the code, nonce, email and user. A successful confirmation
grants eight hours of admin scope; polling does not renew it. Signing out revokes
the session. Native tokens cannot use pending or authenticated admin sessions,
and native sessions alone cannot acquire admin scope.

Cookies are host-only, with Secure in production and HttpOnly for the session.
CSRF protects browser mutations. Responses disable caching and framing and
restrict scripts, styles and network requests to the same origin. The UI stores
no tokens in browser storage. Keep TLS and the existing proxy-header trust
configuration intact. Application authorization also applies when traffic
reaches the origin without a CDN.

## Metric definitions

- Registered users are current accounts; deleted accounts are not counted.
- Active users and audio require an operation with confirmed completion.
  Attempt counts also include running and uncertain operations. An uncertain
  operation does not prove failure or absence of provider charges.
- The funnel uses accounts created in the selected period. Return means a
  confirmed operation on two distinct UTC dates, not long-term retention.
- Periods include today and use UTC. The comparison uses the same elapsed
  duration shifted back by the selected number of days. Details are retained
  for 31 days; the 30-day view cannot compare with an earlier 30-day period.
- Period costs sum the conservative operation ledger. Monthly budget values
  use the current UTC month's durable budget ledger, independent of the selected
  period. Reserved cost is separate. Admission also counts running reservations
  from earlier months, so its available capacity can be lower than this monthly
  balance. Linear projection is an estimate, not a spending promise.
- There is no billing integration: costs are not revenue, profit, or margin.

## Validation and deployment

Run the isolated server suite with `server/scripts/test-postgres.py`, including
cross-client session rejection, code expiry, CSRF, authorization revocation,
atomic concurrent attempt limits and analytics privacy. Run the repository
Python suite and JavaScript syntax checks. Check desktop and mobile layout,
filters, user detail, empty/error states, logout, stale responses and re-login.

After deployment, verify the exact source, terminal deployment success, database
health, HTTPS, unauthenticated denial, security headers and assets. Test owner
login without publishing the code or session. Keep code review, automated
tests, deployment status and observed production behavior as separate evidence.
