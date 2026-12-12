// Browser-side estimates for the entry form. Confirmed postings come from PostgreSQL.
const SCALE = 10000;
const DETAIL_SCALE = BigInt(SCALE);
const GROSS_SCALE = DETAIL_SCALE * DETAIL_SCALE;
const MAX_AMOUNT = 10000000000;
const toMajor = (amount) => amount / SCALE;
const fixed = (amount, precision) => Number(amount.toFixed(precision));
const norm = value => String(value ?? '').trim().toLowerCase();

// Read numbers in the same decimal form that the API sends to PostgreSQL.
function decimalRatio(value) {
  const [digits, exponent = '0'] = String(value).split('e');
  const [whole, fraction = ''] = digits.split('.');
  const coefficient = BigInt(whole + fraction);
  const power = Number(exponent) - fraction.length;
  return power < 0
    ? [coefficient, 10n ** BigInt(-power)]
    : [coefficient * 10n ** BigInt(power), 1n];
}

function roundRatio(numerator, denominator) {
  return (numerator + denominator / 2n) / denominator;
}

function decimalUnits(value, scale) {
  const [numerator, denominator] = decimalRatio(value);
  return roundRatio(numerator * scale, denominator);
}

function percentageUnits(units, percent) {
  const [numerator, denominator] = decimalRatio(percent);
  return roundRatio(units * numerator, denominator * 100n);
}

export function matchesDecimalStep(value, minimum, step) {
  const [numerator, denominator] = decimalRatio(value);
  const [minimumNumerator, minimumDenominator] = decimalRatio(minimum);
  const [stepNumerator, stepDenominator] = decimalRatio(step);
  if (stepNumerator <= 0n) return false;
  const offset = numerator * minimumDenominator - minimumNumerator * denominator;
  return (offset * stepDenominator) % (denominator * minimumDenominator * stepNumerator) === 0n;
}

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

export function lineDiscountAmount(quantity, rate, percent, precision = 2) {
  if ([quantity, rate, percent].some(value => !Number.isFinite(value) || value < 0)) return NaN;
  const amountScale = 10n ** BigInt(precision);
  const product = decimalUnits(quantity, DETAIL_SCALE) * decimalUnits(rate, DETAIL_SCALE);
  const gross = roundRatio(product * amountScale, GROSS_SCALE);
  return Number(percentageUnits(gross, percent)) / Number(amountScale);
}

export function voucherLineTotal(kind, line, precision) {
  if (kind === 'opening' && norm(line.openingKind) === 'inventory') {
    const quantity = decimalUnits(numberValue(line.quantity, 'Opening quantity'), DETAIL_SCALE);
    const [rate, scale] = decimalRatio(numberValue(line.rate, 'Opening rate'));
    return toMajor(Number(roundRatio(quantity * rate, scale)));
  }
  return fixed(numberValue(line.amount, 'Amount'), precision);
}

export function calculateDocumentTotals(data, precision = 2) {
  const amountScale = 10n ** BigInt(precision);
  const amount = units => Number(units) / Number(amountScale);
  let subtotal = 0n;
  let lineDiscount = 0n;
  const netLines = (data.lines ?? []).map((source, index) => {
    const prefix = `Line ${index + 1}`;
    const quantity = decimalUnits(numberValue(source.quantity, `${prefix} quantity`), DETAIL_SCALE);
    const rate = decimalUnits(numberValue(source.rate, `${prefix} rate`), DETAIL_SCALE);
    const unroundedGross = quantity * rate;
    if (unroundedGross > BigInt(MAX_AMOUNT) * GROSS_SCALE) {
      throw new Error(`${prefix} total must be no more than ${MAX_AMOUNT.toLocaleString('en-PK')}.`);
    }
    const gross = roundRatio(unroundedGross * amountScale, GROSS_SCALE);
    const discount = decimalUnits(numberValue(source.discount, `${prefix} discount`), amountScale);
    if (discount > gross) throw new Error(`${prefix} discount exceeds the line amount.`);
    subtotal += gross;
    lineDiscount += discount;
    const tax = numberValue(source.tax, `${prefix} tax percentage`, { max: 100 });
    return { source, quantity, rate, discount, tax, gross, net: gross - discount };
  });
  const discount = decimalUnits(numberValue(data.discount, 'Invoice discount'), amountScale);
  const net = subtotal - lineDiscount;
  if (discount > net) throw new Error('Invoice discount exceeds the discounted subtotal.');
  let remainingBase = net;
  let remainingDiscount = discount;
  let tax = 0n;
  const lines = netLines.map((line) => {
    const allocatedDiscount = remainingBase ? roundRatio(remainingDiscount * line.net, remainingBase) : 0n;
    remainingDiscount -= allocatedDiscount;
    remainingBase -= line.net;
    const netAfterDiscount = line.net - allocatedDiscount;
    const taxAmount = percentageUnits(netAfterDiscount, line.tax);
    tax += taxAmount;
    return {
      ...line.source,
      quantity: toMajor(Number(line.quantity)),
      rate: toMajor(Number(line.rate)),
      discount: amount(line.discount),
      tax: line.tax,
      gross: amount(line.gross),
      net: amount(line.net),
      allocatedDiscount: amount(allocatedDiscount),
      netAfterDiscount: amount(netAfterDiscount),
      taxAmount: amount(taxAmount),
      total: amount(line.net + taxAmount)
    };
  });
  return {
    lines,
    subtotal: amount(subtotal),
    lineDiscount: amount(lineDiscount),
    tax: amount(tax),
    discount: amount(discount),
    total: numberValue(amount(net - discount + tax), 'Grand total')
  };
}

export const salesmanAccountId = id => `@salesman:${id}`;
