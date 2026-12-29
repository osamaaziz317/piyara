"""Post documents in business-date order. Amounts and stock share four decimal places."""

from collections import defaultdict, deque
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .db import FINANCIAL, TITLES, js, masters

ZERO = Decimal(0)
WALK_IN_ACCOUNT = "@walk-in"
WALK_IN_KINDS = {"counter", "sale-return"}
RETURN_INVOICE_KINDS = {"sale-return": ("sale", "counter"), "purchase-return": ("purchase",)}
SYSTEM = [
    ("inventory", "1200", "Inventory", "کارآمد اسٹاک", "Inventory", "Asset"),
    ("damaged", "1210", "Damaged Inventory", "خراب اسٹاک", "Inventory", "Asset"),
    ("purchase-tax", "1250", "Tax on Purchases", "خریداری پر ٹیکس", "Tax", "Asset"),
    ("walk-in", "1290", "Walk-in Sales Clearing", "کاؤنٹر سیل", "Receivables", "Asset"),
    ("sales-tax", "2300", "Tax on Sales", "فروخت پر ٹیکس", "Tax", "Liability"),
    ("opening", "3000", "Opening Balance Equity", "ابتدائی بیلنس", "Equity", "Equity"),
    ("sales", "4000", "Sales", "فروخت", "Sales", "Sale"),
    ("sales-return", "4010", "Sales Returns", "واپسی فروخت", "Sales", "Sale Return"),
    ("breakage-recovery", "4100", "Breakage Recovery", "ٹوٹ پھوٹ کی وصولی", "Other Income", "Income"),
    ("cogs", "5000", "Cost of Goods Sold", "فروخت شدہ مال کی لاگت", "Cost of Goods Sold", "COGS"),
    (
        "stock-variance",
        "5010",
        "Stock Cost Adjustment",
        "اسٹاک لاگت کی ایڈجسٹمنٹ",
        "Cost of Goods Sold",
        "COGS",
    ),
    ("breakage-expense", "5110", "Breakage Expense", "ٹوٹ پھوٹ کا خرچ", "Operating Expenses", "Expense"),
]


def number(value, title="Amount", maximum=10**10):
    try:
        result = Decimal(str(value if value not in ("", None) else 0))
        if result.is_finite() and 0 <= result <= maximum:
            return result
    except InvalidOperation:
        pass
    raise ValueError(f"Invalid {title.lower()}.")


def rounded(value, precision=4):
    return Decimal(value).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP)


def valid_date(value):
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except (ValueError, TypeError):
        pass
    raise ValueError("Enter a valid date in YYYY-MM-DD format.")


def accounts(m):
    rows = [
        {"id": "@" + i, "code": "G-" + c, "name": n, "urdu": u, "group": g, "accountType": t}
        for i, c, n, u, g, t in SYSTEM
    ]
    groups = {r["id"]: r["name"] for r in m["groups"]}
    defaults = {
        "Customer": "Trade Receivables",
        "Supplier": "Trade Payables",
        "Expense": "Operating Expenses",
        "Income": "Other Income",
    }
    for r in m["parties"]:
        rows.append(
            dict(r, group=groups.get(r.get("groupId")) or defaults.get(r["accountType"], r["accountType"]))
        )
    for kind, group, typ in [("cash", "Cash Accounts", "Cash"), ("banks", "Bank Accounts", "Bank")]:
        rows.extend(dict(r, group=group, accountType=typ) for r in m[kind])
    rows.extend(
        dict(
            r, id="@salesman:" + r["id"], salesmanId=r["id"], group="Salesman Payments", accountType="Expense"
        )
        for r in m["salesmen"]
    )
    return {r["id"]: r for r in rows}


def invoice_party(doc):
    return doc.get("partyId") or WALK_IN_ACCOUNT


