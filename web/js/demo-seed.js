export const DOCUMENT_TYPES = {
  receipt: { name: 'Cash Receipt Voucher', prefix: 'CRV', section: 'financial' },
  payment: { name: 'Cash Payment Voucher', prefix: 'CPV', section: 'financial' },
  opening: { name: 'Opening Balance', prefix: 'OB', section: 'financial' },
  journal: { name: 'Journal Voucher', prefix: 'JV', section: 'financial' },
  transfer: { name: 'Account Transfer', prefix: 'TRF', section: 'financial' },
  purchase: { name: 'Purchase Invoice', prefix: 'PUR', section: 'inventory' },
  counter: { name: 'Counter Sale', prefix: 'CS', section: 'inventory' },
  sale: { name: 'Sale Credit', prefix: 'SC', section: 'inventory' },
  'purchase-return': { name: 'Purchase Return', prefix: 'PR', section: 'inventory' },
  'sale-return': { name: 'Sale Return', prefix: 'SR', section: 'inventory' },
  'breakage-receive': { name: 'Breakage Receive', prefix: 'BR', section: 'inventory' },
  'breakage-dispatch': { name: 'Breakage Dispatch', prefix: 'BD', section: 'inventory' },
};

const dateFormatter = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Karachi', year: 'numeric', month: '2-digit', day: '2-digit',
});

export function today() {
  const parts = Object.fromEntries(dateFormatter.formatToParts(new Date()).map(({ type, value }) => [type, value]));
  return `${parts.year}-${parts.month}-${parts.day}`;
}

export function addDays(date, days) {
  const value = new Date(`${date}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

export function monthDate(date, offset, day = 1) {
  const [year, month] = date.split('-').map(Number);
  return new Date(Date.UTC(year, month - 1 + offset, day)).toISOString().slice(0, 10);
}
