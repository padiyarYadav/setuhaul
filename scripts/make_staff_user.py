"""Make one STAFF_ACCOUNTS entry (the staff login: warehouse, ops or admin). Prints the entry to paste into STAFF_ACCOUNTS (comma-separated) in deploy/.env ON THE SERVER.
Only a salted hash is printed, never the password.

  python scripts/make_staff_user.py ops1 ops              asks for the password (not echoed)
  python scripts/make_staff_user.py ops1 ops --random     makes a password, prints it ONCE to stderr (for local trials)
Roles: warehouse (confirm/reject), ops (hand-offs, fleet, sweeps), admin (everything)."""
import getpass
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auth  # noqa: E402

args = [a for a in sys.argv[1:] if a != "--random"]
if len(args) != 2 or args[1] not in auth.ROLES:
    sys.exit(__doc__)
user, role = args
if not auth._ID.fullmatch(user) or ":" in user or "," in user:
    sys.exit("username: letters, digits, - and _ only")
if "--random" in sys.argv:
    pw = secrets.token_urlsafe(12)
    print(f"password for {user}: {pw}", file=sys.stderr)
else:
    pw = getpass.getpass("password (12+ characters): ")
    if len(pw) < 12 or pw != getpass.getpass("again: "):
        sys.exit("too short (under 12) or the two entries differ")
salt, digest = auth.hash_password(pw)
print(f"{user}:{role}:{salt}:{digest}")
