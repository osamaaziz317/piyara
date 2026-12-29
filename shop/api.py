"""Same-origin desktop API. Every request reads or commits one PostgreSQL transaction."""

import hmac
from uuid import UUID, uuid4

from . import commands, queries, reports, security
from .books import accounts, preview_opening, valid_date
from .db import (
    WORKSPACE_ID,
    add_event,
    business,
    connect,
    fingerprint,
    js,
    masters,
)
from .importer import load_workspace, snapshot

WRITES = {
    "saveDocument",
    "cancelDocument",
    "saveMaster",
    "removeMaster",
    "restore",
    "saveSettings",
    "saveProfile",
    "saveUser",
    "changePassword",
}


class Conflict(ValueError):
    pass


def bootstrap(conn, b, s):
    user = s["details"] if s else None
    client = {k: b["profile"].get(k, "") for k in ("id", "name", "urdu", "city")}
    return {
        "clients": [client],
        "remembered": b["remembered"],
        "session": security.session_info(s),
        "revision": b["revision"],
        "profile": b["profile"] if user else None,
        "settings": b["settings"] if user else None,
        "grants": {
            k: [a for a in security.ACTIONS if security.allowed(user, k, a)]
            for k in (*security.SECTIONS, "help", "window")
        }
        if user
        else {},
        "pages": {
            section: [page for page in pages if security.allowed(user, section, page=page)]
            for section, pages in security.ACCESS_PAGES.items()
        }
        if user
        else {},
        "reports": [
            r
            for r in (security.MONEY_REPORTS | security.READ_REPORTS | {"voucher-printing"})
            if security.can_report(user, r)
        ]
        if user
        else [],
        "salesmanAccess": bool(user and queries.can_salesman(user)),
        "finance": bool(user and security.financial(user)),
        "drafts": bool(user and conn.execute("SELECT to_regclass('entry_draft') AS drafts").fetchone()["drafts"]),
    }


def entry_draft(conn, user, kind, *change):
    section = security.document_section(kind)
    security.require(user, section, page=kind)
    key = (user["id"], kind)
    row = conn.execute("SELECT version,draft FROM entry_draft WHERE staff_id=%s AND kind=%s", key).fetchone()
    if row:
        action = "edit" if row["draft"].get("id") else "add"
        if not security.allowed(user, section, action, page=kind):
            if not change:
                return None
            raise PermissionError("You cannot change this draft.")
    if not change:
        return {"version": str(row["version"]), "draft": row["draft"]} if row else None
    expected, draft = change
    if (str(row["version"]) if row else None) != expected:
        raise Conflict("This draft changed in another window. Reopen the entry to recover it.")
    if draft is None:
        conn.execute("DELETE FROM entry_draft WHERE staff_id=%s AND kind=%s", key)
        return None
    if not isinstance(draft, dict):
        raise ValueError("Invalid transaction draft.")
    security.require(user, section, "edit" if draft.get("id") else "add", page=kind)
    version = uuid4()
    conn.execute(
        """INSERT INTO entry_draft VALUES (%s,%s,%s,%s) ON CONFLICT(staff_id,kind)
           DO UPDATE SET version=excluded.version,draft=excluded.draft""", (*key, version, js(draft))
    )
    return str(version)


