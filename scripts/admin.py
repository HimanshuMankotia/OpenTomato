"""Issue a short-lived operator JWT from the server environment only."""

from uuid import uuid4

from tomato.core import token

if __name__ == "__main__":
    print(token(uuid4(), "admin", uuid4(), 3600))
