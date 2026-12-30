import { printRecord } from './entry-ui.js';
import { reportGroups } from './guides.js';
import { kindLabels, label, reportTables } from './report-tables.js';
import { renderCashStatement } from './cash-statement.js';
import { createPagination, EMPTY_PAGE_MESSAGE } from './pagination.js';
import { dayButtons, formatDateInput, parseDateInput, reportDay } from './ui.js';

const filtersByReport = {
  'voucher-printing': ['from', 'to', 'kind', 'voucher'],
  'cash-recovery': ['from', 'to', 'account', 'party'],
  'account-ledger': ['account', 'from', 'to'],
  'trial-balance': ['asOf'],
  'sub-trial-balance': ['asOf', 'group'],
  'profit-loss': ['year'],
  'stock-summary': ['warehouse'],
  'stock-value': ['warehouse'],
  'item-ledger': ['item', 'warehouse', 'stock', 'from', 'to'],
  'purchase-details': ['from', 'to', 'party', 'warehouse', 'kind'],
  'sale-details': ['from', 'to', 'party', 'warehouse', 'kind'],
};

const filterLabels = {
  from: ['From date', 'ابتدائی تاریخ'], to: ['To date', 'آخری تاریخ'], asOf: ['As of date', 'تا تاریخ'],
  account: ['Account', 'کھاتہ'], party: ['Party', 'پارٹی'], warehouse: ['Warehouse', 'گودام'],
  item: ['Item', 'آئٹم'], stock: ['Stock type', 'اسٹاک کی قسم'], group: ['Account group', 'کھاتہ گروپ'],
  year: ['Financial year', 'مالی سال'], kind: ['Document type', 'دستاویز کی قسم'], voucher: ['Voucher', 'واؤچر'],
};

const allOptions = {
  account: ['All cash and bank accounts', 'تمام نقد اور بینک کھاتے'], party: ['All parties', 'تمام پارٹیاں'],
  item: ['All items', 'تمام آئٹمز'],
  warehouse: ['All warehouses', 'تمام گودام'], group: ['All account groups', 'تمام کھاتہ گروپ'],
  kind: ['All document types', 'دستاویزات کی تمام اقسام'], voucher: ['All vouchers', 'تمام واؤچرز'],
};

const kindsByReport = {
  'voucher-printing': ['receipt', 'payment', 'opening', 'journal', 'transfer'],
  'purchase-details': ['purchase', 'purchase-return'], 'sale-details': ['sale', 'counter', 'sale-return'],
};

const wideReports = new Set(['voucher-printing', 'cash-recovery', 'item-ledger', 'purchase-details', 'sale-details']);
const periodFilters = ['from', 'to', 'asOf'];
const reportDate = ['Report date', 'رپورٹ کی تاریخ'];
const stockChoices = [{ id: 'good', name: 'Usable stock', urdu: 'قابل استعمال اسٹاک' }, { id: 'damaged', name: 'Damaged stock', urdu: 'خراب اسٹاک' }];
const reportPaginationLabels = {
  'cash-recovery': ['Receipt totals by account', 'Receipt details'],
  'sub-trial-balance': ['Group totals', 'Account balances'],
};
const reportPageSize = 12;

function years(ui) {
  const profile = Number.parseInt(ui.demo.profile().financialYear, 10);
  const [year, month] = ui.today().split('-').map(Number);
  const current = year - Number(month < 7);
  return [...new Set([profile || current, ...Array.from({ length: 6 }, (_, i) => current - i)])].sort((a, b) => b - a)
    .map(year => ({ id: String(year), name: `${year}–${year + 1}` }));
}

function field(ui, key) {
  const title = label(ui, filterLabels[key]);
  const name = key === 'asOf' ? 'to' : key;
  const control = periodFilters.includes(key)
    ? `<input name="${name}" type="text" data-date-filter inputmode="numeric" maxlength="10" placeholder="DD-MM-YYYY" autocomplete="off" ${key === 'asOf' ? 'required' : ''}>`
    : `<select name="${name}"></select>`;
  return `<label class="field report-filter"><span>${title}</span>${control}</label>`;
}

function setOptions(ui, control, choices, value) {
  const markup = choices.map(row => {
    const pieces = [row.code, row.name, row.urdu, row.date ? ui.date(row.date) : ''].filter(Boolean);
    return `<option value="${ui.escape(row.id)}">${ui.escape(pieces.join(' · '))}</option>`;
  }).join('');
  if (control.innerHTML !== markup) control.innerHTML = markup;
  if (choices.some(row => row.id === value)) control.value = value;
}

