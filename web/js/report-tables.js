import { creditMoney, negativeMoney } from './ui.js';

export const kindLabels = {
  receipt: ['Cash receipt', 'نقد وصولی'], payment: ['Cash payment', 'نقد ادائیگی'],
  opening: ['Opening balance', 'ابتدائی بیلنس'], journal: ['Journal voucher', 'جرنل واؤچر'],
  transfer: ['Account transfer', 'اکاؤنٹ منتقلی'], purchase: ['Purchase', 'خریداری'],
  'purchase-return': ['Purchase return', 'خریداری واپسی'], sale: ['Credit sale', 'ادھار فروخت'],
  counter: ['Counter sale', 'نقد فروخت'], 'sale-return': ['Sale return', 'فروخت واپسی'],
  'breakage-receive': ['Breakage received', 'ٹوٹا مال وصول'], 'breakage-dispatch': ['Breakage dispatched', 'ٹوٹا مال روانہ'],
};

const date = ['Date', 'تاریخ'];
const voucher = ['Voucher no.', 'واؤچر نمبر'];
const account = ['Account', 'کھاتہ'];
const amount = ['Amount', 'رقم', true];
const balance = ['Balance', 'بقایا', true];
const received = ['Received', 'وصولی', true];
const debit = ['Debit', 'ڈیبٹ', true];
const credit = ['Credit', 'کریڈٹ', true];
const total = ['Total', 'مجموعی رقم'];
const warehouse = ['Warehouse', 'گودام'];
const description = ['Reference / Narration', 'حوالہ / تفصیل'];
const item = ['Item', 'آئٹم'];
const group = ['Account group', 'کھاتہ گروپ'];
const opening = ['Opening balance', 'ابتدائی بیلنس'];
const closing = ['Closing balance', 'اختتامی بیلنس'];

export function label(ui, [en, ur]) {
  return `<span>${ui.escape(en)}</span>${ur ? `<bdi class="report-urdu" lang="ur" dir="rtl">${ui.escape(ur)}</bdi>` : ''}`;
}

const plain = (ui, text) => text ? `<bdi dir="auto">${ui.escape(text)}</bdi>` : '';
const entity = (ui, row) => row ? label(ui, [row.name, row.urdu]) : '';
const note = (ui, text) => text ? `<small class="report-cell-note" dir="auto">${ui.escape(text)}</small>` : '';
const code = (ui, value) => `<bdi class="report-code" dir="ltr">${ui.escape(value)}</bdi>`;
const kind = (ui, value) => label(ui, kindLabels[value]);
const money = (ui, value) => `<bdi dir="ltr">${ui.escape(ui.money(value))}</bdi>`;
const optionalMoney = (ui, value) => value ? money(ui, value) : '';
const quantityFormat = new Intl.NumberFormat('en-PK', { maximumFractionDigits: 4 });
const quantity = value => quantityFormat.format(value);
const sum = (rows, field) => rows.reduce((total, row) => total + Math.round((row[field] ?? 0) * 10000), 0) / 10000;
const detail = (ui, row) => plain(ui, row.reference || row.narration) + (row.reference ? note(ui, row.narration) : '');

function documentNumber(ui, row, section) {
  const text = code(ui, row.number);
  return row.id && ui.demo.can(section, 'view', row.kind)
    ? `<button class="sp-text-link report-document-link" type="button" data-report-document="${ui.escape(row.id)}" data-report-kind="${row.kind}" data-report-section="${section}">${text}</button>`
    : text;
}

function table(ui, columns, rows, formatRow, paginate, footer) {
  const cells = row => formatRow(row).map((cell, index) => `<td${columns[index][2] ? ' class="report-number"' : ''}>${cell || '—'}</td>`).join('');
  const renderRows = (start, end) => rows.length
    ? rows.slice(start, end).map(row => `<tr>${cells(row)}</tr>`).join('')
    : `<tr><td colspan="${columns.length}" class="report-empty">${label(ui, ['No records match these filters.', 'منتخب فلٹرز کے مطابق کوئی ریکارڈ نہیں۔'])}</td></tr>`;
  return `<div class="table-wrap report-table-wrap"><table class="data-table report-table">
    <thead><tr>${columns.map(col => `<th scope="col"${col[2] ? ' class="report-number"' : ''}>${label(ui, col)}</th>`).join('')}</tr></thead>
    <tbody>${paginate ? paginate(rows.length, renderRows) : renderRows()}</tbody>
    ${footer ? `<tfoot><tr>${footer.map((cell, index) => index === 0 ? `<th scope="row">${cell}</th>`
      : `<td${columns[index][2] ? ' class="report-number"' : ''}>${cell}</td>`).join('')}</tr></tfoot>` : ''}
  </table></div>`;
}

