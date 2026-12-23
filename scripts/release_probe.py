"""One release check from an independent client against the current production alias.

No HTTP route, queue job or scheduler invokes this. The next build removes the hook.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

import psycopg

from scripts.migrate import migrate


def main():
    if os.environ.get("VERCEL_ENV") != "production":
        return
    host = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
    if host != "opentomato.vercel.app":
        raise RuntimeError("Unexpected production alias")
    # Only a complete installation can be used for this comparison.
    migrate()
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        valid = c.execute(
            """SELECT i.indisvalid FROM pg_index i
               WHERE i.indexrelid=to_regclass('dispatch_fleet_due')
               AND i.indrelid=to_regclass('dispatch_jobs')"""
        ).fetchone()
    if valid != (True,):
        raise RuntimeError("Missing fleet repair index")

    base = "https://" + host
    with urlopen(base + "/api/health", timeout=15) as health:
        if not json.load(health).get("evaluation") or not health.headers.get("Server-Timing"):
            raise RuntimeError("Target revision is unavailable")
        routing = health.headers.get("x-vercel-id", "").split("::")[:-1]

    # The process runs the unchanged simulator. It needs only the test
    # webhook signing key. It has no database or deployment credentials.
    allowed = ("WEBHOOK_SECRET", "PATH", "PYTHONPATH", "SSL_CERT_FILE", "LANG")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.simulate",
            "--url",
            base,
            "--lat",
            "12.971",
            "--lng",
            "77.594",
            "--orders",
            "300",
            "--riders",
            "100",
            "--seconds",
            "120",
            "--uniform",
            "--no-hedge",
        ],
        env={key: os.environ[key] for key in allowed if key in os.environ},
        capture_output=True,
        text=True,
        timeout=230,
    )
    if result.returncode:
        raise RuntimeError("Simulator failed. No timing claim is valid.")
    report = json.loads(result.stdout)
    report["transport"].pop("recent_errors", None)
    report["health_route"] = routing
    report["client"] = "Vercel production build against the previous live revision"
    report["fleet_index_valid"] = True
    print("Uniform integration result", json.dumps(report))
    Path("public/uniform-result.json").write_text(json.dumps(report, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
