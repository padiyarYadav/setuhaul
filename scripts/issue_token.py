"""Print a driver session token: `python scripts/issue_token.py DRV004 [hours]`. Needs AUTH_SECRET (16+ chars) in the environment
or .env. For demos only; on AWS this is replaced by Cognito. Never share a token in logs or screenshots."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auth  # noqa: E402
import db  # noqa: E402,F401  (loads .env)

if len(sys.argv) < 2:
    sys.exit("usage: issue_token.py DRIVER_ID [hours]")
secret = os.environ.get("AUTH_SECRET", "")
if len(secret) < 16:
    sys.exit("AUTH_SECRET is missing or shorter than 16 characters (set it in .env or the environment)")
hours = float(sys.argv[2]) if len(sys.argv) > 2 else 24
print(auth.issue_token(sys.argv[1], secret, int(time.time()), int(hours * 3600)))
