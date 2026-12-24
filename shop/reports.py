from datetime import date

from .books import accounts, rounded, valid_date
from .db import FINANCIAL, js, masters
from .queries import cash_rows, ledger, options, profit, stocks, trial


def report(conn, b, kind, f):
    start = valid_date(f["from"]) if f.get("from") else None
    end = valid_date(f["to"]) if f.get("to") else None
    if start and end and start > end:
        raise ValueError("From date must be on or before To date.")
    aid = f.get("account") or ""
    wh = f.get("warehouse") or ""

    if kind == "profit-loss":
        y = int(str(f.get("year") or b["profile"]["financialYear"])[:4])
        return profit(conn, date(y, 7, 1), date(y + 1, 7, 1), f"{y}–{y + 1}")
    m = masters(conn)
    if kind == "account-ledger":
        catalog = accounts(m)
        choices = options(catalog.values())
        aid = aid or next((r["id"] for r in m["parties"]), choices[0]["id"])
        data = ledger(conn, aid, f, False, catalog=catalog, include_invoices=False)
        return {
            "rows": data["rows"],
            "opening": data["openingBalance"],
            "closing": data["balance"],
            "options": {"account": choices},
            "selected": {"account": aid},
        }
    if kind in ("trial-balance", "sub-trial-balance"):
        data = trial(conn, end, catalog=accounts(m))
        names = {
            "Cash Accounts": "نقد کھاتے",
            "Bank Accounts": "بینک کھاتے",
            "Cost of Goods Sold": "فروخت شدہ مال کی لاگت",
            "Equity": "سرمایہ",
            "Inventory": "اسٹاک",
            "Receivables": "قابل وصول رقم",
            "Sales": "فروخت",
            "Tax": "ٹیکس",
            "Other Income": "دیگر آمدنی",
            "Sales Returns": "فروخت کی واپسی",
            "Operating Expenses": "کاروباری اخراجات",
            "General Accounts": "عمومی کھاتے",
            "Salesman Payments": "سیلز مین کی ادائیگیاں",
        }
        names.update({r["name"]: r["urdu"] for r in m["groups"] if r.get("urdu")})
        groups = [
            {"id": r["name"], "name": r["name"], "urdu": names.get(r["name"], "")} for r in data["groups"]
        ]
        combined = "trade-receivables-payables"
        groups.append(
            {"id": combined, "name": "Trade Receivables + Trade Payables", "urdu": "وصولیاں + ادائیگیاں"}
        )
        group = f.get("group", "")

        def included(name):
            return (
                not group
                or name == group
                or (group == combined and name in ("Trade Receivables", "Trade Payables"))
            )

        return {
            "rows": [r for r in data["rows"] if included(r["group"])],
            "groups": [r for r in data["groups"] if included(r["name"])],
            "options": {"group": groups},
            "selected": {"group": group},
        }
    if kind in ("cash-statement", "cash-recovery"):
        choices = options(m["cash"] + m["banks"])
        if aid and not any(r["id"] == aid for r in choices):
            raise ValueError("Select a cash or bank account.")
        account = next((r for r in choices if r["id"] == aid), None)
        if kind == "cash-recovery":
            words = f.get("search", "").casefold().split()
            party = f.get("party", "")
            rows = cash_rows(
                conn, party or None, account=aid or None, kind="receipt", start=start, end=end, master_data=m
            )

            def match(r):
                text = " ".join(
                    str(r.get(k) or "")
                    for k in ("party", "partyUr", "partyCode", "number", "reference", "narration")
                ).casefold()
                return all(w in text for w in words)

            return {
                "rows": [r for r in rows if match(r)],
                "options": {"account": choices, "party": options(m["parties"])},
                "selected": {"account": aid, "party": party},
            }
        days = []
        if start and end:
            rows = cash_rows(conn, account=aid or None, end=end, master_data=m)
            allrows = [dict(r, received=r["kind"] == "receipt") for r in rows]
            order = {}
            for r in conn.execute(
                """SELECT id,sequence,CASE WHEN kind <> ALL(%s)
                  AND (%s='' OR posted->>'cashId'=%s) AND posted->'paid' NOT IN ('0'::jsonb,'null'::jsonb)
                  THEN posted - ARRAY['lines','movements'] END AS paid_document
                FROM document WHERE status='posted' AND day<=%s""",
                (list(FINANCIAL), aid, aid, end),
            ):
                order[r["id"]] = r["sequence"]
                d = r["paid_document"]
                if not d or not d.get("paid"):
                    continue
                entry = next((a for a in d["entries"] if a["accountId"] == d.get("cashId")), None)
                if not entry:
                    continue
                label = {"sale": "SALE A/C", "counter": "SALE A/C", "purchase": "PURCHASE A/C"}.get(d["kind"])
                allrows.append(
                    {
                        **{k: d.get(k) for k in ("id", "date", "kind", "number", "reference", "narration")},
                        "accountId": d["cashId"],
                        "party": label or d["party"],
                        "partyUr": "" if label else d.get("partyUr"),
                        "amount": entry["credit"] or entry["debit"],
                        "received": entry["debit"] > 0,
                    }
                )
            running = 0

            def dayrow(day):
                return {
                    "date": day,
                    "opening": running,
                    "closing": running,
                    "receipts": [],
                    "payments": [],
                    "received": 0,
                    "paid": 0,
                }

            for r in sorted(allrows, key=lambda r: (r["date"], order[r["id"]])):
                if r["date"] >= start:
                    if not days or days[-1]["date"] != r["date"]:
                        days.append(dayrow(r["date"]))
                    days[-1]["receipts" if r["received"] else "payments"].append(r)
                    days[-1]["received" if r["received"] else "paid"] += r["amount"]
                running += (1 if r["received"] else -1) * r["amount"]
                if days:
                    days[-1]["closing"] = running
            if not days:
                days = [dict(dayrow(start), endDate=end)]
        return {
            "days": days,
            "account": account,
            "options": {"account": choices},
        }
    item_map = {r["id"]: r for r in options(m["items"])}
    locations = {r["id"]: r for r in options(m["warehouses"])}
    if wh not in locations:
        wh = ""
    if kind in ("stock-summary", "stock-value", "item-ledger"):
        bucket = stocks(conn, wh)
        unit_options = options(m["units"])
        units = {r["code"]: r for r in unit_options} | {r["id"]: r for r in unit_options}
        items = []
        for item in m["items"]:
            good = bucket.get((item["id"], False), {})
            bad = bucket.get((item["id"], True), {})
            row = {k: item.get(k) for k in ("id", "name", "urdu", "code", "unit")}
            unit = row["unit"]
            row.update(
                quantity=good.get("quantity", 0),
                damaged=bad.get("quantity", 0),
                unitLabel=(units.get(unit) or {"name": unit}) if unit else None,
            )
            if kind != "stock-summary":
                row.update(value=good.get("value", 0), damagedValue=bad.get("value", 0))
            items.append(row)
        opts = {"warehouse": list(locations.values())}
        if kind != "item-ledger":
            return {"rows": items, "options": opts, "selected": {"warehouse": wh}}
        item = f.get("item", "")
        opening = running = 0
        rows = []
        for r in conn.execute(
            """SELECT m.*,d.posted FROM movement m LEFT JOIN document d ON d.id=m.document_id
          WHERE m.item=%s AND m.damaged=%s AND (%s='' OR warehouse=%s) ORDER BY m.day NULLS FIRST,d.sequence,m.id""",
            (item, f.get("stock") == "damaged", wh, wh),
        ):
            d = r["posted"]
            if end and d and d["date"] > end:
                break
            running += r["quantity"]
            if not d or (start and d["date"] < start):
                opening = running
                continue
            rows.append(
                {
                    **{k: d.get(k) for k in ("id", "date", "number", "kind", "party", "partyUr", "partyId")},
                    "warehouseId": r["warehouse"],
                    "location": locations.get(r["warehouse"]),
                    "quantity": r["quantity"],
                    "balance": running,
                }
            )
        return {
            "items": items,
            "rows": rows,
            "opening": opening,
            "closing": running,
            "options": dict(opts, item=list(item_map.values())),
            "selected": {"warehouse": wh, "item": item},
        }
    if kind == "voucher-printing":
        catalog = accounts(m)
        choices = []
        selected = f.get("voucher", "")
        voucher_kind = f.get("kind")
        methods = {r["id"]: r for r in m["methods"]}
        columns = "posted"
        if selected:
            columns = """CASE WHEN posted->'id'=%(voucher)s THEN posted
                ELSE jsonb_build_object('id',posted->'id','number',posted->'number','date',posted->'date')
                END AS posted"""
        result = []
        for r in conn.execute(
            f"""SELECT {columns} FROM document WHERE kind=ANY(%(kinds)s)
              AND (%(start)s::date IS NULL OR day>=%(start)s)
              AND (%(end)s::date IS NULL OR day<=%(end)s)
              AND (%(kind)s::jsonb IS NULL OR posted->'kind'=%(kind)s)
              ORDER BY day DESC,sequence DESC""",
            {
                "voucher": js(selected),
                "kind": js(voucher_kind) if voucher_kind else None,
                "kinds": list(FINANCIAL),
                "start": start,
                "end": end,
            },
        ):
            d = r["posted"]
            choices.append({"id": d["id"], "name": d["number"], "date": d["date"]})
            if selected and d["id"] != selected:
                continue
            for l in d.get("voucherLines", [d]):
                first = item_map.get(l.get("itemId")) or catalog.get(
                    l.get("partyId")
                    or l.get("accountId")
                    or l.get("debitId")
                    or l.get("fromId")
                    or l.get("cashId")
                )
                second = locations.get(l.get("warehouseId")) or catalog.get(
                    l.get("cashId") if l.get("partyId") else l.get("creditId") or l.get("toId")
                )
                result.append(
                    {
                        **{k: d.get(k) for k in ("id", "number", "date", "kind", "status")},
                        **{
                            k: l.get(k) for k in ("reference", "narration", "openingType", "quantity", "rate")
                        },
                        "first": first,
                        "second": second,
                        "method": methods.get(l.get("methodId")),
                        "total": l.get("total", l.get("amount", 0)),
                    }
                )
        return {"rows": result, "options": {"voucher": choices}, "selected": {"voucher": selected}}
    purchase = kind == "purchase-details"
    account_type = "Supplier" if purchase else "Customer"
    parties = options(r for r in m["parties"] if r["accountType"] == account_type)
    party = f.get("party", "")
    if not any(r["id"] == party for r in parties):
        party = ""
    kinds = ["purchase", "purchase-return"] if purchase else ["sale", "counter", "sale-return"]
    trade_kind = f.get("kind")
    if trade_kind:
        kinds = [k for k in kinds if k == trade_kind]
    result = []
    for r in conn.execute(
        """SELECT posted FROM document
          WHERE kind=ANY(%(kinds)s) AND status='posted'
          AND (%(start)s::date IS NULL OR day>=%(start)s)
          AND (%(end)s::date IS NULL OR day<=%(end)s)
          AND (%(warehouse)s='' OR posted->>'warehouseId'=%(warehouse)s)
          AND (%(party)s='' OR posted->>'partyId'=%(party)s)
          ORDER BY day DESC,sequence DESC""",
        {"kinds": kinds, "start": start, "end": end, "warehouse": wh, "party": party},
    ):
        d = r["posted"]
        lines = [
            {
                "item": item_map[l["itemId"]],
                "quantity": l["quantity"],
                "rate": l["rate"],
                "discountPercent": rounded(100 * l["discount"] / l["gross"]) if l["gross"] else 0,
                "total": rounded(l["netAfterDiscount"] + l["taxAmount"], d.get("precision", 2)),
            }
            for l in d["lines"]
        ]
        result.append(
            {
                **{k: d[k] for k in ("id", "number", "date", "kind", "total", "paid", "balance")},
                "lines": lines,
                "location": locations.get(d.get("warehouseId")),
                "party": {"name": d["party"], "urdu": d.get("partyUr")},
            }
        )
    return {
        "rows": result,
        "options": {"party": parties, "warehouse": list(locations.values())},
        "selected": {"party": party, "warehouse": wh},
    }
