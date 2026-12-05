"""Account admin from the command line. Uses DATABASE_URL when set, else the local SQLite file.

    python -m app.manage create-user --username lucas --email you@example.com --admin
    python -m app.manage invite --username lucas
    python -m app.manage list-users

create-user and invite print a one-time link for choosing a password. Pass
--site https://your-app.onrender.com to get the full link.
"""

import argparse
import sys

from . import auth, config, db


def link(site: str | None, token: str) -> str:
    base = (site or "").rstrip("/") or "<your site>"
    return f"{base}/set-password#token={token}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.manage")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-user", help="create an account and print its invite link")
    c.add_argument("--username", required=True)
    c.add_argument("--email", required=True)
    c.add_argument("--admin", action="store_true")
    c.add_argument("--site")
    i = sub.add_parser("invite", help="print a new set-password link for an account")
    i.add_argument("--username", required=True)
    i.add_argument("--site")
    sub.add_parser("list-users")
    args = parser.parse_args(argv)

    print(f"Database: {'Postgres (DATABASE_URL)' if config.DATABASE_URL else config.DB_PATH}")
    db.init()
    with db.connect() as conn:
        if args.cmd == "create-user":
            try:
                user = auth.create_user(conn, args.username, args.email, args.admin)
            except auth.AuthError as e:
                print(e, file=sys.stderr)
                return 1
            token = auth.create_invite(conn, user["id"])
            print(f"Created {user['username']} ({user['email']}){' as admin' if user['is_admin'] else ''}.")
            print(f"Set-password link (valid {config.INVITE_DAYS} days, one use):\n{link(args.site, token)}")
        elif args.cmd == "invite":
            user = auth.find_user(conn, args.username)
            if user is None:
                print(f"No account '{args.username}'.", file=sys.stderr)
                return 1
            token = auth.create_invite(conn, user["id"])
            print(f"Set-password link for {user['username']} (valid {config.INVITE_DAYS} days, one use):\n"
                  f"{link(args.site, token)}")
        else:
            for r in conn.execute("SELECT * FROM users ORDER BY id").fetchall():
                u = auth.public_user(dict(r))
                flags = [f for f, on in (("admin", u["is_admin"]), ("disabled", u["disabled"]),
                                         ("no password yet", not u["has_password"])) if on]
                print(f"{u['id']:>4}  {u['username']:<20} {u['email']:<35} {', '.join(flags)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
