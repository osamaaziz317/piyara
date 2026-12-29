from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .books import TITLES, ZERO, accounts, valid_date
from .db import MASTERS, masters
from .security import allowed, document_section, financial


def today():
    return datetime.now(ZoneInfo("Asia/Karachi")).date().isoformat()


def item_rates(conn, user, kind, items, party, warehouse, day, editing):
    if kind not in ("sale", "counter", "purchase") or not allowed(user, "inventory", page=kind):
        raise PermissionError("Invoice access required.")
    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
        raise ValueError("Select invoice items.")
    kinds = [k for k in ("purchase", "sale", "counter") if allowed(user, "inventory", page=k)]
    result = {item: {"stock": 0} for item in items}
    for row in conn.execute(
        """SELECT item,sum(quantity) AS stock FROM movement
           WHERE item=ANY(%s) AND warehouse=%s AND NOT damaged GROUP BY item""", (items, warehouse)
    ):
        result[row["item"]]["stock"] = row["stock"]
    # A backdated edit must not use later invoices as its rate history.
    for row in conn.execute(
        """WITH candidates AS (
             SELECT l.details->>'itemId' AS item, l.details->'rate' AS rate,
                    d.day, d.sequence, l.position, d.kind='purchase' AS purchase,
                    d.source->>'partyId' AS party
             FROM document_line l JOIN document d ON d.id=l.document_id
             WHERE l.details->>'itemId'=ANY(%s) AND d.kind=ANY(%s) AND d.status='posted'
               AND d.id<>%s AND (d.day<%s OR (d.day=%s AND d.sequence <
                   coalesce((SELECT sequence FROM document WHERE id=%s),9223372036854775807)))
           )
           SELECT DISTINCT ON (item,category) item, category, rate, day::text AS date FROM (
             SELECT *, CASE WHEN purchase THEN 'purchase' ELSE 'sale' END AS category FROM candidates
             UNION ALL SELECT *, 'party' FROM candidates WHERE party=%s AND purchase=%s
           ) rates ORDER BY item,category,day DESC,sequence DESC,position DESC""",
        (items, kinds, editing or "", valid_date(day), day, editing, party or None, kind == "purchase"),
    ):
        result[row["item"]][row["category"]] = {"rate": row["rate"], "date": row["date"]}
    return result


def options(rows):
    return sorted(
        ({k: r.get(k, "") for k in ("id", "code", "name", "urdu")} for r in rows),
        key=lambda r: r["code"] or r["name"],
    )


def balances(conn, until=None):
    return {
        r["account"]: r["balance"]
        for r in conn.execute(
            """SELECT account,sum(debit-credit) balance FROM journal
        WHERE (%s::date IS NULL OR day IS NULL OR day<=%s) GROUP BY account""",
            (until or None, until or None),
        )
    }


def stocks(conn, wh=None):
    rows = conn.execute(
        """SELECT item,damaged,sum(quantity) quantity,sum(value) value FROM movement
        WHERE (%s::text IS NULL OR warehouse=%s) GROUP BY item,damaged""",
        (wh or None, wh or None),
    )
    return {(r["item"], r["damaged"]): r for r in rows}


def invoices(conn, party=None, asof=None, *, before_sequence=None):
    until = asof or today()
    rows = conn.execute(
        """SELECT d.posted,coalesce(a.paid,0) paid,coalesce(a.returned,0) returned
      FROM document d LEFT JOIN LATERAL (
        SELECT sum(a.paid) paid,sum(a.returned) returned FROM allocation a
        WHERE a.invoice_id=d.id AND a.day<=%s AND (%s::bigint IS NULL OR a.day<%s OR
          EXISTS (SELECT 1 FROM document src WHERE src.id=a.source_id AND src.sequence<%s))
      ) a ON TRUE
      WHERE d.kind IN ('sale','counter') AND d.status='posted' AND d.day<=%s AND (d.source->>'partyId') IS NOT NULL
      AND (%s::bigint IS NULL OR d.day<%s OR d.sequence<%s)
      AND (%s::text IS NULL OR d.source->>'partyId'=%s) ORDER BY day,sequence""",
        (until, before_sequence, until, before_sequence, until, before_sequence, until, before_sequence, party, party),
    )
    result = []
    for r in rows:
        d = r["posted"]
        left = d["balance"] - r["paid"] - r["returned"]
        due = d.get("dueDate")
        days = (date.fromisoformat(until) - date.fromisoformat(due)).days if due else None
        status = (
            "paid"
            if left <= 0
            else "no-terms"
            if days is None
            else "overdue"
            if days > 0
            else "due-soon"
            if days > -8
            else "current"
        )
        result.append(
            {
                **{
                    k: d.get(k)
                    for k in (
                        "id",
                        "number",
                        "date",
                        "dueDate",
                        "terms",
                        "partyId",
                        "party",
                        "partyUr",
                        "total",
                    )
                },
                "paid": d["paid"] + r["paid"],
                "returned": r["returned"],
                "outstanding": left,
                "status": status,
                "daysOverdue": max(0, days or 0),
            }
        )
    return result