function reportHeader(ui, title, filters, landscape) {
  const profile = ui.demo.profile();
  const contact = [profile.address, profile.city, profile.phone].filter(Boolean).join(' · ');
  const logo = /^data:image\/(?:png|jpe?g|webp);base64,[A-Za-z0-9+/=]+$/.test(profile.logo ?? '') ? profile.logo : '';
  return `<article class="report-sheet${landscape ? ' report-landscape' : ''}">
    <header class="report-sheet-header">
      <div class="report-business">${logo ? `<img src="${ui.escape(logo)}" alt="">` : ''}
        <div><strong>${label(ui, [profile.name, profile.urdu])}</strong>${contact ? `<address dir="auto">${ui.escape(contact)}</address>` : ''}</div>
      </div>
      <div class="report-title"><h2>${label(ui, title)}</h2>
        <div class="report-sheet-date">${label(ui, reportDate)} <bdi dir="ltr">${ui.date(ui.today())}</bdi></div>
      </div>
    </header>
    ${filters.length ? `<dl class="report-context">${filters.map(([name, value]) => `<div><dt>${label(ui, name)}</dt><dd>${label(ui, value)}</dd></div>`).join('')}</dl>` : ''}`;
}

function renderPreview(preview, ui, id, title, header, data) {
  const tables = [];
  const paginate = (count, renderRows) => {
    tables.push({ count, renderRows });
    return renderRows(0, reportPageSize);
  };
  const markup = header + reportTables[id](ui, data, id === 'profit-loss' ? undefined : paginate) + '</article>';
  preview.innerHTML = markup;
  const containers = preview.querySelectorAll('.report-table-wrap');
  tables.forEach(({ count, renderRows }, index) => {
    const container = containers[index];
    const body = container.querySelector('tbody');
    const pages = Math.ceil(count / reportPageSize);
    const pagination = createPagination(reportPaginationLabels[id]?.[index] ?? title, page => {
      const first = page * reportPageSize;
      body.innerHTML = renderRows(first, first + reportPageSize);
      pagination.update(page, pages, { detail: page > 0 && first >= count ? EMPTY_PAGE_MESSAGE : '' });
    });
    container.after(pagination.root);
    pagination.update(0, pages);
  });
  // Only reuse the preview when it already contains every row in every table.
  return tables.every(table => table.count <= reportPageSize) ? markup : null;
}

