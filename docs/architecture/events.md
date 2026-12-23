# Events

## Rules

- **`core/events.py` holds shared base classes**: `BaseEvent` (bare fact, mandatory `category: ClassVar[EventCategory]`), `SystemEvent`, `UserEvent` (carries `user: Actor`), `ActorEvent` (carries `actor: Actor`), `ActorTargetEvent` (an `ActorEvent` that also carries `target: Actor`, for admin-on-user actions). `EventCategory` is an `UpperStrEnum` (`AUTH`, `ADMIN_MANAGEMENT`, `USER`, `SETTINGS`, `SUBSCRIPTION`, `PROMOCODE`, `REFERRAL`, `PRICING`, `PLANS`, `PAYMENT`, `BROADCAST`, `INFRASTRUCTURE`) every concrete event must set. Concrete events live with the module that publishes them (`modules/auth/events.py`, `modules/users/events.py`), never centrally.
- **Event class**: `@dataclass(frozen=True, kw_only=True)` subclassing `BaseEvent`/`UserEvent`/`SystemEvent`/`ActorEvent`/`ActorTargetEvent`, always setting `category: ClassVar[EventCategory] = EventCategory.<...>` — the catch-all audit subscriber (see below) reads `event.category` on every event, so a class that omits it breaks that subscriber the moment it's published.
- **Subscribers live in the module's own `subscribers.py`** (event classes stay in `events.py`), which exports `register_subscribers(bus: EventBus) -> None`. `app/worker/subscribers.py`'s `register_all_subscribers()` imports each of them explicitly and calls it — a new module with subscribers adds one import and one call there; `core` never imports a module. Today: `advertising`, `auth`, `customer_notifications`, `loyalty`, `notifications`, `oauth`, `referrals`, `transactions`. A handler takes `(event, entry: StoredEvent)`: `bus.subscribe(EventClass, handler)` restores the typed event from the stored row; `bus.subscribe_stored("<EventType>", handler)` takes the raw `StoredEvent` for a subscriber that only knows event types as strings (`notifications`). Events with no type-specific subscriber are still persisted to the audit log (every published event is, via the outbox below).
- **IP address**: `OutboxEventPublisher` fills `ip_address` of an `ActorEvent` whose actor isn't the system from `core.request_ip.REQUEST_CLIENT_IP`, which `api/middlewares.py`'s `ClientIpMiddleware` sets per request with `resolve_client_ip`; an address the event names wins. Outside the api (worker, bot) it stays empty.
- **What a reader sees of a colleague**: anything that shows an event to an admin (log, entry, bell, push, Telegram card) passes its payload through `core.events.visible_payload` and its address through `visible_event_ip`. Without `ADMINS_MANAGE` another staff member's snapshot keeps only id, login, name and role, and `PERSONAL_FIELDS` (devices, contacts, torrent destination) read `***`. A new field of an event about a person goes into `PERSONAL_FIELDS` or into the impersonal list in `tests/core/test_event_payload.py`, which fails until it is sorted.
- **Renaming or merging a stored event type** needs a data migration over `event_log_entries` and `event_outbox` (`1045_merge_event_types.py`). Types the cabinet or admin notifications read by name (`customer_notifications`' types, `NOTIFICATION_GROUPS`, whose `ntf-<type>` translation keys a shop may have overridden) stay as they are.
- **Publish via the injected `EventPublisher` port** (`core/ports.py`) from inside a usecase (see [usecases.md](usecases.md)), instead of calling `logger.*` directly for anything a subscriber might care about.
- **Publishing goes through a transactional outbox, not straight to `EventBus`.** The `EventPublisher` port (`Scope.REQUEST`) is bound to `core/outbox_event_publisher.py`'s `OutboxEventPublisher`, not to `EventBus` — `EventBus` has no `publish()` of its own. `OutboxEventPublisher.publish()` writes an `EventOutboxEntry` row in the *same* DB transaction as the calling usecase (`flush()`, no commit — the usecase's own `UnitOfWork` commits it) and registers the worker kick through `UnitOfWork.after_commit()` (the `OutboxEntryDispatch` port, wrapped in `contextlib.suppress(Exception)` since the row is already durable either way) — nothing is sent for a transaction that rolls back.
- **Two consumers process the outbox, both in the `worker` process** (`modules/event_log/tasks.py`): `process_outbox_entries_task` runs off the after-commit kick, one per transaction with the ids of every entry it wrote (`process_outbox_entry_task` stays for messages queued by the previous version); `sweep_outbox_task` runs on a `*/1 * * * *` cron and re-processes anything still unprocessed, so nothing depends on the kick arriving. Both run `ProcessOutboxEntryUseCase`: load the row, write it permanently to the audit log (`EventLogRepository.create`) — unconditional, every published event is audited; a `UserDeletedEvent` also anonymizes that customer's log and outbox entries in the same transaction — then call `bus.dispatch_stored(stored)` for any type-specific handler. A handler failure leaves the row `unprocessed` for the next sweep to retry (the audit write already committed); `prune_outbox_task` deletes processed rows older than 14 days on a daily cron, `prune_event_log_task` drops the noisy panel and infrastructure types listed in `event_log/retention.py` after 90 days; money, access, admin and security events stay for good (`tests/modules/event_log/test_retention.py` makes every new subscription or infrastructure event pick a side). An entry published while a bulk job handles its records carries the job's `bulk_job_id` (`core.bulk_jobs.BULK_JOB_ID`): the general log hides those rows behind the job's own start and finish events, a user's card and `?bulk_job_id=` show them.
- **`EventBus` itself is just the type-specific dispatch table**: `subscribe(EventClass, handler)`, `subscribe_stored(event_type, handler)`, `dispatch_stored(entry)` (runs every handler for that event type, isolating failures — see below), `shutdown()`, registered as a plain `Scope.APP` singleton (`EventBusProvider`), not aliased to any port. It holds no outbox/DB logic and never sees an event that hasn't already been persisted.
- **A subscriber's exception is caught and logged inside `dispatch_stored()`, never propagated** — one handler failing (a notification handler hitting a network error) must never stop the audit-log write or break another subscriber for the same event.
- **Cross-process, durable delivery.** The write happens wherever the usecase runs (`api`, `telegram`, ...); persistence and dispatch happen in `worker`, picked up via the outbox row, not an in-memory call — a crash between the usecase's commit and dispatch can't lose the event, since the row is already there for `sweep_outbox_task` to pick up. Only `app/worker/lifespan.py` calls `register_all_subscribers()` and `EventBus.shutdown()` — `dispatch_stored()` only ever runs from that process's outbox sweep, so `api`/`telegram` registering subscribers of their own would sit unused.

## Example

```python
@dataclass(frozen=True, kw_only=True)
class LoginFailedEvent(BaseEvent):
    category: ClassVar[EventCategory] = EventCategory.AUTH
    login: str

# modules/auth/subscribers.py
async def _log_login_failed(event: LoginFailedEvent, entry: StoredEvent) -> None:
    logger.warning(f"Failed login attempt for login='{event.login}'")

def register_subscribers(bus: EventBus) -> None:
    bus.subscribe(LoginFailedEvent, _log_login_failed)
```

Publishing from a usecase:

```python
await self._event_publisher.publish(BootstrapConflictEvent(login=login))
```