def overdue(conn):
    return sorted(
        (r for r in invoices(conn) if r["outstanding"] > 0),
        key=lambda r: (r["dueDate"] or r["date"], r["party"]),
    )


def trial(conn, asof=None, *, catalog=None):
    net = balances(conn, asof)
    rows = []
    groups = defaultdict(lambda: {"debit": ZERO, "credit": ZERO})
    if catalog is None:
        catalog = accounts(masters(conn))
    for a in catalog.values():
        n = net.get(a["id"], 0)
        dr, cr = max(0, n), max(0, -n)
        rows.append(dict(a, debit=dr, credit=cr))
        groups[a["group"]]["debit"] += dr
        groups[a["group"]]["credit"] += cr
    return {
        "rows": rows,
        "groups": [dict(name=k, **g) for k, g in groups.items()],
        "debit": sum(r["debit"] for r in rows),
        "credit": sum(r["credit"] for r in rows),
    }


def profit(conn, start, end, year=""):
    types = {
        "Sale": ("sales", -1),
        "Sale Return": ("salesReturns", 1),
        "COGS": ("costOfGoodsSold", 1),
        "Expense": ("operatingExpenses", 1),
        "Income": ("otherIncome", -1),
    }
    data = {k: ZERO for k, s in types.values()}
    catalog = accounts(masters(conn))
    for r in conn.execute(
        """SELECT account,sum(debit-credit) value FROM journal j JOIN document d ON j.document_id=d.id
      WHERE d.kind<>'opening' AND j.day>=%s AND j.day<%s GROUP BY account""",
        (start, end),
    ):
        t = types.get(catalog[r["account"]]["accountType"])
        if t:
            data[t[0]] += r["value"] * t[1]
    data["netSales"] = data["sales"] - data["salesReturns"]
    data["grossProfit"] = data["netSales"] - data["costOfGoodsSold"]
    return dict(
        data, year=year, netProfit=data["grossProfit"] - data["operatingExpenses"] + data["otherIncome"]
    )


def ledger(conn, aid, period=None, detailed=True, *, catalog=None, include_invoices=True):
    period = period or {}
    if catalog is None:
        catalog = accounts(masters(conn))
    acct = catalog.get(aid)
    if not acct:
        raise ValueError("Select an account.")
    start = period.get("from") or None
    end = period.get("to") or None
    result = []
    opening = received = debit = credit = ZERO
    for r in conn.execute(
        """SELECT j.*,d.posted,d.kind FROM journal j LEFT JOIN document d ON d.id=j.document_id
        WHERE j.account=%s AND (%s::date IS NULL OR j.day<=%s OR j.day IS NULL) ORDER BY j.day NULLS FIRST,d.sequence""",
        (aid, end, end),
    ):
        d = r["posted"]
        if not d or (detailed and r["kind"] == "opening") or (start and d["date"] < start):
            opening += r["debit"] - r["credit"]
            continue
        for line in (
            r["details"]
            if detailed and r["details"]
            else [
                {
                    "debit": r["debit"],
                    "credit": r["credit"],
                    "reference": d.get("reference"),
                    "narration": d.get("narration"),
                }
            ]
        ):
            dr, cr = line["debit"], line["credit"]
            debit += dr
            credit += cr
            payment = (
                cr
                if r["kind"] == "receipt"
                else d.get("paid", 0)
                if r["kind"] in ("sale", "counter") and d.get("partyId") == aid
                else 0
            )
            received += payment
            result.append(
                {
                    **{k: d[k] for k in ("id", "number", "date", "kind", "title")},
                    **line,
                    "balance": debit - credit,
                    "paymentReceived": payment,
                }
            )
    for r in result:
        r["balance"] += opening
    inv = invoices(conn, aid, end) if include_invoices else []
    return dict(
        account=acct,
        rows=result,
        invoices=inv,
        openingBalance=opening,
        balance=opening + debit - credit,
        received=received,
        totalDebit=debit,
        totalCredit=credit,
        outstanding=sum(i["outstanding"] for i in inv),
        **{
            "from": start or (result[0]["date"] if result else end or today()),
            "to": end or max(today(), result[-1]["date"] if result else today()),
        },
    )


