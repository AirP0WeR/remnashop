# Bot process: token, startup and restart

How the `telegram` process gets its configuration and how a dashboard change reaches it. Rules: [AGENTS.md — Settings & Secrets at Rest](../../AGENTS.md#settings--secrets-at-rest).

## No bot env vars

`BOT_TOKEN`/`BOT_SECRET_TOKEN` were removed from `BotConfig` and `.env.example`. A fresh deployment has no bot until someone signs into the dashboard and sets the token (`PATCH /settings/bot`); the webhook secret is generated on that first save. `BotConfig` keeps only `host`/`port` — deployment-level, not dashboard-configurable.

## Reading the token at startup

`telegram/__main__.py` reads the token via `modules.settings.read_bot_settings()` — a standalone, throwaway `AsyncSession`/engine, not the process's dishka container: building the container needs `Bot`, which needs the token, so this read has to come first.

It's called with `asyncio.run()` from the true `if __name__ == "__main__":` entry point, *before* `uvicorn.run()`. Calling it inside a `factory=True` app callable fails: uvicorn invokes that callable synchronously from inside a loop it already owns, and `asyncio.run()` there raises "cannot be called from a running event loop". That's why `telegram/__main__.py` builds a concrete `FastAPI` instance up front and passes it to `uvicorn.run(app=<instance>, ...)`, while `api/__main__.py` uses `factory=True`.

If no token is set, the process serves a minimal idle app (`GET /health` only) instead of crashing.

## Restart instead of hot-reload

There's no in-process hot-reload. "Restart bot" (`POST /settings/bot/actions/restart`, `RestartBotUseCase`) signals through the `BotSignals` port (`core/ports.py`): `core/bot_signals.py` publishes on `core.constants.TELEGRAM_RESTART_CHANNEL` via Redis pub/sub, fire-and-forget — a no-op if nothing is subscribed. Dialog and translation edits reach the bot through the same port.

`app/telegram/bot_signals.py`'s `listen_for_bot_signals()` runs as one background task in *both* the idle app's lifespan (restart only) and the real app's. On a restart message the process sends itself `SIGTERM`, so uvicorn's graceful shutdown runs (dispatcher shutdown events, `endpoint.shutdown()`) rather than a hard kill.

The process exiting is the whole mechanism; something else brings it back: Docker's `restart: unless-stopped` in production, a manual restart for local `uv run` dev (no supervisor there). Remnawave handles node config changes the same way — it restarts the affected Xray node through a queued job instead of hot-swapping its config.
