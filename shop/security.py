import hashlib
import hmac
import secrets
from uuid import uuid4

from .db import FINANCIAL, MASTERS, TITLES, WORKSPACE_ID

SECTIONS = ("dashboard", "coding", "financial", "inventory", "accounting", "reports", "setup")
ACCESS_PAGES = {
    "coding": MASTERS,
    "financial": tuple(kind for kind in TITLES if kind in FINANCIAL),
    "inventory": tuple(kind for kind in TITLES if kind not in FINANCIAL),
}
ACTIONS = ("view", "add", "edit", "delete", "print", "export", "financial")
READ_REPORTS = {
    "cash-statement",
    "cash-recovery",
    "stock-summary",
    "item-ledger",
    "purchase-details",
    "sale-details",
}
MONEY_REPORTS = {"account-ledger", "trial-balance", "sub-trial-balance", "profit-loss", "stock-value"}


def document_section(kind):
    return "financial" if kind in FINANCIAL else "inventory"


def allowed(user, section, action="view", *, page=None):
    section_pages = ACCESS_PAGES.get(section, ())
    if page is not None and page not in section_pages:
        return False
    if section in ("dashboard", "help", "window") and action == "view":
        return True
    if section not in SECTIONS or action not in ACTIONS:
        return False
    if user["role"] in ("Administrator", "Super Admin"):
        return True
    grants = user.get("permissions", {}).get(section, {})
    if section_pages:
        pages = grants.get("pages")
        if isinstance(pages, list):
            if not any(child in pages for child in section_pages) or (page is not None and page not in pages):
                return False
        elif grants.get("enabled") is False:
            return False
    return section != "setup" and bool(grants.get(action) and (section == "dashboard" or grants.get("view")))


def financial(user):
    return allowed(user, "accounting") or any(allowed(user, s, "financial") for s in SECTIONS)


def can_report(user, report):
    return allowed(user, "reports") and (
        report in READ_REPORTS
        or (report == "voucher-printing" and (allowed(user, "financial") or financial(user)))
        or (report in MONEY_REPORTS and financial(user))
    )


def require(user, section, action="view", *, page=None):
    if not allowed(user, section, action, page=page):
        raise PermissionError("Your role does not have access to this action.")


def password_hash(password):
    if not isinstance(password, str) or not 8 <= len(password) <= 256 or not password.strip():
        raise ValueError("Use 8–256 characters for the password.")
    salt = secrets.token_hex(16)
    return salt + ":" + derive(password, salt)


def derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600000).hex()


def matches(password, encoded):
    if not encoded or not isinstance(password, str) or len(password) > 256:
        return False
    salt, digest = encoded.split(":")
    return hmac.compare_digest(digest, derive(password, salt))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(conn, user):
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO sessions(token_hash,public_id,staff_id) VALUES (%s,%s,%s)",
        (token_hash(token), uuid4(), user["id"]),
    )
    return token


def session(conn, token, settings):
    if not token:
        return None
    row = conn.execute(
        """SELECT s.public_id,s.signed_in,s.active_at,s.setup_unlocked,u.details,u.password_hash,
      extract(epoch from now()-s.active_at) AS idle FROM sessions s JOIN staff u ON u.id=s.staff_id WHERE token_hash=%s""",
        (token_hash(token),),
    ).fetchone()
    if not row:
        return None
    limit = int(settings.get("sessionTimeout", 30))
    if not row["details"]["active"] or (limit and row["idle"] >= limit * 60):
        conn.execute("DELETE FROM sessions WHERE token_hash=%s", (token_hash(token),))
        return None
    return row


def session_info(row):
    if not row:
        return None
    u = row["details"]
    return {
        "id": str(row["public_id"]),
        "clientId": WORKSPACE_ID,
        "userId": u["id"],
        "name": u["name"],
        "username": u["username"],
        "role": u["role"],
        "signedInAt": row["signed_in"].isoformat(),
        "device": "Desktop",
        "ip": "127.0.0.1",
    }
