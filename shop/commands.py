"""Validated changes to the shop's books. Caller holds the business row lock."""

import re
from datetime import UTC, datetime

from .books import (
    RETURN_INVOICE_KINDS,
    WALK_IN_ACCOUNT,
    WALK_IN_KINDS,
    allocation_parties,
    invoice_party,
    number,
    rounded,
    rebuild,
    trade_totals,
    valid_date,
    write_source,
)
from .db import FINANCIAL, MASTERS, TITLES, add_event, js, masters, new_id
from .queries import balances, visible
from .security import ACCESS_PAGES, ACTIONS, SECTIONS, document_section, financial, password_hash, require

MASTER_PREFIX = {
    "customers": "C",
    "suppliers": "S",
    "parties": "A",
    "items": "IT",
    "cities": "CITY",
    "categories": "CAT",
    "units": "UN",
    "groups": "GR",
    "warehouses": "WH",
    "cash": "CA",
    "banks": "BA",
    "methods": "PM",
    "salesmen": "SM",
}
PARTY_PREFIX = {"Customer": "C", "Supplier": "S", "Expense": "E", "Income": "R"}
COMMON = ("code", "name", "urdu", "active")
EXTRAS = {
    "parties": "country phone cityCode address accountType groupId openingBalance openingType creditLimit paymentTerms remarks",
    "items": "category unit purchasePrice salePrice openingStock minimumStock barcode description",
    "cities": "country",
    "warehouses": "cityCode",
    "salesmen": "phone remarks",
    "cash": "openingBalance openingType remarks",
    "banks": "openingBalance openingType bankName accountNumber remarks",
}
MASTER_REFERENCES = {
    "parties": (("groupId", "groups", "account group"), ("cityCode", "cities", "city")),
    "items": (
        ("category", "categories", "item category"),
        ("unit", "units", "unit of measurement"),
        ("openingWarehouseId", "warehouses", "warehouse"),
    ),
    "warehouses": (("cityCode", "cities", "city"),),
}
LINE = [
    "partyId",
    "cashId",
    "accountId",
    "warehouseId",
    "methodId",
    "itemId",
    "debitId",
    "creditId",
    "fromId",
    "toId",
    "reference",
    "narration",
    "openingKind",
    "openingType",
    "carryForward",
    "amount",
    "quantity",
    "rate",
]


def picked(source, keys):
    return {k: source[k] for k in keys if k in source}


def stamp():
    return datetime.now(UTC).isoformat()


def metadata(user, old=None):
    t = stamp()
    out = {"updatedAt": t, "updatedBy": user["username"], "updatedByName": user["name"]}
    if not old:
        out.update(createdAt=t, createdBy=user["username"], createdByName=user["name"])
    return out


def check_version(row, expected):
    if row and row.get("updatedAt") != expected:
        raise ValueError("This record changed in another window. Reopen it before saving.")


def next_number(conn, b, kind):
    n = int(b["sequences"].get(kind, 0))
    prefix = b["settings"]["numbering"][kind]
    while True:
        n += 1
        label = f"{prefix}-{n}"
        if not conn.execute("SELECT 1 FROM document WHERE lower(number)=lower(%s)", (label,)).fetchone():
            return n, label


def next_code(conn, kind, typ=None):
    category = "parties" if kind in ("customers", "suppliers") else kind
    prefix = PARTY_PREFIX.get(typ, "A") if kind == "parties" else MASTER_PREFIX[kind]
    n = 0
    for r in conn.execute("SELECT code FROM master WHERE kind=%s", (category,)):
        match = re.fullmatch(re.escape(prefix) + r"-(\d{1,12})", r["code"], re.IGNORECASE)
        if match:
            n = max(n, int(match[1]))
    return f"{prefix}-{n + 1}"


