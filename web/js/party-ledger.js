import { DOCUMENT_TYPES } from './demo-seed.js';
import { printRecord } from './entry-ui.js';
import { options } from './secondary-components.js';

const route = 'accounting.ledger';
const amount = new Intl.NumberFormat('en-PK', { maximumFractionDigits: 4 });
const reportMonth = new Intl.DateTimeFormat('en-US', { month: 'short', timeZone: 'UTC' });
const dateText = value => `${value.slice(8, 10)}-${reportMonth.format(new Date(`${value}T00:00:00Z`)).toUpperCase()}-${value.slice(2, 4)}`;
const shortDate = value => `${value.slice(8, 10)}-${value.slice(5, 7)}-${value.slice(2, 4)}`;
const balanceSide = value => value > 0 ? 'Dr' : value < 0 ? 'Cr' : 'NIL';
const balanceAmount = value => value ? amount.format(Math.abs(value)) : '';

const columnGroups = `<colgroup>
  <col class="ledger-col-balance"><col class="ledger-col-side"><col span="2" class="ledger-col-amount">
  <col class="ledger-col-detail"><col class="ledger-col-date">
</colgroup><colgroup><col class="ledger-col-type"><col class="ledger-col-number"></colgroup>`;

const tableHeading = `<thead lang="ur">
  <tr>
    <th scope="col" aria-label="Balance in rupees">بقایا</th>
    <th scope="col" rowspan="2" aria-label="Debit or credit" class="ledger-side-heading">جمع<br>یا<br>نام</th>
    <th scope="col" aria-label="Credit in rupees">جمع</th><th scope="col" aria-label="Debit in rupees">نام</th>
    <th scope="col" rowspan="2" aria-label="Details" class="ledger-detail-heading">تفصیل</th>
    <th scope="col" rowspan="2" aria-label="Date">تاریخ</th><th scope="colgroup" colspan="2" rowspan="2" aria-label="Voucher type and number">نمبر</th>
  </tr>
  <tr class="ledger-rupees"><td>روپیہ</td><td>روپیہ</td><td>روپیہ</td></tr>
</thead>`;

function transactionRow(ui, row) {
  const kind = row.kind === 'sale' ? 'SV' : DOCUMENT_TYPES[row.kind].prefix;
  const sequence = row.number.match(/^[\w-]+-(\d+)$/)?.[1];
  const isCashVoucher = row.kind === 'receipt' || row.kind === 'payment';
  const number = (isCashVoucher ? sequence?.replace(/^0+(?=\d)/, '') : sequence) ?? row.number;
  const description = [row.kind === 'sale' ? 'Sale Invoice#' : '', row.narration, row.reference].filter(Boolean).join(' · ') || row.title;
  return `<tr>
    <td class="ledger-balance">${balanceAmount(row.balance)}</td><td class="ledger-side">${balanceSide(row.balance)}</td>
    <td class="ledger-movement">${row.credit ? amount.format(row.credit) : ''}</td>
    <td class="ledger-movement">${row.debit ? amount.format(row.debit) : ''}</td>
    <td class="ledger-description"><bdi dir="auto">${ui.escape(description)}</bdi></td>
    <td class="ledger-date">${shortDate(row.date)}</td>
    <td class="ledger-type">${kind}</td><td class="ledger-number" title="${ui.escape(row.number)}">${ui.escape(number)}</td>
  </tr>`;
}

function openingRow(value) {
  return `<tr class="ledger-opening">
    <td class="ledger-balance">${balanceAmount(value)}</td><td class="ledger-side">${balanceSide(value)}</td>
    <th scope="row" lang="ur" dir="rtl">سابقہ بیلنس</th>
    <td class="ledger-opening-divider"></td><td class="ledger-opening-divider"></td><td colspan="3"></td>
  </tr>`;
}

