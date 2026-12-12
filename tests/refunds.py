"""Check edited cash refunds and payment validation on a disposable PostgreSQL restore."""

import sys
from datetime import timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shop.commands import save_doc, save_master
from shop.db import business, connect, masters
from shop.queries import balances, invoices, stocks
from shop.reports import report

USER = {"username": "qa", "name": "QA", "role": "Administrator"}


def expect_error(conn, save, text):
    try:
        with conn.transaction():
            save()
    except ValueError as error:
        assert text in str(error), str(error)
    else:
        raise AssertionError(f"Expected {text!r}")


def exercise(conn):
    if not conn.info.dbname.startswith("fm_solutions_verification_"):
        raise ValueError("Use a disposable verification database.")
    b = business(conn, lock=True)
    customer = save_master(conn, b, USER, "customers", {"name": "QA return customer"})["id"]
    supplier = save_master(conn, b, USER, "suppliers", {"name": "QA return supplier"})["id"]
    item = save_master(conn, b, USER, "items", {"name": "QA return stock", "purchasePrice": 12})["id"]
    m = masters(conn)
    warehouse, cash, bank = [next(r["id"] for r in m[kind] if r["active"]) for kind in ("warehouses", "cash", "banks")]
    day = (conn.execute("SELECT max(day) AS day FROM document").fetchone()["day"] + timedelta(days=1)).isoformat()

    def save(kind, quantity, rate, **fields):
        return save_doc(conn, business(conn), USER, kind, {
            "date": day, "warehouseId": warehouse,
            "lines": [{"itemId": item, "quantity": quantity, "rate": rate}], **fields,
        })

    purchase = save("purchase", 10, 12, partyId=supplier)
    sale = save("sale", 6, 20, partyId=customer)
    sale_return = save("sale-return", 3, 20, partyId=customer, reference=sale["number"], cashId=cash, paid="40.25")
    purchase_return = save(
        "purchase-return", 3, 12, partyId=supplier, reference=purchase["number"], cashId=cash, paid="25.25"
    )

    def edit(original, quantity, rate, **changes):
        return save(
            original["kind"], quantity, rate, id=original["id"], expectedUpdatedAt=original["updatedAt"], **changes
        )

    def journal(record, account):
        return conn.execute(
            "SELECT debit, credit FROM journal WHERE document_id=%s AND account=%s", (record["id"], account)
        ).fetchone()

    def invoice():
        return next(r for r in invoices(conn, customer, day) if r["id"] == sale["id"])

    assert invoice()["outstanding"] == Decimal("100.25")
    assert journal(sale_return, cash) == {"debit": 0, "credit": Decimal("40.25")}
    assert journal(purchase_return, cash) == {"debit": Decimal("25.25"), "credit": 0}
    expect_error(conn, partial(save, "sale", 1, 20, paid=21), "payment amount exceeds the invoice total")
    expect_error(conn, partial(edit, sale_return, 2, 20), "refund amount exceeds the return total")
    expect_error(conn, partial(edit, purchase_return, 2, 12), "refund amount exceeds the return total")
    expect_error(conn, partial(edit, sale_return, 3, 20, cashId=""), "Select a cash or bank account")
    expect_error(conn, partial(edit, purchase_return, 3, 12, cashId=""), "Select a cash or bank account")
    assert invoice()["outstanding"] == Decimal("100.25")
    assert journal(sale_return, cash) == {"debit": 0, "credit": Decimal("40.25")}
    assert journal(purchase_return, cash) == {"debit": Decimal("25.25"), "credit": 0}

    sale_return = edit(sale_return, 2, 20, paid="12.50", cashId=bank)
    purchase_return = edit(purchase_return, 2, 12, paid="10.50", cashId=bank)
    assert sale_return["total"] == 40 and sale_return["paid"] == Decimal("12.50")
    assert purchase_return["total"] == 24 and purchase_return["paid"] == Decimal("10.50")
    assert journal(sale_return, cash) is None and journal(purchase_return, cash) is None
    assert journal(sale_return, bank) == {"debit": 0, "credit": Decimal("12.50")}
    assert journal(purchase_return, bank) == {"debit": Decimal("10.50"), "credit": 0}
    assert invoice()["returned"] == Decimal("27.50") and invoice()["outstanding"] == Decimal("92.50")
    assert balances(conn)[customer] == Decimal("92.50") and balances(conn)[supplier] == Decimal("-106.50")
    assert stocks(conn, warehouse)[item, False]["quantity"] == 4
    cash_day, = report(conn, business(conn), "cash-statement", {"account": bank, "from": day, "to": day})["days"]
    assert cash_day["received"] == Decimal("10.50") and cash_day["paid"] == Decimal("12.50")
    assert sum(balances(conn).values()) == 0
    conn.rollback()


if __name__ == "__main__":
    with connect() as conn:
        exercise(conn)
    print("Payment and refund validation, return edits, ledgers, cash statement, stock and rollback passed.")
