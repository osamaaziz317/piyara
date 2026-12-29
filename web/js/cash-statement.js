import { DOCUMENT_TYPES } from './demo-seed.js';
import { printRecord } from './entry-ui.js';
import { paginateView } from './pagination.js';
import { options } from './secondary-components.js';
import { dayButtons, formatDateInput, parseDateInput, reportDay } from './ui.js';

const route = 'reports.cash-statement';
const report = 'cash-statement';
const amount = new Intl.NumberFormat('en-PK', { maximumFractionDigits: 4 });
const time = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Karachi', hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit',
});
const shortDate = value => `${value.slice(8, 10)}-${value.slice(5, 7)}-${value.slice(2, 4)}`;
const accountText = ({ code, name, urdu }) => [code, name, urdu].filter(Boolean).join(' · ');
const normalize = value => value.trim().normalize('NFC').toLowerCase();

function statementRow(ui, row) {
  const { section, prefix } = DOCUMENT_TYPES[row.kind];
  const type = ['sale', 'counter'].includes(row.kind) ? 'SV' : prefix;
  const number = row.number.match(/^[\w-]+-(\d+)$/)?.[1].replace(/^0+(?=\d)/, '') ?? row.number;
  const title = [row.number, row.reference, row.narration].filter(Boolean).join(' · ');
  const voucher = `<span>${ui.escape(number)}</span><span>${type}</span>`;
  const detail = ui.demo.can(section, 'view', row.kind)
    ? `<button type="button" class="cash-voucher" aria-label="Open ${ui.escape(row.number)}" data-cash-document="${ui.escape(row.id)}" data-cash-route="${section}.${row.kind}">${voucher}</button>`
    : `<span class="cash-voucher">${voucher}</span>`;
  return `<tr>
    <td class="cash-amount">${amount.format(row.amount)}</td>
    <td title="${ui.escape(title)}">${detail}</td>
    <td class="cash-party"><bdi dir="auto"${row.partyUr ? ' lang="ur"' : ''}>${ui.escape(row.partyUr || row.party)}</bdi></td>
  </tr>`;
}

function totalLine(label, value, emphasis = false) {
  return `<p class="cash-total-line${emphasis ? ' cash-closing' : ''}"><strong>${amount.format(value)}</strong><span lang="ur" dir="rtl">${label} :</span></p>`;
}

function statementFooter(day, received, showTotal, showClosing) {
  if (!showTotal && !showClosing) return '';
  return `<footer class="cash-totals">
    ${showTotal ? totalLine('میزان', received ? day.received : day.paid) : ''}
    ${showClosing ? totalLine('بقایا روکڑ', day.closing, true) : ''}
  </footer>`;
}

function statementTable(rows, received, opening) {
  return `<table class="cash-table" aria-label="${received ? 'Receipts' : 'Payments'}">
    <colgroup><col class="cash-amount-col"><col class="cash-voucher-col"><col></colgroup>
    <thead lang="ur"><tr><th scope="col">${received ? 'جمع رقم' : 'بنام رقم'}</th><th scope="col">تفصیل</th><th scope="col">کھاتہ نام</th></tr></thead>
    ${opening !== undefined ? `<tbody><tr class="cash-opening"><td colspan="3">${received ? `<strong>${amount.format(opening)}</strong><span lang="ur" dir="rtl">سابقہ بقایا :</span>` : ''}</td></tr></tbody>` : ''}
    <tbody class="cash-rows">${rows.join('')}</tbody>
  </table>`;
}

function statementHeader(ui, account, day, printed, page, total) {
  const heading = page === 1 ? 'h1' : 'p';
  const dates = day.endDate && day.endDate !== day.date ? `${shortDate(day.date)} – ${shortDate(day.endDate)}` : shortDate(day.date);
  return `<header class="cash-header">
    <${heading} class="cash-company">---${ui.escape(account?.name || 'All cash and bank accounts')}---</${heading}>
    <div class="cash-page-info"><p>Page ${page} of ${total}</p><p>${printed}</p></div>
    <p class="cash-title" lang="ur" dir="rtl">روکڑ</p>
    <p class="cash-day"><strong>${dates}</strong><span lang="ur" dir="rtl">تاریخ :</span></p>
  </header>`;
}

