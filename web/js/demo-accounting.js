// Browser-side estimates for the entry form. Confirmed postings come from PostgreSQL.
const SCALE = 10000;
const MAX_AMOUNT = 10000000000;
const toMinor = (amount) => Math.round(amount * SCALE);
const toMajor = (amount) => amount / SCALE;
const fixed = (amount, precision) => Number(amount.toFixed(precision));
const norm = value => String(value ?? '').trim().toLowerCase();

export function numberValue(value, title, { min = 0, max = MAX_AMOUNT, integer = false } = {}) {
  const number = Number(value ?? 0);
  if (!Number.isFinite(number) || number < min || number > max || (integer && !Number.isInteger(number))) {
    const range = min > 0 ? `greater than zero and no more than ${max.toLocaleString('en-PK')}` : `between 0 and ${max.toLocaleString('en-PK')}`;
    throw new Error(`${title} must be ${integer ? 'a whole number ' : ''}${range}.`);
  }
  return number;
}

export function voucherLines(doc) {
  return doc.voucherLines ?? [doc];
}

export function lineDiscountPercentage(line, precision = 4) {
  const gross = Number(line.gross ?? Number(line.quantity ?? 0) * Number(line.rate ?? 0));
  return gross > 0 ? fixed(Number(line.discount ?? 0) / gross * 100, precision) : 0;
}

export function voucherLineTotal(kind, line, precision) {
  if (kind === 'opening' && norm(line.openingKind) === 'inventory') {
    const quantity = toMinor(numberValue(line.quantity, 'Opening quantity'));
    return toMajor(Math.round(quantity * numberValue(line.rate, 'Opening rate')));
  }
  return fixed(numberValue(line.amount, 'Amount'), precision);
}

export function calculateDocumentTotals(data, precision = 2) {
  const factor = 10 ** precision;
  const round = (amount) => Math.round((amount + Number.EPSILON) * factor) / factor;
  let subtotal = 0;
  let lineDiscount = 0;
  const netLines = (data.lines ?? []).map((line, index) => {
    const prefix = `Line ${index + 1}`;
    const quantity = fixed(numberValue(line.quantity, `${prefix} quantity`), 4);
    const rate = fixed(numberValue(line.rate, `${prefix} rate`), 4);
    const gross = round(numberValue(quantity * rate, `${prefix} total`));
    const discount = round(numberValue(line.discount, `${prefix} discount`));
    if (discount > gross) throw new Error(`${prefix} discount exceeds the line amount.`);
    const net = round(gross - discount);
    subtotal += gross;
    lineDiscount += discount;
    const tax = numberValue(line.tax, `${prefix} tax percentage`, { max: 100 });
    return { ...line, quantity, rate, discount, tax, gross, net };
  });
  const discount = round(numberValue(data.discount, 'Invoice discount'));
  const net = round(subtotal - lineDiscount);
  if (discount > net) throw new Error('Invoice discount exceeds the discounted subtotal.');
  let remainingBase = net;
  let remainingDiscount = discount;
  let tax = 0;
  const lines = netLines.map((line) => {
    const allocatedDiscount = remainingBase ? round(remainingDiscount * line.net / remainingBase) : 0;
    remainingDiscount = round(remainingDiscount - allocatedDiscount);
    remainingBase = round(remainingBase - line.net);
    const netAfterDiscount = round(line.net - allocatedDiscount);
    const taxAmount = round(netAfterDiscount * line.tax / 100);
    tax += taxAmount;
    return { ...line, allocatedDiscount, netAfterDiscount, taxAmount, total: round(line.net + taxAmount) };
  });
  const total = round(net - discount + tax);
  return { lines, subtotal: round(subtotal), lineDiscount: round(lineDiscount), tax: round(tax), discount, total: numberValue(total, 'Grand total') };
}

export const salesmanAccountId = id => `@salesman:${id}`;