def used(conn, kind, row):
    m = masters(conn)
    rid = row["id"]
    if row.get("openingBalance") or row.get("openingStock"):
        return True
    for collection, fields in MASTER_REFERENCES.items():
        for key, target, _ in fields:
            if target == kind and any(r.get(key) in (rid, row["code"]) for r in m[collection]):
                return True
    keys = {
        "items": ["itemId"],
        "parties": ["partyId", "accountId", "debitId", "creditId"],
        "cash": ["cashId", "accountId", "debitId", "creditId", "toId", "fromId"],
        "banks": ["cashId", "accountId", "debitId", "creditId", "toId", "fromId"],
        "warehouses": ["warehouseId"],
        "salesmen": ["salesmanId", "partyId"],
        "methods": ["methodId"],
    }.get(kind, [])
    for d in conn.execute("SELECT original FROM source_document") if keys else []:
        doc = d["original"]
        if any(
            r.get(k) in (rid, "@salesman:" + rid)
            for r in [doc, *doc.get("lines", []), *doc.get("voucherLines", [])]
            for k in keys
        ):
            return True
    return False


def save_master(conn, b, u, kind, v, remove=False):
    category = "parties" if kind in ("suppliers", "customers") else kind
    if category not in MASTERS:
        raise ValueError("Unknown master type.")
    rid = v.get("id")
    require(u, "coding", "delete" if remove else "edit" if rid else "add", page=category)
    m = masters(conn)
    old = next((r for r in m[category] if r["id"] == rid), None)
    if rid and not old:
        raise ValueError("Record no longer exists.")
    check_version(old, v.get("expectedUpdatedAt"))
    if remove:
        if used(conn, category, old):
            raise ValueError("This record has history. Mark it inactive.")
        conn.execute("DELETE FROM master WHERE kind=%s AND id=%s", (category, rid))
        add_event(conn, u, "Deleted master", old["code"], old)
        rebuild(conn, b["settings"])
        return
    r = {
        **(old or {}),
        **picked(v, (*COMMON, *EXTRAS.get(category, "").split())),
        "id": rid or new_id(conn, category),
    }
    r.update(
        name=str(r.get("name", "")).strip(), urdu=str(r.get("urdu", "")).strip(), active=r.get("active", True)
    )
    r["code"] = str(r.get("code") or next_code(conn, kind, r.get("accountType"))).strip()
    if not r["code"] or len(r["code"]) > 32 or not 1 <= len(r["name"]) <= 160:
        raise ValueError("Enter a valid name and code.")
    for other in m[category]:
        if other["id"] == r["id"]:
            continue
        for k in ("name", "urdu", "code"):
            if r[k] and r[k].casefold() == str(other.get(k, "")).casefold():
                raise ValueError(f"This {k} is already in use.")
    if category == "parties":
        typ = {"customers": "Customer", "suppliers": "Supplier"}.get(kind, r.get("accountType", "Customer"))
        if typ not in (*PARTY_PREFIX, "Asset", "Liability", "Equity", "Other"):
            raise ValueError("Invalid account type.")
        if old and old["accountType"] != typ and used(conn, category, old):
            raise ValueError("Account type is in use.")
        r["accountType"] = typ
        r["creditLimit"] = number(r.get("creditLimit"))
        if r.get("paymentTerms") is not None:
            r["paymentTerms"] = integer(r["paymentTerms"], 3650)
    if category in ("parties", "cash", "banks"):
        if not financial(u) and number(v.get("openingBalance")):
            raise PermissionError("Opening balance access denied.")
        if financial(u):
            r.update(
                openingBalance=number(r.get("openingBalance")),
                openingType="Credit" if str(r.get("openingType")).lower() == "credit" else "Debit",
            )
        else:
            r.update(
                openingBalance=(old or {}).get("openingBalance", 0),
                openingType=(old or {}).get("openingType", "Debit"),
            )
    if category == "items":
        for k in ("openingStock", "purchasePrice", "salePrice", "minimumStock"):
            r[k] = number(r.get(k))
        if r.get("barcode") and any(
            i["id"] != r["id"] and i.get("barcode") == r["barcode"] for i in m["items"]
        ):
            raise ValueError("Barcode is already used.")
        r["openingRate"] = (
            old.get("openingRate", old["purchasePrice"])
            if old and old.get("openingStock")
            else r["purchasePrice"]
        )
        r["openingWarehouseId"] = (old or {}).get("openingWarehouseId") or next(
            (w["id"] for w in m["warehouses"] if w["active"]), None
        )
    for key, target, label in MASTER_REFERENCES.get(category, ()):
        value = r.get(key)
        if value not in (None, "") and not any(
            value in (choice["id"], choice["code"]) for choice in m[target]
        ):
            raise ValueError(f"Select an existing {label}.")
    if old and category in ("parties", "cash", "banks", "items") and not v.get("confirmDuplicate"):
        stock = category == "items"
        field = "openingStock" if stock else "openingBalance"
        if r.get(field) and (r[field] != old.get(field) or r.get("openingType") != old.get("openingType")):
            table, col = ("movement", "item") if stock else ("journal", "account")
            if conn.execute(
                f"""SELECT 1 FROM {table} j JOIN document d ON d.id=j.document_id
                    WHERE j.{col}=%s AND d.kind='opening' AND d.status='posted' LIMIT 1""", (rid,)
            ).fetchone():
                raise ValueError("Possible duplicate. An opening voucher already exists for this record. Both amounts will be added.")
    change = metadata(u, old)
    r.update(change)
    conn.execute(
        """INSERT INTO master(kind,id,code,details) VALUES(%s,%s,%s,%s) ON CONFLICT(kind,id) DO UPDATE SET code=excluded.code,details=excluded.details""",
        (category, r["id"], r["code"], js(r)),
    )
    if old and old["code"] != r["code"] and old["code"] != old["id"]:
        # Some imported records store a code in place of its stable ID.
        for collection, fields in MASTER_REFERENCES.items():
            for key, target, _ in fields:
                if target == category:
                    conn.execute(
                        """UPDATE master SET details=jsonb_set(details,%s,%s) || %s
                        WHERE kind=%s AND details->>%s=%s""",
                        ([key], js(r["code"]), js(change), collection, key, old["code"]),
                    )
    rebuild(conn, b["settings"])
    add_event(conn, u, "Edited master" if old else "Created master", r["code"], old, r)
    return r if financial(u) else dict(r, openingBalance=0)


