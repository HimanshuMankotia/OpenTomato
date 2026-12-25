"""Create private browser login credentials and a hashed deployment manifest."""

import argparse
import json
import secrets
from pathlib import Path
from uuid import uuid4

from tomato.accounts import digest


def generate(folder):
    folder.mkdir(parents=True, exist_ok=True)
    settings = {"fleet": str(uuid4()), "users": {}}
    lines = ["OpenTomato private reviewer credentials", ""]
    for role in ("customer", "restaurant", "rider", "admin"):
        email = f"{role}-{secrets.token_hex(4)}@opentomato.demo"
        password = secrets.token_urlsafe(24)
        salt = secrets.token_bytes(16)
        settings["users"][email] = {
            "id": str(uuid4()),
            "role": role,
            "salt": salt.hex(),
            "hash": digest(password, salt).hex(),
        }
        lines.append(f"{role.title()} | {email} | {password}")
    with (folder / "judge-logins.txt").open("x", encoding="utf-8") as out:
        out.write("\n".join(lines) + "\n")
    with (folder / "account-manifest.json").open("x", encoding="utf-8") as out:
        json.dump(settings, out, separators=(",", ":"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("private_folder", type=Path)
    generate(parser.parse_args().private_folder)