function ledgerHeader(ui, data, business, printed, page, total) {
  const { account, from, to } = data;
  const initials = /^[A-Z\d]{2,4}$/.test(business) ? business
    : business.split(/\s+/).slice(0, 2).map(word => [...word][0]).join('').toUpperCase();
  const heading = page === 1 ? 'h1' : 'p';
  const phones = String(account.phone ?? '').split(/[,;/\n]+/).map(phone => phone.trim()).filter(Boolean);
  const continued = page > 1 ? ' class="ledger-repeated-label" aria-hidden="true"' : '';
  return `<header class="ledger-header">
    <div class="ledger-brand"><${heading} aria-label="${ui.escape(business)} party ledger">${ui.escape(initials)}</${heading}></div>
    <div class="ledger-dates">
      <p class="ledger-date-range">From Date:${dateText(from)} To ${dateText(to)}</p>
      <div class="ledger-page-info"><p>Page ${page} of ${total}</p><p>${dateText(printed)}</p></div>
    </div>
    <div class="ledger-identity">
      <div class="ledger-account">
        <p><strong>${ui.escape(account.code)}</strong><span lang="ur" dir="rtl"${continued}>کھاتہ نمبر</span></p>
        <p class="ledger-phones">${phones.map(phone => `<strong>${ui.escape(phone)}</strong>`).join('')}</p>
      </div>
      <p class="ledger-name"><strong ${account.urdu ? 'lang="ur" dir="rtl"' : 'dir="auto"'}>${ui.escape(account.urdu || account.name)}</strong><span lang="ur" dir="rtl"${continued}>کھاتہ نام</span></p>
    </div>
  </header>`;
}

function ledgerFooter({ totalCredit, totalDebit, balance }) {
  return `<footer class="ledger-footer">
    <div class="ledger-totals">
      <span><span class="sp-sr-only">Total credit </span>${amount.format(totalCredit)}</span>
      <span><span class="sp-sr-only">Total debit </span>${amount.format(totalDebit)}</span>
    </div>
    <div class="ledger-closing">
      <span lang="ur" dir="rtl">بیلنس</span><strong>${balanceAmount(balance)}</strong>
      <span lang="ur" dir="rtl">${balance < 0 ? 'جمع' : balance > 0 ? 'نام' : ''}</span>
    </div>
    <p class="ledger-closing-side">${balanceSide(balance)}</p>
  </footer>`;
}

function ledgerSheets(ui, data) {
  const business = ui.demo.profile().name?.trim() || 'FM Solutions';
  const printed = ui.today();
  const transactionRows = data.rows.map(row => transactionRow(ui, row));
  const opening = openingRow(data.openingBalance);
  const footer = ledgerFooter(data);
  const table = rows => `<table class="ledger-table">${columnGroups}${tableHeading}<tbody>${rows}</tbody></table>`;

  // Measure using the paper width so a long narration uses the same space on screen and in print.
  const probe = document.createElement('section');
  probe.className = 'party-ledger-sheet ledger-measure';
  probe.innerHTML = ledgerHeader(ui, data, business, printed, 1, 1) + table(opening + transactionRows.join('')) + footer;
  document.body.append(probe);
  const height = element => element.getBoundingClientRect().height;
  const styles = getComputedStyle(probe);
  const capacity = parseFloat(styles.minHeight) - parseFloat(styles.paddingBottom)
    - height(probe.querySelector('header')) - height(probe.querySelector('thead'));
  const footerHeight = height(probe.querySelector('footer'));
  const [openingHeight, ...rowHeights] = Array.from(probe.querySelector('tbody').rows, height);
  probe.remove();

  const pages = [[]];
  let used = openingHeight;
  for (const [index, row] of transactionRows.entries()) {
    const final = index === transactionRows.length - 1;
    const needed = rowHeights[index] + (final ? footerHeight : 0);
    if (used && used + needed > capacity) {
      pages.push([]);
      used = 0;
    }
    pages.at(-1).push(row);
    used += rowHeights[index];
  }
  return pages.map((rows, index) => `<section class="party-ledger-sheet" aria-label="Page ${index + 1} of ${pages.length}">
    ${ledgerHeader(ui, data, business, printed, index + 1, pages.length)}
    ${table((index === 0 ? opening : '') + rows.join(''))}
    ${index === pages.length - 1 ? footer : ''}
  </section>`).join('');
}