def references(conn, d, m, old=None):
    if d["kind"] in WALK_IN_KINDS and d.get("partyId") == WALK_IN_ACCOUNT:
        d.pop("partyId")
    categories = {
        "partyId": "parties",
        "cashId": "cash",
        "accountId": "accounts",
        "warehouseId": "warehouses",
        "methodId": "methods",
        "itemId": "items",
        "debitId": "accounts",
        "creditId": "accounts",
        "fromId": "cash",
        "toId": "cash",
        "salesmanId": "salesmen",
    }
    choices = {**m, "cash": m["cash"] + m["banks"], "accounts": m["parties"] + m["cash"] + m["banks"]}
    if d["kind"] == "payment":
        choices["parties"] = m["parties"] + [dict(r, id="@salesman:" + r["id"]) for r in m["salesmen"]]
    previous = [old or {}, *(old or {}).get("voucherLines", []), *(old or {}).get("lines", [])]
    for r in [d, *d.get("voucherLines", []), *d.get("lines", [])]:
        for k, collection in categories.items():
            if r.get(k) and not any(
                a["id"] == r[k] and (a.get("active", True) or any(v.get(k) == r[k] for v in previous))
                for a in choices[collection]
            ):
                raise ValueError(f"Select an available {collection} record.")
        if r is d and "voucherLines" in d:
            continue
        if d["kind"] in ("receipt", "payment") and not r.get("methodId"):
            raise ValueError("Select a payment method.")
        if d["kind"] == "receipt":
            r["reference"] = str(r.get("reference") or "").strip()
            r["carryForward"] = r.get("carryForward", True) not in (False, "no")
        if r.get("reference") and d["kind"] in ("receipt", "sale-return", "purchase-return"):
            target = conn.execute(
                "SELECT id,kind,day,sequence,source,status FROM document WHERE lower(number)=lower(%s)",
                (r["reference"],),
            ).fetchone()
            if not target and d["kind"] == "receipt":
                if not any(p.get("reference") == r["reference"] and p.get("partyId") == r.get("partyId")
                           for p in previous):
                    raise ValueError("Invoice not found. Choose an unpaid bill or put other details in Narration.")
            if target:
                kinds = RETURN_INVOICE_KINDS.get(d["kind"], ("sale", "counter"))
                if (
                    target["kind"] not in kinds
                    or target["status"] != "posted"
                    or invoice_party(target["source"]) != invoice_party(r)
                    or (target["day"].isoformat(), target["sequence"]) >= (d["date"], d["order"])
                ):
                    raise ValueError("Select an earlier invoice for this party.")
                r["referenceInvoiceId"] = target["id"]


