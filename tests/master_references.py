"""Check legacy master links and backup restoration on a disposable database."""

import sys
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shop.commands import save_master
from shop.db import business, connect, masters
from shop.importer import load_workspace, snapshot

USER = {"username": "qa", "name": "QA", "role": "Administrator"}


def exercise(conn):
    if not conn.info.dbname.startswith("fm_solutions_verification_"):
        raise ValueError("Use a disposable verification database.")
    shop = business(conn, lock=True)

    def add(kind, name, **fields):
        return save_master(conn, shop, USER, kind, {"name": name, **fields})

    def rename(kind, record, code):
        return save_master(
            conn,
            shop,
            USER,
            kind,
            {"code": code, "id": record["id"], "expectedUpdatedAt": record["updatedAt"]},
        )

    city = add("cities", "QA Master City", code="QAM-CITY-1")
    group = add("groups", "QA Master Group", code="QAM-GROUP-1")
    category = add("categories", "QA Master Category", code="QAM-CAT-1")
    unit = add("units", "QA Master Unit", code="QAM-UNIT-1")
    party = add("parties", "QA Code Party", groupId=group["code"], cityCode=city["code"])
    warehouse = add("warehouses", "QA Code Warehouse", cityCode=city["code"])
    item = add("items", "QA Code Item", category=category["code"], unit=unit["code"])
    id_item = add("items", "QA ID Item", category=category["id"], unit=unit["id"])
    id_party = add("parties", "QA ID Party", groupId=group["id"])

    for kind, target in (("cities", city), ("groups", group), ("categories", category), ("units", unit)):
        rename(kind, target, target["code"][:-1] + "2")

    def record(kind, original):
        return next(row for row in masters(conn)[kind] if row["id"] == original["id"])

    assert record("items", item)["category"] == "QAM-CAT-2"
    assert record("items", item)["unit"] == "QAM-UNIT-2"
    assert record("parties", party)["groupId"] == "QAM-GROUP-2"
    assert record("parties", party)["cityCode"] == "QAM-CITY-2"
    assert record("warehouses", warehouse)["cityCode"] == "QAM-CITY-2"
    assert record("items", item)["updatedAt"] != item["updatedAt"]
    assert record("items", id_item) == id_item
    assert record("parties", id_party) == id_party

    def reject(action, message):
        try:
            with conn.transaction():
                action()
        except ValueError as error:
            assert message in str(error), str(error)
        else:
            raise AssertionError(f"Expected {message!r}")

    for kind, key, expected in (
        ("parties", "groupId", "account group"),
        ("parties", "cityCode", "city"),
        ("warehouses", "cityCode", "city"),
        ("items", "category", "item category"),
        ("items", "unit", "unit of measurement"),
    ):
        reject(partial(add, kind, "QA invalid reference", **{key: "missing"}), expected)

    reject(lambda: rename("items", item, "QAM-STALE"), "record changed")
    updated_unit = record("units", unit)
    reject(
        lambda: save_master(
            conn,
            shop,
            USER,
            "units",
            {"id": unit["id"], "expectedUpdatedAt": updated_unit["updatedAt"]},
            remove=True,
        ),
        "has history",
    )

    backup = snapshot(conn, business(conn))
    load_workspace(conn, backup, restore_by=USER)
    assert snapshot(conn, business(conn))["data"]["masters"] == backup["data"]["masters"]
    conn.rollback()


if __name__ == "__main__":
    with connect() as conn:
        exercise(conn)
    print("Master references checked. Code renames survived JSON restore, and bad references were rejected.")
