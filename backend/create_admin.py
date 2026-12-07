"""Create Pathway's first administrator from an interactive local terminal."""
from __future__ import annotations

import getpass
import re
import sys
import uuid

from backend.app.main import connect, hash_password, utcnow


def main() -> int:
    email = input("Administrator email: ").strip().lower()
    full_name = input("Administrator name: ").strip()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(full_name) < 2:
        print("Enter a valid email address and a name of at least two characters.", file=sys.stderr)
        return 2
    password = getpass.getpass("Administrator password (minimum 16 characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if len(password) < 16:
        print("Password must contain at least 16 characters.", file=sys.stderr)
        return 2
    if password != confirmation:
        print("Passwords do not match.", file=sys.stderr)
        return 2
    with connect() as db:
        if db.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone():
            print("An administrator already exists; refusing to create another bootstrap account.", file=sys.stderr)
            return 3
        if db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
            print("That email address is already registered.", file=sys.stderr)
            return 3
        db.execute("INSERT INTO users(id,email,full_name,password_hash,role,active,created_at) VALUES(?,?,?,?,?,?,?)",
                   (str(uuid.uuid4()), email, full_name, hash_password(password), "admin", 1,
                    utcnow().isoformat()))
    print("Administrator created. Sign in through Pathway; the password was not displayed or stored in plaintext.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
