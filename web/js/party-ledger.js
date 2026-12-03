import { DOCUMENT_TYPES } from './demo-seed.js';
import { printRecord } from './entry-ui.js';
import { options } from './secondary-components.js';

const route = 'accounting.ledger';
const amount = new Intl.NumberFormat('en-PK', { maximumFractionDigits: 4 });
const reportMonth = new Intl.DateTimeFormat('en-US', { month: 'short', timeZone: 'UTC' });
const dateText = value => `${value.slice(8, 10)}-${reportMonth.format(new Date(`${value}T00:00:00Z`)).toUpperCase()}-${value.slice(2, 4)}`;
const shortDate = value => `${value.slice(8, 10)}-${value.slice(5, 7)}-${value.slice(2, 4)}`;
const formatDateInput = value => value ? `${value.slice(8, 10)}-${value.slice(5, 7)}-${value.slice(0, 4)}` : '';
function parseDateInput(value) {
  const match = /^(\d{2})-(\d{2})-(\d{4})$/.exec(value);
  if (!match) return '';
  const [, day, month, year] = match;
  const date = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day)));
  if (date.getUTCFullYear() !== Number(year) || date.getUTCMonth() !== Number(month) - 1 || date.getUTCDate() !== Number(day)) return '';
  return `${year}-${month}-${day}`;
}
const balanceSide = value => value > 0 ? 'Dr' : value < 0 ? 'Cr' : 'NIL';
const balanceAmount = value => value ? `${value < 0 ? '-' : ''}${amount.format(Math.abs(value))}` : '';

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
  const openingAmount = balanceAmount(value);
  return `<tr class="ledger-opening">
    <td class="ledger-balance">${openingAmount}</td><td class="ledger-side">${balanceSide(value)}</td>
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
    const data = ui.demo.ledger(id, ui.params?.from && ui.params?.to
      ? { from: ui.params.from, to: ui.params.to } : undefined);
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
    const back = () => ui.go(route, {
      search: ui.params?.search ?? '',
      ...(ui.params?.from && ui.params?.to ? { from: ui.params.from, to: ui.params.to } : {}),
    });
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

  page.innerHTML = `<form class="card sp-account-picker ledger-period-filter" data-ledger-select>
    <label class="field"><span>ACCOUNT</span><select name="account" required></select></label>
    <label class="field sp-inline-field"><span>Find an account</span><input name="account-search" type="search" placeholder="Name or account code"></label>
    <label class="field"><span>Start date (DD-MM-YYYY)</span><input name="from" type="text" inputmode="numeric" maxlength="10" placeholder="DD-MM-YYYY" autocomplete="off"></label>
    <label class="field"><span>End date (DD-MM-YYYY)</span><input name="to" type="text" inputmode="numeric" maxlength="10" placeholder="DD-MM-YYYY" autocomplete="off"></label>
    <button class="btn btn-primary" type="submit">View ledger</button>
  </form>`;
  const selectionForm = page.querySelector('[data-ledger-select]');
  const picker = page.querySelector('select');
  const search = page.querySelector('[name="account-search"]');
  const from = page.querySelector('[name="from"]');
  const to = page.querySelector('[name="to"]');
  search.value = ui.params?.search ?? '';
  from.value = formatDateInput(ui.params?.from ?? '');
  to.value = formatDateInput(ui.params?.to ?? ui.today());
  const initializeStartDate = () => {
    if (!picker.value || from.value) return;
    from.value = formatDateInput(ui.demo.ledger(picker.value).from);
  };
  const focusAndSelect = input => {
    input.focus();
    input.select();
  };
  const updateOptions = () => {
    const query = search.value.trim().toLowerCase();
    const matches = groups.map(([label, choices]) => {
      const visible = choices.filter(([, name]) => name.toLowerCase().includes(query));
      return visible.length ? `<optgroup label="${label}">${options(ui, visible, '')}</optgroup>` : '';
    }).join('');
    picker.innerHTML = `<option value="" selected disabled>${matches ? 'Select an account' : 'No accounts match'}</option>${matches}`;
    picker.disabled = !matches;
  };
  picker.addEventListener('change', initializeStartDate);
  selectionForm.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.isComposing || event.shiftKey) return;
    if (event.target === picker && picker.value) {
      event.preventDefault();
      initializeStartDate();
      focusAndSelect(from);
    } else if (event.target === from) {
      event.preventDefault();
      focusAndSelect(to);
    } else if (event.target === to) {
      event.preventDefault();
      selectionForm.querySelector('[type="submit"]').focus();
    }
  });
  selectionForm.addEventListener('focusin', event => {
    if (event.target === from || event.target === to) event.target.select();
  });
  selectionForm.addEventListener('submit', event => {
    event.preventDefault();
    from.setCustomValidity('');
    to.setCustomValidity('');
    const start = parseDateInput(from.value.trim());
    const end = parseDateInput(to.value.trim());
    if (from.value.trim() && !start) from.setCustomValidity('Enter a valid start date as DD-MM-YYYY.');
    if (to.value.trim() && !end) to.setCustomValidity('Enter a valid end date as DD-MM-YYYY.');
    if (!from.value.trim() && to.value.trim()) from.setCustomValidity('Enter a start date when using an end date.');
    if (from.value.trim() && !to.value.trim()) to.setCustomValidity('Enter an end date when using a start date.');
    if (start && end && start > end) to.setCustomValidity('End date must be on or after start date.');
    const invalid = [from, to].find(input => !input.checkValidity());
    if (invalid) {
      invalid.reportValidity();
      return;
    }
    if (!selectionForm.reportValidity()) return;
    if (!picker.value) return;
    ui.go(route, {
      id: picker.value,
      search: search.value,
      ...(start && end ? { from: start, to: end } : {}),
    });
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
