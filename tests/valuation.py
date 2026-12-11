"""Verify the effect of earlier purchase edits on FIFO and weighted-average sales."""

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shop.commands import save_doc, save_master, settings_edit
from shop.db import business, connect, masters


def run(method, expected, edited):
    with connect() as conn:
        assert conn.info.dbname.startswith("fm_solutions_verification_")
        user = {"username": "qa", "name": "QA", "role": "Administrator"}
        b = business(conn, lock=True)
        settings_edit(conn, b, user, {"stockValuation": method})
        b = business(conn)
        item = save_master(
            conn,
            b,
            user,
            "items",
            {
                "name": "QA costing " + method,
                "openingStock": 0,
                "salePrice": 100,
                "purchasePrice": 10,
                "active": True,
            },
        )
        m = masters(conn)
        warehouse = next(r["id"] for r in m["warehouses"] if r["active"])
        supplier = next(r["id"] for r in m["parties"] if r["active"] and r["accountType"] == "Supplier")
        customer = next(r["id"] for r in m["parties"] if r["active"] and r["accountType"] == "Customer")
        last = conn.execute("select max(day) d from document").fetchone()["d"]

        def doc(offset, rate, party):
            return {
                "date": (last + timedelta(days=offset)).isoformat(),
                "warehouseId": warehouse,
                "partyId": party,
                "lines": [{"itemId": item["id"], "quantity": 2, "rate": rate, "tax": 0, "discount": 0}],
            }

        first = save_doc(conn, b, user, "purchase", doc(1, 10, supplier))
        save_doc(conn, business(conn), user, "purchase", doc(2, 30, supplier))
        sale = save_doc(conn, business(conn), user, "sale", doc(3, 100, customer))
        assert sale["movements"][0]["value"] == -expected
        save_doc(
            conn,
            business(conn),
            user,
            "purchase",
            dict(doc(1, 20, supplier), id=first["id"], expectedUpdatedAt=first["updatedAt"]),
        )
        value = conn.execute("SELECT value FROM movement WHERE document_id=%s", (sale["id"],)).fetchone()[
            "value"
        ]
        assert value == -edited, (method, value)
        conn.rollback()


if __name__ == "__main__":
    run("fifo", 20, 40)
    run("weightedAverage", 40, 50)
    print("Both stock valuation methods correctly recost later sales after an earlier edit.")
