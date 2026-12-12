"""Compare browser invoice and opening stock totals with the posting rules."""

import json
import random
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shop.books import number, rounded, trade_totals

BROWSER_TOTALS = """
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { calculateDocumentTotals, lineDiscountAmount, matchesDecimalStep, voucherLineTotal } from './web/js/demo-accounting.js';
assert(matchesDecimalStep('1234567.89', '0', '0.01'));
assert(matchesDecimalStep('9999999999.9876', '0.0001', '0.0001'));
assert(matchesDecimalStep('.15', '.05', '0.1'));
assert(!matchesDecimalStep('1234567.891', '0', '0.01'));
assert(!matchesDecimalStep('9999999999.98765', '0.0001', '0.0001'));
assert(!matchesDecimalStep('.20', '.05', '0.1'));
const { invoices, openingStock } = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify({
  invoices: invoices.map(([document, precision]) => ({
    totals: calculateDocumentTotals(document, precision),
    percentDiscounts: document.lines.map(line => lineDiscountAmount(line.quantity, line.rate, line.tax, precision))
  })),
  openingStock: openingStock.map(line => voucherLineTotal('opening', line, 2))
}));
"""
AMOUNTS = ("total", "subtotal", "lineDiscount", "discount", "tax")
LINE_AMOUNTS = (
    "quantity",
    "rate",
    "gross",
    "discount",
    "net",
    "allocatedDiscount",
    "netAfterDiscount",
    "taxAmount",
    "total",
)


def cases():
    yield {"lines": [{"quantity": 1, "rate": 849, "tax": 17.5}]}, 2
    yield {"lines": [{"quantity": 2, "rate": 849, "tax": 17.5}]}, 2
    yield {"lines": [{"quantity": 1.00005, "rate": 1.00105, "tax": 7.5}]}, 4
    yield {"lines": [{"quantity": 1, "rate": 214425.12345, "tax": 5e-7}]}, 4
    source = random.Random(1487)
    for precision in range(5):
        for _ in range(300):
            lines = [
                {
                    "quantity": source.randrange(1, 5),
                    "rate": source.randrange(10, 1100),
                    "discount": source.choice((0, 1, 2.125)),
                    "tax": source.choice((0, 0, 5, 7.5, 12.5, 17.5)),
                }
                for _ in range(source.randrange(1, 5))
            ]
            yield {"lines": lines, "discount": source.choice((0, 1, 2.125, 5))}, precision


if __name__ == "__main__":
    inputs = list(cases())
    opening_stock = [
        {"openingKind": "Inventory", "quantity": qty, "rate": rate}
        for qty, rate in (
            ("0.0625", "0.7192"),
            ("0.06255", "0.71925"),
            ("1", "2.00005"),
            ("0.002", "1.00005"),
            ("123.4567", "98.7654321"),
            ("20", "1e-6"),
        )
    ]
    output = subprocess.check_output(
        ["node", "--input-type=module", "-e", BROWSER_TOTALS],
        input=json.dumps({"invoices": inputs, "openingStock": opening_stock}),
        text=True,
        cwd=ROOT,
    )
    results = json.loads(output, parse_float=Decimal)
    for (document, precision), result in zip(inputs, results["invoices"], strict=True):
        actual = result["totals"]
        expected = trade_totals(document, precision)
        for field in AMOUNTS:
            assert actual[field] == expected[field], (document, precision, field, actual[field], expected[field])
        for browser, posted, discount in zip(
            actual["lines"], expected["lines"], result["percentDiscounts"], strict=True
        ):
            for field in LINE_AMOUNTS:
                assert browser[field] == posted[field], (document, precision, field, browser[field], posted[field])
            expected_discount = rounded(posted["gross"] * posted["tax"] / 100, precision)
            assert discount == expected_discount, (document, precision, discount, expected_discount)
    for line, displayed in zip(opening_stock, results["openingStock"], strict=True):
        expected = rounded(rounded(number(line["quantity"])) * number(line["rate"]))
        assert displayed == expected, (line, displayed, expected)
    print(f"Browser and PostgreSQL posting totals matched at every precision across {len(inputs)} invoices.")
    print(f"Exact opening inventory totals matched across {len(opening_stock)} cases.")