def trade_totals(doc, p):
    lines = []
    for raw in doc.get("lines", []):
        qty, rate = rounded(number(raw["quantity"])), rounded(number(raw["rate"]))
        gross = rounded(number(qty * rate), p)
        discount = rounded(number(raw.get("discount")), p)
        if qty <= 0 or discount > gross:
            raise ValueError("Check the line quantity and discount.")
        lines.append(
            dict(
                raw,
                quantity=qty,
                rate=rate,
                gross=gross,
                discount=discount,
                net=gross - discount,
                tax=number(raw.get("tax"), "tax", 100),
            )
        )
    if not lines:
        raise ValueError("Add at least one item.")
    subtotal = sum(r["gross"] for r in lines)
    line_discount = sum(r["discount"] for r in lines)
    discount = rounded(number(doc.get("discount")), p)
    base = subtotal - line_discount
    if discount > base:
        raise ValueError("Invoice discount exceeds the line total.")
    remaining = discount
    for r in lines:
        share = rounded(remaining * r["net"] / base, p) if base else ZERO
        base -= r["net"]
        remaining -= share
        after = r["net"] - share
        tax = rounded(after * r["tax"] / 100, p)
        r.update(allocatedDiscount=share, netAfterDiscount=after, taxAmount=tax, total=r["net"] + tax)
    tax = sum(r["taxAmount"] for r in lines)
    return {
        "lines": lines,
        "subtotal": subtotal,
        "lineDiscount": line_discount,
        "discount": discount,
        "tax": tax,
        "total": number(subtotal - line_discount - discount + tax),
    }