def cash_rows(conn, party=None, *, account=None, kind=None, start=None, end=None, master_data=None):
    m = master_data if master_data is not None else masters(conn)
    catalog = accounts(m)
    methods = {r["id"]: r for r in m["methods"]}
    rows = []
    for row in conn.execute(
        """SELECT d.id,d.kind,d.day,d.number,s.details FROM settlement s JOIN document d ON d.id=s.document_id
        WHERE (%(party)s::text IS NULL OR s.party=%(party)s)
        AND (%(account)s::text IS NULL OR s.details->>'cashId'=%(account)s)
        AND (%(kind)s::text IS NULL OR d.kind=%(kind)s)
        AND (%(start)s::date IS NULL OR d.day>=%(start)s)
        AND (%(end)s::date IS NULL OR d.day<=%(end)s)
        ORDER BY d.day DESC,d.sequence DESC,s.position""",
        {"party": party, "account": account, "kind": kind, "start": start, "end": end},
    ):
        l = row["details"]
        a = catalog[l["cashId"]]
        p = catalog[l["partyId"]]
        method = methods.get(l.get("methodId"), {})
        rows.append(
            {
                "id": row["id"],
                "date": row["day"].isoformat(),
                "kind": row["kind"],
                "number": row["number"],
                "partyId": p["id"],
                "party": p["name"],
                "partyUr": p.get("urdu"),
                "partyCode": p["code"],
                "salesmanId": p.get("salesmanId"),
                "accountId": a["id"],
                "account": a["name"],
                "accountUr": a.get("urdu"),
                "accountCode": a["code"],
                "method": method.get("name"),
                "methodUr": method.get("urdu"),
                "amount": l["total"],
                "reference": l.get("reference", ""),
                "narration": l.get("narration", ""),
            }
        )
    return rows


def salesman(conn, sid):
    rows = cash_rows(conn, "@salesman:" + sid)
    return {
        "rows": rows,
        "totalPaid": sum(r["amount"] for r in rows),
        "lastPaymentDate": rows[0]["date"] if rows else "",
    }