function workspace(ui, host, entry, state) {
  const [id, ...title] = entry;
  if (!ui.demo.canReport(id)) {
    host.innerHTML = `<div class="card report-notice" role="status">${label(ui, ['Your role does not have access to this report.', 'آپ کو اس رپورٹ تک رسائی کی اجازت نہیں ہے۔'])}</div>`;
    ui.setActions({ refresh: ui.refresh });
    return null;
  }
  const keys = filtersByReport[id];
  const printPermission = ui.demo.can('reports', 'print');
  host.innerHTML = `<div class="card report-toolbar">
    <div class="report-filters">${keys.map(key => field(ui, key)).join('')}</div>
    ${printPermission ? `<button type="button" class="btn btn-print report-print" data-print-report disabled>${ui.icon('printer', 16)}<span>${label(ui, ['Print / PDF', 'پرنٹ / پی ڈی ایف'])}</span><kbd>F7</kbd></button>` : ''}
  </div>
  <p class="card report-notice" role="status" hidden>${label(ui, ['Loading report…', 'رپورٹ لوڈ ہو رہی ہے۔'])}</p>
  <p class="inline-error report-error" role="alert" hidden></p>
  <div class="card report-preview" data-report-preview hidden></div>`;
  const controls = Object.fromEntries([...host.querySelectorAll('[name]')].map(control => [control.name, control]));
  const preview = host.querySelector('[data-report-preview]');
  const loading = host.querySelector('[role="status"]');
  const alert = host.querySelector('.report-error');
  const print = host.querySelector('[data-print-report]');
  let requestNumber = 0;
  let requestedRevision;
  let requestedDate;
  let renderedReport;
  const staticChoices = {};
  if (controls.kind) staticChoices.kind = kindsByReport[id].map(value => ({ id: value, name: kindLabels[value][0], urdu: kindLabels[value][1] }));
  if (controls.year) staticChoices.year = years(ui);
  if (controls.stock) staticChoices.stock = stockChoices;
  const optional = key => Object.hasOwn(allOptions, key) && !(key === 'account' && id === 'account-ledger');
  const selections = (key, rows) => optional(key) ? [{ id: '', name: allOptions[key][0], urdu: allOptions[key][1] }, ...rows] : rows;
  const read = () => Object.fromEntries(Object.entries(controls).map(([name, control]) => {
    if (!control.hasAttribute('data-date-filter')) return [name, control.value];
    const raw = control.value.trim();
    return [name, raw ? parseDateInput(raw) || `invalid:${raw}` : ''];
  }));
  const defaults = state.get(id) ?? { to: keys.includes('asOf') ? ui.today() : '', year: String(Number.parseInt(ui.demo.profile().financialYear, 10)) };
  for (const [key, control] of Object.entries(controls)) {
    if (control.hasAttribute('data-date-filter')) control.value = formatDateInput(defaults[key] || '');
    else if (control.tagName !== 'SELECT') control.value = defaults[key] || '';
    else if (staticChoices[key]) setOptions(ui, control, selections(key, staticChoices[key]), defaults[key]);
  }

  async function update(params = read()) {
    const request = ++requestNumber;
    const revision = ui.demo.revision();
    requestedRevision = revision;
    requestedDate = ui.today();
    renderedReport = undefined;
    alert.hidden = true;
    loading.hidden = true;
    preview.hidden = true;
    if (print) print.disabled = true;
    const invalidDate = ['from', 'to'].find(key => params[key]?.startsWith('invalid:'));
    if (invalidDate) {
      alert.innerHTML = label(ui, [`Enter a valid ${invalidDate === 'from' ? 'From' : 'To'} date as DD-MM-YYYY or six-digit DDMMYY.`,
        `درست ${invalidDate === 'from' ? 'ابتدائی' : 'آخری'} تاریخ DD-MM-YYYY یا چھ ہندسوں کی DDMMYY صورت میں درج کریں۔`]);
      alert.hidden = false;
      return;
    }
    if (keys.includes('asOf') && !params.to) {
      const currentDate = ui.today();
      controls.to.value = formatDateInput(currentDate);
      params = { ...params, to: currentDate };
    }
    if (params.from && params.to && params.from > params.to) {
      alert.hidden = false;
      alert.innerHTML = label(ui, ['From date must be on or before To date.', 'ابتدائی تاریخ آخری تاریخ کے بعد نہیں ہو سکتی۔']);
      return;
    }
    const isCurrent = () => request === requestNumber && preview.isConnected;
    loading.hidden = false;
    try {
      const data = await ui.demo.reportData(id, params);
      if (!isCurrent()) return;
      if (revision !== ui.demo.revision()) return update(params);
      const choices = { ...staticChoices, ...data.options };
      const current = { ...params };
      for (const [key, rows] of Object.entries(data.options || {})) {
        const control = controls[key];
        if (!control) continue;
        setOptions(ui, control, selections(key, rows), data.selected[key]);
        current[key] = control.value;
      }
      state.set(id, current);
      const values = keys.flatMap(key => {
        const value = current[key === 'asOf' ? 'to' : key];
        if (!value) return [];
        if (periodFilters.includes(key)) return [[filterLabels[key], [ui.date(value)]]];
        const option = choices[key]?.find(row => row.id === value);
        return [[filterLabels[key], option ? [option.name, option.urdu] : [value]]];
      });
      if (controls.from && !current.from && !current.to) values.unshift([['Period', 'مدت'], ['All dates', 'تمام تاریخیں']]);
      const header = reportHeader(ui, title, values, wideReports.has(id));
      const markup = renderPreview(preview, ui, id, title[0], header, data);
      renderedReport = { header, data, markup };
      preview.hidden = false;
      if (print) print.disabled = false;
    } catch (error) {
      if (!isCurrent()) return;
      alert.innerHTML = label(ui, ['The report could not be loaded.', 'رپورٹ نہیں کھولی جا سکی۔']);
      alert.hidden = false;
      console.error(error);
    } finally {
      if (isCurrent()) loading.hidden = true;
    }
  }

  const printSheet = () => {
    if (!renderedReport || !ui.demo.can('reports', 'print') || !ui.demo.canReport(id)) return;
    const { header, data } = renderedReport;
    const previous = document.title;
    const printedTitle = `${ui.demo.profile().name} - ${title[0]}`;
    document.title = printedTitle;
    window.addEventListener('afterprint', () => {
      if (document.title === printedTitle) document.title = previous;
    }, { once: true });
    renderedReport.markup ??= header + reportTables[id](ui, data) + '</article>';
    printRecord(renderedReport.markup);
  };
  if (id === 'item-ledger') {
    preview.addEventListener('click', event => {
      const selectItem = event.target.closest('[data-item-ledger-select]');
      if (selectItem) {
        controls.item.value = selectItem.dataset.itemLedgerSelect;
        update();
        return;
      }
      if (event.target.closest('[data-item-ledger-clear]')) {
        controls.item.value = '';
        update();
      }
    });
  }
  const reportFilters = host.querySelector('.report-filters');
  if (controls.to) {
    reportFilters.insertAdjacentHTML('beforeend', dayButtons);
    reportFilters.addEventListener('click', event => {
      const button = event.target.closest('[data-day]');
      if (!button) return;
      controls.to.value = formatDateInput(reportDay(Number(button.dataset.day)));
      if (controls.from) controls.from.value = controls.to.value;
      update();
    });
  }
  reportFilters.addEventListener('change', () => update());
  reportFilters.addEventListener('keydown', event => {
    if (event.key !== 'Enter' || event.isComposing || !event.target.matches('[data-date-filter]')) return;
    event.preventDefault();
    const input = event.target;
    const raw = input.value.trim();
    const parsed = parseDateInput(raw);
    if (parsed) input.value = formatDateInput(parsed);
    update();
    if (input.name === 'from' && controls.to && (!raw || parsed)) controls.to.focus();
  });
  print?.addEventListener('click', printSheet);
  ui.setActions({ refresh: () => update(), search: () => Object.values(controls)[0]?.focus(), ...(print ? { print: printSheet } : {}) });
  update();
  return {
    refresh: () => {
      if (requestedRevision !== ui.demo.revision() || requestedDate !== ui.today()) update();
    },
  };
}