function splitRows(rows, heights, capacity, openingHeight, footerHeight) {
  const chunks = [[]];
  let used = openingHeight;
  rows.forEach((row, index) => {
    const last = index === rows.length - 1;
    if (used && used + heights[index] + (last ? footerHeight : 0) > capacity) {
      chunks.push([]);
      used = 0;
    }
    chunks.at(-1).push(row);
    used += heights[index];
  });
  return chunks;
}

function statementSheets(ui, data, printed) {
  const dayRows = data.days.map(day => [day.payments, day.receipts].map(rows => rows.map(row => statementRow(ui, row))));
  const probe = document.createElement('section');
  probe.className = 'cash-sheet cash-measure';
  probe.innerHTML = statementHeader(ui, data.account, data.days[0], printed, 1, 1) +
    `<div class="cash-columns">${[false, true].map((received, index) => `<div>
      ${statementTable(dayRows.flatMap(rows => rows[index]), received, 0)}${statementFooter(data.days[0], received, true, !received)}
    </div>`).join('')}</div>`;
  document.body.append(probe);
  const height = element => element.getBoundingClientRect().height;
  const styles = getComputedStyle(probe);
  const capacity = parseFloat(styles.minHeight) - parseFloat(styles.paddingBottom)
    - height(probe.querySelector('.cash-header')) - height(probe.querySelector('thead'));
  const openingHeight = height(probe.querySelector('.cash-opening'));
  const measurements = [...probe.querySelector('.cash-columns').children].map(column => ({
    rows: Array.from(column.querySelector('.cash-rows').rows, height), offset: 0, footer: height(column.querySelector('footer')),
  }));
  probe.remove();

  const pages = data.days.flatMap((day, dayIndex) => {
    const columns = dayRows[dayIndex].map((rows, index) => {
      const measured = measurements[index];
      const heights = measured.rows.slice(measured.offset, measured.offset + rows.length);
      measured.offset += rows.length;
      return splitRows(rows, heights, capacity, openingHeight, measured.footer);
    });
    const pageCount = Math.max(...columns.map(chunks => chunks.length));
    return Array.from({ length: pageCount }, (_, index) => ({ day, columns, index, last: index === pageCount - 1 }));
  });
  return pages.map(({ day, columns, index, last }, pageIndex) => `<section class="cash-sheet" aria-label="Page ${pageIndex + 1} of ${pages.length}">
    ${statementHeader(ui, data.account, day, printed, pageIndex + 1, pages.length)}
    <div class="cash-columns">${columns.map((chunks, column) => {
      const received = column === 1;
      const rows = chunks[index];
      return `<div>
        ${rows ? statementTable(rows, received, index === 0 ? day.opening : undefined) : ''}
        ${statementFooter(day, received, index === chunks.length - 1, !received && last)}
      </div>`;
    }).join('')}</div>
  </section>`).join('');
}

