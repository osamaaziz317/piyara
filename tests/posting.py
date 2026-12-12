"""Post, edit and cancel all document types against a disposable PostgreSQL restore."""

import sys
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reconcile import check

from shop.commands import save_doc, save_master
from shop.db import TITLES, business, connect, dumps, masters
from shop.importer import snapshot
from shop.queries import invoices, stocks


def run(conn):
    if not conn.info.dbname.startswith("fm_solutions_verification_"):
        raise ValueError("Use a disposable verification database.")
    user = {"username": "qa", "name": "QA", "role": "Administrator"}
    shop = business(conn, lock=True)
    item = save_master(conn, shop, user, "items", {"name": "QA posting item", "purchasePrice": 4})["id"]
    customer = save_master(conn, shop, user, "customers", {"name": "QA posting customer"})["id"]
    m = masters(conn)

    def active(kind):
        return next(record["id"] for record in m[kind] if record["active"])

    supplier = next(r["id"] for r in m["parties"] if r["active"] and r["accountType"] == "Supplier")
    warehouse, cash, bank, method = (active(k) for k in ("warehouses", "cash", "banks", "methods"))
    last = conn.execute("SELECT max(day) AS day FROM document").fetchone()["day"]
    day = (last + timedelta(days=1)).isoformat()
    documents = []

    def post(kind, **fields):
        draft = {"date": day, **fields}
        row = save_doc(conn, business(conn), user, kind, draft)
        edited = save_doc(
            conn,
            business(conn),
            user,
            kind,
            {**draft, "id": row["id"], "expectedUpdatedAt": row["updatedAt"], "narration": "Checked"},
        )
        assert edited["id"] == row["id"] and edited["number"] == row["number"]
        documents.append(edited)
        return edited

    def trade(kind, qty, rate, **fields):
        return post(
            kind, warehouseId=warehouse, lines=[{"itemId": item, "quantity": qty, "rate": rate}], **fields
        )

    def voucher(kind, *lines):
        return post(kind, voucherLines=list(lines))

    voucher(
        "opening",
        {"openingKind": "inventory", "itemId": item, "warehouseId": warehouse, "quantity": 2, "rate": 4},
        {"openingKind": "account", "accountId": cash, "amount": 15},
    )
    purchase = trade("purchase", 20, 4, partyId=supplier)
    sale = trade("sale", 5, 10, partyId=customer)
    trade("counter", 1, 10, paid=10, cashId=cash)
    trade("sale-return", 1, 10, partyId=customer, reference=sale["number"])
    trade("purchase-return", 2, 4, partyId=supplier, reference=purchase["number"])
    trade("breakage-receive", 3, 4)
    trade("breakage-dispatch", 1, 4)
    voucher(
        "receipt",
        {"partyId": customer, "cashId": cash, "methodId": method, "amount": 12, "reference": sale["number"]},
        {"partyId": customer, "cashId": bank, "methodId": method, "amount": 8, "reference": sale["number"]},
    )
    voucher("payment", {"partyId": supplier, "cashId": cash, "methodId": method, "amount": 5})
    voucher("journal", {"debitId": cash, "creditId": customer, "amount": 5})
    voucher("transfer", {"fromId": cash, "toId": bank, "amount": 3})
    assert {d["kind"] for d in documents} == set(TITLES)
    assert next(i for i in invoices(conn, customer, day) if i["id"] == sale["id"])["outstanding"] == 20
    inventory = stocks(conn, warehouse)
    assert inventory[item, False]["quantity"] == 15 and inventory[item, True]["quantity"] == 2

    def reconcile():
        with TemporaryDirectory() as temp:
            path = Path(temp) / "books.json"
            path.write_text(dumps(snapshot(conn, business(conn))))
            check(conn, path)

    reconcile()
    for row in reversed(documents):
        cancelled = save_doc(
            conn,
            business(conn),
            user,
            None,
            {"id": row["id"], "expectedUpdatedAt": row["updatedAt"]},
            cancel=True,
        )
        assert cancelled["status"] == "cancelled" and cancelled["number"] == row["number"]
    reconcile()
    conn.rollback()


if __name__ == "__main__":
    with connect() as conn:
        run(conn)
    print(
        "Created, edited and cancelled all 12 document types. Compared ledger, stock and allocations after posting and cancellation."
    )
