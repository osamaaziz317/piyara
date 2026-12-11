"""Compare a browser backup with an actual PostgreSQL transaction or restored DB."""

import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shop.books import accounts
from shop.db import business, connect, masters
from shop.importer import import_file
from shop.queries import balances, invoices
from shop.reports import report


def check(conn, backup):
    proc = subprocess.run(
        ["node", str(ROOT / "tests/legacy-books.mjs")],
        input=backup.read_bytes(),
        capture_output=True,
        check=True,
    )
    expected = json.loads(proc.stdout, parse_float=Decimal)
    actual = {
        "balances": balances(conn),
        "totals": {
            r["id"]: r["posted"]["total"]
            for r in conn.execute("SELECT id,posted FROM document WHERE status='posted'")
        },
        "outstanding": {r["id"]: r["outstanding"] for r in invoices(conn) if r["outstanding"] > 0},
    }
    stock = {
        (r["item"], r["warehouse"], r["damaged"]): (r["quantity"], r["value"])
        for r in conn.execute(
            "SELECT item,warehouse,damaged,sum(quantity) quantity,sum(value) value FROM movement GROUP BY 1,2,3"
        )
    }
    normal = lambda d: {k: v for k, v in d.items() if v}
    for key, data in actual.items():
        left, right = normal(data), normal(expected[key])
        diff = [
            k
            for k in left.keys() | right.keys()
            if abs(left.get(k, 0) - right.get(k, 0)) > Decimal("0.0000001")
        ]
        if diff:
            raise ValueError(f"{key}: {len(diff)} differences. First record {diff[0]}")
    posted = sorted(
        (r["doc"], r["account"], r["debit"], r["credit"])
        for r in conn.execute("SELECT coalesce(document_id,'') doc,account,debit,credit FROM journal")
    )
    if posted != sorted(tuple(r) for r in expected["journal"]):
        raise ValueError("Individual journal debits and credits differ.")
    if {key: a["group"] for key, a in accounts(masters(conn)).items()} != expected["groups"]:
        raise ValueError("Trial balance account groups differ.")
    cash = report(conn, business(conn), "cash-statement", {"from": "1900-01-01", "to": "9999-12-31"})["days"]
    if [[r[k] for k in ("date", "opening", "received", "paid", "closing")] for r in cash] != expected["cash"]:
        raise ValueError("Cash statement daily balances differ.")
    if stock != {tuple(row[:3]): tuple(row[3:]) for row in expected["stock"]}:
        raise ValueError("Stock quantity or value differs")
    print("Reconciled invoice totals, trial and party balances, unpaid invoices and stock by warehouse.")


if __name__ == "__main__":
    backup = Path(sys.argv[1])
    with connect() as conn:
        if "--preview" in sys.argv:
            import_file(conn, backup, False)
        check(conn, backup)
        conn.rollback()