class Posting:
    def __init__(self, conn, settings):
        self.conn, self.settings = conn, settings
        self.masters = masters(conn)
        self.accounts = accounts(self.masters)
        self.items = {r["id"]: r for r in self.masters["items"]}
        self.warehouses = {r["id"] for r in self.masters["warehouses"]}
        self.default_warehouse = next((r["id"] for r in self.masters["warehouses"]), None)
        self.lots = {}

    def prior_lots(self, key):
        row = self.conn.execute(
            "SELECT lots FROM movement WHERE item=%s AND warehouse=%s AND damaged=%s ORDER BY id DESC LIMIT 1",
            key,
        ).fetchone()
        return row["lots"] if row else []

    def record_movement(self, doc, key, quantity, value):
        self.conn.execute(
            "INSERT INTO movement(document_id,item,warehouse,damaged,day,quantity,value,lots) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (doc.get("id"), *key, doc.get("date"), quantity, value, js(self.lots[key])),
        )

    def move(self, doc, line, qty, cost, damaged=False):
        item = self.items.get(line.get("itemId"))
        wh = line.get("warehouseId") or doc.get("warehouseId") or self.default_warehouse
        if not item or wh not in self.warehouses or not qty:
            raise ValueError("Select an item, warehouse and nonzero quantity.")
        key = (item["id"], wh, damaged)
        if key not in self.lots:
            self.lots[key] = self.prior_lots(key)
        lots = self.lots[key]
        available = sum(r[0] for r in lots)
        if qty < 0 and not doc.get("allowNegative") and -qty > available:
            raise ValueError(f"{item['name']} has only {max(0, available)} in the selected warehouse.")
        if qty < 0 and doc.get("valuation") == "weightedAverage" and available > 0:
            lots[:] = [[available, sum(r[1] for r in lots)]]
        remaining, value, remaining_cost = abs(qty), ZERO, cost
        for lot in lots:
            if not remaining or lot[0] * qty >= 0:
                continue
            take = min(remaining, abs(lot[0]))
            recovered = rounded(lot[1] * take / lot[0])
            sign = 1 if qty > 0 else -1
            lot[0] += sign * take
            lot[1] += sign * recovered
            value += sign * recovered
            if qty > 0:
                remaining_cost -= rounded(remaining_cost * take / remaining)
            remaining -= take
        if remaining:
            tail = (
                remaining_cost
                if qty > 0
                else -rounded(remaining * number(line.get("costBasis", item.get("purchasePrice"))))
            )
            lots.append([remaining if qty > 0 else -remaining, tail])
            value += tail
        lots[:] = [r for r in lots if r[0]]
        self.record_movement(doc, key, qty, value)
        doc["movements"].append(
            {"itemId": item["id"], "warehouseId": wh, "damaged": damaged, "quantity": qty, "value": value}
        )
        return value

    def opening_item(self, doc, line):
        qty = rounded(number(line.get("quantity")))
        if qty <= 0:
            raise ValueError("Enter an opening quantity.")
        return self.move(doc, line, qty, rounded(qty * number(line.get("rate"))))

    def journal(self, doc, entries, details):
        totals = defaultdict(lambda: [ZERO, ZERO])
        for account, amount in entries:
            if not amount:
                continue
            if account not in self.accounts:
                raise ValueError("Unknown posting account.")
            if amount > 0:
                totals[account][0] += amount
            else:
                totals[account][1] -= amount
        if sum(dr - cr for dr, cr in totals.values()) != 0:
            raise ValueError("Debits and credits must balance.")
        result = []
        for account, (debit, credit) in totals.items():
            self.conn.execute(
                "INSERT INTO journal(document_id,account,day,debit,credit,details) VALUES (%s,%s,%s,%s,%s,%s)",
                (doc.get("id"), account, doc.get("date"), debit, credit, js(details.get(account, []))),
            )
            result.append({"accountId": account, "debit": debit, "credit": credit})
        return result

    def opening(self):
        doc = {"movements": []}
        entries = []
        for a in self.accounts.values():
            amount = rounded(number(a.get("openingBalance"))) * (
                -1 if str(a.get("openingType")).lower() == "credit" else 1
            )
            entries.extend([(a["id"], amount), ("@opening", -amount)])
        for item in self.items.values():
            qty = rounded(number(item.get("openingStock")))
            if qty:
                cost = rounded(qty * number(item.get("openingRate", item.get("purchasePrice"))))
                value = self.move(
                    doc, {"itemId": item["id"], "warehouseId": item.get("openingWarehouseId")}, qty, cost
                )
                entries.extend([("@inventory", value), ("@opening", -value)])
        self.journal(doc, entries, {})

    def cash(self, key):
        if self.accounts.get(key, {}).get("accountType") not in ("Cash", "Bank"):
            raise ValueError("Select a cash or bank account.")

    def referenced_invoice(self, doc):
        row = self.conn.execute(
            "SELECT posted FROM document WHERE lower(number)=lower(%s) AND status='posted' AND (day,sequence)<(%s,%s)",
            (doc["reference"], doc["date"], doc["order"]),
        ).fetchone()
        return row["posted"] if row else None

    def trade(self, doc, p):
        kind = doc["kind"]
        totals = trade_totals(doc, p)
        total, tax = totals["total"], totals["tax"]
        paid = rounded(number(doc.get("paid")), p)
        damaged = kind.startswith("breakage")
        if damaged and paid:
            raise ValueError("Set the payment to zero for a breakage document.")
        if paid > total:
            if kind.endswith("-return"):
                raise ValueError("The refund amount exceeds the return total. Adjust the refund before saving.")
            raise ValueError("The payment amount exceeds the invoice total. Adjust the payment before saving.")
        party = invoice_party(doc)
        group = self.accounts.get(party, {}).get("accountType")
        if kind.startswith("purchase") and group != "Supplier":
            raise ValueError("Select a supplier.")
        if (kind == "sale" or (kind in WALK_IN_KINDS and total > paid)) and group != "Customer":
            raise ValueError("Select a customer.")
        if paid:
            self.cash(doc.get("cashId"))
        ref = None
        linked_id = doc.get("referenceInvoiceId") if kind in RETURN_INVOICE_KINDS else None
        if kind in RETURN_INVOICE_KINDS and doc.get("reference"):
            ref = self.referenced_invoice(doc)
        if linked_id and (
            not ref
            or ref["id"] != linked_id
            or ref["kind"] not in RETURN_INVOICE_KINDS[kind]
            or invoice_party(ref) != party
        ):
            raise ValueError("The linked invoice must remain posted for the same party.")
        use_reference_cost = ref and (
            ref.get("partyId") == party or (linked_id and invoice_party(ref) == party)
        )
        returned = defaultdict(lambda: ZERO)
        if linked_id:
            for r in self.conn.execute(
                """SELECT l.details FROM document d JOIN document_line l ON d.id=l.document_id
               WHERE d.source->>'referenceInvoiceId'=%s AND d.status='posted' AND (d.day,d.sequence)<(%s,%s)""",
                (linked_id, doc["date"], doc["order"]),
            ):
                line = r["details"]
                returned[line["itemId"]] += rounded(number(line["quantity"]))
        stock = ZERO
        for line in totals["lines"]:
            qty = line["quantity"]
            key = line["itemId"]
            if key not in self.items:
                raise ValueError("Unknown item.")
            if linked_id:
                returned[key] += qty
                if returned[key] > sum(
                    number(l["quantity"]) for l in ref.get("lines", []) if l["itemId"] == key
                ):
                    raise ValueError("Return quantity exceeds the linked invoice.")
            cost = line["netAfterDiscount"]
            if kind == "sale-return":
                moves = (
                    [m for m in ref.get("movements", []) if m["itemId"] == key and m["quantity"] < 0]
                    if use_reference_cost
                    else []
                )
                cost = rounded(
                    qty
                    * (
                        sum(m["value"] for m in moves) / sum(m["quantity"] for m in moves)
                        if moves
                        else number(line.get("costBasis", self.items[key].get("purchasePrice")))
                    )
                )
            incoming = kind in ("purchase", "sale-return", "breakage-receive")
            stock += self.move(doc, line, qty if incoming else -qty, cost, damaged)
        doc.update(totals, paid=paid, balance=ZERO if damaged else total - paid)
        net = total - tax
        if kind == "purchase":
            e = [
                ("@inventory", stock),
                ("@stock-variance", net - stock),
                ("@purchase-tax", tax),
                (party, -total),
            ]
        elif kind == "purchase-return":
            e = [
                (party, total),
                ("@inventory", stock),
                ("@stock-variance", -net - stock),
                ("@purchase-tax", -tax),
            ]
        elif kind in ("sale", "counter"):
            e = [
                (party, total),
                ("@sales", -net),
                ("@sales-tax", -tax),
                ("@cogs", -stock),
                ("@inventory", stock),
            ]
        elif kind == "sale-return":
            e = [
                ("@sales-return", net),
                ("@sales-tax", tax),
                (party, -total),
                ("@inventory", stock),
                ("@cogs", -stock),
            ]
        else:
            e = [
                ("@damaged", stock),
                (
                    "@breakage-recovery"
                    if kind == "breakage-receive" and doc.get("breakageTreatment") != "expense"
                    else "@breakage-expense",
                    -stock,
                ),
            ]
        if paid:
            cash = paid if kind in ("sale", "counter", "purchase-return") else -paid
            e.extend([(doc["cashId"], cash), (party, -cash)])
        return e

    def post(self, raw):
        doc = dict(raw, title=TITLES[raw["kind"]], total=ZERO, balance=ZERO, movements=[])
        kind = doc["kind"]
        p = int(doc.get("precision", self.settings["decimalPrecision"]))
        if not 0 <= p <= 4:
            raise ValueError("Invalid decimal precision.")
        details = defaultdict(list)
        if kind not in FINANCIAL:
            entries = self.trade(doc, p)
        else:
            entries = []
            lines = []
            for i, r in enumerate(doc.get("voucherLines", [dict(doc)])):
                account = (
                    r.get("partyId")
                    or r.get("accountId")
                    or r.get("debitId")
                    or r.get("toId")
                    or r.get("cashId")
                )
                amount = rounded(number(r.get("amount")), p)
                if kind == "opening" and str(r.get("openingKind")).lower() == "inventory":
                    amount = self.opening_item(doc, r)
                    rows = [("@inventory", amount), ("@opening", -amount)]
                elif amount <= 0:
                    raise ValueError("Enter an amount greater than zero.")
                elif kind in ("receipt", "payment"):
                    self.cash(r.get("cashId"))
                    if not any(a["id"] == account for a in self.masters["parties"]) and not (
                        kind == "payment" and self.accounts.get(account, {}).get("salesmanId")
                    ):
                        raise ValueError("Select a party account.")
                    incoming = amount if kind == "receipt" else -amount
                    rows = [(r["cashId"], incoming), (account, -incoming)]
                elif kind in ("journal", "transfer"):
                    dr, cr = (
                        (r.get("toId"), r.get("fromId"))
                        if kind == "transfer"
                        else (r.get("debitId"), r.get("creditId"))
                    )
                    if dr == cr:
                        raise ValueError("Select two different accounts.")
                    if kind == "transfer":
                        self.cash(dr)
                        self.cash(cr)
                    rows = [(dr, amount), (cr, -amount)]
                else:
                    net = -amount if str(r.get("openingType")).lower() == "credit" else amount
                    rows = [(account, net), ("@opening", -net)]
                entries.extend(rows)
                label = self.accounts.get(account) or self.items.get(r.get("itemId"), {})
                line = dict(r, total=amount, party=label.get("name"), partyUr=label.get("urdu"))
                if kind in ("receipt", "payment"):
                    self.conn.execute(
                        "INSERT INTO settlement VALUES(%s,%s,%s,%s)",
                        (
                            doc["id"],
                            account,
                            i,
                            js(
                                {
                                    k: v
                                    for k, v in line.items()
                                    if k not in ("movements", "entries", "voucherLines")
                                }
                            ),
                        ),
                    )
                if "voucherLines" in raw:
                    lines.append(line)
                    for aid, val in rows:
                        details[aid].append(
                            {
                                "debit": max(0, val),
                                "credit": max(0, -val),
                                "reference": r.get("reference", ""),
                                "narration": r.get("narration", ""),
                            }
                        )
                doc["total"] += amount
            if "voucherLines" in raw:
                if not lines:
                    raise ValueError("Add a voucher line.")
                doc["voucherLines"] = lines
        aid = (
            doc.get("partyId")
            or doc.get("accountId")
            or doc.get("debitId")
            or doc.get("toId")
            or doc.get("cashId")
        )
        walk_in = kind in WALK_IN_KINDS and invoice_party(doc) == WALK_IN_ACCOUNT
        label = {} if walk_in else self.accounts.get(aid, {})
        doc.update(
            party=label.get("name")
            or (
                "Walk-in Customer"
                if walk_in
                else self.items.get(doc.get("itemId"), {}).get("name", "—")
            ),
            partyUr=label.get("urdu") or ("کاؤنٹر خریدار" if walk_in or kind == "counter" else ""),
        )
        if "voucherLines" in doc:
            doc.update(
                party=", ".join(dict.fromkeys(l["party"] for l in doc["voucherLines"] if l.get("party")))
                or "—",
                partyUr=(doc["voucherLines"][0].get("partyUr") or "")
                if len(doc["voucherLines"]) == 1
                else "",
            )
        if kind in ("sale", "counter"):
            terms = doc.get("terms", self.accounts.get(aid, {}).get("paymentTerms"))
            if "terms" not in doc and terms is None:
                terms = self.settings.get("paymentTerms")
            if terms is not None:
                doc.update(
                    terms=int(number(terms, "terms", 3650)),
                    dueDate=(date.fromisoformat(doc["date"]) + timedelta(days=int(terms))).isoformat(),
                )
        doc["entries"] = self.journal(doc, entries, details)
        return doc


