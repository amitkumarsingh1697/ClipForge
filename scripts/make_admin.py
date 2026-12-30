#!/usr/bin/env python3
"""Let somebody into the admin area at /admin:  python scripts/make_admin.py <email>

They need an account first. It prints the secret for an authenticator app, once: put it in the app, and clear the
screen. Running it again makes a new secret, for a lost phone. With --remove, they are an administrator no more.

Needs MIGRATION_DATABASE_URL, the login that owns the tables, and the CREDENTIAL_KEYS of the app. Neither the app nor
an administrator can do this.
"""
import os
import sys
import tempfile
from pathlib import Path

from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("DATA_DIR", str(Path(tempfile.gettempdir()) / "clipforge"))  # reading the settings makes folders there

from app.core import crypto  # noqa: E402
from app.modules.platform.service import context, new_secret  # noqa: E402


def make_admin(url: str, email: str, remove: bool = False) -> str | None:
    engine = create_engine(url)
    with engine.begin() as c:
        user = c.scalar(text("UPDATE users SET is_platform_admin = :a WHERE email = :e AND email_verified_at IS NOT NULL RETURNING id"),
                        {"a": not remove, "e": email})
        if user is None:
            raise SystemExit("There is no account with this email, or the email is not confirmed yet.")
        c.execute(text("DELETE FROM admin_keys WHERE user_id = :u"), {"u": user})
        c.execute(text("UPDATE sessions SET admin_until = NULL WHERE user_id = :u"), {"u": user})
        c.execute(text("INSERT INTO admin_events (admin, admin_email, action, subject) VALUES (NULL, 'command line', :a, :e)"),
                  {"a": "removed_admin" if remove else "made_admin", "e": email})
        secret = None
        if not remove:
            secret = new_secret()
            sealed = crypto.seal(secret, context(user))
            c.execute(text("INSERT INTO admin_keys (user_id, ciphertext, wrapped_key, kek_id) VALUES (:u, :c, :w, :k)"),
                      {"u": user, "c": sealed.ciphertext, "w": sealed.wrapped_key, "k": sealed.kek_id})
    engine.dispose()
    return secret


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--remove"]
    if len(args) != 1:
        raise SystemExit(__doc__)
    made = make_admin(os.environ["MIGRATION_DATABASE_URL"], args[0], "--remove" in sys.argv)
    if made:
        print(f"Secret for the authenticator app (type: time-based):\n\n  {made}\n\n"
              f"  otpauth://totp/ClipForge%20admin?secret={made}&issuer=ClipForge\n")
    print("Done.")