def warn_duplicate(conn, doc, m):
    kind = doc["kind"]
    if kind == "opening":
        seen = set()
        for line in doc.get("voucherLines", [doc]):
            stock = str(line.get("openingKind")).lower() == "inventory"
            key = line.get("itemId") if stock else line.get("accountId") or line.get("partyId") or line.get("cashId")
            if not key:
                continue
            table, col = ("movement", "item") if stock else ("journal", "account")
            if key in seen or conn.execute(
                f"""SELECT 1 FROM {table} j LEFT JOIN document d ON d.id=j.document_id
                    WHERE j.{col}=%s AND (j.document_id IS NULL OR
                      (d.kind='opening' AND d.status='posted' AND d.id<>%s)) LIMIT 1""", (key, doc["id"])
            ).fetchone():
                name = next((a["name"] for group in ("cash","banks","parties","items")
                             for a in m[group] if a["id"] == key), key)
                raise ValueError(f"Possible duplicate. {name} already has an opening entry. Both amounts will be added.")
            seen.add(key)
    elif kind in ("receipt", "payment"):
        seen = set()
        for line in doc.get("voucherLines", [doc]):
            key = line.get("partyId"), rounded(number(line.get("amount")), doc["precision"])
            if key in seen:
                raise ValueError(f"Possible duplicate. The same party has two lines for {key[1]} in this voucher.")
            seen.add(key)
    elif kind not in FINANCIAL and doc.get("partyId") and doc.get("lines"):
        total = trade_totals(doc, doc["precision"])["total"]
        match = conn.execute(
            """SELECT number FROM document WHERE day=%s AND kind=%s AND id<>%s AND status='posted'
               AND source->>'partyId'=%s AND (posted->>'total')::numeric=%s LIMIT 1""",
            (doc["date"], kind, doc["id"], doc["partyId"], total),
        ).fetchone()
        if match:
            raise ValueError(f"Possible duplicate. {match['number']} already has the same date, party and amount ({total}).")


