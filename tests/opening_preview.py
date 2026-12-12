"""Verify the opening inventory preview against PostgreSQL postings."""

import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shop.books import OpeningPreview, preview_opening
from shop.commands import save_doc, save_master, settings_edit
from shop.db import business, connect, masters

USER = {"username": "qa", "name": "QA", "role": "Administrator"}


def exercise(conn):
    settings = settings_edit(conn, business(conn, lock=True), USER, {"negativeStock": True})

    def add_item(name):
        return save_master(
            conn, business(conn), USER, "items", {"name": name, "purchasePrice": 10, "salePrice": 50}
        )["id"]

    m = masters(conn)
    cash = next(r["id"] for r in m["cash"] if r["active"])
    warehouse = next(r["id"] for r in m["warehouses"] if r["active"])
    last = conn.execute("SELECT max(day) AS day FROM document").fetchone()["day"]

    def day(offset):
        return (last + timedelta(days=offset)).isoformat()

    def line(item, qty, rate):
        return {"itemId": item, "warehouseId": warehouse, "quantity": qty, "rate": rate}

    def counter(day, item, qty):
        return save_doc(
            conn,
            business(conn),
            USER,
            "counter",
            {
                "date": day,
                "cashId": cash,
                "warehouseId": warehouse,
                "paid": qty * 50,
                "lines": [line(item, qty, 50)],
            },
        )

    def opening(day, rows, old=None, extra=()):
        field = {"id": old["id"], "expectedUpdatedAt": old["updatedAt"]} if old else {}
        return save_doc(
            conn,
            business(conn),
            USER,
            "opening",
            {
                "date": day,
                "voucherLines": [*[dict(r, openingKind="inventory") for r in rows], *extra],
                **field,
            },
        )

    def preview(day, rows, old=None):
        # A preview may change in-memory layers, never the persisted layers or their IDs.
        def state():
            return conn.execute(
                """SELECT (SELECT last_value FROM movement_id_seq) AS movement_id,
                   (SELECT count(*) FROM movement) AS movements,
                   (SELECT count(*) FROM journal) AS entries,
                   (SELECT count(*) FROM document) AS documents,
                   (SELECT revision FROM business) AS revision"""
            ).fetchone()

        before = state()
        value = preview_opening(conn, settings, {"date": day, "id": old and old["id"], "lines": rows})
        assert before == state()
        return value

    item = add_item("QA opening preview negative layers")
    main_day = day(2)
    counter(main_day, item, 1)
    rows = [line(item, "0.5", 20), line(item, "0.75", 40)]
    assert preview(day(1), rows) == 40
    assert preview(main_day, rows) == 20
    cash_line = {"openingKind": "Cash", "accountId": cash, "amount": 7}
    voucher = opening(main_day, rows, extra=[cash_line])
    assert voucher["total"] == 27
    assert [v["total"] for v in voucher["voucherLines"]] == [5, 15, 7]

    updated_rows = [line(item, 1, 35)]
    assert preview(main_day, updated_rows, voucher) == 10
    updated = opening(main_day, updated_rows, old=voucher)
    assert updated["total"] == 10

    item = add_item("QA opening preview changed date")
    original = opening(day(3), [line(item, 2, 3)])
    intervening = counter(day(4), item, 2)
    assert intervening["movements"][0]["value"] == -6
    changes = [line(item, 1, 20)]
    assert preview(day(5), changes, original) == 10
    moved = opening(day(5), changes, old=original)
    assert moved["total"] == 10
    assert conn.execute("SELECT posted FROM document WHERE id=%s", (intervening["id"],)).fetchone()[
        "posted"
    ]["movements"][0]["value"] == -20
    assert preview(day(3), changes, moved) == 20
    assert opening(day(3), changes, old=moved)["total"] == 20

    item = add_item("QA opening preview linked return")
    original = opening(day(6), [line(item, 1, 3)])
    sale = counter(day(7), item, 1)
    supplier = next(r["id"] for r in m["parties"] if r["active"] and r["accountType"] == "Supplier")
    save_doc(
        conn,
        business(conn),
        USER,
        "purchase",
        {"date": day(8), "partyId": supplier, "warehouseId": warehouse, "lines": [line(item, 1, 100)]},
    )
    refund = save_doc(
        conn,
        business(conn),
        USER,
        "sale-return",
        {
            "date": day(9),
            "cashId": cash,
            "warehouseId": warehouse,
            "reference": sale["number"],
            "paid": 50,
            "lines": [line(item, 1, 50)],
        },
    )
    assert refund["referenceInvoiceId"] == sale["id"]
    assert refund["movements"][0]["value"] == 3
    replay = OpeningPreview(conn, settings, (date.fromisoformat(day(6)), original["order"]))
    replay.replay_before((date.fromisoformat(day(10)), original["order"]))
    assert replay.replayed[sale["id"]]["movements"][0]["value"] == -10
    assert replay.replayed[refund["id"]]["movements"][0]["value"] == 10
    assert preview(day(10), [line(item, 1, 20)], original) == 20
    assert opening(day(10), [line(item, 1, 20)], old=original)["total"] == 20
    saved_refund = conn.execute("SELECT posted FROM document WHERE id=%s", (refund["id"],)).fetchone()
    assert saved_refund["posted"]["movements"][0]["value"] == 10
    conn.rollback()


def exercise_read_only(conn):
    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    m = masters(conn)
    item = next(r["id"] for r in m["items"] if r["active"])
    warehouse = next(r["id"] for r in m["warehouses"] if r["active"])
    first = conn.execute("SELECT min(day) AS day FROM document").fetchone()["day"]
    draft = {
        "date": (first - timedelta(days=1)).isoformat(),
        "lines": [{"itemId": item, "warehouseId": warehouse, "quantity": "0.0625", "rate": "0.7192"}],
    }
    assert preview_opening(conn, business(conn)["settings"], draft) == Decimal("0.0450")
    conn.rollback()


if __name__ == "__main__":
    with connect() as conn:
        if not conn.info.dbname.startswith("fm_solutions_verification_"):
            raise ValueError("Use a disposable verification database.")
        exercise_read_only(conn)
        exercise(conn)
    print("Read-only opening previews matched new, edited, backdated, and repriced PostgreSQL postings.")