export function renderPartyLedger(ui) {
  const page = document.createElement('section');
  page.className = 'page secondary-page party-ledger-view';
  page.setAttribute('aria-label', 'Party ledger');
  const groups = [['parties', 'Parties'], ['cash', 'Cash accounts'], ['banks', 'Bank accounts']]
    .map(([collection, label]) => [label, ui.demo.list(collection).map(({ id, name, urdu, code }) => [id, [name, urdu, code].filter(Boolean).join(' · ')])]);
  const id = ui.params?.id;
  if (id && groups.some(([, choices]) => choices.some(([value]) => value === id))) {
    const canPrint = ui.demo.can('accounting', 'print');
    page.innerHTML = `<div class="ledger-actions no-print">
      <button class="btn btn-secondary" type="button" data-ledger-back>${ui.icon('arrow-left')} Accounts</button>
      ${canPrint ? `<button class="btn btn-secondary" type="button" data-ledger-print>${ui.icon('printer')} Print</button>` : ''}
    </div><div class="party-ledger-preview"></div>`;
    const preview = page.querySelector('.party-ledger-preview');
    const data = ui.demo.ledger(id);
    const render = () => { preview.innerHTML = ledgerSheets(ui, data); };
    render();
    const fontLoading = document.fonts.status === 'loading';
    const fonts = document.fonts.ready.then(() => {
      if (!fontLoading || !page.isConnected) return;
      const headingFocused = document.activeElement === preview.querySelector('h1');
      render();
      if (headingFocused) {
        const heading = preview.querySelector('h1');
        heading.tabIndex = -1;
        heading.focus({ preventScroll: true });
      }
    });
    const back = () => ui.go(route, { search: ui.params?.search ?? '' });
    const print = async () => {
      await fonts;
      if (!page.closest('[hidden]') && page.isConnected && ui.demo.can('accounting', 'print')) printRecord(preview.innerHTML);
    };
    page.querySelector('[data-ledger-back]').addEventListener('click', back);
    page.querySelector('[data-ledger-print]')?.addEventListener('click', print);
    ui.setActions({ refresh: ui.refresh, escape: back, search: async () => {
      await back();
      document.querySelector('[data-section="accounting.ledger"]:not([hidden]) [name="account-search"]')?.focus();
    }, ...(canPrint ? { print } : {}) });
    return page;
  }

  page.innerHTML = `<div class="card sp-account-picker">
    <label class="field"><span>ACCOUNT</span><select name="account"></select></label>
    <label class="field sp-inline-field"><span>Find an account</span><input name="account-search" type="search" placeholder="Name or account code"></label>
  </div>`;
  const picker = page.querySelector('select');
  const search = page.querySelector('[name="account-search"]');
  search.value = ui.params?.search ?? '';
  const updateOptions = () => {
    const query = search.value.trim().toLowerCase();
    const matches = groups.map(([label, choices]) => {
      const visible = choices.filter(([, name]) => name.toLowerCase().includes(query));
      return visible.length ? `<optgroup label="${label}">${options(ui, visible, '')}</optgroup>` : '';
    }).join('');
    picker.innerHTML = `<option value="" selected disabled>${matches ? 'Select an account' : 'No accounts match'}</option>${matches}`;
    picker.disabled = !matches;
  };
  picker.addEventListener('change', () => {
    if (picker.value) ui.go(route, { id: picker.value, search: search.value });
  });
  search.addEventListener('input', updateOptions);
  search.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !picker.disabled) {
      event.preventDefault();
      picker.focus();
    }
  });
  updateOptions();
  ui.setActions({ refresh: ui.refresh, search: () => search.focus() });
  return page;
}