def save_doc(conn, b, u, kind, v, cancel=False):
    rid = v.get("id")
    record = (
        conn.execute("SELECT original,posted FROM source_document WHERE id=%s", (rid,)).fetchone()
        if rid
        else None
    )
    if rid and not record:
        raise ValueError("Document no longer exists.")
    old = record["original"] if record else None
    if cancel:
        kind = old["kind"]
    if kind not in TITLES or (old and old["kind"] != kind):
        raise ValueError("Unknown document type.")
    require(u, document_section(kind), "delete" if cancel else "edit" if old else "add", page=kind)
    check_version(old, v.get("expectedUpdatedAt"))
    if old and old["status"] != "posted":
        raise ValueError("This document was cancelled.")
    settings = b["settings"]
    if cancel:
        doc = dict(old, **metadata(u, old), status="cancelled", cancelledDocument=record["posted"])
        doc.update(cancelledAt=doc["updatedAt"], cancelledBy=u["username"], cancelledByName=u["name"])
    else:
        doc = dict(old or {}, **metadata(u, old))
        doc.update(picked(v, (*LINE, "salesmanId", "paid", "discount", "terms")))
        doc["date"] = valid_date(v["date"])
        if not old:
            sequence, label = next_number(conn, b, kind)
            counters = {**b["sequences"], kind: sequence}
            conn.execute("UPDATE business SET sequences=%s", (js(counters),))
            order = conn.execute("SELECT coalesce(max(sequence),0)+1 n FROM document").fetchone()["n"]
            doc.update(
                id=new_id(conn, "document"),
                number=label,
                kind=kind,
                order=order,
                status="posted",
                precision=settings["decimalPrecision"],
                valuation=settings["stockValuation"],
                breakageTreatment=settings["breakageTreatment"],
            )
        doc["allowNegative"] = settings["negativeStock"]
        doc.setdefault("precision", settings["decimalPrecision"])
        if old and "voucherLines" in v:
            for field in LINE:
                doc.pop(field, None)
        doc.pop("referenceInvoiceId", None)
        m = masters(conn)
        if kind in FINANCIAL:
            if conn.execute(
                "SELECT 1 FROM document WHERE kind=%s AND day=%s AND id<>%s AND status='posted'", (kind, doc["date"], doc["id"])
            ).fetchone():
                raise ValueError("This voucher type already exists on this date.")
            if "voucherLines" in v:
                doc["voucherLines"] = [picked(l, LINE) for l in v["voucherLines"]]
        else:
            costs = {r["id"]: r.get("purchasePrice", 0) for r in m["items"]}
            prior = (old or {}).get("lines", [])
            doc["lines"] = []
            for i, l in enumerate(v.get("lines", [])):
                basis = (
                    prior[i].get("costBasis")
                    if i < len(prior) and prior[i]["itemId"] == l["itemId"]
                    else None
                )
                doc["lines"].append(
                    dict(
                        picked(l, ("itemId", "quantity", "rate", "discount", "tax")),
                        costBasis=costs.get(l["itemId"]) if basis is None else basis,
                    )
                )
            if doc.get("terms") == "":
                doc["terms"] = None
            if kind == "counter":
                total = trade_totals(doc, doc["precision"])["total"]
                tendered = rounded(number(doc.get("paid")), doc["precision"])
                doc["paid"] = min(total, tendered)
                doc["tendered"] = tendered
                doc["change"] = tendered - doc["paid"]
        references(conn, doc, m, old)
        if not v.get("confirmDuplicate"):
            warn_duplicate(conn, doc, m)
        if kind not in FINANCIAL and not doc.get("warehouseId"):
            doc["warehouseId"] = next((w["id"] for w in m["warehouses"] if w["active"]), None)
    previous_balance = (
        balances(conn).get(doc.get("partyId"), 0) if kind in ("sale", "counter") and not cancel else 0
    )
    write_source(conn, doc)
    start = (
        min((old["date"], old["order"]), (doc["date"], doc["order"])) if old else (doc["date"], doc["order"])
    )
    rebuild(conn, settings, start, allocation_parties(old) | allocation_parties(doc))
    posted = conn.execute("SELECT posted FROM document WHERE id=%s", (doc["id"],)).fetchone()["posted"]
    if not cancel and kind in ("sale", "counter") and posted["balance"] > 0:
        party = next(r for r in m["parties"] if r["id"] == doc["partyId"])
        limit = party.get("creditLimit") or settings["creditLimit"]
        current = balances(conn).get(party["id"], 0)
        if limit and current > limit and current > previous_balance:
            raise ValueError("This sale exceeds the party credit limit.")
    add_event(
        conn,
        u,
        "Cancelled document" if cancel else "Edited document" if old else "Posted document",
        doc["number"],
        record["posted"] if record else None,
        posted,
    )
    return visible(posted, u)


def integer(value, maximum):
    v = number(value, maximum=maximum)
    if v != int(v):
        raise ValueError("Enter a whole number.")
    return int(v)