function summary(ui, values) {
  return `<dl class="report-summary">${values.map(([title, value]) => `<div><dt>${label(ui, title)}</dt><dd>${value}</dd></div>`).join('')}</dl>`;
}

function cashRecoveryTable(ui, { rows }, paginate) {
  const cash = ['Cash or bank account', 'نقد یا بینک کھاتہ'];
  const columns = [date, voucher, ['Received from', 'وصولی کس سے'], cash, description, received];
  const formatRow = row => [ui.date(row.date), documentNumber(ui, row, 'financial'), label(ui, [row.party, row.partyUr]),
    label(ui, [row.account, row.accountUr]) + (row.method ? `<small class="report-cell-note report-method">${label(ui, [row.method, row.methodUr])}</small>` : ''), detail(ui, row),
    money(ui, row.amount)];
  const accounts = new Map();
  for (const row of rows) {
    if (!accounts.has(row.accountId)) accounts.set(row.accountId, { name: row.account, urdu: row.accountUr, receipts: [] });
    accounts.get(row.accountId).receipts.push(row);
  }
  return summary(ui, [[['Total received', 'کل وصولی'], money(ui, sum(rows, 'amount'))]]) + table(ui, [cash, ['Receipt entries', 'وصولی کے اندراجات', true], received],
    [...accounts.values()], row => [entity(ui, row), String(row.receipts.length), money(ui, sum(row.receipts, 'amount'))], paginate) +
    `<h3 class="report-table-title">${label(ui, ['Receipt details', 'وصولی کی تفصیل'])}</h3>` + table(ui, columns, rows, formatRow, paginate);
}

function voucherTable(ui, { rows, selected }, paginate) {
  const columns = [date, voucher, ['Voucher type / Status', 'واؤچر کی قسم / حیثیت'], ['Accounts / Item', 'کھاتے / آئٹم'], description, amount];
  const directions = {
    receipt: [['Received from', 'وصولی کس سے'], ['Received into', 'وصولی کا کھاتہ']],
    payment: [['Paid to', 'ادائیگی کس کو'], ['Paid from', 'ادائیگی کا کھاتہ']],
    journal: [debit, credit], transfer: [['From account', 'بذریعہ کھاتہ'], ['To account', 'منتقلی کا کھاتہ']],
    opening: [item, warehouse],
  };
  const accountLine = (row, caption) => row ? `<div class="report-voucher-account">${caption ? `<small class="report-cell-note report-method">${label(ui, caption)}</small>` : ''}${entity(ui, row)}</div>` : '';
  const formatRow = row => {
    const isCancelled = row.status === 'cancelled';
    const status = isCancelled ? ['Cancelled', 'منسوخ'] : ['Posted', 'درج شدہ'];
    const openingDetails = row.quantity ? note(ui, `${quantity(row.quantity)} × ${ui.money(row.rate)}`)
      : row.openingType ? `<small class="report-cell-note">${label(ui, row.openingType.toLowerCase() === 'credit' ? credit : debit)}</small>` : '';
    const [first, second] = directions[row.kind];
    return [ui.date(row.date), documentNumber(ui, row, 'financial'), kind(ui, row.kind) + `<small class="report-cell-note">${label(ui, status)}</small>`,
      accountLine(row.first, row.kind === 'opening' && !row.second ? account : first) + accountLine(row.second, second) + openingDetails,
      detail(ui, row) + (row.method ? `<small class="report-cell-note">${entity(ui, row.method)}</small>` : ''), money(ui, row.total)];
  };
  return (selected.voucher && rows.length ? summary(ui, [[['Voucher total', 'واؤچر کی کل رقم'], money(ui, sum(rows, 'total'))]]) : '') + table(ui, columns, rows, formatRow, paginate);
}

function ledgerTable(ui, { rows, opening: start, closing: end }, paginate) {
  const ledgerBalance = value => `${value < 0
    ? `<bdi dir="ltr">${ui.escape(negativeMoney(ui, value))}</bdi>`
    : money(ui, value)}${value ? `<small class="report-cell-note">${label(ui, value < 0 ? credit : debit)}</small>` : ''}`;
  return summary(ui, [[opening, ledgerBalance(start)], [closing, ledgerBalance(end)]]) +
    table(ui, [date, voucher, ['Description', 'تفصیل'], debit, credit, balance], rows, row => [
      ui.date(row.date), code(ui, row.number), kind(ui, row.kind) + note(ui, row.narration),
      optionalMoney(ui, row.debit), optionalMoney(ui, row.credit), ledgerBalance(row.balance),
    ], paginate, [label(ui, total), '', '', money(ui, sum(rows, 'debit')), money(ui, sum(rows, 'credit')), ledgerBalance(end)]);
}