def read(conn, b, u, op, args, *, network=None):
    if op == "itemRates":
        return queries.item_rates(conn, u, *args)
    if op == "registerTotals":
        day, editing = args
        kinds = [k for k in ("receipt", "payment") if security.allowed(u, "financial", page=k)]
        if not kinds:
            raise PermissionError("Voucher access required.")
        return {**dict.fromkeys(kinds, 0), **{
            row["kind"]: row["total"] for row in conn.execute(
                """SELECT kind,sum((posted->>'total')::numeric) AS total FROM document
                   WHERE kind=ANY(%s) AND day=%s AND status='posted' AND id<>%s GROUP BY kind""",
                (kinds, valid_date(day), editing or ""),
            )
        }}
    if op == "entryDraft":
        (kind,) = args
        return entry_draft(conn, u, kind)
    if op == "entryParty":
        kind, party, date, editing = args
        security.require(u, security.document_section(kind), page=kind)
        day = valid_date(date)
        if not party or not security.financial(u):
            return None
        balance = conn.execute(
            """SELECT coalesce(sum(debit-credit),0) AS net FROM journal WHERE account=%s
               AND (day IS NULL OR day<=%s) AND (document_id IS NULL OR document_id<>%s)""",
            (party, day, editing or ""),
        ).fetchone()["net"]
        bills = []
        if kind == "receipt":
            prior = conn.execute("SELECT sequence FROM document WHERE id=%s AND kind='receipt'", (editing,)).fetchone() if editing else None
            bills = [
                {k: inv[k] for k in ("number","date","outstanding")}
                for inv in queries.invoices(conn, party, day, before_sequence=prior["sequence"] if prior else None)
                if inv["outstanding"] > 0
            ]
        return {"balance": balance, "bills": bills}
    if op == "list":
        return queries.master_list(conn, u, *args)
    if op == "lookup":
        return queries.master_list(conn, u, *args, lookup=True)
    if op == "browse":
        return queries.browse(conn, u, *args)
    if op == "dashboard":
        data = queries.dashboard(conn, u, b, *args)
        if security.financial(u):
            data["daily"] = reports.daily_summary(conn, masters(conn), queries.today())
        return data
    if op == "previewOpening":
        (draft,) = args
        if not isinstance(draft, dict):
            raise TypeError("Enter an opening voucher draft.")
        security.require(u, "financial", "edit" if draft.get("id") else "add", page="opening")
        lines = draft.get("lines")
        if not isinstance(lines, list) or any(not isinstance(line, dict) for line in lines):
            raise TypeError("Enter opening inventory lines.")
        return preview_opening(conn, b["settings"], draft)
    if op == "stockFor":
        if not any(security.allowed(u, s) for s in ("coding", "financial", "inventory")):
            raise PermissionError("Stock access denied.")
        item, warehouse, *damaged = args
        return (
            queries.stocks(conn, warehouse).get((item, bool(damaged and damaged[0])), {}).get("quantity", 0)
        )
    if op == "nextCode":
        category = "parties" if args[0] in ("customers", "suppliers") else args[0]
        security.require(u, "coding", page=category)
        return commands.next_code(conn, *args)
    if op == "nextNumber":
        security.require(u, security.document_section(args[0]), page=args[0])
        return commands.next_number(conn, b, *args)[1]
    if op == "paymentPayees":
        security.require(u, "financial", page="payment")
        return queries.master_list(conn, u, "parties", lookup=True) + [
            r for r in accounts(masters(conn)).values() if r.get("salesmanId")
        ]
    if op == "salesmanPayments":
        if not queries.can_salesman(u):
            raise PermissionError("Salesman payment access denied.")
        return queries.salesman(conn, *args)
    if op == "reportData":
        if not security.can_report(u, args[0]):
            raise PermissionError("Report access denied.")
        return reports.report(conn, b, args[0], args[1] if len(args) > 1 else {})
    if op == "cashStatement":
        security.require(u, "reports")
        return queries.cash_rows(conn)
    if op in ("ledger", "profit", "trialBalance", "overdue"):
        security.require(u, "accounting")
        if op == "profit":
            return reports.report(conn, b, "profit-loss", {"year": args[0] if args else ""})
        return {"ledger": queries.ledger, "trialBalance": queries.trial, "overdue": queries.overdue}[op](
            conn, *args
        )
    security.require(u, "setup")
    if op == "pairingInfo":
        if not network or u["id"] != b["owner_id"]:
            raise PermissionError("Only the owner on the Main Server can connect computers.")
        return network.pairing_info()
    if op == "snapshot":
        return snapshot(conn, b)
    if op == "backupInfo":
        from .backups import backup_info

        return backup_info(conn, network.backup_root if network else None)
    if op == "users":
        return [
            dict(r["details"], needsPassword=r["needs"])
            for r in conn.execute(
                "SELECT details,password_hash IS NULL AS needs FROM staff ORDER BY username"
            )
        ]
    if op in ("audit", "loginHistory"):
        return [
            r["details"]
            for r in conn.execute(
                "SELECT details FROM event WHERE kind=%s ORDER BY position DESC",
                ("audit" if op == "audit" else "login",),
            )
        ]
    raise ValueError("Unknown API operation.")


