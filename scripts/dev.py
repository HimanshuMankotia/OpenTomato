"""Quick local startup. Production uses the private Vercel queue subscriber."""

import os
from threading import Thread

import uvicorn

from scripts.migrate import migrate
from tomato.dispatch import run

if __name__ == "__main__":
    migrate()
    for _ in range(4):
        Thread(target=run, daemon=True).start()
    uvicorn.run("app:app", host="127.0.0.1", port=int(os.getenv("PORT", "8000")), access_log=False)
