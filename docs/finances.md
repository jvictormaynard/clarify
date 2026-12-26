# Public finances

Clarify uses confirmed contributions to pay operating costs. The project has
no profit goal. Contributions do not imply registered charity status, tax
deductibility, or a financial return.

## Operating costs and historical processing

Record cash when the project receives it. Reserve money for known bills.
Payment consumes the reserve first. Release any unused part of the reserve
to make it available again.

Hosted processing has ended. The server creates no new weekly quotas or
reserves for new accounts. Existing commitments count until they expire.
Maintenance still settles unfinished work once. Historical costs stay in the
public totals. Personal provider keys and local processing are independent of
project funding.

## Record confirmed funds and costs

Use the server's private operator environment and its database. These commands
change financial records. Do not run examples against production. Replace the
amounts, references and timestamps with confirmed records before use.

```sh
python server/manage.py record_finance contribution 10.00 \
  --reference receipt-001 --occurred-at 2026-10-25T00:00:00Z
python server/manage.py record_finance reserve 2.00 \
  --reference hosting-provision-001 --occurred-at 2026-10-25T00:00:00Z
python server/manage.py record_finance expense 2.00 \
  --reference hosting-payment-001 --occurred-at 2026-10-25T00:00:00Z
```

The USD 10 above is an example. Installation never books the maintainer's intended
monthly contribution. Record it only after the money is available to the project.
Use `release` to return an unused operating provision. Expenses consume existing
provisions first. An expense or provision that would spend committed user funds
is rejected.

The pair of source and reference identifies a financial record. Repeating the
same record has no further effect. Reusing it with different details fails.
References remain private.

## Public page

`/transparency/` serves the public page in Portuguese, English and Spanish.
`/v1/public/finances` returns its public JSON data. Neither requires an account.
The private administrator host does not serve these routes.

The page separates confirmed receipts, paid operating costs, operating provisions,
processing costs, outstanding quotas, existing reserves for new accounts, and
available funds. Some amounts appear in more than one total.
Public records contain amounts, dates and neutral labels. They exclude names,
email addresses, payment identifiers, operator references and bank details.
Uncertain processing costs carry an explicit estimate label. Imported historical
costs have no invented payment date. History queries load at most 50 records per
public page; the JSON response includes the total and next/previous page numbers.
HTML and JSON reads share public request limits. They use one read-only database
snapshot per response and do not acquire the treasury write lock.

## Future Stripe connection

Stripe registration is deferred until the project can use a business account.
Keep all `CLARIFY_STRIPE_*` values blank or disabled. The public project ledger
works without Stripe. No payment button appears without a verified live link.

When a business account is ready, configure a restricted live key with read
access to balance and balance transactions in the server's private secret store.
Set `CLARIFY_STRIPE_READ_KEY`, then run:

```sh
python server/manage.py sync_stripe_finance
```

The command only reads Stripe. It persists normalized amounts, currencies and
movement categories. It does not create credits, funding receipts or payments.
Test keys and general secret keys cannot publish live financial data. Never put
keys in client builds, public files, screenshots or Git.

Schedule this command through the operator's scheduler if the connection is
enabled. The page reports the last successful sync and marks data older than
24 hours or a failed sync as stale. Each sync reads up to 10,000 movements and
reports incomplete history if Stripe has more. Pagination serves 50 rows per page.

Stripe available and pending balances remain separate by currency. The page does
not convert them or add them to project cash. Payouts are transfers out of Stripe,
not operating expenses. Record a confirmed project receipt once through the
financial ledger; a Stripe sync never records it a second time.

An optional live Payment Link must use `https://buy.stripe.com/`. Verify its
destination and business account before setting `CLARIFY_STRIPE_PAYMENT_LINK`
and `CLARIFY_STRIPE_PAYMENT_LINK_VERIFIED=1`. The page also requires a successful
live sync before showing the link. Support is voluntary and does not change an
individual quota during its current period.
