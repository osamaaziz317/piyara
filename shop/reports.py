from collections import defaultdict
from datetime import date

from .books import accounts, rounded, valid_date
from .db import FINANCIAL, masters
from .queries import cash_rows, ledger, options, profit, stocks, trial


def _cash_statement_days(conn, m, aid, start, end, cash_only=False):
    account_ids = [aid] if aid else [a["id"] for a in (m["cash"] if cash_only else m["cash"] + m["banks"])]
    # Undated account openings and all earlier postings are already in the ledger.
    running = conn.execute(
        """SELECT coalesce(sum(debit-credit), 0) AS balance FROM journal
           WHERE account=ANY(%s) AND (day IS NULL OR day<%s)""",
        (account_ids, start),
    ).fetchone()["balance"]

    def dayrow(day):
        return {
            "date": day, "opening": running, "closing": running,
            "receipts": [], "payments": [], "received": 0, "paid": 0,
        }

    # The ledger groups voucher lines by account. Keep the individual party names and amounts.
    vouchers = defaultdict(list)
    for row in cash_rows(conn, account=aid or None, start=start, end=end, master_data=m):
        vouchers[row["id"], row["accountId"]].append(dict(row, received=row["kind"] == "receipt"))

    days = []
    for entry in conn.execute(
        """SELECT d.id, d.kind, d.number, j.day, j.account, j.debit, j.credit, j.details,
                  d.posted->>'party' AS party, d.posted->>'partyUr' AS party_ur,
                  d.posted->>'reference' AS reference, d.posted->>'narration' AS narration,
                  CASE WHEN d.kind='transfer' THEN coalesce(d.posted->'voucherLines',jsonb_build_array(d.posted)) END AS transfers
           FROM journal j JOIN document d ON d.id=j.document_id
           WHERE j.account=ANY(%s) AND j.day BETWEEN %s AND %s AND d.status='posted'
           ORDER BY j.day, (d.kind='opening') DESC, d.sequence, j.account""",
        (account_ids, start, end),
    ):
        day = entry["day"].isoformat()
        if not days or days[-1]["date"] != day:
            days.append(dayrow(day))
        current = days[-1]
        running += entry["debit"] - entry["credit"]
        current["closing"] = running
        kind = entry["kind"]
        if kind == "opening":
            # A dated opening belongs to this morning, even if entered after the day's sales.
            current["opening"] = running
            continue
        if kind in ("receipt", "payment"):
            rows = vouchers[entry["id"], entry["account"]]
        else:
            label = {
                "sale": "SALE A/C", "counter": "SALE A/C", "purchase": "PURCHASE A/C",
                "journal": "Journal voucher", "transfer": "Account transfer",
            }.get(kind)
            rows = [
                {
                    "id": entry["id"], "date": day, "kind": kind, "number": entry["number"],
                    "accountId": entry["account"],
                    "party": label or entry["party"], "partyUr": "" if label else entry["party_ur"],
                    "reference": line.get("reference"), "narration": line.get("narration"),
                    "amount": line["debit"] or line["credit"], "received": line["debit"] > 0,
                }
                for line in entry["details"] or [entry]
            ]
            if kind == "transfer":
                matching = (line for line in entry["transfers"] if entry["account"] in (line["toId"], line["fromId"]))
                for row, line in zip(rows, matching):
                    row["otherAccountId"] = line["fromId" if row["received"] else "toId"]
        for row in rows:
            current["receipts" if row["received"] else "payments"].append(row)
            current["received" if row["received"] else "paid"] += row["amount"]
    return days or [dict(dayrow(start), endDate=end)]


def daily_summary(conn, m, day):
    """Split today's posted movements without counting bank receipts as till cash."""
    cash = _cash_statement_days(conn, m, "", day, day, cash_only=True)[0]
    catalog = accounts(m)
    totals = defaultdict(int)
    for row in cash["receipts"] + cash["payments"]:
        kind = row["kind"]
        party_type = catalog.get(row.get("partyId"), {}).get("accountType")
        if kind in ("counter", "sale"):
            key = "cashSales"
        elif kind == "purchase":
            key = "cashPurchases"
        elif kind == "receipt" and party_type == "Customer":
            key = "collections"
        elif kind == "payment" and party_type == "Supplier":
            key = "suppliers"
        elif kind == "payment" and party_type == "Expense":
            key = "expenses"
        elif kind == "transfer" and catalog.get(row.get("otherAccountId"), {}).get("accountType") == "Bank":
            key = "transfersIn" if row["received"] else "transfersOut"
        else:
            key = "otherIn" if row["received"] else "otherOut"
        totals[key] += row["amount"]
    for row in conn.execute(
        """SELECT kind, sum((posted->>'balance')::numeric) AS amount FROM document
           WHERE status='posted' AND day=%s AND kind IN ('sale','counter','purchase') GROUP BY kind""",
        (day,),
    ):
        totals["creditPurchases" if row["kind"] == "purchase" else "creditSales"] += row["amount"]
    totals["bank"] = conn.execute(
        """SELECT coalesce(sum(debit-credit),0) AS amount FROM journal
           WHERE account=ANY(%s) AND (day IS NULL OR day<=%s)""",
        ([a["id"] for a in m["banks"]], day),
    ).fetchone()["amount"]
    return {**totals, **{k: cash[k] for k in ("opening", "received", "paid", "closing", "date")}}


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
        cash_only = not aid and f.get("cashOnly", "account" not in f)
        if cash_only:
            account = {"name": "Cash only"}
        days = _cash_statement_days(conn, m, aid, start, end, cash_only) if start and end else []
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
        result = []
        for r in conn.execute(
            """SELECT id, number, day, CASE WHEN %(voucher)s='' OR id=%(voucher)s THEN posted END AS posted
              FROM document WHERE kind=ANY(%(kinds)s)
              AND (%(start)s::date IS NULL OR day>=%(start)s)
              AND (%(end)s::date IS NULL OR day<=%(end)s)
              ORDER BY day DESC,sequence DESC""",
            {
                "voucher": selected or "",
                "kinds": [k for k in FINANCIAL if not voucher_kind or k == voucher_kind],
                "start": start,
                "end": end,
            },
        ):
            d = r["posted"]
            choices.append({"id": r["id"], "name": r["number"], "date": r["day"].isoformat()})
            if not d:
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
