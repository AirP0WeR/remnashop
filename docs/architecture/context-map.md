# Context Map

What each module in `backend/app/modules/*` owns, and how they actually depend on each other (from cross-module imports, not just what import-linter *permits*). See [Topology](../../AGENTS.md#topology) for the four-process split (`api`/`telegram`/`worker`/`cli`) that runs these modules, and [permissions-roles.md](permissions-roles.md) for the actor model referenced throughout.

## Modules

| Module | Type | Owns |
|---|---|---|
| `access` | Supporting | Registration access mode — registration check and `is_restricted_for` enforcement per channel; `CheckRegistrationAccessUseCase` used by api/telegram dependencies. The mode's settings live in `settings`, the payment waitlist in `transactions` |
| `auth` | Generic | Login/password, bootstrap of the single `OWNER`, sessions + refresh-token rotation, theft detection |
| `oauth` | Generic | OAuth provider adapters (GitHub/OIDC/Telegram/Google/Yandex, `oauth/providers/`), state store, identity linking, the dashboard's OAuth-connect routes; sign-in through a provider is served by `cabinet_auth` |
| `passkeys` | Generic | WebAuthn passkey login/register — discoverable credentials, usernameless authentication |
| `users` | Generic | Accounts (customers + admins), roles, per-user permission grants/revokes, IP allowlist — the actor every other module authorizes against |
| `settings` | Supporting | Single-row bot config (token, proxy, OAuth client secrets, appearance, shop settings), encrypted at rest; the bot's command menu and its push to Telegram (`BotCommandsPusher`, the `BotCommandsSync` port) |
| `event_log` | Supporting | Audit trail — also relays *every* published event off the transactional outbox to in-process `EventBus` subscribers, from the `worker` process |
| `banners` | Supporting | Marketing image/banner content served to the bot |
| `api_tokens` | Supporting | Scoped API tokens for programmatic dashboard access |
| `translations` | Supporting | Fluent (`.ftl`) translation entries per locale, DB-editable, and the set of active locales (`/settings/locales` routes live here) |
| `gateways` | Supporting | Payment gateway configuration (which providers are enabled, field-level settings) |
| `blacklist` | Supporting | Telegram-id/email ban list, entries added manually or synced from external source lists |
| `backups` | Generic | Signed Postgres dumps, media archives, local rotation, S3 uploads and restore. S3 credentials are encrypted and the bucket controls remote retention. |
| `advertising` | Supporting | Ad-link tracking — attribution codes, per-link conversion stats |
| `pricing` | Core | FX pricing engine: currency rates, pricing settings (anchor currency), `price_for`/`resolve_price`/`round_amount`. Also the single home of `convert_for_report`, the display-only FX conversion every report goes through (analytics, overview, advertising, payment/promocode/referral summaries, referral percent rewards). Knows nothing about plans or add-ons |
| `plans` | Core | The sellable catalog: plans with durations and squad access, add-ons, their base prices and per-currency overrides, and the price book over both (`/pricing` admin routes, anchor switch, base-price adjustment, change preview) |
| `subscriptions` | Core | Multi-subscription orchestration: platform user → Remnawave VPN subscription, add-on entitlements, lifecycle/renewal, admin management (free grant, plan change, expiry, status, pause, traffic reset, link reissue, devices), switch-off reasons (`subscription_switch_offs`: admin, expiry, channel, blacklist, panel; DISABLED exactly while one is active; `SwitchOffService` turns the panel on only once the last one is lifted), the customer-facing catalog (`GET /plans/catalog`) and `PurchaseEligibility` (concurrent-subscription cap, plan availability). Two-way with the panel: every user webhook carries status, expiry, link, limits, squads and tag into the row, limits stored net of add-ons — a panel limit at or below the add-ons becomes the base and drops them; the dashboard pulls from or pushes to the panel per subscription or in bulk (`panel_sync.py`) |
| `promocodes` | Supporting | Discount codes, redemption |
| `referrals` | Supporting | Two-level referral program — attribution, points ledger, reward payout (including granting reward subscriptions) |
| `transactions` | Core | Checkout orchestration — turns a plan + gateway selection into a subscription purchase; the gateway adapters (`transactions/gateways/`), their webhooks and admin test payments |
| `recurring_payments` | Core | YooKassa auto-renewal: the per-subscription mandate and its state machine (`transitions.py`, applied under lock by `lifecycle.py`), the customer's consent journal, the debit worker (reserve an order, submit, poll), the customer's own toggle and the admin list and actions (check/close/retry). `transactions` reaches it only through its `RecurringCheckout`/`RecurringOrderHooks` ports |
| `saved_methods` | Core | The customer's YooKassa cards, saved to the account: the encrypted token, the masked card and `one_tap`, the consent to pay without the payment page; one physical card may be several rows, grouped by `same_card`. A card is saved only together with an auto-renewal consent; several subscriptions may renew from one. Own-cards list and removal under `/saved-methods/me`; removal switches auto-renewal off through the `SavedMethodUsage` port, which `recurring_payments` implements. Paying with a card lives in `transactions`: `saved_method_offer.py` decides which cards a channel offers (the YooKassa setting `one_tap_enabled`, off by default), `saved_charge.py` claims the order, charges and records the outcome; such an order stays open 24 hours, the life of YooKassa's idempotency key |
| `cabinet_auth` | Generic | Customer sign-in for the web cabinet (`/cabinet/*`): Mini App `initData`, bot deeplink with an explicit confirm button, Telegram/Google/Yandex/OIDC OAuth (an OIDC email matches an account only with `oidc_trust_email`), email codes; also OAuth sign-in for the dashboard (`audience` field); `CABINET`-audience sessions that never pass `require_admin`, with their own refresh/CSRF cookies |
| `identity_links` | Supporting | A signed-in customer links Telegram, OAuth or an email to their own account; a key owned by another account leads to a confirmed merge through `account_merge`; staff do the same for their own account, without a merge — email, Google and Yandex here too, but Telegram only from the dashboard profile (`/auth/identities/*`), since a Telegram may sign into the dashboard and a cabinet session must not be enough to set one |
| `account_merge` | Supporting | Admin merge of two user accounts: per-conflict choices, the staff side keeps its role/login/block flag, child rows moved by one repository guarded by an FK test; depends on `users` only, publishes `AccountsMergedEvent` (`loyalty` subscribes) |
| `email` | Generic | SMTP sending from `worker` (sign-in codes, test email), optional bulk SMTP profile and per-minute rate for broadcasts |
| `notifications` | Supporting | Admin notifications: groups, per-admin group × channel matrix, web push subscriptions and VAPID keys, delivery by push and Telegram |
| `customer_notifications` | Supporting | Transactional messages to customers about their own subscription, payments, referral rewards, new-device sign-ins; cabinet notification feed. Texts are `ntf-customer-*` keys rendered via `NotificationRenderer`. A customer with a Telegram account gets Telegram, otherwise email; the `ALWAYS_BOTH` events — purchases, renewals, plan changes, add-ons, admin grants, refunds, a paid order left unissued, new-device sign-in — go to both. Sends are deduplicated per outbox row and channel |
| `broadcasts` | Supporting | Customer broadcasts: audience filters, `delivery` Telegram/email/both per broadcast, per-locale Telegram content and a separate allowlisted email HTML with inline images, Telegram bot + channel delivery and paced SMTP email delivery from `worker`, recall. MARKETING emails carry an HMAC unsubscribe link and RFC 8058 headers handled by `users`' zero-session `POST /cabinet/unsubscribe`; a permanent mailbox refusal sets `users.email_undeliverable_at` |
| `loyalty` | Supporting | Automatic loyalty discount tiers, per-user exclusion, recalculated from `worker` |
| `announcements` | Supporting | Maintainer announcements synced from the public GitHub feed |
| `connect_guide` | Supporting | Several dashboard-edited connection guides, each linked to a Remnawave subpage config: pushed to the panel on save, imported once on link; the cabinet gets the one its external squad maps to |
| `analytics` | Supporting | Reporting — KPI (revenue, MRR, ARPU, conversion), churn/retention, funnel, cohorts, LTV distribution. History-wide metrics computed in SQL, paid coverage with window functions in `TransactionStatsRepository`; every report cached in Redis for 5 minutes through `AnalyticsCache` |
| `overview` | Supporting | Dashboard home — one aggregate read over users/subscriptions/transactions/online/runtime, each section gated by the actor's own permissions |
| `dialogs` | Supporting | Bot dialog windows and buttons editable from the dashboard, custom windows, export/import — rendered by `app/telegram/dialogs/` |
| `emoji_packs` | Supporting | Telegram custom-emoji packs for the dialog editor — pack catalog, thumbnail/animation media |
| `legal` | Supporting | Legal documents (offer, user agreement, privacy policy, personal data consent, auto-renewal terms): per-channel visibility flags, append-only per-locale revisions with optional BOT/CABINET override, the append-only acceptance journal (`LegalAcceptanceRecorder`, written at checkout by `transactions`, at the first cabinet sign-in by `cabinet_auth`, and when auto-renewal is switched on), public `/legal/documents` for the cabinet. The personal data consent is a step of its own after the other pending documents, with its own button, given once for the bot and the cabinet, never by signing in or paying. The auto-renewal consent text is the purchase's figures (`recurring-terms-text`) followed by that document, its shipped template while the shop has none. The bot sends a document as one rich message via `/terms` and a main-menu button |

Core/Supporting/Generic is a DDD strategic classification, not enforced anywhere in code — it's a judgment call to help prioritize where investment matters most (Core = differentiates the product; Supporting = necessary but replaceable; Generic = solved problem, not worth innovating on).

### S3 restore

The worker uses the saved S3 connection. Its bucket policy needs `s3:ListBucket`
and `s3:GetObject` for the backup prefix. A database restore requires a signed
Remnashop dump, the matching `APP_CRYPT_KEY`, and a PostgreSQL role that owns
the application database, can connect to `postgres`, and has `CREATEDB`.

The worker restores and migrates a staging database before draining activity and
switching database names. The configured Redis database must be dedicated to
Remnashop. The switch discards queued jobs from the previous state, revokes
restored sessions, and pauses YooKassa auto-renewal. The previous database is
kept as `remnashop_before_<restore_id>`.

All Remnashop processes use the same media volume for the maintenance lock.
A files restore replaces the media tree except for the backup and restore
directories. The previous media tree is kept in `.restore/previous-<restore_id>`.
Review disk usage and remove retained copies after the rollback window.

## Worker tasks

Every module's `tasks.py` is imported by both the worker and the scheduler (`--tasks-pattern "app/modules/*/tasks.py"`). Rules for writing a task: [Topology](../../AGENTS.md#topology).

| Module | Tasks |
|---|---|
| `event_log` | Outbox → audit log and subscriber dispatch, outbox sweep and pruning ([events.md](events.md)) |
| `subscriptions` | Purchase/renewal; `process_remnawave_webhook_task` — the api only verifies a panel webhook and queues it, the worker syncs the subscription, retries a failed sync and skips an event older than the last one applied to that panel user; `run_panel_sync_task` — an admin-started sync of every subscription from or to the panel. Nothing polls the panel on a schedule, webhooks carry its changes; `run_subscription_bulk_lane_task` — one lane of a bulk delete or extend; `sweep_subscription_holds_task` — lifts admin pauses whose term has run out; `lift_blacklist_switch_offs_task` — lifts the blacklist reasons of an unblocked customer |
| `transactions` | Expired-transaction pruning, paid-transaction reconciliation, `settle_saved_charges_task` (a `*/1` tick that resends or polls saved-card charges without an outcome), `confirm_stars_payment_task` (the fallback when the bot's `successful_payment` handler can't settle the order in place) |
| `recurring_payments` | A `*/5` tick that leases due mandates and queues one `process_one_recurring_payment_task` each; a daily wipe of saved cards whose owner switched auto-renewal off 30 days ago |
| `auth` | Stale sessions |
| `announcements` | Syncs the public GitHub feed on a taskiq `interval` schedule (fires when the scheduler starts) and web-pushes admins once about an item that became due in the last 24 hours |
| `notifications` | Delivers grouped events to admins by web push and Telegram |
| `email` | SMTP delivery of sign-in codes and the test email; optional bulk SMTP profile and per-minute rate for broadcasts |
| `customer_notifications` | A `notify_customer_task` per customer-facing event, queued by its subscribers, plus a retried `send_customer_telegram_task` |
| `broadcasts` | Start/materialize one recipient row per channel, paced Telegram delivery batches and a separate paced email chain over one SMTP connection per batch, recall, a `*/1` tick that starts due broadcasts and re-kicks stalled ones, daily recipient pruning |
| `users` | Hourly blacklist reconciliation; `run_user_bulk_lane_task` — one lane of a bulk delete, block or unblock |
| `promocodes` | Hourly warning about expiring promocode discounts |
| `loyalty` | Nightly loyalty-discount recalculation, plus an on-demand run through `LoyaltyRecalcDispatch` |
| `referrals`, `backups`, `blacklist`, `advertising`, `overview` | Their own scheduled and on-demand jobs |

## Dependency graph

**`users` is the universal dependency**: a usecase acting on the caller's own account narrows its actor to `UserDto` ([usecases.md](usecases.md)), and almost every module reads or writes the `User` row through `UserRepository`; `analytics` and `overview` also read `UserStatsRepository`. Below, `users` is left out of each line unless it is the module's only edge.

Real cross-module edges (`users` omitted), all through the target module's public `__init__.py`, from grepping `app.modules.*` imports:

```
customer_notifications -> account_merge, cabinet_auth, email, notifications, promocodes, recurring_payments, referrals, settings, subscriptions, transactions
overview      -> api_tokens, backups, broadcasts, email, event_log, notifications, plans, pricing, settings, subscriptions, transactions
cabinet_auth  -> access, auth, blacklist, email, legal, oauth, settings
identity_links -> account_merge, auth, blacklist, cabinet_auth, email, oauth, settings
analytics     -> advertising, pricing, promocodes, referrals, subscriptions, transactions
transactions  -> gateways, legal, plans, pricing, saved_methods, settings, subscriptions
recurring_payments -> gateways, plans, saved_methods, settings, subscriptions, transactions, users
referrals     -> plans, pricing, settings, subscriptions, transactions
loyalty       -> account_merge, plans, pricing, subscriptions, transactions
broadcasts    -> email, promocodes, settings, subscriptions, translations
promocodes    -> plans, pricing, subscriptions, transactions
subscriptions -> plans, pricing, settings
advertising   -> pricing, promocodes, settings, transactions
access        -> advertising, settings
oauth         -> auth, blacklist, settings
passkeys      -> auth, settings
notifications -> promocodes, recurring_payments, settings, subscriptions, transactions, translations
plans         -> pricing, settings
dialogs       -> banners, translations
auth, email   -> settings
settings      -> translations
banners       -> translations
legal         -> translations
emoji_packs   -> settings
event_log     -> notifications
users         -> api_tokens, blacklist
account_merge, announcements, gateways, saved_methods -> users
backups      -> gateways
api_tokens, blacklist, connect_guide, pricing, translations -> (nothing)
```

**There are no cycles.** The commerce core is layered `pricing → plans → subscriptions → transactions → referrals/promocodes`, each module importing only the ones to its left. Where a lower module needs something a higher one owns, it declares a port in its own `ports.py` (exported from `__init__.py`) and the higher module implements it through DI — e.g. `users.SessionRevoker`/`SubscriptionRevoker`/`PasskeyRevoker`/`OAuthIdentityLookup`/`SignInMethodCheck`/`PromocodeLiveness`/`SavedMethodEraser`, `auth.PasskeyCounter`, `plans.PlanReferenceCleaner`/`AnchorAmountRescaler`/`LoyaltyThresholdRescaler`, `subscriptions.ReferrerLookup`/`OrderFailer`/`OpenOrderCounter`, `transactions.PromocodeLiveness`/`PaymentsRestoredNotifier`/`RecurringCheckout`/`RecurringOrderHooks` (synchronous: they run in the transaction that moved the order's status, under its row lock), `subscriptions.RecurringPaymentCloser`, `recurring_payments.RecurringTermsTexts`, `saved_methods.SavedMethodUsage`, `settings.OidcIdentityCleaner`/`AudienceSessionRevoker`, `translations.DefaultBannerSeed`/`BotCommandsSync`. `core/ports.py` keeps only infrastructure ports (`EventPublisher`, `OutboxEntryDispatch`, `BotSignals`, the translator protocols). The less obvious ones:

- `ReferrerLookup` — `subscriptions`' `PurchaseEligibility` asks whether a user was invited (INVITED plans); `referrals` aliases its `ReferralRepository` to it.
- `BotCommandsSync` — `translations` re-pushes the bot's command menu after an edit or a locale change; `settings` implements it with `BotCommandsPusher`, since only it holds the bot token.
- `BotSignals` — dialogs, translations and settings tell a running bot process to reload or restart; `core/bot_signals.py` implements it over Redis pub/sub and `app/telegram/bot_signals.py` listens.

`backend/.importlinter`'s `modules-acyclic` contract (`acyclic_siblings` over `app.modules`) fails the build on any new cycle, so a two-way need between modules has to become a port or an event, not an import back.

`convert_for_report` (`pricing/resolver.py`) is the one report-side currency conversion: amount → anchor → target, cut to cents (`ROUND_HALF_UP`), no rounding mode or charm ending — those are checkout rules, `resolve_price`'s job. A new report converts through it, not a local helper. Charged and listed prices go through `price_for` (a duration's or add-on's pinned price, else its converted base) — the catalog and the checkout quote share it.

`referrals`' edge into `subscriptions` is a real usecase call, not just a repo read: `AssignReferralRewardsUseCase` runs `PurchaseSubscriptionUseCase` to grant reward days.

**Event-driven decoupling, not import** (handlers in each module's `subscribers.py`, registered by `app/worker/subscribers.py`): `advertising` reacts to `TelegramUserRegisteredEvent`/`CabinetUserRegisteredEvent` for attribution; `referrals` to the same two plus `SubscriptionPurchasedEvent`/`SubscriptionRenewedEvent`/`SubscriptionChangedEvent`/`TransactionRefundedEvent` for rewards and their reversal; `loyalty` to purchases, renewals, plan changes, refunds and `AccountsMergedEvent` for recalculation; `transactions` to purchases/renewals/changes (marking a paid order fulfilled) and `AccessSettingsChangedEvent` (notifying the payment waitlist); `customer_notifications` to every customer-facing event; `notifications` subscribes by stored event type (`subscribe_stored`) to deliver grouped events to admins. The publishing modules never import their consumers — the modules only share the event class. `translations`' `LocaleChangedEvent` has no subscriber (audit only): `add_locale` copies `en` translations into the new locale directly in its own transaction, since the dashboard re-reads them right after and an async copy lost that race.

Every publish goes through a transactional outbox, not straight to in-process subscribers — `core/outbox_event_publisher.py`'s `OutboxEventPublisher` (bound to the `EventPublisher` port every usecase injects) writes an `EventOutboxEntry` row in the *same* DB transaction as the usecase and kicks the worker after commit. `event_log`'s `process_outbox_entries_task` (one per committed transaction)/`sweep_outbox_task` (running in the `worker` process) pick the rows up — a row written by a bulk job carries its `bulk_job_id`, hidden from the general log — persist each permanently to the audit log, and call `bus.dispatch_stored()` to run any type-specific `EventBus` subscriber (e.g. auth's per-event logging) — so `event_log` sits on the delivery path for every event in the system, not just as a passive listener. See [events.md](events.md).

**Boundary enforcement:** `backend/.importlinter`'s `module-boundaries` contract (custom type `ModuleBoundariesContract` in `backend/import_contracts.py`) covers every child of `app.modules` automatically: everything under `app.modules.<x>.*` is importable only from the module itself and from the two composition roots that wire it (`app.api.routers`, `app.worker.subscribers`), so a new file is private by default — only the graph above, through `__init__.py`, is allowed. Next to it: `modules-acyclic` (no cycles), `core-layer` (core imports no module or process), `modules-layer` (only routers reach their process), `telegram-extra` (aiogram/aiogram-dialog/fluentogram only inside the `telegram` process) and `usecases-without-sqlalchemy`. The bot's request-time code reading only through usecases is a test, `tests/telegram/test_no_repositories_at_request_time.py`, since repositories are exported from the same `__init__.py` as usecases and the import graph can't tell them apart. Run via `uv run lint-imports` (part of the standard verification command).