def write(conn, b, s, op, args, token):
    u = s["details"]
    if op == "saveDocument":
        result = commands.save_doc(conn, b, u, *args)
        if args[1].get("printNames"):
            queries.add_print_names(conn, [result])
        if args[1].get("draftVersion"):
            entry_draft(conn, u, args[0], args[1]["draftVersion"], None)
        return result
    if op == "cancelDocument":
        return commands.save_doc(conn, b, u, None, {"id": args[0], "expectedUpdatedAt": args[1]}, cancel=True)
    if op == "saveMaster":
        return commands.save_master(conn, b, u, *args)
    if op == "removeMaster":
        return commands.save_master(
            conn, b, u, args[0], {"id": args[1], "expectedUpdatedAt": args[2]}, remove=True
        )
    if op == "saveUser":
        return commands.save_user(conn, b, u, *args)
    if op in ("saveSettings", "saveProfile"):
        return commands.settings_edit(conn, b, u, args[0], op == "saveProfile")
    if op == "restore":
        security.require(u, "setup")
        return load_workspace(conn, args[0], restore_by=u)
    if op == "changePassword":
        old, new = args
        if old == new or not security.matches(old, s["password_hash"]):
            raise ValueError("Check the current password and choose a new password.")
        conn.execute("UPDATE staff SET password_hash=%s WHERE id=%s", (security.password_hash(new), u["id"]))
        conn.execute(
            "DELETE FROM sessions WHERE staff_id=%s AND token_hash<>%s", (u["id"], security.token_hash(token))
        )
        add_event(conn, u, "Changed password", u["username"])
        return security.session_info(s)
    raise ValueError("Unknown write operation.")


def new_invoice(op, args):
    # Only these new documents allocate a number at posting time and validate
    # their lines against the current books under the business row lock.
    return (op == "saveDocument" and len(args) == 2 and args[0] in ("purchase", "sale", "counter")
            and isinstance(args[1], dict) and not args[1].get("id") and not args[1].get("expectedUpdatedAt"))