class OpeningPreview(Posting):
    def __init__(self, conn, settings, cutoff):
        super().__init__(conn, settings)
        self.cutoff = cutoff
        self.replayed = {}

    def prior_lots(self, key):
        row = self.conn.execute(
            """SELECT m.lots FROM movement m LEFT JOIN document d ON d.id=m.document_id
             WHERE m.item=%s AND m.warehouse=%s AND m.damaged=%s
               AND (m.document_id IS NULL OR (d.day,d.sequence)<(%s,%s))
             ORDER BY m.id DESC LIMIT 1""",
            (*key, *self.cutoff),
        ).fetchone()
        return row["lots"] if row else []

    def record_movement(self, doc, key, quantity, value):
        # The layers and recorded document movements already live in memory.
        return

    def referenced_invoice(self, doc):
        invoice = super().referenced_invoice(doc)
        return self.replayed.get(invoice["id"], invoice) if invoice else None

    def replay_before(self, position):
        for row in self.conn.execute(
            """SELECT original FROM source_document
             WHERE (day,sequence)>(%s,%s) AND (day,sequence)<(%s,%s)
               AND status='posted' AND (kind='opening' OR NOT kind=ANY(%s))
             ORDER BY day,sequence""",
            (*self.cutoff, *position, list(FINANCIAL)),
        ):
            doc = dict(row["original"], movements=[])
            if doc["kind"] == "opening":
                for line in doc.get("voucherLines", [doc]):
                    if str(line.get("openingKind")).lower() == "inventory":
                        self.opening_item(doc, line)
            else:
                self.trade(doc, int(doc.get("precision", self.settings["decimalPrecision"])))
                self.replayed[doc["id"]] = doc