def master_list(conn, user, kind, *, lookup=False):
    category = "parties" if kind in ("customers", "suppliers") else kind
    if category not in MASTERS:
        raise ValueError("Unknown record type.")
    coding = allowed(user, "coding", page=category)
    if not coding:
        coding_grants = user.get("permissions", {}).get("coding", {})
        if not lookup and isinstance(coding_grants.get("pages"), list):
            raise PermissionError("Record access denied.")
        coding_dependency = {"cities": "parties", "groups": "parties", "categories": "items", "units": "items"}
        if not (
            (category in ("parties", "cash", "banks", "items", "warehouses", "methods")
             and any(allowed(user, section) for section in ("financial", "inventory")))
            or (category in ("parties", "cash", "banks") and allowed(user, "accounting"))
            or (category in coding_dependency and allowed(user, "coding", page=coding_dependency[category]))
        ):
            raise PermissionError("Record access denied.")
    m = masters(conn)
    net = balances(conn) if category in ("parties", "cash", "banks") and financial(user) else {}
    stock = stocks(conn) if category == "items" else {}
    cities = {c["code"]: c for c in m["cities"]}
    rows = []
    for r in m[category]:
        if kind in ("customers", "suppliers") and r.get("accountType", "").lower() != kind[:-1]:
            continue
        v = dict(r) if coding else {k: r.get(k) for k in ("id", "code", "name", "urdu", "active")}
        if category == "items":
            v.update(
                {k: r.get(k) for k in ("category", "unit", "salePrice", "purchasePrice")},
                stock=stock.get((r["id"], False), {}).get("quantity", 0),
                damagedStock=stock.get((r["id"], True), {}).get("quantity", 0),
            )
            if lookup:
                v["barcode"] = r.get("barcode")
        if category in ("parties", "cash", "banks"):
            city = cities.get(r.get("cityCode"), {})
            v.update(
                accountType={"cash": "Cash", "banks": "Bank"}.get(category, r.get("accountType")),
                paymentTerms=r.get("paymentTerms"),
                openingBalance=r.get("openingBalance", 0) if financial(user) else 0,
                balance=net.get(r["id"], 0),
                city=city.get("name"),
                cityUr=city.get("urdu"),
            )
        if category == "salesmen" and can_salesman(user):
            h = salesman(conn, r["id"])
            v.update(totalPaid=h["totalPaid"], lastPaymentDate=h["lastPaymentDate"])
        rows.append(v)
    return rows


def can_salesman(user):
    return allowed(user, "coding", page="salesmen") and (
        allowed(user, "financial") or allowed(user, "reports") or financial(user)
    )


def visible(doc, user):
    if financial(user):
        return doc
    d = {k: v for k, v in doc.items() if k not in ("entries", "movements", "cancelledDocument")}
    if "lines" in d:
        d["lines"] = [{k: v for k, v in r.items() if k != "costBasis"} for r in d["lines"]]
    return d


def document_kinds(user):
    return [kind for kind in TITLES if allowed(user, document_section(kind), page=kind)]


def add_print_names(conn, documents):
    """Resolve just the names used by the visible bills in one indexed lookup."""
    fields = ("itemId", "warehouseId", "cashId", "methodId", "accountId", "partyId",
              "debitId", "creditId", "fromId", "toId")
    references = []
    for doc in documents:
        lines = [doc, *doc.get("lines", []), *doc.get("voucherLines", [])]
        references.append({line[k] for line in lines for k in fields if line.get(k)})
    ids = set().union(*references)
    if not ids:
        return
    ids.update([v.removeprefix("@salesman:") for v in ids if v.startswith("@salesman:")])
    labels = {}
    for row in conn.execute(
        """SELECT kind,id,details->>'name' AS name,details->>'urdu' AS urdu
           FROM master WHERE kind=ANY(%s) AND id=ANY(%s)""",
        (["items", "warehouses", "cash", "banks", "parties", "methods", "salesmen"], list(ids)),
    ):
        key = "@salesman:" + row["id"] if row["kind"] == "salesmen" else row["id"]
        labels[key] = {"name": row["name"], "urdu": row["urdu"]}
    for doc, keys in zip(documents, references):
        doc["printNames"] = {key: labels[key] for key in keys if key in labels}