def request(payload, token, *, network=None):
    op, args = payload["op"], payload.get("args", [])
    if not isinstance(op, str) or not isinstance(args, list):
        raise TypeError("Invalid request.")
    cookie = None
    with connect() as conn:
        mutating = op in WRITES or op in ("signIn", "signOut", "claimOwner", "saveDraft")
        if not mutating:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        b = business(conn, lock=mutating)
        s = security.session(conn, token, b["settings"])
        if op == "bootstrap":
            result = bootstrap(conn, b, s)
        elif op == "status":
            result = {
                "sessionId": str(s["public_id"]) if s else None, "revision": b["revision"],
                "username": s["details"]["username"] if s else None,
            }
        elif op == "claimOwner":
            if conn.execute(
                "SELECT 1 FROM staff WHERE id=%s AND password_hash IS NOT NULL", (b["owner_id"],)
            ).fetchone():
                raise Conflict("The owner account has already been configured.")
            from .importer import set_owner

            username = set_owner(conn, args[0])
            b = business(conn)
            identity = conn.execute("SELECT details FROM staff WHERE username=%s", (username,)).fetchone()[
                "details"
            ]
            cookie = security.start_session(conn, identity)
            result = bootstrap(conn, b, security.session(conn, cookie, b["settings"]))
        elif op == "signIn":
            cid, name, password, remember = args
            name = str(name).strip()[:80]
            row = (
                conn.execute("SELECT * FROM staff WHERE lower(username)=lower(%s)", (name,)).fetchone()
                if cid == WORKSPACE_ID
                else None
            )
            ok = row and row["details"]["active"] and security.matches(password, row["password_hash"])
            identity = row["details"] if ok else {"username": name, "name": name}
            add_event(conn, identity, "Success" if ok else "Failed", b["profile"]["name"], kind="login")
            add_event(conn, identity, "Signed in" if ok else "Failed login", b["profile"]["name"])
            if not ok:
                return {"error": "The username or password is incorrect."}, 401, None
            if token:
                conn.execute("DELETE FROM sessions WHERE token_hash=%s", (security.token_hash(token),))
            cookie = security.start_session(conn, identity)
            conn.execute("UPDATE business SET remembered=%s", (identity["username"] if remember else "",))
            result = bootstrap(conn, business(conn), security.session(conn, cookie, b["settings"]))
        elif op == "signOut":
            if s:
                add_event(conn, s["details"], "Signed out", b["profile"]["name"])
            conn.execute("DELETE FROM sessions WHERE token_hash=%s", (security.token_hash(token),))
            result, cookie = bootstrap(conn, b, None), ""
        elif not s:
            return {"error": "Your session ended. Sign in again."}, 401, None
        elif op == "saveDraft":
            result = entry_draft(conn, s["details"], *args)
        elif op == "touch":
            conn.execute(
                "UPDATE sessions SET active_at=now() WHERE token_hash=%s", (security.token_hash(token),)
            )
            result = True
        elif op in ("verifyPassword", "lockSetup"):
            result = op == "verifyPassword" and security.matches(args[0], s["password_hash"])
            conn.execute(
                "UPDATE sessions SET setup_unlocked=%s WHERE token_hash=%s",
                (result, security.token_hash(token)),
            )
        elif (
            op
            in (
                "restore",
                "saveProfile",
                "saveSettings",
                "saveUser",
                "snapshot",
                "backupInfo",
                "pairingInfo",
                "audit",
                "loginHistory",
                "users",
                "superAdminStatus",
            )
            and b["settings"].get("protectSetup")
            and not s["setup_unlocked"]
        ):
            raise PermissionError("Unlock Setup with your password.")
        elif op in WRITES:
            key = UUID(payload["key"])
            signature = hmac.digest(token.encode(), fingerprint([op, args]).encode(), "sha256").hex()
            old = conn.execute(
                "SELECT fingerprint,result FROM saved_request WHERE session_id=%s AND key=%s",
                (s["public_id"], key),
            ).fetchone()
            if old:
                if old["fingerprint"] != signature:
                    raise Conflict("This request number was already used.")
                result = old["result"]
            else:
                revision = payload.get("revision")
                concurrent = (network and new_invoice(op, args) and type(revision) is int
                              and network.invoice_revisions.stop == b["revision"]
                              and revision in network.invoice_revisions)
                if revision != b["revision"] and not concurrent:
                    raise Conflict("The books changed in another window. Refresh this screen and try again.")
                result = write(conn, b, s, op, args, token)
                conn.execute(
                    "INSERT INTO saved_request SELECT public_id,%s,%s,%s FROM sessions WHERE public_id=%s",
                    (key, signature, js(result), s["public_id"]),
                )
                b = conn.execute("UPDATE business SET revision=revision+1 RETURNING *").fetchone()
        else:
            result = read(conn, b, s["details"], op, args, network=network)
    if network and op in WRITES and not old:
        # Only accept late invoices across an uninterrupted series of other
        # invoice inserts. In particular, never post across a restore or edit.
        # The shared license access lock covers the commit and this update.
        prior = network.invoice_revisions
        end = b["revision"]
        start = prior.start if prior.stop == end - 1 else end - 1
        network.invoice_revisions = range(start, end) if new_invoice(op, args) else range(0)
    return {"value": result, "revision": b["revision"]}, 200, cookie