def preview_opening(conn, settings, draft):
    """Value the inventory lines at the voucher's position without writing movements."""
    day = date.fromisoformat(valid_date(draft["date"]))
    rid = draft.get("id")
    if rid:
        old = conn.execute(
            "SELECT day,sequence FROM document WHERE id=%s AND kind='opening' AND status='posted'", (rid,)
        ).fetchone()
        if not old:
            raise ValueError("The opening voucher is no longer available.")
        old_position = old["day"], old["sequence"]
        position = day, old["sequence"]
    else:
        order = conn.execute("SELECT coalesce(max(sequence),0)+1 AS n FROM document").fetchone()["n"]
        position = old_position = day, order
    preview = OpeningPreview(conn, settings, min(position, old_position))
    if position > old_position:
        # Moving a saved voucher forward removes its effects from intermediate documents.
        preview.replay_before(position)
    doc = {"movements": []}
    return sum((preview.opening_item(doc, line) for line in draft["lines"]), ZERO)


def write_source(conn, doc):
    raw = dict(doc)
    field = "lines" if "lines" in raw else "voucherLines" if "voucherLines" in raw else None
    rows = raw.get(field, [])
    if field:
        raw[field] = []
    conn.execute(
        """INSERT INTO document(id,kind,number,day,sequence,status,source) VALUES(%s,%s,%s,%s,%s,%s,%s)
      ON CONFLICT(id) DO UPDATE SET day=excluded.day,status=excluded.status,source=excluded.source""",
        (
            raw["id"],
            raw["kind"],
            raw["number"],
            valid_date(raw["date"]),
            raw["order"],
            raw["status"],
            js(raw),
        ),
    )
    conn.execute("DELETE FROM document_line WHERE document_id=%s", (raw["id"],))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO document_line VALUES(%s,%s,%s)", [(raw["id"], i, js(r)) for i, r in enumerate(rows)]
        )