function trialTable(ui, { rows, groups, options }, grouped, paginate) {
  const names = new Map(options.group.map(row => [row.id, row]));
  const debitTotal = sum(rows, 'debit');
  const creditTotal = sum(rows, 'credit');
  const headers = [['Code', 'کوڈ'], account, group, debit, credit];
  return summary(ui, [[['Total debit', 'کل ڈیبٹ'], money(ui, debitTotal)], [['Total credit', 'کل کریڈٹ'], creditMoney(ui, creditTotal)],
    [['Difference', 'فرق'], money(ui, debitTotal - creditTotal)]]) + (grouped
    ? table(ui, [group, debit, credit], groups, row => [entity(ui, names.get(row.name)), money(ui, row.debit), creditMoney(ui, row.credit)],
      paginate, [label(ui, total), money(ui, debitTotal), creditMoney(ui, creditTotal)]) + `<h3 class="report-table-title">${label(ui, ['Account balances', 'کھاتوں کے بقایا جات'])}</h3>` : '') +
    table(ui, headers, rows, row => [code(ui, row.code), entity(ui, row), entity(ui, names.get(row.group)), optionalMoney(ui, row.debit), row.credit ? creditMoney(ui, row.credit) : ''],
      paginate, [label(ui, total), '', '', money(ui, debitTotal), creditMoney(ui, creditTotal)]);
}

function profitTable(ui, data, paginate) {
  const titles = {
    sales: ['Total sales', 'کل فروخت'], salesReturns: ['Sales returns', 'فروخت واپسی'], netSales: ['Net sales', 'خالص فروخت'],
    costOfGoodsSold: ['Cost of goods sold', 'فروخت شدہ مال کی لاگت'], grossProfit: ['Gross profit', 'مجموعی منافع'],
    operatingExpenses: ['Operating expenses', 'کاروباری اخراجات'], otherIncome: ['Other income', 'دیگر آمدنی'], netProfit: ['Net profit / loss', 'خالص نفع / نقصان'],
  };
  const rows = Object.entries(titles).filter(([key]) => key !== 'netProfit');
  return table(ui, [['Income and expenses', 'آمدنی اور اخراجات'], amount], rows,
    ([key, title]) => [label(ui, title), money(ui, data[key])], paginate, [label(ui, titles.netProfit), money(ui, data.netProfit)]);
}

function stockTable(ui, { rows }, valued, paginate) {
  const columns = [item, ['Unit', 'اکائی'], ['Usable stock', 'قابل استعمال اسٹاک', true], ['Damaged stock', 'خراب اسٹاک', true]];
  const valuedColumns = [['Usable value', 'قابل استعمال مالیت', true], ['Damaged value', 'خراب مال کی مالیت', true]];
  const formatRow = row => [entity(ui, row) + note(ui, row.code), entity(ui, row.unitLabel), quantity(row.quantity), quantity(row.damaged),
    ...(valued ? [money(ui, row.value), money(ui, row.damagedValue)] : [])];
  const footer = valued ? [label(ui, total), '', '', '', money(ui, sum(rows, 'value')), money(ui, sum(rows, 'damagedValue'))] : undefined;
  return table(ui, valued ? [...columns, ...valuedColumns] : columns, rows, formatRow, paginate, footer);
}

