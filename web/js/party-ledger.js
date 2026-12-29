import { DOCUMENT_TYPES } from './demo-seed.js';
import { printRecord } from './entry-ui.js';
import { paginateView } from './pagination.js';
import { dayButtons, negativeMoney, parseDateInput, reportDay } from './ui.js';

const route = 'accounting.ledger';
const amount = new Intl.NumberFormat('en-PK', { maximumFractionDigits: 4 });
const accountNameOrder = new Intl.Collator('en', { sensitivity: 'base', numeric: true });
const reportMonth = new Intl.DateTimeFormat('en-US', { month: 'short', timeZone: 'UTC' });
const dateText = value => `${value.slice(8, 10)}-${reportMonth.format(new Date(`${value}T00:00:00Z`)).toUpperCase()}-${value.slice(2, 4)}`;
const shortDate = value => `${value.slice(8, 10)}-${value.slice(5, 7)}-${value.slice(2, 4)}`;
const formatDateInput = value => value ? `${value.slice(8, 10)}-${value.slice(5, 7)}-${value.slice(0, 4)}` : '';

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
  const section = DOCUMENT_TYPES[row.kind].section;
  const open = ui.demo.can(section, 'view', row.kind);
  const target = open ? `data-voucher="${ui.escape(row.id)}" data-route="${section}.${row.kind}" title="Double-click to open ${ui.escape(row.number)}"` : '';
  return `<tr ${target}>
    <td class="ledger-balance">${balanceAmount(row.balance)}</td><td class="ledger-side">${balanceSide(row.balance)}</td>
    <td class="ledger-movement">${row.credit ? amount.format(row.credit) : ''}</td>
    <td class="ledger-movement">${row.debit ? amount.format(row.debit) : ''}</td>
    <td class="ledger-description"><bdi dir="auto">${ui.escape(description)}</bdi></td>
    <td class="ledger-date">${shortDate(row.date)}</td>
    <td class="ledger-type">${kind}</td><td class="ledger-number" title="${ui.escape(row.number)}">
      ${open ? `<button type="button" aria-label="Open ${ui.escape(row.number)}">${ui.escape(number)}</button>` : ui.escape(number)}</td>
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
    .map(([collection, label]) => [label, ui.demo.lookup(collection)]);
  const showBalances = ui.demo.can('accounting', 'financial');
  const pageHeading = `<header class="page-header ledger-page-heading">
    <h1>${ui.sectionHeadingIcon}PARTY LEDGER <span class="urdu" lang="ur" dir="rtl">کھاتہ</span></h1>
  </header>`;
  const id = ui.params?.id;
  if (id && groups.some(([, choices]) => choices.some(row => row.id === id))) {
    const canPrint = ui.demo.can('accounting', 'print');
    page.innerHTML = `${pageHeading}<div class="ledger-actions no-print">
      <button class="btn btn-secondary" type="button" data-ledger-back>${ui.icon('arrow-left')} Accounts</button>
      ${canPrint ? `<button class="btn btn-print" type="button" data-ledger-print>${ui.icon('printer')} Print</button>` : ''}
    </div><div class="party-ledger-preview"></div>`;
    const preview = page.querySelector('.party-ledger-preview');
    const paginateLedger = paginateView(preview, { label: 'Party ledger', selector: '.party-ledger-sheet', pageSize: 1 });
    const period = ui.params?.from && ui.params?.to ? { from: ui.params.from, to: ui.params.to } : undefined;
    let selected;
    const render = () => {
      preview.innerHTML = ledgerSheets(ui, ui.demo.ledger(id, period));
      const match = [...preview.querySelectorAll('[data-voucher]')].filter(row => row.dataset.voucher === selected?.id);
      const row = match[selected?.index] || match[0];
      if (row) row.classList.add('ledger-selected');
      paginateLedger(false, row?.closest('.party-ledger-sheet'));
    };
    function openVoucher(event) {
      const row = event.target.closest('[data-voucher]');
      if (!row || (event.type === 'click' && !event.target.closest('button'))) return;
      const id = row.dataset.voucher;
      selected = {id, index:[...preview.querySelectorAll('[data-voucher]')].filter(item => item.dataset.voucher === id).indexOf(row)};
      ui.go(row.dataset.route, {id, fromLedger:true, fresh:true});
    }
    preview.addEventListener('dblclick', openVoucher);
    preview.addEventListener('click', openVoucher);
    page.addEventListener('fm:sync', render);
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

  page.innerHTML = `${pageHeading}<form class="card sp-account-picker ledger-period-filter" data-ledger-select>
    <label class="field sp-inline-field"><span>Find an account</span><input name="account-search" type="search" placeholder="Name or account code"></label>
    <div class="table-wrap ledger-account-results"><table class="data-table">
      <thead><tr><th scope="col">Party / Account</th><th scope="col">Code</th><th scope="col" class="sp-number">Balance</th></tr></thead>
      <tbody data-account-results></tbody>
    </table></div>
    <label class="field"><span>Start date (DD-MM-YYYY)</span><input name="from" type="text" inputmode="numeric" maxlength="10" placeholder="DD-MM-YYYY" autocomplete="off"></label>
    <label class="field"><span>End date (DD-MM-YYYY)</span><input name="to" type="text" inputmode="numeric" maxlength="10" placeholder="DD-MM-YYYY" autocomplete="off"></label>
    ${dayButtons}<button class="btn btn-primary" type="submit">View ledger</button>
  </form>`;
  const selectionForm = page.querySelector('[data-ledger-select]');
  const search = page.querySelector('[name="account-search"]');
  const accountResults = page.querySelector('[data-account-results]');
  const paginateAccounts = paginateView(accountResults.closest('.ledger-account-results'), {
    label: 'Ledger accounts', selector: 'tbody > tr:has([data-account-id])',
  });
  const from = page.querySelector('[name="from"]');
  const to = page.querySelector('[name="to"]');
  selectionForm.querySelector('.day-buttons').addEventListener('click', event => {
    const button = event.target.closest('[data-day]');
    if (!button) return;
    from.value = to.value = formatDateInput(reportDay(Number(button.dataset.day)));
    from.setCustomValidity('');
    to.setCustomValidity('');
    if (selectedAccountId) selectionForm.requestSubmit();
  });
  let selectedAccountId = '';
  search.value = ui.params?.search ?? '';
  from.value = formatDateInput(ui.params?.from ?? '');
  to.value = formatDateInput(ui.params?.to ?? ui.today());
  const initializeStartDate = () => {
    if (!selectedAccountId || from.value) return;
    from.value = formatDateInput(ui.demo.ledger(selectedAccountId).from);
  };
  const focusAndSelect = input => {
    input.focus();
    input.select();
  };
  const normalizeDateField = input => {
    const raw = input.value.trim();
    const parsed = raw ? parseDateInput(raw) : '';
    input.setCustomValidity(raw && !parsed ? 'Enter a valid date as DD-MM-YYYY or six-digit DDMMYY.' : '');
    if (parsed) input.value = formatDateInput(parsed);
    return !raw || Boolean(parsed);
  };
  const updateAccountResults = () => {
    const query = search.value.trim().toLowerCase();
    const matches = groups.flatMap(([label, choices]) => choices
      .filter(row => `${row.name} ${row.urdu || ''} ${row.code}`.toLowerCase().includes(query))
      .map(row => ({ ...row, groupLabel: label })))
      .sort((a, b) => accountNameOrder.compare(a.name, b.name)
        || accountNameOrder.compare(a.code || '', b.code || ''));
    accountResults.innerHTML = matches.map(row => {
      const balance = Number(row.balance || 0);
      const balanceText = !showBalances ? '—'
        : balance > 0 ? `${ui.money(balance)} Dr`
          : balance < 0 ? `${negativeMoney(ui, balance)} Cr`
            : `${ui.money(0)} NIL`;
      const selected = row.id === selectedAccountId;
      return `<tr class="${selected ? 'ledger-account-selected' : ''}">
        <td><button class="ledger-account-choice" type="button" data-account-id="${ui.escape(row.id)}" aria-pressed="${selected}">
          <strong>${ui.escape(row.name)}</strong>${row.urdu ? `<span class="urdu" lang="ur" dir="rtl">${ui.escape(row.urdu)}</span>` : ''}
          <small>${ui.escape(row.groupLabel)}</small>
        </button></td>
        <td class="ledger-account-code">${ui.escape(row.code || '—')}</td>
        <td class="sp-number ledger-account-balance">${ui.escape(balanceText)}</td>
      </tr>`;
    }).join('') || '<tr><td class="sp-empty-row muted" colspan="3">No accounts match your search.</td></tr>';
    paginateAccounts(true);
  };
  const selectAccount = accountId => {
    selectedAccountId = accountId;
    search.setCustomValidity('');
    accountResults.querySelectorAll('[data-account-id]').forEach(button => {
      const selected = button.dataset.accountId === selectedAccountId;
      button.setAttribute('aria-pressed', String(selected));
      button.closest('tr').classList.toggle('ledger-account-selected', selected);
    });
    initializeStartDate();
  };
  accountResults.addEventListener('click', event => {
    const button = event.target.closest('[data-account-id]');
    if (button) selectAccount(button.dataset.accountId);
  });
  selectionForm.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.isComposing || event.shiftKey) return;
    if (event.target.matches('[data-account-id]')) {
      event.preventDefault();
      selectAccount(event.target.dataset.accountId);
      initializeStartDate();
      focusAndSelect(from);
    } else if (event.target === from) {
      event.preventDefault();
      if (!normalizeDateField(from)) {
        from.reportValidity();
        return;
      }
      focusAndSelect(to);
    } else if (event.target === to) {
      event.preventDefault();
      if (!normalizeDateField(to)) {
        to.reportValidity();
        return;
      }
      selectionForm.querySelector('[type="submit"]').focus();
    }
  });
  selectionForm.addEventListener('focusin', event => {
    if (event.target === from || event.target === to) event.target.select();
  });
  selectionForm.addEventListener('submit', event => {
    event.preventDefault();
    search.setCustomValidity('');
    from.setCustomValidity('');
    to.setCustomValidity('');
    if (!selectedAccountId) {
      search.setCustomValidity('Choose a party or account from the results.');
      search.reportValidity();
      return;
    }
    const start = parseDateInput(from.value.trim());
    const end = parseDateInput(to.value.trim());
    if (start) from.value = formatDateInput(start);
    if (end) to.value = formatDateInput(end);
    if (from.value.trim() && !start) from.setCustomValidity('Enter a valid start date as DD-MM-YYYY or six-digit DDMMYY.');
    if (to.value.trim() && !end) to.setCustomValidity('Enter a valid end date as DD-MM-YYYY or six-digit DDMMYY.');
    if (!from.value.trim() && to.value.trim()) from.setCustomValidity('Enter a start date when using an end date.');
    if (from.value.trim() && !to.value.trim()) to.setCustomValidity('Enter an end date when using a start date.');
    if (start && end && start > end) to.setCustomValidity('End date must be on or after start date.');
    const invalid = [from, to].find(input => !input.checkValidity());
    if (invalid) {
      invalid.reportValidity();
      return;
    }
    if (!selectionForm.reportValidity()) return;
    ui.go(route, {
      id: selectedAccountId,
      search: search.value,
      ...(start && end ? { from: start, to: end } : {}),
    });
  });
  search.addEventListener('input', () => {
    selectedAccountId = '';
    search.setCustomValidity('');
    updateAccountResults();
  });
  search.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing) {
      event.preventDefault();
      accountResults.querySelector('[data-account-id]')?.focus();
    }
  });
  updateAccountResults();
  ui.setActions({ refresh: ui.refresh, search: () => search.focus() });
  return page;
}
