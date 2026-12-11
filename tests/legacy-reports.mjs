import { cashStatementTotals, cashVoucherRows, inventoryReportRows, itemMovementTotals, ledgerTotals, lineDiscountPercentage, profitTotals, trialTotals, voucherLines } from './legacy-accounting.mjs';
import { combinedTradeGroup, isCombinedTradeGroupMember } from '../web/js/account-groups.js';

const option = ({ id, name, urdu, code }) => ({ id, name, urdu, code });
const choices = rows => [...rows].map(option).sort((a, b) => (a.code || a.name).localeCompare(b.code || b.name, undefined, { numeric: true }));
const selected = (rows, id, fallback = '') => rows.some(row => row.id === id) ? id : fallback;
const inPeriod = (date, { from, to }) => (!from || date >= from) && (!to || date <= to);
const groupTranslations = {
  'Cash Accounts': 'نقد کھاتے', 'Bank Accounts': 'بینک کھاتے', 'Cost of Goods Sold': 'فروخت شدہ مال کی لاگت',
  Equity: 'سرمایہ', Inventory: 'اسٹاک', Receivables: 'قابل وصول رقم', Sales: 'فروخت', Tax: 'ٹیکس',
  'Other Income': 'دیگر آمدنی', 'Sales Returns': 'فروخت کی واپسی', 'Operating Expenses': 'کاروباری اخراجات',
  'General Accounts': 'عمومی کھاتے', 'Salesman Payments': 'سیلز مین کی ادائیگیاں',
};

function cashRecovery(book, state, filters) {
  const accounts = choices([...state.masters.cash, ...state.masters.banks]);
  const parties = choices(state.masters.parties);
  const account = selected(accounts, filters.account);
  const party = selected(parties, filters.party);
  const query = String(filters.search ?? '').trim().normalize('NFC').toLowerCase().split(/\s+/).filter(Boolean);
  const rows = cashVoucherRows(book, state.masters.methods).filter(row => {
    if (row.kind !== 'receipt' || !inPeriod(row.date, filters) || (account && row.accountId !== account) || (party && row.partyId !== party)) return false;
    const text = [row.party, row.partyUr, row.partyCode, row.number, row.reference, row.narration].join(' ').normalize('NFC').toLowerCase();
    return query.every(word => text.includes(word));
  });
  return { rows, options: { account: accounts, party: parties }, selected: { account, party } };
}

function financialVouchers(book, state, filters) {
  const items = new Map(state.masters.items.map(row => [row.id, row]));
  const warehouses = new Map(state.masters.warehouses.map(row => [row.id, row]));
  const methods = new Map(state.masters.methods.map(row => [row.id, row]));
  const formatAccount = id => { const row = book.accounts.get(id); return row ? option(row) : null; };
  const documents = state.documents.filter(doc => ['receipt', 'payment', 'opening', 'journal', 'transfer'].includes(doc.kind)
    && inPeriod(doc.date, filters) && (!filters.kind || doc.kind === filters.kind))
    .sort((a, b) => b.date.localeCompare(a.date) || b.order - a.order);
  const vouchers = documents.map(doc => ({ id: doc.id, name: doc.number, date: doc.date }));
  const voucher = selected(vouchers, filters.voucher);
  const rows = documents.filter(doc => !voucher || doc.id === voucher).flatMap(source => {
    const doc = source.status === 'cancelled' ? (source.cancelledDocument || source) : book.documentsById.get(source.id);
    return voucherLines(doc).map(line => {
      const first = items.get(line.itemId) || formatAccount(line.partyId || line.accountId || line.debitId || line.fromId || line.cashId);
      const second = warehouses.get(line.warehouseId) || formatAccount(line.partyId ? line.cashId : line.creditId || line.toId);
      const method = methods.get(line.methodId);
      return { id: source.id, number: source.number, date: source.date, kind: source.kind, status: source.status,
        first: first ? option(first) : null, second: second ? option(second) : null, method: method ? option(method) : null,
        reference: line.reference, narration: line.narration, openingType: line.openingType, quantity: line.quantity, rate: line.rate,
        total: line.total ?? line.amount ?? 0 };
    });
  });
  return { rows, options: { voucher: vouchers }, selected: { voucher } };
}