def browse(conn, user, query):
    kinds = [kind for kind in document_kinds(user) if not query.get("kind") or query["kind"] == kind]
    if len(kinds) == 1:
        clauses = ["kind=%s"]
        args = [kinds[0]]
    else:
        clauses = ["kind=ANY(%s)"]
        args = [kinds]
    if query.get("postedOnly"):
        clauses.append("status='posted'")
    for key, col in [("from", "day>="), ("to", "day<="), ("id", "id="), ("number", "lower(number)=lower(")]:
        if query.get(key):
            clauses.append(col + "%s" + (")" if key == "number" else ""))
            args.append(valid_date(query[key]) if key in ("from", "to") else query[key])
    for word in query.get("search", "").split():
        clauses.append("lower(search_text) LIKE lower(%s) ESCAPE '!'")
        args.append("%" + word.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%")
    where = " AND ".join(clauses)
    if query.get("id") or query.get("number"):
        row = conn.execute("SELECT posted FROM document WHERE " + where, args).fetchone()
        documents = [visible(row["posted"], user)] if row else []
        if query.get("printNames"):
            add_print_names(conn, documents)
        return {"total": len(documents), "rows": documents}
    count = conn.execute("SELECT count(*) n FROM document WHERE " + where, args).fetchone()["n"]
    size = max(1, min(int(query.get("size", 20)), 100))
    offset = min(max(0, int(query.get("page", 0))), max(0, (count - 1) // size)) * size
    order = "sequence DESC"
    if query.get("kind"):
        order = (
            "substring(number from '-([0-9]+)$')::numeric DESC NULLS LAST, lower(number) DESC, sequence DESC"
        )
    rows = conn.execute(
        "SELECT posted FROM document WHERE " + where + " ORDER BY " + order + " LIMIT %s OFFSET %s",
        (*args, size, offset),
    )
    documents = [visible(r["posted"], user) for r in rows]
    if query.get("printNames"):
        add_print_names(conn, documents)
    return {"total": count, "rows": documents}


def month_start(base, offset):
    n = base.year * 12 + base.month - 1 + offset
    return date(n // 12, n % 12 + 1, 1)


def dashboard(conn, user, b, requested=""):
    m = masters(conn)
    now = date.fromisoformat(today())
    month = month_start(now, 0)
    year = int(b["profile"]["financialYear"][:4])
    start = (
        date(year, 7, 1)
        if requested in ("year", "financial year", "this year")
        else month_start(now, -2)
        if requested in ("quarter", "last 3 months", "90 days")
        else month
    )
    end = (
        date(year + 1, 7, 1) if requested in ("year", "financial year", "this year") else month_start(now, 1)
    )

    def totals(start, end):
        rows = conn.execute(
            """SELECT kind,sum((posted->>'total')::numeric) total FROM document WHERE status='posted' AND day>=%s AND day<%s GROUP BY kind""",
            (start, end),
        )
        t = {r["kind"]: r["total"] for r in rows}
        return {
            "sales": t.get("sale", 0) + t.get("counter", 0) - t.get("sale-return", 0),
            "purchases": t.get("purchase", 0) - t.get("purchase-return", 0),
        }

    stock = stocks(conn)
    net = balances(conn)
    catalog = accounts(m)

    def group(typ, sign, positive):
        vals = [sign * net.get(k, 0) for k, v in catalog.items() if v["accountType"] == typ]
        return sum(max(0, n) if positive else n for n in vals)

    due = overdue(conn)
    data = totals(start, end)
    data.update(
        cash=group("Cash", 1, False),
        receivables=group("Customer", 1, True),
        payables=group("Supplier", -1, True),
        stockValue=sum(r["value"] for r in stock.values()),
        monthProfit=profit(conn, month, month_start(now, 1))["netProfit"],
        yearProfit=profit(conn, date(year, 7, 1), date(year + 1, 7, 1))["netProfit"],
        outstanding=sum(r["outstanding"] for r in due),
        overdueCount=sum(r["status"] == "overdue" for r in due),
        overdueAmount=sum(r["outstanding"] for r in due if r["status"] == "overdue"),
    )
    series = [
        dict(
            label=month_start(now, i).strftime("%b").replace("Sep", "Sept"),
            **totals(month_start(now, i), month_start(now, i + 1)),
        )
        for i in range(-6, 1)
    ]
    if not financial(user):
        data = dict.fromkeys(data, 0)
        for r in series:
            r.update(sales=0, purchases=0)
    low = [
        dict(r, stock=stock.get((r["id"], False), {}).get("quantity", 0))
        for r in m["items"]
        if r.get("active") and allowed(user, "inventory")
    ]
    recent = conn.execute(
        "SELECT posted FROM document WHERE status='posted' AND kind=ANY(%s) ORDER BY day DESC,sequence DESC LIMIT 12",
        (document_kinds(user),),
    )
    return dict(
        data,
        series=series,
        activity=[visible(r["posted"], user) for r in recent],
        lowStock=sorted((r for r in low if r["stock"] <= r.get("minimumStock", 0)), key=lambda r: r["stock"]),
    )