export function renderReports(route, ui) {
  if (route === 'reports.cash-statement' || (route === 'reports.financial' && ui.params?.id === 'cash-statement')) return renderCashStatement(ui);
  const category = route === 'reports.inventory' ? 'inventory' : 'financial';
  const group = reportGroups[category];
  const active = ui.params?.id || group.entries[0][0];
  const page = document.createElement('section');
  page.className = 'page secondary-page report-workspace';
  page.innerHTML = `
    <header class="page-header report-page-header"><h1>${ui.sectionHeadingIcon}${label(ui, ['Reports', 'رپورٹس'])}</h1></header>
    <div class="card report-navigation no-print">
      <div class="sp-report-tabs" aria-label="Report categories">${Object.entries(reportGroups).map(([key, item]) => `
        <button type="button" class="btn btn-${category === key ? 'primary' : 'secondary'}" data-report-group="${key}" ${category === key ? 'aria-current="page"' : ''}>${label(ui, [item.label, item.urdu])}</button>`).join('')}</div>
      <div class="report-links" aria-label="${group.label}">${group.entries.map(([key, ...title]) => `
        <button type="button" class="report-link" data-report="${key}">${ui.icon('file-text', 16)}<span>${label(ui, title)}</span></button>`).join('')}</div>
    </div>
    <div class="sp-stack" data-report-workspace></div>`;
  const host = page.querySelector('[data-report-workspace]');
  const state = new Map();
  let selected;
  let current;
  function select(id) {
    const entry = group.entries.find(([key]) => key === id) || group.entries[0];
    if (selected === entry[0]) return;
    selected = entry[0];
    for (const button of page.querySelectorAll('[data-report]')) button.setAttribute('aria-pressed', String(button.dataset.report === selected));
    current = workspace(ui, host, entry, state);
  }

  page.addEventListener('click', event => {
    const tab = event.target.closest('[data-report-group]');
    const report = event.target.closest('[data-report]');
    const document = event.target.closest('[data-report-document]');
    if (tab && tab.dataset.reportGroup !== category) ui.go(`reports.${tab.dataset.reportGroup}`);
    if (report?.dataset.report === 'cash-statement') ui.go('reports.cash-statement', {});
    else if (report) select(report.dataset.report);
    if (document) ui.go(`${document.dataset.reportSection}.${document.dataset.reportKind}`, { id: document.dataset.reportDocument, fresh: true });
  });
  page.addEventListener('fm:show', () => current?.refresh());
  select(active);
  return page;
}