def rebuild(conn, settings, start=None, parties=None):
    engine = Posting(conn, settings)
    condition = " WHERE (day,sequence)>=(%s,%s)" if start else ""
    for table in ("settlement", "journal", "movement"):
        if start:
            conn.execute(
                f"DELETE FROM {table} WHERE document_id IN (SELECT id FROM document" + condition + ")", start
            )
        else:
            conn.execute("DELETE FROM " + table)
    if not start:
        engine.opening()
    for row in conn.execute(
        "SELECT original FROM source_document" + condition + " ORDER BY day,sequence", start or ()
    ):
        raw = row["original"]
        if raw["status"] == "cancelled":
            posted = {
                **raw.get("cancelledDocument", {}),
                **{
                    k: v
                    for k, v in raw.items()
                    if k.startswith(("updated", "cancelled")) and k != "cancelledDocument"
                },
                "status": "cancelled",
            }
            if not raw.get("cancelledDocument"):
                posted.update(raw)
        else:
            posted = engine.post(raw)
        search = " ".join(
            str(l.get(k) or "")
            for l in [posted, *posted.get("voucherLines", [])]
            for k in ("number", "date", "title", "reference", "narration", "party", "partyUr")
        )
        search += " " + date.fromisoformat(raw["date"]).strftime("%d-%m-%Y")
        conn.execute(
            "UPDATE document SET posted=%s,search_text=%s WHERE id=%s", (js(posted), search, raw["id"])
        )
    if not settings.get("negativeStock") and any(
        sum(lot[0] for lot in lots) < 0 for lots in engine.lots.values()
    ):
        raise ValueError("Stock would become negative.")
    if parties is None or parties:
        rebuild_allocations(conn, parties)


