"""Verify linked walk-in Counter Sale returns and rollback against a disposable PostgreSQL restore."""

import sys
from datetime import timedelta
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shop.books import WALK_IN_ACCOUNT
from shop.commands import save_doc, save_master
from shop.db import business, connect, masters
from shop.importer import load_workspace, snapshot
from shop.queries import balances, stocks

USER = {"username": "qa", "name": "QA", "role": "Administrator"}


def expect_error(conn, operation, text):
    try:
        with conn.transaction():
            operation()
    except ValueError as error:
        assert text in str(error), str(error)
    else:
        raise AssertionError(f"Expected {text!r}")


def exercise(conn):
    if not conn.info.dbname.startswith("fm_solutions_verification_"):
        raise ValueError("Use a disposable verification database.")
    b = business(conn, lock=True)
    customer = save_master(conn, b, USER, "customers", {"name": "QA Walk-in customer"})["id"]
    supplier = save_master(conn, b, USER, "suppliers", {"name": "QA Walk-in supplier"})["id"]
    item = save_master(conn, b, USER, "items", {"name": "QA Walk-in stock", "purchasePrice": 200})["id"]
    m = masters(conn)
    cash, warehouse = (next(r["id"] for r in m[k] if r["active"]) for k in ("cash", "warehouses"))
    day = (conn.execute("SELECT max(day) AS day FROM document").fetchone()["day"] + timedelta(days=1)).isoformat()

    def save(kind, quantity, rate, **fields):
        return save_doc(
            conn,
            business(conn),
            USER,
            kind,
            {"date": day, "warehouseId": warehouse,
             "lines": [{"itemId": item, "quantity": quantity, "rate": rate}], **fields},
        )

    def linked(doc, quantity, paid, **fields):
        return save("sale-return", quantity, 20, reference=doc["number"], paid=paid, cashId=cash, **fields)

    def original(rid):
        return conn.execute("SELECT original FROM source_document WHERE id=%s", (rid,)).fetchone()["original"]

    def journal(doc, account):
        return conn.execute(
            "SELECT debit, credit FROM journal WHERE document_id=%s AND account=%s", (doc["id"], account)
        ).fetchone()

    def update(doc, quantity, paid, **fields):
        return save(
            doc["kind"], quantity, 20, paid=paid, id=doc["id"], expectedUpdatedAt=doc["updatedAt"], **fields
        )

    save("purchase", 20, 12, partyId=supplier)
    sold = save("counter", 4, 20, cashId=cash, paid=80)
    sold_empty = save("counter", 1, 20, cashId=cash, paid=20, partyId="")
    sold_sentinel = save("counter", 1, 20, cashId=cash, paid=20, partyId=WALK_IN_ACCOUNT)
    assert "partyId" not in original(sold_sentinel["id"])
    cash_before_returns = balances(conn)[cash]

    returned = linked(sold, 2, 40, partyId="")
    later = linked(sold, 1, 20)
    returned_empty = linked(sold_empty, 1, 20, partyId=WALK_IN_ACCOUNT)
    returned_sentinel = linked(sold_sentinel, 1, 20)
    for refund, invoice, quantity in (
        (returned, sold, 2), (later, sold, 1), (returned_empty, sold_empty, 1),
        (returned_sentinel, sold_sentinel, 1),
    ):
        assert refund["referenceInvoiceId"] == invoice["id"]
        assert refund["party"] == "Walk-in Customer" and refund["balance"] == 0
        assert journal(refund, cash) == {"debit": 0, "credit": 20 * quantity}
        assert refund["movements"][0]["quantity"] == quantity
        assert refund["movements"][0]["value"] == 12 * quantity
    assert stocks(conn, warehouse)[item, False]["quantity"] == 19
    assert balances(conn)[cash] == cash_before_returns - 100
    assert balances(conn).get(WALK_IN_ACCOUNT, 0) == 0

    expect_error(conn, partial(linked, sold, 2, 40), "Return quantity exceeds the linked invoice")
    expect_error(conn, partial(linked, sold, 1, 10), "Select a customer")
    expect_error(conn, partial(linked, sold, 1, 20, partyId=customer), "Select an earlier invoice for this party")
    expect_error(
        conn,
        lambda: save_doc(
            conn, business(conn), USER, "counter",
            {"id": sold["id"], "expectedUpdatedAt": sold["updatedAt"]}, cancel=True,
        ),
        "The linked invoice must remain posted",
    )
    expect_error(conn, partial(update, sold, 4, 80, partyId=customer), "The linked invoice must remain posted")
    expect_error(conn, partial(update, sold, 2, 40), "Return quantity exceeds the linked invoice")
    assert original(sold["id"])["status"] == "posted"
    assert original(sold["id"])["lines"][0]["quantity"] == 4
    assert balances(conn)[cash] == cash_before_returns - 100

    returned = update(returned, 1, 20)
    assert returned["referenceInvoiceId"] == sold["id"]
    assert journal(returned, cash) == {"debit": 0, "credit": 20}
    assert stocks(conn, warehouse)[item, False]["quantity"] == 18

    fractional = save("counter", "0.0002", 10000, cashId=cash, paid=2)
    one_fraction = partial(
        save, "sale-return", "0.00005", 10000, reference=fractional["number"], cashId=cash, paid=1
    )
    one_fraction()
    one_fraction()
    expect_error(conn, one_fraction, "Return quantity exceeds the linked invoice")

    saved = snapshot(conn, business(conn))
    load_workspace(conn, saved, restore_by=USER)
    assert original(returned["id"])["referenceInvoiceId"] == sold["id"]
    assert journal(returned, cash) == {"debit": 0, "credit": 20}
    assert stocks(conn, warehouse)[item, False]["quantity"] == 18
    assert sum(balances(conn).values()) == 0
    conn.rollback()


if __name__ == "__main__":
    with connect() as conn:
        exercise(conn)
    print("Linked walk-in refunds, original invoice edits, quantity caps, journals and backup restore passed.")
