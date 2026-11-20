"""Demo credentials (DEMO-GRADE; on AWS this is replaced by Cognito). Needs AUTH_SECRET (16+ chars) in the environment or .env. Never share these in logs or screenshots.

  python scripts/issue_token.py DRV012 [hours]        a driver session token (same as logging in)
  python scripts/issue_token.py --otp DRV012          the current 6-digit login code for that driver (valid about 5-10 minutes), for POST /auth/login
  python scripts/issue_token.py --role warehouse      a warehouse token (or --role ops), for the console endpoints"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auth  # noqa: E402
import db  # noqa: E402,F401  (loads .env)

args = sys.argv[1:]
secret = os.environ.get("AUTH_SECRET", "")
if not args:
    sys.exit(__doc__)
if len(secret) < 16:
    sys.exit("AUTH_SECRET is missing or shorter than 16 characters (set it in .env or the environment)")
now = int(time.time())
if args[0] == "--otp" and len(args) == 2:
    print(auth.otp_code(args[1], secret, now))
elif args[0] == "--role" and len(args) == 2:
    print(auth.issue_role_token(args[1], f"{args[1]}-1", secret, now))
else:
    print(auth.issue_token(args[0], secret, now, int((float(args[1]) if len(args) > 1 else 24) * 3600)))
