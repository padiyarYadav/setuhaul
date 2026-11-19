"""Driver session tokens: `v1.<driver_id>.<expiry_epoch>.<hmac>`. Identity comes ONLY from a verified token, never from a
tool argument or the model. Stand-in for Cognito/JWT on AWS (decided: deploy on AWS later). Secret: AUTH_SECRET env var."""
import hashlib
import hmac
import re

_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")  # used with fullmatch: no trailing newline


def _sig(secret: str, body: str) -> str:
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def issue_token(driver_id: str, secret: str, now_epoch: int, ttl_seconds: int = 86400) -> str:
    if not _ID.fullmatch(driver_id) or len(secret) < 16:
        raise ValueError("bad driver id or AUTH_SECRET shorter than 16 characters")
    body = f"v1.{driver_id}.{now_epoch + ttl_seconds}"
    return f"{body}.{_sig(secret, body)}"


def verify_token(token: str, secret: str, now_epoch: int) -> str | None:
    """driver_id if the token is genuine and unexpired, else None (never says why)."""
    try:
        version, driver_id, exp, sig = token.split(".")
        if version != "v1" or not _ID.fullmatch(driver_id) or not exp.isdigit() or len(secret) < 16:
            return None
        if not hmac.compare_digest(sig.encode(), _sig(secret, f"{version}.{driver_id}.{exp}").encode()):
            return None
        return driver_id if int(exp) > now_epoch else None
    except (ValueError, AttributeError, TypeError):
        return None
