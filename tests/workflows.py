"""Run against a disposable restored FM Solutions test database; never use the shop DB."""

import os
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shop import api
from shop.db import business, connect
from shop.importer import set_owner


def main():
    with connect() as conn:
        name = conn.info.dbname
        if not (os.environ.get("FM_SOLUTIONS_DATABASE_URL") and name.startswith("fm_solutions_verification_")):
            raise RuntimeError("Use an explicitly configured disposable fm_solutions_verification_ database.")
        password = secrets.token_urlsafe(24)
        owner = set_owner(conn, password)

    def invoke(op, *args, t="", key=None, rev=None):
        return api.request({"op": op, "args": list(args), "key": str(key or uuid4()), "revision": rev}, t)

    _resp, status, token = invoke("signIn", "FM-001", owner, password, True)
    assert status == 200

    def get(op, *args):
        return invoke(op, *args, t=token)[0]["value"]

    def change(op, *args):
        rev = get("bootstrap")["revision"]
        return invoke(op, *args, t=token, rev=rev)[0]["value"]

    snap = get("snapshot")
    client = next(
        p["id"] for p in snap["data"]["masters"]["parties"] if p["active"] and p["accountType"] == "Customer"
    )
    item = next(r for r in get("list", "items") if r["active"] and r["stock"] > 2)
    warehouse = next(
        w["id"]
        for w in get("list", "warehouses")
        if w["active"] and get("stockFor", item["id"], w["id"]) >= 2
    )
    cash = get("list", "cash")[0]["id"]
    method = get("list", "methods")[0]["id"]
    voucher_dates = {d["date"] for d in snap["data"]["documents"] if d["kind"] == "receipt"}
    from datetime import date, timedelta

    day = date.today()
    while day.isoformat() in voucher_dates:
        day += timedelta(days=1)
    d = day.isoformat()
    opening = get("stockFor", item["id"], warehouse)
    sale = {
        "date": d,
        "partyId": client,
        "warehouseId": warehouse,
        "paid": 0,
        "discount": 0,
        "lines": [{"itemId": item["id"], "quantity": 1, "rate": 100, "discount": 0, "tax": 0}],
    }
    key = uuid4()
    rev = get("bootstrap")["revision"]

    def save():
        return invoke("saveDocument", "sale", sale, t=token, key=key, rev=rev)[0]["value"]

    with ThreadPoolExecutor(2) as pool:
        a, b = [f.result() for f in [pool.submit(save), pool.submit(save)]]
    assert a["id"] == b["id"] and get("stockFor", item["id"], warehouse) == opening - 1
    try:
        invoke("saveDocument", "sale", sale, t=token, rev=rev)
    except api.Conflict:
        pass
    else:
        raise AssertionError("Stale revision accepted")
    bad = dict(sale, lines=[dict(sale["lines"][0], quantity=10000000)])
    failed_rev = get("bootstrap")["revision"]
    try:
        change("saveDocument", "sale", bad)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid stock posted")
    assert get("bootstrap")["revision"] == failed_rev
    v = change(
        "saveDocument",
        "receipt",
        {
            "date": d,
            "voucherLines": [
                {
                    "partyId": client,
                    "cashId": cash,
                    "methodId": method,
                    "amount": 40,
                    "reference": a["number"],
                }
            ],
        },
    )
    ledger = get("ledger", client, {"from": d, "to": d})
    assert get("registerTotals", d, None)["receipt"] == 40
    assert get("registerTotals", d, v["id"])["receipt"] == 0
    rates = get("itemRates", "sale", [item["id"]], client, warehouse, d, None)[item["id"]]
    assert rates["stock"] == opening - 1 and rates["party"] == rates["sale"] == {"date": d, "rate": 100}
    assert "party" not in get("itemRates", "sale", [item["id"]], "", warehouse, d, None)[item["id"]]
    assert next(i["outstanding"] for i in ledger["invoices"] if i["id"] == a["id"]) == 60
    for kind in (
        "cash-statement",
        "stock-summary",
        "stock-value",
        "item-ledger",
        "cash-recovery",
        "account-ledger",
        "profit-loss",
        "trial-balance",
        "sub-trial-balance",
        "voucher-printing",
        "sale-details",
        "purchase-details",
    ):
        get("reportData", kind, {"from": d, "to": d})
    change("cancelDocument", v["id"], v["updatedAt"])
    # A cancelled receipt must not block its replacement. Bad bill numbers
    # must not silently settle another invoice.
    line = {"partyId": client, "cashId": cash, "methodId": method, "amount": 140}
    def receipt(reference):
        return change("saveDocument", "receipt", {
            "date": d, "voucherLines": [dict(line, reference=reference, carryForward=True)]
        })
    try:
        receipt("SC-invalid-number")
    except ValueError as error:
        assert "Invoice not found" in str(error)
    else:
        raise AssertionError("Unknown invoice was accepted")
    replacement = receipt(a["number"])
    assert not any(row["number"] == a["number"] for row in get("entryParty", "receipt", client, d, None)["bills"])
    assert any(row["number"] == a["number"] for row in get("entryParty", "receipt", client, d, replacement["id"])["bills"])
    try:
        change("saveDocument", "sale", sale)
    except ValueError as error:
        assert "Possible duplicate" in str(error)
    else:
        raise AssertionError("No warning for a duplicate sale")
    extra = change("saveDocument", "sale", dict(sale, confirmDuplicate=True))
    after = get("ledger", client, {"from": d, "to": d})
    assert next(i["outstanding"] for i in after["invoices"] if i["id"] == extra["id"]) == 60
    change("cancelDocument", extra["id"], extra["updatedAt"])
    change("cancelDocument", replacement["id"], replacement["updatedAt"])
    change("cancelDocument", a["id"], a["updatedAt"])
    draft = dict(sale, partyId="", cashId=cash, paid=150, printNames=True)
    rev_before = get("bootstrap")["revision"]
    version = get("saveDraft", "counter", None, draft)
    assert get("entryDraft", "counter")["draft"] == draft
    assert get("bootstrap")["revision"] == rev_before
    previous = version
    version = get("saveDraft", "counter", previous, draft)
    try:
        get("saveDraft", "counter", previous, None)
    except api.Conflict:
        pass
    else:
        raise AssertionError("A stale window discarded a newer draft")
    assert get("entryDraft", "counter")["version"] == version
    counter = change("saveDocument", "counter", dict(draft, draftVersion=version))
    assert counter["paid"] == 100 and counter["change"] == 50 and counter["balance"] == 0
    assert counter["printNames"][item["id"]]["name"] == item["name"]
    saved = get("browse", {"id": counter["id"], "printNames": True})["rows"][0]
    assert saved["printNames"] == counter["printNames"]
    assert "printNames" not in get("browse", {"id": counter["id"]})["rows"][0]
    assert get("entryDraft", "counter") is None
    change("cancelDocument", counter["id"], counter["updatedAt"])
    duplicated = {"date": d, "voucherLines": [line, line]}
    try:
        change("saveDocument", "receipt", duplicated)
    except ValueError as error:
        assert "Possible duplicate" in str(error)
    else:
        raise AssertionError("Two identical receipts were posted without warning")
    assert get("stockFor", item["id"], warehouse) == opening
    assert get("trialBalance")["debit"] == get("trialBalance")["credit"]
    # Disconnect during a real PostgreSQL transaction before commit.
    from shop import commands

    conn = connect()
    before_count = len(get("snapshot")["data"]["documents"])
    try:
        identity = conn.execute("SELECT details FROM staff WHERE username=%s", (owner,)).fetchone()["details"]
        commands.save_doc(conn, business(conn, lock=True), identity, "sale", sale)
    finally:
        conn.close()
    assert (
        len(get("snapshot")["data"]["documents"]) == before_count
        and get("stockFor", item["id"], warehouse) == opening
    )
    clerk = change(
        "saveUser",
        {
            "name": "Verification clerk",
            "username": "qa" + secrets.token_hex(4),
            "role": "Clerk",
            "password": password,
            "active": True,
            "permissions": {},
        },
    )
    _, _, ct = invoke("signIn", "FM-001", clerk["username"], password, False)
    try:
        invoke("snapshot", t=ct)
    except PermissionError:
        pass
    else:
        raise AssertionError("Clerk could export the books")
    change("restore", snap)
    assert len(get("snapshot")["data"]["documents"]) == len(snap["data"]["documents"])
    print(
        "Passed save and retry, stale edit, rollback, credit sale, partial receipt, cancellation, reports, clerk permissions and restore."
    )


if __name__ == "__main__":
    main()