function renderStatement(page, ui, filters) {
  const canPrint = ui.demo.can('reports', 'print');
  page.innerHTML = `<div class="cash-actions no-print">
    <button class="btn btn-secondary" type="button" data-cash-back>${ui.icon('arrow-left')} Filters</button>
    ${canPrint ? `<button class="btn btn-print" type="button" data-cash-print disabled>${ui.icon('printer')} Print</button>` : ''}
  </div>
  <p class="card report-notice no-print" role="status">Loading cash statement…</p>
  <p class="inline-error report-error no-print" role="alert" hidden></p>
  <div class="cash-preview" aria-busy="true"></div>`;
  const preview = page.querySelector('.cash-preview');
  const status = page.querySelector('[role="status"]');
  const alert = page.querySelector('[role="alert"]');
  const printButton = page.querySelector('[data-cash-print]');
  let paginateStatement;
  let revision;
  let latestRequest = 0;

  function paint(data, printed) {
    const previousHeading = preview.querySelector('h1');
    const focusHeading = document.activeElement === previousHeading ||
      (!previousHeading && document.activeElement === document.body);
    preview.innerHTML = statementSheets(ui, data, printed);
    preview.hidden = false;
    if (paginateStatement) {
      preview.nextElementSibling.hidden = false;
      paginateStatement();
    } else {
      paginateStatement = paginateView(preview, { label: 'Cash statement', selector: '.cash-sheet', pageSize: 1 });
    }
    if (focusHeading) {
      const heading = preview.querySelector('h1');
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
  }

  async function load(checkAccount = false) {
    revision = ui.demo.revision();
    const request = ++latestRequest;
    const current = () => request === latestRequest && page.isConnected;
    status.hidden = false;
    alert.hidden = true;
    preview.setAttribute('aria-busy', 'true');
    if (printButton) printButton.disabled = true;
    try {
      if (checkAccount && filters.account) {
        const { options } = await ui.demo.reportData(report);
        if (!current()) return false;
        if (revision !== ui.demo.revision()) return load(true);
        if (!options.account.some(row => row.id === filters.account)) {
          ui.go(route, { filters: { ...filters, account: '' } });
          return false;
        }
      }
      const data = await ui.demo.reportData(report, filters);
      if (!current()) return false;
      if (revision !== ui.demo.revision()) return load(true);
      const printed = `${shortDate(ui.today())} ${time.format(new Date())}`;
      paint(data, printed);
      if (document.fonts.status === 'loading') {
        await document.fonts.ready;
        if (!current()) return false;
        if (revision !== ui.demo.revision()) return load(true);
        paint(data, printed);
      }
      if (printButton) printButton.disabled = false;
      return true;
    } catch (error) {
      if (current()) {
        alert.textContent = 'The cash statement could not be loaded.';
        alert.hidden = false;
        preview.hidden = true;
        if (paginateStatement) preview.nextElementSibling.hidden = true;
        console.error(error);
      }
      return false;
    } finally {
      if (current()) {
        status.hidden = true;
        preview.removeAttribute('aria-busy');
      }
    }
  }

  let pending = load();
  const back = () => ui.go(route, { filters });
  page.addEventListener('fm:show', () => {
    if (revision !== ui.demo.revision()) pending = load(true);
  });
  const print = async () => {
    const requested = pending;
    if (await requested && requested === pending && page.isConnected && !page.closest('[hidden]') &&
        ui.demo.can('reports', 'print') && ui.demo.canReport(report)) {
      printRecord(preview.innerHTML);
    }
  };
  page.querySelector('[data-cash-back]').addEventListener('click', back);
  printButton?.addEventListener('click', print);
  preview.addEventListener('click', event => {
    const link = event.target.closest('[data-cash-document]');
    if (link) ui.go(link.dataset.cashRoute, { id: link.dataset.cashDocument, fresh: true });
  });
  ui.setActions({ refresh: ui.refresh, escape: back, search: async () => {
    await back();
    document.querySelector('[data-section="reports.cash-statement"]:not([hidden]) [name="account-search"]')?.focus();
  }, ...(canPrint ? { print } : {}) });
}

export function renderCashStatement(ui) {
  const page = document.createElement('section');
  page.className = 'page secondary-page cash-statement-view';
  page.setAttribute('aria-label', 'Cash statement');
  const filters = ui.params?.filters ?? {};
  if (ui.params?.open) {
    renderStatement(page, ui, filters);
    return page;
  }

  let accounts = [];
  page.innerHTML = `<form class="card cash-filters no-print" aria-busy="true">
    <label class="field"><span>From date (DD-MM-YYYY)</span><input name="from" type="text" inputmode="numeric" maxlength="10" placeholder="DD-MM-YYYY" autocomplete="off" required></label>
    <label class="field"><span>To date (DD-MM-YYYY)</span><input name="to" type="text" inputmode="numeric" maxlength="10" placeholder="DD-MM-YYYY" autocomplete="off" required></label>
    <label class="field"><span>Account</span><select name="account" disabled></select></label>
    <label class="field"><span>Find an account</span><input name="account-search" type="search" placeholder="Name or account code" dir="auto" autocomplete="off"></label>
    ${dayButtons}<button type="submit" class="btn btn-primary">View statement</button>
  </form>
  <p class="card report-notice no-print" role="status">Loading accounts…</p>
  <p class="inline-error report-error no-print" role="alert" hidden></p>`;
  const form = page.querySelector('form');
  const status = page.querySelector('[role="status"]');
  const alert = page.querySelector('[role="alert"]');
  const { from, to, account, 'account-search': search } = form.elements;
  from.value = formatDateInput(filters.from ?? '');
  to.value = formatDateInput(filters.to ?? '');
  search.value = filters.search ?? '';

  function updateOptions(selected) {
    const query = normalize(search.value).split(/\s+/).filter(Boolean);
    const matches = accounts.filter(row => query.every(word => normalize(accountText(row)).includes(word)));
    account.innerHTML = options(ui, [['@cash', 'Cash only · صرف نقد'], ['', 'All cash and bank accounts'], ...matches.map(row => [row.id, accountText(row)])], selected);
  }

  let revision;
  let latestRequest = 0;
  let pending;
  async function loadAccounts() {
    revision = ui.demo.revision();
    const request = ++latestRequest;
    const current = () => request === latestRequest && page.isConnected;
    form.setAttribute('aria-busy', 'true');
    status.hidden = false;
    alert.hidden = true;
    try {
      const { options } = await ui.demo.reportData(report);
      if (!current()) return false;
      if (revision !== ui.demo.revision()) return loadAccounts();
      const selected = account.disabled ? (filters.cashOnly || filters.account == null ? '@cash' : filters.account) : account.value;
      accounts = options.account;
      updateOptions(selected);
      account.disabled = false;
      return true;
    } catch (error) {
      if (current()) {
        alert.textContent = 'Cash and bank accounts could not be loaded.';
        alert.hidden = false;
        console.error(error);
      }
      return false;
    } finally {
      if (current()) {
        status.hidden = true;
        form.removeAttribute('aria-busy');
      }
    }
  }

  const refresh = () => { pending = loadAccounts(); };

  function validateDateRange(requireFrom = true, requireTo = true) {
    from.setCustomValidity('');
    to.setCustomValidity('');
    const fromDate = parseDateInput(from.value);
    const toDate = parseDateInput(to.value);
    if (fromDate) from.value = formatDateInput(fromDate);
    if (toDate) to.value = formatDateInput(toDate);
    if (!from.value.trim() && requireFrom) from.setCustomValidity('Enter a start date as DD-MM-YYYY.');
    else if (from.value.trim() && !fromDate) from.setCustomValidity('Enter a valid start date as DD-MM-YYYY.');
    if (!to.value.trim() && requireTo) to.setCustomValidity('Enter an end date as DD-MM-YYYY.');
    else if (to.value.trim() && !toDate) to.setCustomValidity('Enter a valid end date as DD-MM-YYYY.');
    if (fromDate && toDate && toDate < fromDate) to.setCustomValidity('To date must be on or after From date.');
    const invalid = [[from, requireFrom], [to, requireTo]].find(([input, required]) => (
      (required || input.value.trim()) && !input.checkValidity()
    ))?.[0];
    return { fromDate, toDate, invalid };
  }

  let opening = false;
  function open() {
    if (opening) return;
    opening = true;
    // Removing the focused field can dispatch a change event during navigation.
    queueMicrotask(async () => {
      try {
        const requested = pending;
        if (!await requested || requested !== pending || !page.isConnected || page.hidden) return;
        const { fromDate, toDate, invalid } = validateDateRange();
        if (invalid) {
          invalid.reportValidity();
          return;
        }
        const cashOnly = account.value === '@cash';
        await ui.go(route, { open: true, filters: { from: fromDate, to: toDate, account: cashOnly ? '' : account.value, cashOnly, search: search.value } });
      } finally {
        opening = false;
      }
    });
  }

  form.addEventListener('click', event => {
    const button = event.target.closest('[data-day]');
    if (!button) return;
    from.value = to.value = formatDateInput(reportDay(Number(button.dataset.day)));
    open();
  });
  form.addEventListener('change', event => {
    if (event.target === from || event.target === to) validateDateRange(false, false);
  });
  form.addEventListener('submit', event => { event.preventDefault(); open(); });
  form.addEventListener('keydown', async event => {
    if (event.key !== 'Enter' || event.isComposing) return;
    if (event.target === search) {
      event.preventDefault();
      const requested = pending;
      if (await requested && requested === pending && page.isConnected && document.activeElement === search) account.focus();
    } else if (event.target === from) {
      event.preventDefault();
      const { invalid } = validateDateRange(true, false);
      if (invalid) invalid.reportValidity();
      else to.focus();
    } else if (event.target === to) {
      event.preventDefault();
      open();
    }
  });
  search.addEventListener('input', () => { if (!account.disabled) updateOptions(account.value); });
  page.addEventListener('fm:show', () => {
    if (revision !== ui.demo.revision()) refresh();
  });
  ui.setActions({ refresh, search: () => search.focus() });
  refresh();
  return page;
}
