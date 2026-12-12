"""Check report labels and retained filters on a disposable PostgreSQL restore."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shop.db import business, connect, masters
from shop.reports import report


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
        conn.rollback()
    print("Bilingual unit labels and valid or stale report filters passed.")