def settings_edit(conn, b, u, values, profile=False):
    require(u, "setup")
    field = "profile" if profile else "settings"
    before = b[field]
    r = dict(before, **picked(values, before.keys()))
    if profile:
        r["id"] = before["id"]
        if not str(r["name"]).strip():
            raise ValueError("Enter a business name.")
        match = re.fullmatch(r"(\d{4})[–/-](\d{4})", r["financialYear"])
        if not match or int(match[1]) + 1 != int(match[2]):
            raise ValueError("Enter a one-year financial period.")
    else:
        for k, maxval in [("decimalPrecision", 4), ("sessionTimeout", 1440), ("paymentTerms", 3650)]:
            r[k] = integer(r[k], maxval)
        r["creditLimit"] = number(r["creditLimit"])
        r["currency"] = str(r["currency"]).upper()
        if not re.fullmatch("[A-Z]{3}", r["currency"]):
            raise ValueError("Invalid currency.")
        for k, opts in {
            "stockValuation": ["weightedAverage", "fifo"],
            "breakageTreatment": ["separate", "expense"],
            "invoiceFormat": ["standard", "compact"],
            "purchasePriceDefault": ["item", "manual"],
            "salePriceDefault": ["item", "manual"],
        }.items():
            if r[k] not in opts:
                raise ValueError("Invalid business preference.")
        if any(not re.fullmatch("[A-Z0-9][A-Z0-9-]{0,9}", r["numbering"].get(k, "")) for k in TITLES):
            raise ValueError("Invalid document prefix.")
    conn.execute(f"UPDATE business SET {field}=%s", (js(r),))
    if not profile and before["negativeStock"] and not r["negativeStock"]:
        rebuild(conn, r)
    add_event(conn, u, "Updated business " + field, b["profile"]["name"], before, r)
    return r


def save_user(conn, b, u, v):
    require(u, "setup")
    rid = v.get("id")
    row = conn.execute("SELECT * FROM staff WHERE id=%s", (rid,)).fetchone() if rid else None
    if rid and (not row or rid == b["owner_id"]):
        raise ValueError("This account cannot be edited here.")
    before = row["details"] if row else None
    r = {
        **(before or {}),
        **picked(v, ("username", "name", "role", "active", "permissions")),
        "id": rid or new_id(conn, "user"),
    }
    if (
        r.get("role") not in ("Administrator", "Clerk")
        or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]{0,49}", r["username"])
        or not r["name"].strip()
    ):
        raise ValueError("Invalid staff details.")
    r["active"] = bool(r.get("active", True))
    grants = r.get("permissions", {})
    r["permissions"] = {}
    if r["role"] == "Clerk":
        previous_grants = before.get("permissions", {}) if before else {}
        for section in SECTIONS:
            section_grants = grants.get(section, {})
            permissions = {action: bool(section_grants.get(action)) for action in ACTIONS}
            if section in ACCESS_PAGES:
                previous_section = previous_grants.get(section, {})
                pages = section_grants.get("pages")
                if not isinstance(pages, list):
                    pages = previous_section.get("pages")
                if isinstance(pages, list):
                    permissions["pages"] = [page for page in ACCESS_PAGES[section] if page in pages]
                else:
                    enabled = section_grants.get("enabled")
                    if not isinstance(enabled, bool):
                        enabled = previous_section.get("enabled")
                    if isinstance(enabled, bool):
                        permissions["enabled"] = enabled
            r["permissions"][section] = permissions
    encoded = row["password_hash"] if row else None
    if v.get("password"):
        if rid == u["id"]:
            raise ValueError("Use Change password for your own account.")
        encoded = password_hash(v["password"])
    if r["active"] and not encoded:
        raise ValueError("Set a password for this account.")
    conn.execute(
        """INSERT INTO staff VALUES(%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET username=excluded.username,details=excluded.details,password_hash=excluded.password_hash""",
        (r["id"], r["username"], js(r), encoded),
    )
    conn.execute("DELETE FROM sessions WHERE staff_id=%s", (r["id"],))
    add_event(conn, u, "Updated user" if before else "Created user", r["username"], before, r)
    return r