function inventoryReport(book, state, id, filters) {
  const warehouses = choices(state.masters.warehouses);
  const warehouse = selected(warehouses, filters.warehouse);
  const options = { warehouse: warehouses };
  if (id !== 'item-ledger') {
    const units = new Map(state.masters.units.map(row => [row.code, option(row)]));
    const rows = inventoryReportRows(book, state.masters.items, warehouse, id === 'stock-value')
      .map(row => ({ ...row, unitLabel: row.unit ? units.get(row.unit) || { name: row.unit } : null }));
    return { rows, options, selected: { warehouse } };
  }
  const items = choices(state.masters.items);
  const item = selected(items, filters.item);
  const units = new Map(state.masters.units.map(row => [row.code, option(row)]));
  const itemRows = inventoryReportRows(book, state.masters.items, warehouse, true)
    .map(row => ({ ...row, unitLabel: row.unit ? units.get(row.unit) || { name: row.unit } : null }));
  const data = item ? itemMovementTotals(book, item, { ...filters, warehouse }) : { rows: [], opening: 0, closing: 0 };
  const locations = new Map(warehouses.map(row => [row.id, row]));
  return { ...data, items: itemRows, rows: data.rows.map(row => ({ ...row, location: locations.get(row.warehouseId) })),
    options: { ...options, item: items }, selected: { warehouse, item } };
}

function tradeReport(book, state, id, filters) {
  const purchase = id === 'purchase-details';
  const returnKind = purchase ? 'purchase-return' : 'sale-return';
  const kinds = purchase ? ['purchase', returnKind] : ['sale', 'counter', returnKind];
  const warehouses = choices(state.masters.warehouses);
  const parties = choices(state.masters.parties.filter(row => row.accountType === (purchase ? 'Supplier' : 'Customer')));
  const warehouse = selected(warehouses, filters.warehouse);
  const party = selected(parties, filters.party);
  const items = new Map(state.masters.items.map(row => [row.id, option(row)]));
  const locations = new Map(warehouses.map(row => [row.id, row]));
  const rows = book.posted.filter(doc => kinds.includes(doc.kind) && inPeriod(doc.date, filters)
    && (!filters.kind || filters.kind === doc.kind) && (!party || party === doc.partyId) && (!warehouse || warehouse === doc.warehouseId))
    .reverse().map(doc => ({
      id: doc.id, number: doc.number, date: doc.date, kind: doc.kind, party: { name: doc.party, urdu: doc.partyUr },
      location: locations.get(doc.warehouseId), total: doc.total, paid: doc.paid, balance: doc.balance,
      lines: doc.lines.map(line => ({ item: items.get(line.itemId), quantity: line.quantity, rate: line.rate,
        discountPercent: lineDiscountPercentage(line),
        total: Number((line.netAfterDiscount + line.taxAmount).toFixed(doc.precision ?? state.settings.decimalPrecision)) })),
    }));
  return { rows, options: { party: parties, warehouse: warehouses }, selected: { party, warehouse } };
}

export function buildReportData(book, state, id, filters) {
  switch (id) {
    case 'cash-statement': {
      const accounts = choices([...state.masters.cash, ...state.masters.banks]);
      const account = selected(accounts, filters.account);
      if (filters.account && !account) throw new Error('Select a cash or bank account.');
      const days = filters.from && filters.to ? cashStatementTotals(book, state.masters.methods, { ...filters, account }) : [];
      return { days, account: accounts.find(row => row.id === account), options: { account: accounts } };
    }
    case 'cash-recovery':
      return cashRecovery(book, state, filters);
    case 'voucher-printing':
      return financialVouchers(book, state, filters);
    case 'account-ledger': {
      const accounts = choices(book.accounts.values());
      const account = selected(accounts, filters.account, state.masters.parties[0]?.id || accounts[0]?.id);
      const ledger = account ? ledgerTotals(book, account, filters) : null;
      return { rows: ledger?.rows ?? [], opening: ledger?.openingBalance ?? 0, closing: ledger?.balance ?? 0,
        options: { account: accounts }, selected: { account } };
    }
    case 'trial-balance':
    case 'sub-trial-balance': {
      const data = trialTotals(book, filters.to);
      const groupNames = new Map(state.masters.groups.map(row => [row.name, row.urdu]));
      const groups = [...data.groups.map(row => ({ id: row.name, name: row.name, urdu: groupNames.get(row.name) || groupTranslations[row.name] })),
        combinedTradeGroup];
      const group = selected(groups, filters.group);
      const combined = group === combinedTradeGroup.id;
      const rows = data.rows.filter(row => !group || (combined ? isCombinedTradeGroupMember(row.group) : row.group === group));
      const visibleGroupNames = new Set(rows.map(row => row.group));
      return { rows, groups: data.groups.filter(row => !group || (combined ? visibleGroupNames.has(row.name) : row.name === group)),
        options: { group: groups }, selected: { group } };
    }
    case 'profit-loss': {
      const year = Number(filters.year);
      return profitTotals(book, `${year}-07-01`, `${year + 1}-07-01`, `${year}–${year + 1}`);
    }
    case 'stock-summary':
    case 'stock-value':
    case 'item-ledger':
      return inventoryReport(book, state, id, filters);
    case 'purchase-details':
    case 'sale-details':
      return tradeReport(book, state, id, filters);
    default:
      throw new Error('Choose a report.');
  }
}
