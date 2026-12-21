# 🍅 OpenTomato

Live food delivery dispatch with a FastAPI API, PostgreSQL spatial index, capacity reservations, a private queue worker and a multi-device tracking UI.

[Design and industry research](docs/DESIGN.md) · [Illustration credits](docs/ARTWORK.md)

## Run locally

Use Python 3.13, uv and an empty PostgreSQL database with cube and earthdistance available. Copy `.env.example` to `.env`, configure DATABASE_URL and set independent random JWT_SECRET and WEBHOOK_SECRET values. Enable ENABLE_EVAL for the hackathon.

```sh
uv sync --locked
uv run python -m scripts.dev
```

Visit http://127.0.0.1:8000 and /docs. The development entrypoint migrates the database and starts four queue consumers alongside Uvicorn. Use a separate database for tests.