function itemTable(ui, data, paginate) {
  const selectedItem = data.items.find(row => row.id === data.selected.item);
  if (!selectedItem) {
    const columns = [
      ['Code', 'کوڈ'], item, ['Unit', 'اکائی'], ['Usable stock', 'قابل استعمال اسٹاک', true],
      ['Damaged stock', 'خراب اسٹاک', true], ['Usable value', 'قابل استعمال مالیت', true],
      ['Damaged value', 'خراب مالیت', true], ['Total value', 'کل مالیت', true],
    ];
    const formatRow = row => [
      code(ui, row.code),
      `<button class="sp-text-link report-item-ledger-link" type="button" data-item-ledger-select="${ui.escape(row.id)}"
        aria-label="View ledger for ${ui.escape(row.name)}">${entity(ui, row)}</button>`,
      entity(ui, row.unitLabel), quantity(row.quantity), quantity(row.damaged), money(ui, row.value), money(ui, row.damagedValue),
      money(ui, row.value + row.damagedValue),
    ];
    return `<p class="report-item-ledger-hint">${label(ui, ['Select an item to view its full movement history and related parties.', 'آئٹم کی مکمل نقل و حرکت اور متعلقہ پارٹیوں کی تفصیل کے لیے آئٹم منتخب کریں۔'])}</p>` +
      table(ui, columns, data.items, formatRow, paginate, [label(ui, total), '', '',
        quantity(sum(data.items, 'quantity')), quantity(sum(data.items, 'damaged')),
        money(ui, sum(data.items, 'value')), money(ui, sum(data.items, 'damagedValue')),
        money(ui, sum(data.items, 'value') + sum(data.items, 'damagedValue'))]);
  }
  const columns = [
    date, voucher, ['Movement', 'اندراج کی قسم'], ['Party', 'پارٹی'], warehouse,
    ['In', 'آمد', true], ['Out', 'اخراج', true], ['Stock balance', 'باقی اسٹاک', true],
  ];
  return `<div class="report-item-ledger-heading">
    <button class="btn btn-secondary no-print" type="button" data-item-ledger-clear>${label(ui, ['All items', 'تمام آئٹمز'])}</button>
    ${entity(ui, selectedItem)}
  </div>` +
    summary(ui, [
      [['Opening stock', 'ابتدائی اسٹاک'], quantity(data.opening)],
      [['Closing stock', 'اختتامی اسٹاک'], quantity(data.closing)],
      [['Usable stock value', 'قابل استعمال مالیت'], money(ui, selectedItem.value)],
      [['Damaged stock value', 'خراب مال کی مالیت'], money(ui, selectedItem.damagedValue)],
    ]) +
    table(ui, columns, data.rows, row => [
      ui.date(row.date), documentNumber(ui, row, 'inventory'), kind(ui, row.kind),
      row.party ? label(ui, [row.party, row.partyUr]) : '', entity(ui, row.location),
      row.quantity > 0 ? quantity(row.quantity) : '', row.quantity < 0 ? quantity(-row.quantity) : '', quantity(row.balance),
    ], paginate);
}

function tradeTable(ui, { rows }, purchase, paginate) {
  const returnKind = purchase ? 'purchase-return' : 'sale-return';
  const returned = sum(rows.filter(row => row.kind === returnKind), 'total');
  const gross = sum(rows.filter(row => row.kind !== returnKind), 'total');
  const columns = [['Date / Document', 'تاریخ / دستاویز'], [purchase ? 'Supplier / Warehouse' : 'Customer / Warehouse', purchase ? 'سپلائر / گودام' : 'گاہک / گودام'],
    ['Items · Qty × Rate', 'آئٹم · مقدار × نرخ'], ['Invoice total', 'بل کی کل رقم', true], ['Settled', 'ادا شدہ', true], balance];
  const summaries = [
    [purchase ? ['Purchases', 'خریداری'] : ['Sales', 'فروخت'], money(ui, gross)], [['Returns', 'واپسی'], money(ui, returned)],
    [purchase ? ['Net purchases', 'خالص خریداری'] : ['Net sales', 'خالص فروخت'], money(ui, gross - returned)],
  ];
  return summary(ui, summaries) + table(ui, columns, rows, row => [ui.date(row.date) + `<div>${documentNumber(ui, row, 'inventory')}${kind(ui, row.kind)}</div>`,
    entity(ui, row.party) + (row.location ? `<small class="report-cell-note">${entity(ui, row.location)}</small>` : ''),
    `<ul class="report-items">${row.lines.map((line, index) => `<li><span class="report-item-number">${index + 1}</span><div>${entity(ui, line.item)}${note(ui, `${quantity(line.quantity)} × ${ui.money(line.rate)}`)}
      ${line.discountPercent > 0 ? note(ui, `Discount: ${quantity(line.discountPercent)}%`) : ''}
      <small class="report-cell-note">${label(ui, ['Line total', 'آئٹم کی کل رقم'])} ${money(ui, line.total)}</small></div></li>`).join('')}</ul>`,
    money(ui, row.total), money(ui, row.paid), money(ui, row.balance),
  ], paginate);
}

export const reportTables = {
  'voucher-printing': voucherTable,
  'cash-recovery': cashRecoveryTable,
  'account-ledger': ledgerTable,
  'trial-balance': (ui, data, paginate) => trialTable(ui, data, false, paginate),
  'sub-trial-balance': (ui, data, paginate) => trialTable(ui, data, true, paginate),
  'profit-loss': profitTable,
  'stock-summary': (ui, data, paginate) => stockTable(ui, data, false, paginate),
  'stock-value': (ui, data, paginate) => stockTable(ui, data, true, paginate),
  'item-ledger': itemTable,
  'purchase-details': (ui, data, paginate) => tradeTable(ui, data, true, paginate),
  'sale-details': (ui, data, paginate) => tradeTable(ui, data, false, paginate),
};
