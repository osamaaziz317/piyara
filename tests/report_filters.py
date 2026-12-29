"""Check report labels and retained filters on a disposable PostgreSQL restore."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shop.books import Posting
from shop.db import business, connect, js, masters
from shop.reports import daily_summary, report


def check_cash_statement(conn):
    # Isolate the example from any cash or bank accounts in the restored books.
    for table in ("master", "document", "journal", "settlement", "movement"):
        conn.execute(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL) ON COMMIT DROP")
    for kind, key, fields in [
        ("cash", "till", {}),
        ("banks", "bank", {"openingBalance": 200, "openingType": "Credit"}),
        ("parties", "customer", {"accountType": "Customer", "openingBalance": 900}),
        ("items", "item", {}),
        ("warehouses", "warehouse", {}),
    ]:
        conn.execute(
            "INSERT INTO master(kind,id,code,details) VALUES (%s,%s,%s,%s)",
            (kind, key, key, js(dict(fields, id=key, code=key, name=key))),
        )
    engine = Posting(conn, {"decimalPrecision": 2})
    engine.opening()
    first, second, third = "2026-12-01", "2026-12-02", "2026-12-03"

    def post(seq, day, kind, *lines, **fields):
        doc = dict(id=str(seq), number=str(seq), order=seq, date=day, kind=kind, status="posted", **fields)
        if lines:
            doc["voucherLines"] = list(lines)
        conn.execute(
            """INSERT INTO document(id,kind,number,day,sequence,status,source)
               VALUES (%s,%s,%s,%s,%s,'posted',%s)""",
            (doc["id"], kind, doc["number"], day, seq, js(doc)),
        )
        conn.execute("UPDATE document SET posted=%s WHERE id=%s", (js(engine.post(doc)), doc["id"]))

    post(1, first, "counter", cashId="till", paid=20000, allowNegative=True,
         lines=[{"itemId": "item", "quantity": 1, "rate": 20000}])
    receipt = {"cashId": "till", "partyId": "customer"}
    post(2, first, "receipt", dict(receipt, amount=6000), dict(receipt, amount=4000))
    post(3, first, "payment", dict(receipt, amount=15000))
    post(4, first, "opening", {"accountId": "till", "amount": 50000, "openingType": "Debit"})
    post(5, second, "transfer", {"fromId": "till", "toId": "bank", "amount": 5000})
    post(6, second, "journal", {"debitId": "till", "creditId": "customer", "amount": 30},
         {"creditId": "till", "debitId": "customer", "amount": 10})
    post(7, "2026-12-04", "opening", {"accountId": "till", "amount": 50, "openingType": "Credit"})

    def statement(start, end, account="till"):
        filters = {"from": start, "to": end, "account": account}
        days = report(conn, {}, "cash-statement", filters)["days"]
        if account:
            assert days[-1]["closing"] == report(conn, {}, "account-ledger", filters)["closing"]
        for day in days:
            assert day["opening"] + day["received"] - day["paid"] == day["closing"]
        return days

    one, two = statement(first, second)
    assert (one["opening"], one["received"], one["paid"], one["closing"]) == (50000, 30000, 15000, 65000)
    assert [r["amount"] for r in one["receipts"]] == [20000, 6000, 4000]
    assert two["opening"] == 65000 and two["closing"] == 60020
    assert statement(second, second) == [two]
    quiet, = statement(third, third)
    assert quiet["opening"] == quiet["closing"] == 60020
    bank, = statement(first, second, "bank")
    assert bank["opening"] == -200 and bank["closing"] == 4800
    assert statement(first, second, "")[-1]["closing"] == 64820
    assert report(conn, {}, "cash-statement", {"from": first, "to": second})["days"] == [one, two]
    daily = daily_summary(conn, masters(conn), first)
    assert daily["closing"] == 65000 and daily["cashSales"] == 20000 and daily["collections"] == 10000
    assert daily["bank"] == -200 and daily["otherOut"] == 15000
    assert daily_summary(conn, masters(conn), second)["transfersOut"] == 5000
    later = statement(first, "2026-12-04")[-1]
    assert later["opening"] == later["closing"] == 59970 and not later["payments"]


def check(conn):
    b = business(conn, lock=True)
    m = masters(conn)
    unit = next(r for r in m["units"] if r.get("urdu"))
    item = m["items"][0]["id"]
    for reference in (unit["id"], unit["code"]):
        conn.execute(
            "UPDATE master SET details=jsonb_set(details,'{unit}',to_jsonb(%s::text)) WHERE kind='items' AND id=%s",
            (reference, item),
        )
        for kind in ("stock-summary", "stock-value", "item-ledger"):
            data = report(conn, b, kind, {})
            rows = data["items"] if kind == "item-ledger" else data["rows"]
            label = next(r["unitLabel"] for r in rows if r["id"] == item)
            assert label["name"] == unit["name"] and label["urdu"] == unit["urdu"], (reference, kind)

    unavailable = "qa-unavailable-warehouse"
    for kind in ("stock-summary", "stock-value", "item-ledger"):
        assert report(conn, b, kind, {"warehouse": unavailable}) == report(conn, b, kind, {})

    for kind in ("sale-details", "purchase-details"):
        base = report(conn, b, kind, {})
        assert base["rows"], kind
        stale = {"party": "qa-unavailable-party", "warehouse": unavailable}
        assert report(conn, b, kind, stale) == base, kind
        wrong_type = "Supplier" if kind == "sale-details" else "Customer"
        wrong_party = next(r["id"] for r in m["parties"] if r["accountType"] == wrong_type)
        assert report(conn, b, kind, {"party": wrong_party}) == base, kind
        posted = conn.execute(
            "SELECT posted FROM document WHERE id=%s",
            (next(r["id"] for r in base["rows"] if r["location"] and r["kind"] in ("sale", "purchase")),),
        ).fetchone()["posted"]
        valid = {"party": posted["partyId"], "warehouse": posted["warehouseId"]}
        filtered = report(conn, b, kind, valid)
        matching = conn.execute(
            "SELECT id FROM document WHERE id=ANY(%s) AND posted->>'partyId'=%s AND posted->>'warehouseId'=%s",
            ([r["id"] for r in base["rows"]], valid["party"], valid["warehouse"]),
        )
        assert filtered["selected"] == valid, kind
        assert {r["id"] for r in filtered["rows"]} == {r["id"] for r in matching}, kind
        for k, value in stale.items():
            wrong = {**valid, k: value}
            omitted = {**valid, k: ""}
            assert report(conn, b, kind, wrong) == report(conn, b, kind, omitted), (kind, k)


if __name__ == "__main__":
    with connect() as conn:
        if not conn.info.dbname.startswith("fm_solutions_verification_"):
            raise ValueError("Use a disposable verification database.")
        check(conn)
        check_cash_statement(conn)
        conn.rollback()
    print("Report labels, filters and daily cash balances passed.")
