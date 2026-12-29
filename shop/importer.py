"""Validated version-1 exports, owner handoff and business-scoped backups."""

import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from .books import rebuild, valid_date, write_source
from .db import (
    MASTERS,
    TITLES,
    WORKSPACE_ID,
    add_event,
    business,
    fingerprint,
    js,
    masters,
)
from .security import password_hash

PUBLIC_USER = ("id", "username", "name", "active", "role", "permissions")


def checked(snapshot):
    if snapshot.get("version") != 1 or snapshot.get("clientId") != WORKSPACE_ID:
        raise ValueError("Choose a version 1 FM Solutions backup (FM-001).")
    d = snapshot["data"]
    if d["profile"]["id"] != WORKSPACE_ID or not isinstance(d["nextId"], int) or d["nextId"] < 1:
        raise ValueError("Invalid FM Solutions workspace.")
    if set(MASTERS) - d["masters"].keys() or not 0 <= d["settings"]["decimalPrecision"] <= 4:
        raise ValueError("Incomplete master data or invalid settings.")
    for group in [*d["masters"].values(), d["documents"], d["users"], d["login"], d["audit"]]:
        ids = [r["id"] for r in group]
        if any(not isinstance(i, str) or not i for i in ids) or len(ids) != len(set(ids)):
            raise ValueError("Missing or duplicate record ID.")
    numbers = set()
    for doc in d["documents"]:
        valid_date(doc["date"])
        if (
            doc["kind"] not in TITLES
            or doc["status"] not in ("posted", "cancelled")
            or doc["number"].casefold() in numbers
        ):
            raise ValueError("Invalid or duplicate document " + str(doc.get("number")))
        numbers.add(doc["number"].casefold())
    for group, key, target in [
        ("parties", "groupId", "groups"),
        ("items", "category", "categories"),
        ("items", "unit", "units"),
        ("parties", "cityCode", "cities"),
        ("warehouses", "cityCode", "cities"),
        ("items", "openingWarehouseId", "warehouses"),
    ]:
        choices = {r[k] for r in d["masters"][target] for k in ("code", "id")}
        if any(r.get(key) and r[key] not in choices for r in d["masters"][group]):
            raise ValueError(f"Unknown {key} in {group}.")
    lookup = {k: {r["id"] for r in v} for k, v in d["masters"].items()}
    bank = lookup["banks"] | lookup["cash"]
    ledger = bank | lookup["parties"]
    source_ids = {doc["id"] for doc in d["documents"]}
    for doc in d["documents"]:
        sets = {
            "warehouseId": lookup["warehouses"],
            "partyId": lookup["parties"],
            "cashId": bank,
            "accountId": ledger,
            "debitId": ledger,
            "creditId": ledger,
            "toId": bank,
            "fromId": bank,
            "methodId": lookup["methods"],
            "salesmanId": lookup["salesmen"],
            "itemId": lookup["items"],
            "referenceInvoiceId": source_ids,
        }
        if doc["kind"] == "payment":
            sets["partyId"] = sets["partyId"] | {"@salesman:" + sid for sid in lookup["salesmen"]}
        for row in [doc, *doc.get("lines", []), *doc.get("voucherLines", [])]:
            for key, ids in sets.items():
                if row.get(key) and row[key] not in ids:
                    raise ValueError(f"{doc['number']} has an unknown {key}.")
    for u in d["users"]:
        if u["role"] not in ("Super Admin", "Administrator", "Clerk") or (u["role"] == "Super Admin") != (
            u["id"] == d.get("superAdminId")
        ):
            raise ValueError("Invalid staff role or owner reference.")
    if d.get("superAdminId") and not any(u["id"] == d["superAdminId"] for u in d["users"]):
        raise ValueError("Missing owner.")
    return d


def snapshot(conn, b):
    return {
        "version": 1,
        "clientId": WORKSPACE_ID,
        "data": dict(
            profile=b["profile"],
            settings=b["settings"],
            masters=masters(conn),
            documents=[
                r["original"] for r in conn.execute("SELECT original FROM source_document ORDER BY sequence")
            ],
            sequences=b["sequences"],
            nextId=b["next_id"],
            users=[r["details"] for r in conn.execute("SELECT details FROM staff ORDER BY id")],
            **({"superAdminId": b["owner_id"]} if b["owner_id"] else {}),
            **{
                k: [
                    r["details"]
                    for r in conn.execute(
                        "SELECT details FROM event WHERE kind=%s ORDER BY position DESC", (k,)
                    )
                ]
                for k in ("audit", "login")
            },
        ),
    }