def allocation_parties(doc):
    if not doc or doc["kind"] not in ("sale", "counter", "receipt", "sale-return"):
        return set()
    return {line["partyId"] for line in doc.get("voucherLines", [doc]) if line.get("partyId")}


def rebuild_allocations(conn, parties):
    params = (list(parties),) if parties is not None else ()
    if parties is None:
        conn.execute("DELETE FROM allocation")
    else:
        conn.execute(
            "DELETE FROM allocation WHERE invoice_id IN (SELECT id FROM document WHERE source->>'partyId'=ANY(%s))",
            params,
        )
    invoices = defaultdict(deque)
    by_id = {}
    by_number = {}
    credits = defaultdict(list)
    allocations = []

    def apply(source, day, amount, field, eligible):
        for inv in eligible:
            used = min(amount, inv["remaining"])
            if used:
                allocations.append(
                    (
                        inv["id"],
                        source,
                        day,
                        used if field == "paid" else 0,
                        used if field == "returned" else 0,
                    )
                )
                inv["remaining"] -= used
                amount -= used
            if not amount:
                break
        return amount

    sql = "SELECT posted FROM document WHERE status='posted' AND kind IN ('sale','counter','receipt','sale-return')"
    if parties is not None:
        sql += " AND (source->>'partyId'=ANY(%s) OR id IN (SELECT document_id FROM settlement WHERE party=ANY(%s)))"
    for row in conn.execute(sql + " ORDER BY day,sequence", params * 2):
        doc = row["posted"]
        kind, day, source = doc["kind"], doc["date"], doc["id"]
        if kind in ("sale", "counter"):
            party = doc.get("partyId")
            inv = {"id": source, "remaining": doc["balance"]}
            invoices[party].append(inv)
            by_id[(party, source)] = inv
            by_number[(party, doc["number"].lower())] = inv
            for credit in sorted(credits[party], key=lambda c: c[2] != "paid"):
                credit[1] = apply(credit[0], day, credit[1], credit[2], [inv])
            credits[party] = [c for c in credits[party] if c[1]]
        else:
            field = "paid" if kind == "receipt" else "returned"
            for line in doc.get("voucherLines", [doc]):
                party = line.get("partyId")
                if parties is not None and party not in parties:
                    continue
                ref = line.get("referenceInvoiceId")
                target = (
                    by_id.get((party, ref))
                    if ref
                    else by_number.get((party, str(line.get("reference", "")).lower()))
                )
                if ref and not target:
                    # Preserve a referenced receipt in the cash ledger if its invoice is cancelled.
                    continue
                amount = line["total"] if kind == "receipt" else doc["balance"]
                rest = apply(source, day, amount, field, [target] if target else invoices[party])
                if rest and (not target or (kind == "receipt" and line.get("carryForward", True))):
                    credits[party].append([source, rest, field])
                while invoices[party] and not invoices[party][0]["remaining"]:
                    invoices[party].popleft()
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO allocation VALUES(%s,%s,%s,%s,%s)", allocations)
