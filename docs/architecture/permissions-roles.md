# Roles & Permissions

## Rules

- **`core/enums.Role`: `USER < ADMIN < OWNER < SYSTEM`, ordered.** `OWNER` is singular, enforced by a DB partial unique index (see [db-models.md](db-models.md)), not just an app-level check. `SYSTEM` is the internal/background actor, never a real login.
- **`Permission` (`core/security/permissions.py`) is a flat `UpperStrEnum`**, named `RESOURCE_VERB` (`BANNERS_UPLOAD`, `LOCALES_ADD`, `BOT_COMMANDS_VIEW`, ...) — resource first, verb second, matching Remnawave's own `resource:action` scope convention and AWS IAM/GitHub OAuth scope ordering. Plus the special `PUBLIC` value that always passes regardless of actor.
- **`ROLE_PERMISSIONS: dict[Role, frozenset[Permission]]` is the role default.** `ADMIN` is the catalog minus `_OWNER_DEFAULT_RESOURCES`/`_OWNER_DEFAULT_PERMISSIONS`, plus `OWN_ACCOUNT_MANAGE`; `OWNER`/`SYSTEM` get every `Permission`. Per-user overrides on top of this are built: `User.permission_grants`/`permission_revokes` (JSONB columns), granted/revoked by `OWNER` via `/admins*` endpoints, restricted to `GRANTABLE_PERMISSIONS`.
- **`PermissionPolicy.effective_permissions(actor)`** = `(ROLE_PERMISSIONS[actor.role] | grants) - revokes`. **`PermissionPolicy.has_permission(actor, permission)`**: `PUBLIC` always passes, otherwise membership check against `effective_permissions(actor)` (which is `set(Permission)` for `SYSTEM`/`OWNER` by role default, so they still always pass in practice). Both `grants`/`revokes` filter out any string that isn't a live `Permission` member (`if p in Permission`) — a renamed or retired permission just silently drops out of an actor's stored overrides, no migration needed when the enum changes.
- **Enforcement point is the usecase, not the router.** Every post-auth `UseCase` subclass sets `required_permission: Permission`; `UseCase.check_permissions()` runs before `_execute()`; a route that must refuse before reading an upload body calls it itself (`broadcasts` media and email images). A usecase with no `required_permission` set **denies by default** — see [usecases.md](usecases.md). For an API-token actor specifically, this is the *only* authorization boundary: `require_admin`'s role check passes any token (a `SyntheticActor`'s `is_privileged` is set to `True` explicitly at construction), so a wrong `required_permission` on a usecase is a real security bug, not just a UX inconvenience — see the granularity rule below for why every usecase needs its own test asserting this value.
- **`api/dependencies/admin.py`'s `require_admin` is a coarse routing-level gate** (role ≥ `ADMIN`), used to decide which router a request can even reach (`admin_router.py` vs `public_router.py`). It does not replace the fine-grained `Permission` check inside the usecase — both layers exist: "can this actor hit an admin endpoint at all" (router) and "does this actor have this specific capability" (usecase). "Admin" means the staff audience (`ADMIN`, `OWNER`, `SYSTEM`), not literally `Role.ADMIN`. Renaming it to `dashboard`/`privileged`/`staff` to avoid the apparent collision with the enum value was considered and dropped: `admin` is standard enough, and Remnawave uses the same word.
- **`get_current_actor`** (`api/dependencies/public.py`) returns `core.actor.Actor` (a `Protocol`), not `UserDto`. It decodes the bearer credential as a session JWT first; if that fails, it resolves it as an API token (`ApiTokenRepository`) and returns a `SyntheticActor` (`is_privileged=True`, `permission_grants` from the token's scopes) instead of raising. It also enforces each privileged account's self-service `ip_allowlist` on every authenticated request — every role, `OWNER` included, no exemption.

```python
class Permission(UpperStrEnum):
    PUBLIC = auto()
    BOT_SETTINGS_VIEW = auto()
    BOT_COMMANDS_VIEW = auto()
    BOT_SETTINGS_MANAGE = auto()
    BOT_COMMANDS_MANAGE = auto()
    BOT_RESTART = auto()
    OAUTH_SETTINGS_VIEW = auto()
    OAUTH_SETTINGS_MANAGE = auto()
    BANNERS_IMAGE_VIEW = auto()
    BANNERS_UPLOAD = auto()
    BANNERS_DELETE = auto()
    LOCALES_VIEW = auto()
    LOCALES_ADD = auto()
    LOCALES_REMOVE = auto()
    TRANSLATIONS_VIEW = auto()
    TRANSLATIONS_UPDATE = auto()
    OWN_ACCOUNT_MANAGE = auto()
    ADMINS_MANAGE = auto()
    API_TOKENS_MANAGE = auto()
    EVENT_LOG_VIEW = auto()
    USERS_VIEW = auto()
    USERS_DETAIL_VIEW = auto()
    USERS_DELETE = auto()
    USERS_DISCOUNT_MANAGE = auto()
    USER_SESSIONS_VIEW = auto()
    USER_SESSIONS_REVOKE = auto()
    APPEARANCE_SETTINGS_MANAGE = auto()
    APPEARANCE_IMAGE_UPLOAD = auto()
    APPEARANCE_IMAGE_DELETE = auto()
    GATEWAYS_VIEW = auto()
    GATEWAYS_UPDATE = auto()
    GATEWAYS_ACTIVE_SET = auto()
    GATEWAYS_REORDER = auto()
    PLANS_VIEW = auto()
    PLANS_CREATE = auto()
    PLANS_UPDATE = auto()
    PLANS_DELETE = auto()
    PLANS_DURATIONS_MANAGE = auto()
    PLANS_ACCESS_MANAGE = auto()
    PLANS_SQUADS_MANAGE = auto()
    PLANS_ORDER_MANAGE = auto()
    SUBSCRIPTIONS_VIEW = auto()
    SUBSCRIPTIONS_UPDATE = auto()
    SUBSCRIPTIONS_SQUADS_MANAGE = auto()
    SUBSCRIPTIONS_DELETE = auto()
    ADDONS_VIEW = auto()
    ADDONS_CREATE = auto()
    ADDONS_UPDATE = auto()
    ADDONS_DELETE = auto()
    ADDONS_PRICES_MANAGE = auto()
    ADDONS_REORDER = auto()
    PROMOCODES_VIEW = auto()
    PROMOCODES_CREATE = auto()
    PROMOCODES_UPDATE = auto()
    PROMOCODES_DELETE = auto()
    TRANSACTIONS_VIEW = auto()
    # ...about 250 members; core/security/permissions.py has the exact list

GRANTABLE_PERMISSIONS: Final[frozenset[Permission]] = frozenset(PERMISSION_METADATA)
# minus login/bot/gateway-credential changes, legal texts, irreversible and
# bulk-overwrite actions (USERS_DELETE and the *_BULK_* actions on users and
# subscriptions stay: a token may hold them on purpose), and whatever a token can't call (a UserDto usecase,
# a require_admin_user route: tests/core/security/test_token_reachable_permissions.py)
TOKEN_GRANTABLE_PERMISSIONS: Final[frozenset[Permission]] = (
    GRANTABLE_PERMISSIONS - _TOKEN_EXCLUDED_PERMISSIONS
)

# ADMIN's default is the catalog minus what stays OWNER's by default: whole
# resources (appearance, backups, blacklist, gateways, notification settings,
# user sessions) plus single permissions (OAuth and SMTP changes, the event log,
# refunds, block/delete/merge/Telegram bind, STAFF_SELF_MANAGE). A new catalog
# permission reaches ADMIN unless it is added to one of the two sets;
# test_admin_default_is_the_catalog_minus_the_owner_defaults pins the result.
ROLE_PERMISSIONS: Final[dict[Role, frozenset[Permission]]] = {
    Role.SYSTEM: frozenset(Permission),
    Role.OWNER: frozenset(Permission),
    Role.ADMIN: frozenset(
        {
            permission
            for permission, meta in PERMISSION_METADATA.items()
            if meta.resource not in _OWNER_DEFAULT_RESOURCES
            and permission not in _OWNER_DEFAULT_PERMISSIONS
        }
        | {Permission.OWN_ACCOUNT_MANAGE}
    ),
    Role.USER: frozenset(),
}
```

## Granularity rule: one `Permission` per usecase, with named exceptions

**Default: every operation an owner would grant on its own gets its own `Permission` member.** Two usecases share a `required_permission` value only when one is a companion of the other, listed in `tests/core/security/test_permission_uniqueness.py`'s `_COMPANIONS`: a list's summary or stats tiles (`USERS_VIEW`), resetting a settings form to defaults (`LOYALTY_SETTINGS_MANAGE`), generating a code for a create form (`PROMOCODES_CREATE`), previewing a draft (`BROADCASTS_UPDATE`), a narrower form of the same edit (`BOT_REQUIREMENTS_MANAGE` for the Telegram channel). Nobody holds one half of such a pair without the other, so a separate permission only adds a checkbox. Per-target routes of one operation are one usecase with a path parameter (`PUT /settings/appearance/{target}/images/{kind}`, `APPEARANCE_IMAGE_UPLOAD`). Resets that wipe more than a form stay separate (`*_RESET_ALL`, `BACKUPS_SETTINGS_RESET`, `EMAIL_SETTINGS_RESET`). This is a hard rule, not a case-by-case judgment call — a bundled permission means an `OWNER` can't grant one operation on a resource without also granting every other operation bundled under the same name, and an API token can't be scoped to less than the whole bundle. `Permission` is the actual authorization boundary for token actors (see the enforcement-point rule above), so under-granularity there is a real capability leak, not just an inconvenience.

**`PERMISSION_METADATA: dict[Permission, PermissionMeta]`** (`resource: str`, `kind: Literal["read", "write"]`) is the single source of truth for which permissions are *grantable at all* — `GRANTABLE_PERMISSIONS` is `frozenset(PERMISSION_METADATA)` and `TOKEN_GRANTABLE_PERMISSIONS` subtracts only the explicit `_TOKEN_EXCLUDED_PERMISSIONS` from it (the catalog's `token_grantable` flag is read from the result), never a separately maintained list, and it's also what `GET /permissions/catalog` returns verbatim (drives the frontend's `PermissionPicker`, grouped by `resource`). Adding a new `Permission` member without a `PERMISSION_METADATA` entry (and without adding it to the exceptions below) is a bug — `tests/core/security/test_permissions.py::test_every_catalog_permission_has_metadata` pins the exact set of non-catalog members, so forgetting one fails CI.

**Naming:** `RESOURCE_VERB`. Reading one entity by id is `RESOURCE_DETAIL_VIEW`, separate from the list's `RESOURCE_VIEW` (`USERS_DETAIL_VIEW`, `PLANS_DETAIL_VIEW`, `TRANSACTIONS_DETAIL_VIEW`, ...) and mirrored into `ADMIN`'s default wherever the list permission is. When a resource has a natural sub-resource with its own write permission already (e.g. `bot_settings` has both `BOT_SETTINGS_MANAGE` and `BOT_COMMANDS_MANAGE`), give the read side matching siblings too (`BOT_SETTINGS_VIEW` / `BOT_COMMANDS_VIEW`) instead of bundling both reads under one name — read and write sides of the same resource should have the same split shape.

**Exceptions — permissions that intentionally stay bundled across multiple usecases, and are never added to `PERMISSION_METADATA`:**

1. **Self-referential resources: `ADMINS_MANAGE`, `API_TOKENS_MANAGE`.** These gate an actor managing *other actors of the same kind* (admins managing admins, tokens managing tokens) — `OWNER`/`SYSTEM`-only forever, never token-grantable, so splitting them into per-usecase permissions buys nothing (nobody can ever be granted a subset). Confirmed against Remnawave's own backend (`ScopeCatalogService`, `libs/contracts`): their API-tokens and admin/role-management controllers carry no `@ScopeResource` decorator either — the same resources are structurally excluded from *their* token-scope catalog too. This is deliberate parity, not an oversight.
2. **`OWN_ACCOUNT_MANAGE`** — gates "the current actor operating on their own profile/sessions/OAuth identities/passkeys/notifications" across 25 usecases. This isn't a resource an actor CRUDs; it's "am I allowed to manage myself at all," which is binary by nature (an admin who can view their own sessions but can't revoke them isn't a distinction anyone has asked for) — neither admin- nor token-grantable: it's in every privileged role's default, and revoking it would break `GET /users/me`.
3. **`PUBLIC`** — always passes for any authenticated actor (~40 usecases). Most are customer self-service (checkout, plan catalog, promocode activation, referrals and bonus days, trial, devices, own transactions, notification feed, profile, ...) where the boundary is that the usecase acts on the actor's own identity (`get_current_user`/`get_cabinet_user`, see [AGENTS.md](../../AGENTS.md#topology)), not a capability to grant; plus a few reads every channel needs (`GetBannerForDisplayUseCase`, `GetCabinetSettingsUseCase`). The dashboard overview's `GetOverviewUseCase`, `GetRevenueChartUseCase`, `GetOnlineChartUseCase` and `GetAttentionUseCase` check each section's own read permission (`USERS_VIEW`, `SUBSCRIPTIONS_VIEW`, `TRANSACTIONS_VIEW`, `PLANS_VIEW`, ...) inside `_execute` instead; `GetHourlyOnlineUseCase` is open to any staff member on purpose.

**Not bundled, but still outside the catalog — `OWNER`/`SYSTEM`-only:** `PRICING_RATES_MANAGE`, `PRICING_ANCHOR_MANAGE`, `USERS_UNBLOCK_BLACKLIST_MATCHES`, `BACKUPS_RUN_DOWNLOAD` (a DATABASE dump subsumes every other read permission), `BACKUPS_RESTORE` (a restored database rolls back roles and permission overrides), `NOTIFICATION_VAPID_KEYS_GENERATE` (regenerating drops every device's push subscription), `OVERVIEW_RECAP_VIEW` (the shop recap card), `TRANSACTIONS_UNRATED_RATE` (rating transactions that lack an anchor amount). Each gates one usecase, but none is grantable to an admin or a token, and `ADMIN`'s role default doesn't include them. `tests/core/security/test_permissions.py` pins this set.

Everything else — every resource an admin or a scoped API token actually operates on (banners, locales, translations, bot settings, users, event log, ...) — follows the default rule: one permission per operation, even when no concrete use case for the split has been named yet. A hand-authored enum that's *sometimes* coarse is a worse mental model than one that's always fine-grained except for the named, load-bearing exceptions above, and it matches Remnawave's per-endpoint token-scope granularity.

**Mechanism, deliberately not Remnawave's:** the catalog stays a hand-authored `Permission` enum + `PERMISSION_METADATA` dict, not an auto-discovered catalog built from route/usecase decorators (which is what Remnawave's `ScopeCatalogService` actually does, via NestJS's `DiscoveryService`/`Reflector`). `required_permission: Permission` being a real, `mypy`-checked enum member reference — not a runtime-validated string — is worth more than the boilerplate it costs. A typo in a decorator-driven scope string is a runtime bug; a typo referencing a `Permission` enum member that doesn't exist is a CI failure. This project has no reflection-based patterns anywhere else (Dishka is explicit DI, not scanning), and this isn't the place to start.

## Per-admin overrides and API tokens

- `OWNER` grants and revokes permissions per admin from the Admins page (`modules/users/usecases/`, `/admins*` and `/users/me/security`), stored in the `permission_grants`/`permission_revokes` JSONB columns on `User`. `ADMINS_MANAGE` is `OWNER`/`SYSTEM`-only by default — the first place `ADMIN` and `OWNER` diverged.
- `TRANSACTIONS_REFUND`/`TRANSACTIONS_REFUND_PREVIEW` (a Telegram Stars or YooKassa refund and its preview) are grantable to an admin but in `OWNER`'s default only, and never on a token.
- Dashboard-only metadata routes — `/overview*`, `/gateways/catalog`, `/permissions/catalog` — take `require_admin_user`, so no token reaches them.
- A token stores Remnawave-style `scopes` — `*`, `<resource>:*`, `<resource>:read|write` or a single permission — expanded on every request by `expand_token_scopes`, so new permissions reach resource-scoped tokens and exclusions reach every token. `expires_in_days` is mandatory.

## History

- `Role.DEV` and `Role.PREVIEW` came from the pre-rebuild codebase and were removed on 2026-08-13. `DEV` was the auto-demotion target for a former `OWNER` on ownership transfer, with the same permissions as `OWNER` — a role tier for "full access, not the current owner". Per-admin grants made it redundant: an `ADMIN` can be granted every permission directly. `PREVIEW` was a `# TODO: Implement demo Bot instance` with no creation path. Neither had a reference left in `backend/app/` at removal.
- 2026-08-24: composite permissions that gated more than one usecase were split into one `Permission` per usecase (the granularity rule above).