def load_workspace(conn, snap, restore_by=None):
    d = checked(snap)
    conn.execute("SELECT pg_advisory_xact_lock(741506438)")
    existing = conn.execute("SELECT * FROM business FOR UPDATE").fetchone()
    if restore_by:
        if not existing:
            raise ValueError("No active business to restore.")
        if conn.execute("SELECT to_regclass('entry_draft') AS drafts").fetchone()["drafts"]:
            conn.execute("DELETE FROM entry_draft")
        for table in (
            "allocation",
            "journal",
            "movement",
            "settlement",
            "document_line",
            "document",
            "master",
            "event",
        ):
            conn.execute("DELETE FROM " + table)
        conn.execute(
            "UPDATE business SET profile=%s,settings=%s,sequences=%s,next_id=greatest(next_id,%s)",
            (js(d["profile"]), js(d["settings"]), js(d["sequences"]), d["nextId"]),
        )
    else:
        if existing:
            raise ValueError("FM Solutions has already been imported. Its existing books are protected.")
        conn.execute(
            "INSERT INTO business(id,profile,settings,sequences,next_id,owner_id,imported) VALUES(%s,%s,%s,%s,%s,%s,%s)",
            (
                WORKSPACE_ID,
                js(d["profile"]),
                js(d["settings"]),
                js(d["sequences"]),
                d["nextId"],
                d.get("superAdminId"),
                fingerprint(snap),
            ),
        )
        for user in d["users"]:
            u = {k: user[k] for k in PUBLIC_USER}
            conn.execute(
                "INSERT INTO staff(id,username,details) VALUES(%s,%s,%s)", (u["id"], u["username"], js(u))
            )
    for kind in MASTERS:
        for r in d["masters"][kind]:
            conn.execute(
                "INSERT INTO master(kind,id,code,details) VALUES(%s,%s,%s,%s)",
                (kind, r["id"], r["code"], js(r)),
            )
    for doc in d["documents"]:
        write_source(conn, doc)
    for kind in ("audit", "login"):
        for r in reversed(d[kind]):
            conn.execute("INSERT INTO event(id,kind,details) VALUES(%s,%s,%s)", (r["id"], kind, js(r)))
    if conn.execute("SELECT 1 FROM fm_solutions_migration WHERE version='006_workspace_name'").fetchone():
        conn.execute("SELECT apply_fm_workspace_name()")
    rebuild(conn, d["settings"])
    if restore_by:
        add_event(conn, restore_by, "Restored workspace backup", business(conn)["profile"]["name"])
    return {
        "documents": len(d["documents"]),
        "by_kind": dict(Counter(doc["kind"] for doc in d["documents"])),
        "masters": sum(map(len, d["masters"].values())),
        "users": len(d["users"]),
    }


def import_file(conn, path, check):
    snap = json.loads(Path(path).read_bytes(), parse_float=Decimal)
    result = load_workspace(conn, snap)
    if check:
        conn.rollback()
    return result


def set_owner(conn, password):
    b = business(conn, lock=True)
    uid = b["owner_id"]
    if uid:
        u = conn.execute("SELECT details FROM staff WHERE id=%s", (uid,)).fetchone()["details"]
    else:
        from .db import new_id

        uid = new_id(conn, "user")
        username = "superadmin"
        suffix = 1
        while conn.execute("SELECT 1 FROM staff WHERE lower(username)=%s", (username,)).fetchone():
            suffix += 1
            username = f"superadmin{suffix}"
        u = {
            "id": uid,
            "name": b["profile"].get("owner") or "Shop owner",
            "username": username,
            "permissions": {},
            "role": "Super Admin",
            "active": True,
        }
    u.update(active=True, role="Super Admin")
    conn.execute(
        """INSERT INTO staff VALUES (%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET details=excluded.details,password_hash=excluded.password_hash""",
        (uid, u["username"], js(u), password_hash(password)),
    )
    conn.execute("UPDATE business SET owner_id=%s,revision=revision+1", (uid,))
    conn.execute("DELETE FROM sessions WHERE staff_id=%s", (uid,))
    add_event(conn, u, "Configured owner sign-in", u["username"])
    return u["username"]
