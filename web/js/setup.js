import { validateNewPassword } from './credentials.js';
import { MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, network } from './demo.js';
import { emptyRow, options, secondaryPage } from './secondary-components.js';
import { formatGroupedNumber, parseGroupedNumber } from './ui.js';
import { paginateView } from './pagination.js';
import { moduleSections } from './workspace-sections.js';

const numberingFields = [
  ['receipt', 'Cash receipt', 'CRV'], ['payment', 'Cash payment', 'CPV'],
  ['opening', 'Opening balance', 'OB'], ['journal', 'Journal voucher', 'JV'],
  ['transfer', 'Account transfer', 'TRF'], ['purchase', 'Purchase', 'PUR'],
  ['counter', 'Counter sale', 'CS'], ['sale', 'Sale credit', 'SC'],
  ['purchase-return', 'Purchase return', 'PR'], ['sale-return', 'Sale return', 'SR'],
  ['breakage-receive', 'Breakage receive', 'BR'], ['breakage-dispatch', 'Breakage dispatch', 'BD'],
];

const permissionSections = [
  ...moduleSections.map(({ id, title }) => [id, title]),
  ['accounting', 'Accounting and late payments'], ['reports', 'Reports'], ['setup', 'Setup'],
];
const permissionActions = [['view', 'View'], ['add', 'Add'], ['edit', 'Edit'], ['delete', 'Delete'], ['print', 'Print'], ['export', 'Export'], ['financial', 'Financial information']];
let setupUnlockedFor = null;

function textField(ui, name, label, value, attributes = '') {
  return `<label class="field"><span>${label}</span><input name="${name}" value="${ui.escape(value ?? '')}" ${attributes}></label>`;
}

function selectField(ui, name, label, choices, value) {
  return `<label class="field"><span>${label}</span><select name="${name}">${options(ui, choices, value)}</select></label>`;
}

function checkbox(name, label, checked, detail = '') {
  return `<label class="sp-check-field"><input name="${name}" type="checkbox" ${checked ? 'checked' : ''}><span>${label}${detail ? `<small>${detail}</small>` : ''}</span></label>`;
}

function saveBar(label) {
  return `<div class="sp-form-footer"><p class="inline-error" role="alert" hidden></p><button type="submit" class="btn btn-primary">${label} <kbd>F6</kbd></button></div>`;
}

function formPanel(title, contents, description = '') {
  return `<section class="card sp-panel"><div class="sp-panel-heading"><div><h2>${title}</h2>${description ? `<p>${description}</p>` : ''}</div></div><div class="sp-panel-body">${contents}</div></section>`;
}

function trackFormDraft(form, ui, draftState) {
  const snapshot = () => JSON.stringify([
    [...new FormData(form)].filter(([, value]) => typeof value === 'string').map(([name, value]) => [
      name, form.elements.namedItem(name)?.matches?.('[data-money-input]') ? parseGroupedNumber(value) : value,
    ]),
    draftState?.(),
  ]);
  const original = snapshot();
  const trackDraft = () => ui.setDirty?.(snapshot() !== original);
  form.addEventListener('input', trackDraft);
  form.addEventListener('change', trackDraft);
  return trackDraft;
}

function bindForm(form, ui, save, actions = {}, draftState) {
  const openedAt = ui.demo.revision();
  const error = form.querySelector('.inline-error');
  async function submitForm() {
    const submit = form.querySelector('[type=submit]');
    if (submit.disabled) return;
    const dialog = form.closest('dialog');
    const closeButton = dialog?.querySelector('.dialog-header button');
    const stopClose = event => event.preventDefault();
    error.hidden = true;
    submit.disabled = true;
    if (closeButton) closeButton.disabled = true;
    dialog?.addEventListener('cancel', stopClose);
    try {
      if (ui.demo.revision() !== openedAt) {
        error.hidden = false;
        error.textContent = 'The books changed while this form was open. Your edits have not been saved. ';
        if (dialog) error.append('Close this form and reopen it to see the latest data.');
        else {
          const reload = document.createElement('button');
          reload.className = 'link-button';
          reload.type = 'button';
          reload.textContent = 'Reload saved data';
          reload.onclick = async () => {
            if (!await ui.confirm('Discard these edits and load the latest saved data?', {title: 'Reload form', confirmLabel: 'Discard and reload', danger: true})) return;
            ui.setDirty?.(false);
            ui.refresh();
          };
          error.append(reload);
        }
        return;
      }
      await save(new FormData(form));
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      submit.disabled = false;
      if (closeButton) closeButton.disabled = false;
      dialog?.removeEventListener('cancel', stopClose);
    }
  }
  form.addEventListener('submit', event => {
    event.preventDefault();
    submitForm();
  });
  if (actions !== null) {
    ui.setActions({
      refresh: ui.refresh, save: () => form.reportValidity() && submitForm(),
      busy: () => form.querySelector('[type=submit]').disabled, ...actions
    });
    return trackFormDraft(form, ui, draftState);
  }
}

function complete(ui, message) {
  ui.setDirty?.(false);
  ui.toast(message);
  ui.refresh();
}

function renderProfile(ui) {
  const page = secondaryPage(ui, 'Business profile', 'Set the details shown in the workspace and on your documents.');
  const profile = ui.demo.profile();
  const originalLogo = /^data:image\/(png|jpeg|webp);base64,/i.test(profile.logo ?? '') ? profile.logo : '';
  let logo = originalLogo;
  page.insertAdjacentHTML('beforeend', `<form autocomplete="off" class="sp-stack sp-setup-form">
    ${formPanel('Business details', `<div class="form-grid sp-form-grid">
      ${textField(ui, 'name', 'Business name', profile.name, 'required maxlength="100" autocomplete="off"')}
      ${textField(ui, 'urdu', 'Business name in Urdu', profile.urdu, 'dir="rtl" lang="ur" maxlength="100"')}
      ${textField(ui, 'owner', 'Owner name', profile.owner, 'required maxlength="100" autocomplete="off"')}
      ${textField(ui, 'phone', 'Phone number', profile.phone, 'type="tel" maxlength="40" autocomplete="off"')}
      ${textField(ui, 'country', 'Country', profile.country, 'required maxlength="60" autocomplete="off"')}
      ${textField(ui, 'city', 'City', profile.city, 'maxlength="60" autocomplete="off"')}
      <label class="field sp-field-wide"><span>Business address</span><textarea name="address" rows="2" maxlength="360" dir="auto">${ui.escape(profile.address)}</textarea></label>
      ${textField(ui, 'financialYear', 'Financial year', profile.financialYear, 'required maxlength="9" placeholder="2026–2027" pattern="[0-9]{4}(?:-|–)[0-9]{4}" title="Enter a range such as 2026–2027"')}
      <div class="sp-profile-id"><span>Client identification</span><strong class="sp-code">${ui.escape(profile.id)}</strong></div>
    </div>`)}
    ${formPanel('Business logo', `<div class="sp-logo-settings"><div class="sp-logo-preview" aria-label="Business logo preview"></div><div class="sp-logo-fields">
      <label class="field"><span>Upload logo</span><input type="file" accept="image/png,image/jpeg,image/webp" name="logoFile"></label>
      <small class="muted">PNG, JPG, or WebP up to 256 KB.</small>
      <button class="btn btn-ghost" type="button" data-remove-logo>Remove logo</button>
    </div></div>`)}
    ${saveBar('Save profile')}
  </form>`);
  const form = page.querySelector('form');
  const input = form.elements.logoFile;
  const preview = form.querySelector('.sp-logo-preview');
  const remove = form.querySelector('[data-remove-logo]');
  let logoRequest = 0;
  let logoRead = Promise.resolve();
  let logoPending = false;
  const showLogo = () => {
    preview.innerHTML = logo ? `<img src="${ui.escape(logo)}" alt="Business logo">` : ui.icon('building', 28);
    remove.disabled = !logo;
  };
  showLogo();
  input.addEventListener('change', () => {
    const selected = input.files[0];
    const request = ++logoRequest;
    const valid = !selected || (/^(image\/png|image\/jpeg|image\/webp)$/.test(selected.type) && selected.size <= 256 * 1024);
    input.setCustomValidity(valid ? '' : 'Choose a PNG, JPG, or WebP image up to 256 KB.');
    logoPending = Boolean(selected && valid);
    trackDraft();
    if (!valid) {
      input.reportValidity();
      return;
    }
    if (!selected) return;
    const reader = new FileReader();
    logoRead = new Promise(resolve => {
      reader.addEventListener('load', () => {
        if (request === logoRequest) {
          logo = String(reader.result);
          logoPending = false;
          showLogo();
          trackDraft();
        }
        resolve();
      });
      reader.addEventListener('error', () => {
        if (request === logoRequest) {
          logoPending = false;
          trackDraft();
          ui.toast('The logo file could not be read.', 'error');
        }
        resolve();
      });
      reader.readAsDataURL(selected);
    });
  });
  remove.addEventListener('click', () => {
    logoRequest += 1;
    input.value = '';
    input.setCustomValidity('');
    logo = '';
    logoPending = false;
    trackDraft();
    showLogo();
  });
  const trackDraft = bindForm(form, ui, async values => {
    const { logoFile, ...text } = Object.fromEntries(values);
    const [start, end] = text.financialYear.split(/[-–]/).map(Number);
    if (end !== start + 1) throw new Error('Enter two consecutive years, for example 2026–2027.');
    await logoRead;
    await ui.demo.saveProfile({ ...profile, ...text, financialYear: `${start}–${end}`, logo });
    complete(ui, 'Business profile saved.');
  }, {}, () => logoPending || logo !== originalLogo);
  return page;
}

function renderSettings(ui) {
  const page = secondaryPage(ui, 'Business settings', 'Set stock controls, invoice defaults and document numbering for this business.');
  const settings = ui.demo.settings();
  const prices = [['item', 'Use item rate'], ['manual', 'Enter manually']];
  page.insertAdjacentHTML('beforeend', `<form autocomplete="off" class="sp-stack sp-setup-form">
    ${formPanel('Inventory', `<div class="form-grid sp-form-grid">
      ${selectField(ui, 'stockValuation', 'Stock valuation method', [['weightedAverage', 'Weighted average'], ['fifo', 'First in, first out (FIFO)']], settings.stockValuation)}
      ${selectField(ui, 'breakageTreatment', 'Breakage accounting', [['separate', 'Separate damaged stock'], ['expense', 'Expense damaged stock']], settings.breakageTreatment)}
      ${selectField(ui, 'salePriceDefault', 'Default sale price', prices, settings.salePriceDefault)}
      ${selectField(ui, 'purchasePriceDefault', 'Default purchase price', prices, settings.purchasePriceDefault)}
      <div class="sp-field-wide">${checkbox('negativeStock', 'Allow negative stock', settings.negativeStock, 'Allow documents that bring sellable stock below zero.')}</div>
    </div><div class="sp-settings-links"><button type="button" class="btn btn-secondary" data-coding="units">Units of measurement ${ui.icon('chevron-right', 15)}</button><button type="button" class="btn btn-secondary" data-coding="categories">Item categories ${ui.icon('chevron-right', 15)}</button></div>`)}
    ${formPanel('Invoices and payment terms', `<div class="form-grid sp-form-grid">
      ${selectField(ui, 'invoiceFormat', 'Invoice format', [['standard', 'Standard'], ['compact', 'Compact']], settings.invoiceFormat)}
      ${textField(ui, 'currency', 'Currency code', settings.currency, 'required minlength="3" maxlength="3" pattern="[A-Za-z]{3}" placeholder="PKR"')}
      ${textField(ui, 'decimalPrecision', 'Decimal precision', settings.decimalPrecision, 'required type="number" min="0" max="4" step="1"')}
      ${textField(ui, 'creditLimit', 'Default credit limit', formatGroupedNumber(settings.creditLimit), 'required type="text" inputmode="decimal" data-money-input data-money-min="0" data-money-step="0.0001"')}
      ${textField(ui, 'paymentTerms', 'Default payment terms (days)', settings.paymentTerms, 'required type="number" min="0" max="3650" step="1"')}
    </div>`)}
    ${formPanel('Document numbering', `<div class="form-grid sp-form-grid sp-prefix-grid">
      ${numberingFields.map(([key, label, prefix]) => textField(ui, `prefix-${key}`, label, settings.numbering?.[key] ?? prefix, 'required maxlength="10" pattern="[A-Za-z0-9](?:[A-Za-z0-9]|-){0,9}" autocapitalize="characters"')).join('')}
    </div>`, 'Set the prefix for new documents using letters, numbers or hyphens.')}
    ${saveBar('Save settings')}
  </form>`);
  const form = page.querySelector('form');
  for (const button of page.querySelectorAll('[data-coding]')) {
    button.addEventListener('click', () => ui.go(`coding.${button.dataset.coding}`));
  }
  bindForm(form, ui, async values => {
    const numbering = Object.fromEntries(numberingFields.map(([key]) => [key, values.get(`prefix-${key}`).trim().toUpperCase()]));
    const currency = values.get('currency').toUpperCase();
    await ui.demo.saveSettings({ ...ui.demo.settings(), numbering, currency,
      stockValuation: values.get('stockValuation'), breakageTreatment: values.get('breakageTreatment'),
      salePriceDefault: values.get('salePriceDefault'), purchasePriceDefault: values.get('purchasePriceDefault'),
      invoiceFormat: values.get('invoiceFormat'), negativeStock: values.has('negativeStock'),
      decimalPrecision: Number(values.get('decimalPrecision')), creditLimit: Number(parseGroupedNumber(values.get('creditLimit'))),
      paymentTerms: Number(values.get('paymentTerms')),
    });
    complete(ui, 'Business settings saved.');
  });
  return page;
}

function permissionMatrix(existing) {
  return `<fieldset class="sp-permissions"><legend>Section permissions</legend>
    <label class="sp-check-field"><input type="checkbox" data-select-permissions><span>Select All</span></label>
    <div class="table-wrap"><table class="data-table">
      <thead><tr><th scope="col">Section</th>${permissionActions.map(([, label]) => `<th scope="col">${label}</th>`).join('')}</tr></thead>
      <tbody>${permissionSections.map(([section, title]) => `<tr><th scope="row">${title}</th>
        ${permissionActions.map(([action, label]) => {
          const unavailable = section === 'setup' || (action === 'financial' && !['financial', 'accounting', 'reports'].includes(section));
          const checked = !unavailable && existing[section]?.[action];
          return `<td>${unavailable ? '<span aria-hidden="true" class="muted">—</span>' : `<input name="${section}.${action}" type="checkbox" aria-label="${title}, ${label}" ${checked ? 'checked' : ''}>`}</td>`;
        }).join('')}
      </tr>`).join('')}</tbody>
    </table></div>
  </fieldset>`;
}

function userPermissions(user) {
  const existing = user ? (user.permissions ?? {}) : { coding: { view: true } };
  return `<fieldset class="sp-user-permissions sp-stack" aria-label="User permissions">
    <fieldset class="sp-permissions"><legend>Section access</legend>
      <label class="sp-check-field"><input type="checkbox" data-select-pages><span>Select All</span></label>
      <div class="sp-section-options">
        ${moduleSections.map(({ id, title, children }) => {
          const { enabled, view, pages } = existing[id] ?? {};
          const defaultAccess = Boolean(user && view && enabled !== false);
          return `<fieldset class="sp-permissions"><legend>${id === 'financial' ? `${title} (FT)` : title}</legend>
            ${children.map(([page, label]) => checkbox(`${id}.page.${page}`, label,
              Array.isArray(pages) ? pages.includes(page) : defaultAccess)).join('')}
          </fieldset>`;
        }).join('')}
      </div>
      <p class="muted sp-section-access-note">Each selected page also needs View permission for its section.</p>
    </fieldset>
    ${permissionMatrix(existing)}
  </fieldset>`;
}

function bindDialogSave(form) {
  form.addEventListener('keydown', event => {
    if (event.key !== 'F6' && !((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's')) return;
    event.preventDefault();
    event.stopPropagation();
    form.requestSubmit();
  });
}

function editUser(ui, user) {
  const content = document.createElement('form');
  content.autocomplete = 'off';
  content.className = 'sp-stack sp-user-form';
  const self = user && user.id === ui.demo.session()?.userId;
  const passwordField = self
    ? '<div class="field"><span>Password</span><small>Change your password from the user menu.</small></div>'
    : textField(ui, 'password', user ? 'New password (optional)' : 'Password', '', `type="password" maxlength="${MAX_PASSWORD_LENGTH * 2}" autocomplete="new-password" ${user ? '' : 'required'}`);
  content.innerHTML = `
    <div class="form-grid sp-form-grid">
      ${textField(ui, 'name', 'Full name', user?.name, 'required maxlength="160"')}
      ${textField(ui, 'username', 'Username', user?.username, 'required maxlength="50" autocomplete="off"')}
      ${selectField(ui, 'role', 'User role', [['Clerk', 'Clerk'], ['Administrator', 'Administrator']], user?.role ?? 'Clerk')}
      ${passwordField}
      <div class="sp-field-wide">${checkbox('active', 'Active user', user?.active ?? true)}</div>
    </div>
    ${userPermissions(user)}
    <p class="muted sp-admin-permission-note" hidden>Administrators can access all sections and operations.</p>
    ${saveBar(user ? 'Save user' : 'Create user')}`;
  const { dialog, close } = ui.modal({ title: user ? 'Edit user' : 'Create user', content, wide: true });
  const role = content.elements.role;
  const active = content.elements.active;
  const password = content.elements.password;
  const userPermissionsField = content.querySelector('.sp-user-permissions');
  const selectPages = userPermissionsField.querySelector('[data-select-pages]');
  const selectPermissions = userPermissionsField.querySelector('[data-select-permissions]');
  const pageChecks = [...userPermissionsField.querySelectorAll('.sp-section-options input[type="checkbox"]')];
  const actionChecks = [...userPermissionsField.querySelectorAll('td input[type="checkbox"]')];
  const syncSelectAll = () => {
    for (const [selectAll, checks] of [[selectPages, pageChecks], [selectPermissions, actionChecks]]) {
      selectAll.checked = checks.every(input => input.checked);
      selectAll.indeterminate = !selectAll.checked && checks.some(input => input.checked);
    }
  };
  userPermissionsField.addEventListener('change', ({ target: input }) => {
    if (input === selectPages) {
      for (const page of pageChecks) page.checked = input.checked;
      if (input.checked) {
        for (const { id } of moduleSections) content.elements.namedItem(`${id}.view`).checked = true;
      }
    } else if (input === selectPermissions) {
      for (const action of actionChecks) action.checked = input.checked;
    } else if (input.checked && input.name.includes('.page.')) {
      content.elements.namedItem(`${input.name.split('.')[0]}.view`).checked = true;
    }
    syncSelectAll();
  });
  syncSelectAll();
  const update = () => {
    const admin = role.value === 'Administrator';
    userPermissionsField.hidden = admin;
    userPermissionsField.disabled = admin;
    content.querySelector('.sp-admin-permission-note').hidden = !admin;
  };
  role.addEventListener('change', update);
  update();
  if (user?.needsPassword && password) {
    const passwordLabel = password.closest('.field').querySelector('span');
    const updatePassword = () => {
      password.required = active.checked;
      passwordLabel.textContent = active.checked ? 'New password (required to activate)' : 'New password (optional)';
    };
    active.addEventListener('change', updatePassword);
    updatePassword();
  }
  bindForm(content, ui, async values => {
    const permissions = Object.fromEntries(permissionSections.map(([section]) => [section,
      Object.fromEntries(permissionActions.map(([action]) => [action, values.has(`${section}.${action}`)])),
    ]));
    for (const { id, children } of moduleSections) {
      permissions[id].pages = children.filter(([page]) => values.has(`${id}.page.${page}`)).map(([page]) => page);
    }
    const password = values.get('password');
    await ui.demo.saveUser({ id: user?.id, name: values.get('name').trim(), username: values.get('username').trim(),
      role: values.get('role'), active: values.has('active'), permissions, ...(password ? { password } : {}),
    });
    close();
    complete(ui, user ? 'User updated.' : 'User created.');
  }, null);
  trackFormDraft(content, ui);
  dialog.addEventListener('close', () => ui.setDirty?.(false), { once: true });
  bindDialogSave(content);
  requestAnimationFrame(() => content.elements.name.focus());
}

function viewOwner(ui, user) {
  const content = document.createElement('div');
  content.className = 'sp-stack';
  content.innerHTML = `
    <dl class="sp-audit-meta"><dt>Name</dt><dd>${ui.escape(user.name)}</dd><dt>Username</dt><dd>${ui.escape(user.username)}</dd><dt>Role</dt><dd>Super Admin</dd><dt>Status</dt><dd>${user.active ? 'Active' : 'Inactive'}</dd></dl>
    <p class="muted">The Super Admin can change their own password from the user menu.</p>`;
  ui.modal({ title: 'Owner account', content });
}

function renderUsers(ui) {
  const page = secondaryPage(ui, 'Users and permissions', 'Manage company logins, roles and access to individual operations.',
    `<button type="button" class="btn btn-primary" data-add-user>${ui.icon('plus')} New user</button>`);
  const users = ui.demo.users();
  const session = ui.demo.session();
  const add = () => editUser(ui);
  const isOwner = user => user?.role === 'Super Admin';
  const openUser = user => isOwner(user) ? viewOwner(ui, user) : editUser(ui, user);
  let selected = users[0];
  let deactivating = false;
  page.insertAdjacentHTML('beforeend', `
    <section class="card sp-panel sp-table-panel">
      <div class="sp-panel-heading sp-responsive-heading"><h2>Users</h2>
        <label class="field sp-inline-field"><span class="sp-sr-only">Find a user</span><input type="search" name="user-search" placeholder="Find a user"></label>
      </div>
      <div class="table-wrap"><table class="data-table">
        <thead><tr><th scope="col">Name</th><th scope="col">Username</th><th scope="col">Role</th><th scope="col">Status</th><th scope="col"><span class="sp-sr-only">Actions</span></th></tr></thead>
        <tbody></tbody>
      </table></div>
    </section>`);
  const search = page.querySelector('[name=user-search]');
  const body = page.querySelector('tbody');
  const refreshUsers = paginateView(body.closest('.table-wrap'), {
    label: 'Users', selector: '[data-user-id]',
  });
  const visibleUser = () => {
    const rows = [...body.querySelectorAll('[data-user-id]')].filter(row => row.getClientRects().length);
    const current = rows.find(row => row.dataset.userId === String(selected?.id)) ?? rows[0];
    return users.find(user => String(user.id) === current?.dataset.userId);
  };
  const isSelf = user => user.username === session?.username || user.id === session?.userId;
  const update = () => {
    const query = search.value.trim().toLowerCase();
    const visible = users.filter(user => `${user.name} ${user.username} ${user.role}`.toLowerCase().includes(query));
    if (!visible.includes(selected)) selected = visible[0];
    body.innerHTML = visible.map(user => `<tr data-user-id="${ui.escape(user.id)}">
      <td><strong>${ui.escape(user.name)}</strong>${isSelf(user) ? '<small class="sp-cell-caption">Signed in</small>' : ''}</td>
      <td><span class="sp-code">${ui.escape(user.username)}</span></td><td>${ui.escape(user.role)}</td>
      <td><span class="chip sp-payment-chip ${user.active ? 'sp-payment-current' : 'sp-neutral-chip'}">${user.active ? 'Active' : 'Inactive'}</span></td>
      <td><div class="sp-row-actions"><button type="button" class="btn btn-ghost" data-user-action="${isOwner(user) ? 'view' : 'edit'}">${isOwner(user) ? 'View' : 'Edit'}</button>
        ${user.active && !isSelf(user) && !isOwner(user) ? '<button type="button" class="btn btn-ghost sp-warn-action" data-user-action="deactivate">Deactivate</button>' : ''}</div></td>
    </tr>`).join('') || emptyRow(5, 'No users match.');
    refreshUsers(true);
  };
  const deactivate = async user => {
    if (!user || !user.active || isSelf(user) || isOwner(user) || deactivating) return;
    deactivating = true;
    try {
      if (!(await ui.confirm(`Deactivate ${user.username}?`, { title: 'Deactivate user', confirmLabel: 'Deactivate', danger: true }))) return;
      await ui.demo.saveUser({ ...user, active: false });
      complete(ui, 'User deactivated.');
    } catch (error) {
      ui.toast(error.message, 'error');
    } finally {
      deactivating = false;
    }
  };
  page.querySelector('[data-add-user]').addEventListener('click', add);
  search.addEventListener('input', update);
  body.addEventListener('focusin', event => {
    const row = event.target.closest('[data-user-id]');
    if (row) selected = users.find(user => String(user.id) === row.dataset.userId);
  });
  body.addEventListener('click', event => {
    const row = event.target.closest('[data-user-id]');
    if (!row) return;
    selected = users.find(user => String(user.id) === row.dataset.userId);
    const action = event.target.closest('[data-user-action]')?.dataset.userAction;
    if (action === 'edit' || action === 'view') openUser(selected);
    if (action === 'deactivate') deactivate(selected);
  });
  update();
  ui.setActions({
    refresh: ui.refresh,
    add,
    edit: () => { const user = visibleUser(); if (user) openUser(user); },
    remove: () => deactivate(visibleUser()),
    search: () => search.focus(),
  });
  return page;
}

function activityTime(ui, timestamp) {
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return ui.escape(timestamp || '—');
  const time = new Intl.DateTimeFormat('en-PK', {
    timeZone: 'Asia/Karachi', timeStyle: 'medium',
  }).format(date);
  return ui.escape(`${ui.date(date)} ${time}`);
}

function showAudit(ui, row) {
  const content = document.createElement('div');
  content.className = 'sp-stack';
  const record = typeof row.record === 'string' ? row.record : JSON.stringify(row.record ?? '');
  content.innerHTML = `
    <dl class="sp-audit-meta"><dt>Timestamp</dt><dd>${activityTime(ui, row.time)}</dd><dt>User</dt><dd>${ui.escape(row.userName || row.user)}</dd><dt>Action</dt><dd>${ui.escape(row.action)}</dd><dt>Record</dt><dd>${ui.escape(record || '—')}</dd><dt>Device</dt><dd>${ui.escape(row.device || '—')}</dd></dl>
    <div class="sp-audit-values">${[['Previous values', row.before], ['Updated values', row.after]].map(([label, value]) => `<div><h3>${label}</h3><pre>${ui.escape(value == null ? '—' : JSON.stringify(value, null, 2))}</pre></div>`).join('')}</div>`;
  ui.modal({ title: 'Activity detail', content, wide: true });
}

function renderSecurity(ui) {
  const settings = ui.demo.settings();
  const lock = settings.protectSetup ? `<button class="btn btn-secondary" type="button" data-lock-setup>${ui.icon('lock')} Lock Setup</button>` : '';
  const page = secondaryPage(ui, 'Security and activity', 'Manage session controls and review sign-ins and changes for this business.', lock);
  const logins = ui.demo.loginHistory();
  const audit = ui.demo.audit();
  page.insertAdjacentHTML('beforeend', `
    <form autocomplete="off" class="sp-stack sp-setup-form">
      ${formPanel('Access controls', `<div class="form-grid sp-form-grid">
        <label class="field"><span>Idle timeout (minutes)</span><input name="sessionTimeout" type="number" min="0" max="1440" step="1" value="${ui.escape(settings.sessionTimeout)}" required><small>Enter 0 to keep the session active until sign-out.</small></label>
        <div>${checkbox('hideSetup', 'Hide Setup from clerks', settings.hideSetup, 'Setup is available to administrators.')}</div>
        <div class="sp-field-wide">${checkbox('protectSetup', 'Require password to open Setup', settings.protectSetup, 'Ask the administrator to unlock Setup after signing in.')}</div>
      </div>`)}
      ${saveBar('Save security settings')}
    </form>
    <section class="card sp-panel sp-table-panel">
      <div class="sp-panel-heading"><div><h2>Login history</h2><p>Successful and failed sign-in attempts, in Pakistan time</p></div></div>
      <div class="table-wrap" data-login-history><table class="data-table">
        <thead><tr><th scope="col">Timestamp</th><th scope="col">Username</th><th scope="col">Status</th><th scope="col">Device</th></tr></thead>
        <tbody>${logins.map(row => `<tr data-record-row><td class="sp-nowrap">${activityTime(ui, row.time)}</td><td>${ui.escape(row.username)}</td><td>${ui.escape(row.status)}</td><td class="sp-device">${ui.escape(row.device || '—')}</td></tr>`).join('') || emptyRow(4, 'No sign-in attempts recorded.')}</tbody>
      </table></div>
    </section>
    <section class="card sp-panel sp-table-panel">
      <div class="sp-panel-heading sp-responsive-heading"><div><h2>Activity log</h2><p>Record changes, reversals and administration activity</p></div>
        <label class="field sp-inline-field"><span class="sp-sr-only">Search activity</span><input type="search" name="activity-search" placeholder="Find an activity"></label>
      </div>
      <div class="table-wrap"><table class="data-table">
        <thead><tr><th scope="col">Timestamp</th><th scope="col">User</th><th scope="col">Action</th><th scope="col">Record</th><th scope="col"><span class="sp-sr-only">Details</span></th></tr></thead><tbody data-activity></tbody>
      </table></div>
    </section>`);
  const search = page.querySelector('[name=activity-search]');
  const body = page.querySelector('[data-activity]');
  paginateView(page.querySelector('[data-login-history]'), {
    label: 'Login history', selector: '[data-record-row]',
  });
  const refreshActivity = paginateView(body.closest('.table-wrap'), {
    label: 'Activity log', selector: '[data-record-row]',
  });
  const update = () => {
    const query = search.value.trim().toLowerCase();
    const visible = audit.filter(row => `${row.userName || row.user} ${row.user} ${row.action} ${JSON.stringify(row.record)}`.toLowerCase().includes(query));
    body.innerHTML = visible.map(row => `<tr data-record-row><td class="sp-nowrap">${activityTime(ui, row.time)}</td><td>${ui.escape(row.userName || row.user)}</td>
      <td>${ui.escape(row.action)}</td><td dir="auto">${ui.escape(typeof row.record === 'string' ? row.record : JSON.stringify(row.record ?? ''))}</td>
      <td><button class="btn btn-ghost" type="button" data-audit="${ui.escape(row.id)}">Details</button></td>
    </tr>`).join('') || emptyRow(5, 'No activity matches.');
    refreshActivity(true);
  };
  search.addEventListener('input', update);
  body.addEventListener('click', event => {
    const button = event.target.closest('[data-audit]');
    const entry = button && audit.find(row => String(row.id) === button.dataset.audit);
    if (entry) showAudit(ui, entry);
  });
  update();
  page.querySelector('[data-lock-setup]')?.addEventListener('click', async () => {
    const form = page.querySelector('form');
    const data = new FormData(form);
    const changed = Number(data.get('sessionTimeout')) !== settings.sessionTimeout
      || data.has('hideSetup') !== settings.hideSetup || data.has('protectSetup') !== settings.protectSetup;
    if (changed && !(await ui.confirm('Discard unsaved changes and lock Setup?', { title: 'Lock Setup', confirmLabel: 'Lock Setup' }))) return;
    await ui.demo.lockSetup();
    setupUnlockedFor = null;
    ui.setDirty?.(false);
    ui.refresh();
  });
  bindForm(page.querySelector('form'), ui, async values => {
    const protectSetup = values.has('protectSetup');
    await ui.demo.saveSettings({ ...ui.demo.settings(), sessionTimeout: Number(values.get('sessionTimeout')), hideSetup: values.has('hideSetup'), protectSetup });
    if (protectSetup !== Boolean(settings.protectSetup)) setupUnlockedFor = null;
    complete(ui, 'Security settings saved.');
  }, { search: () => search.focus() });
  return page;
}

function renderNetwork(ui) {
  const page = secondaryPage(ui, 'Connect computers', 'Share this business with laptops on the same Wi-Fi.');
  page.insertAdjacentHTML('beforeend', formPanel('Main Server IP address', `
    <div class="sp-stack">
      <div class="network-address">
        <strong data-address aria-live="polite">Checking the connection…</strong>
        <button class="link-button" type="button" data-refresh-address>${ui.icon('refresh',14)} Refresh IP</button>
      </div>
      <p class="muted">If a paired laptop can’t reconnect, select <strong>Enter new IP</strong> on that laptop and enter this server’s Wi-Fi address. The same server won’t need another code.</p>
    </div>`));
  page.insertAdjacentHTML('beforeend', formPanel('Pair a client laptop', `
    <div class="sp-stack">
      <p>Install FM Solutions on the other laptop, select <strong>Client Computer</strong> and choose this Main Server. If it is missing, enter the IP address above.</p>
      <div><button class="btn btn-primary" type="button" data-generate>Create pairing code</button></div>
      <p class="inline-error" role="alert" hidden></p>
      <div class="network-code" role="status" hidden></div>
      <p class="muted">Use a new code for each laptop. Each person signs in with a username and password from Users &amp; permissions.</p>
      <p class="muted">Keep the Main Server on and connected to this network. Client laptops will pause while the server is unavailable and reconnect automatically.</p>
    </div>`));
  const address = page.querySelector('[data-address]');
  const reload = page.querySelector('[data-refresh-address]');
  let nextCheck;
  async function refreshAddress() {
    clearTimeout(nextCheck);
    reload.disabled = true;
    try {
      const status = await network.status();
      address.textContent = status.addresses?.join(' / ') || 'No local IP found. Check the Wi-Fi connection.';
    } catch {
      address.textContent = 'Could not check this computer’s IP address.';
    } finally {
      reload.disabled = false;
      nextCheck = setTimeout(() => { if (page.isConnected) refreshAddress(); }, 5000);
    }
  }
  reload.onclick = refreshAddress;
  refreshAddress();
  const generate = page.querySelector('[data-generate]');
  const message = page.querySelector('[role=alert]');
  const result = page.querySelector('[role=status]');
  let expiry;
  generate.onclick = async () => {
    generate.disabled = true;
    message.hidden = result.hidden = true;
    clearTimeout(expiry);
    try {
      const info = await network.pairingInfo();
      if (!page.isConnected) return;
      const expires = new Date(info.expiresAt * 1000);
      result.innerHTML = `<p>${ui.escape(info.name)}</p>
        <strong>${ui.escape(info.code)}</strong>
        <p>Valid for one connection until ${ui.escape(expires.toLocaleTimeString())}.</p>`;
      result.hidden = false;
      generate.textContent = 'Get code for another laptop';
      expiry = setTimeout(() => { result.textContent = 'Code expired. Create another code to connect a laptop.'; }, expires.getTime() - Date.now());
    } catch (failure) {
      message.textContent = failure.message;
      message.hidden = false;
    } finally {
      generate.disabled = false;
    }
  };
  return page;
}

function renderBackups(ui) {
  const client = window.fmDesktop?.role === 'client';
  const page = secondaryPage(ui, 'Backup and restore', client
    ? 'Download a copy of your books here. Use the Main Server to restore a backup.'
    : 'Download a copy of this business’s workspace or restore a saved copy.');
  const settings = ui.demo.settings();
  const automatic = client ? null : ui.demo.backupInfo();
  const backupDetails = client
    ? '<p>Closing this app while signed in and connected saves the backup on the Main Server. Open Setup → Backup &amp; restore on that computer to see the backup folder.</p>'
    : automatic.error
    ? `<p class="inline-error" role="alert">${ui.escape(automatic.error)}</p>`
    : `<div class="sp-stack sp-backup-details">
        <p>Closing the desktop app after sign-in saves a JSON backup. The latest ${automatic.limit} copies are kept for this business.</p>
        <label class="field">Backup folder<input readonly data-backup-folder value="${ui.escape(automatic.directory)}"></label>
        <p class="muted">${automatic.latest ? 'Latest backup · ' + ui.escape(automatic.latest) : 'Your first backup will be saved when you close the app.'}</p>
      </div>`;
  page.insertAdjacentHTML('beforeend', `
    ${formPanel('Automatic backups on close', backupDetails)}
    <div class="sp-backup-layout">
      ${formPanel('Create a backup', `<div class="sp-stack"><p class="muted">The backup includes this client’s saved master data, transactions and settings.</p><div><button class="btn btn-primary" type="button" data-backup-download>${ui.icon('download')} Download backup</button></div></div>`)}
      ${client ? '' : formPanel('Restore from a file', `<div class="sp-stack"><p class="muted">Restoring replaces this client’s current workspace.</p><label class="field"><span>Backup file</span><input type="file" name="backup" accept=".json,application/json"></label><div><button class="btn btn-secondary" type="button" data-backup-restore disabled>Restore backup</button></div><p class="inline-error" data-restore-error role="alert" hidden></p></div>`)}
    </div>
    <form autocomplete="off" class="sp-stack sp-setup-form">
      ${formPanel('Additional backup schedule', `<div class="form-grid sp-form-grid">
        ${selectField(ui, 'backupSchedule', 'Frequency', [['off', 'Off'], ['daily', 'Daily'], ['weekly', 'Weekly']], settings.backupSchedule ?? 'off')}
        ${textField(ui, 'backupTime', 'Time (Pakistan)', settings.backupTime ?? '18:00', 'type="time" required')}
      </div>`, 'These preferences are for future scheduled backups. Backups on close are always enabled.')}
      ${saveBar('Save schedule')}
    </form>`);
  const input = page.querySelector('[name=backup]');
  page.querySelector('[data-backup-folder]')?.addEventListener('click', event => event.target.select());
  const restore = page.querySelector('[data-backup-restore]');
  const error = page.querySelector('[data-restore-error]');
  input?.addEventListener('change', () => { restore.disabled = !input.files.length; error.hidden = true; });
  page.querySelector('[data-backup-download]').addEventListener('click', () => {
    try {
      const snapshot = ui.demo.snapshot();
      const blob = new Blob([JSON.stringify(snapshot, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `FM-Backup-${String(snapshot.clientId).replace(/[^a-z0-9-]/gi, '-')}-${ui.today()}.json`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      ui.toast('Backup downloaded.');
    } catch (failure) {
      ui.toast(failure.message, 'error');
    }
  });
  restore?.addEventListener('click', async () => {
    const file = input.files[0];
    if (!file) return;
    error.hidden = true;
    restore.disabled = true;
    try {
      if (file.size > 120 * 1024 * 1024) throw new Error('Choose a backup under 120 MB.');
      let data;
      try { data = JSON.parse(await file.text()); }
      catch { throw new Error('Choose a valid FM Solutions JSON backup.'); }
      const name = data?.data?.profile?.name;
      if (typeof name !== 'string') throw new Error('Choose a valid FM Solutions JSON backup.');
      const prompt = `Replace the books of “${ui.demo.profile().name}” with the backup of “${name}”? Current users and passwords will be kept.`;
      if (!(await ui.confirm(prompt, { title: 'Restore backup', confirmLabel: 'Restore', danger: true }))) return;
      if (!ui.canRestore()) return;
      await ui.demo.restore(data);
      ui.afterRestore();
      ui.toast('Workspace restored from backup.');
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      restore.disabled = false;
    }
  });
  bindForm(page.querySelector('form'), ui, async values => {
    await ui.demo.saveSettings({ ...ui.demo.settings(), backupSchedule: values.get('backupSchedule'), backupTime: values.get('backupTime') });
    complete(ui, 'Backup schedule preference saved.');
  });
  return page;
}

const setupScreens = {
  'setup.profile': renderProfile,
  'setup.settings': renderSettings,
  'setup.users': renderUsers,
  'setup.security': renderSecurity,
  'setup.backups': renderBackups,
  'setup.network': renderNetwork,
};

function setupLocked(ui) {
  return ui.demo.settings().protectSetup && setupUnlockedFor !== ui.demo.session()?.id;
}

function renderUnlock(ui, unlock) {
  const page = secondaryPage(ui, 'Setup locked', 'Enter your administrator password to open business settings.');
  page.insertAdjacentHTML('beforeend', `<form autocomplete="off" class="card sp-stack sp-lock-card">
    <span class="sp-lock-icon">${ui.icon('lock', 24)}</span>
    ${textField(ui, 'password', 'Password', '', 'type="password" required autocomplete="off"')}
    ${saveBar('Unlock Setup')}
  </form>`);
  const form = page.querySelector('form');
  bindForm(form, ui, async values => {
    const sessionId = ui.demo.session()?.id;
    const verified = await ui.demo.verifyPassword(values.get('password'));
    if (sessionId !== ui.demo.session()?.id) return;
    if (!verified) {
      form.elements.password.select();
      throw new Error('Enter the password you used to sign in.');
    }
    setupUnlockedFor = sessionId;
    unlock();
  }, null);
  ui.setActions({ refresh: ui.refresh, save: () => form.requestSubmit() });
  requestAnimationFrame(() => form.elements.password.focus());
  return page;
}

export function renderSetup(route, ui) {
  if (!ui.demo.can('setup')) return secondaryPage(ui, 'Setup access', 'Sign in as an administrator to manage business settings.');
  const host = document.createElement('div');
  const render = setupScreens[route] ?? renderProfile;
  let content;
  let visibleMode;
  const createView = (renderer, unlock) => {
    const view = { revision: ui.demo.revision(), dirty: false };
    view.node = renderer({
      ...ui,
      setActions: actions => { view.actions = actions; },
      setDirty: dirty => {
        view.dirty = Boolean(dirty);
        ui.setDirty(view.dirty);
      }
    }, unlock);
    return view;
  };
  const update = () => {
    const locked = Boolean(setupLocked(ui));
    const retain = route === 'setup.network' || content?.dirty || content?.node.querySelector('[name="backup"]')?.files.length || document.querySelector('dialog[open]');
    const refreshContent = !locked && (!content || (!retain && content.revision !== ui.demo.revision()));
    if (visibleMode === locked && !refreshContent) return;
    if (refreshContent) content = createView(render);
    const view = locked ? createView(renderUnlock, update) : content;
    host.replaceChildren(view.node);
    ui.setActions(view.actions);
    visibleMode = locked;
  };
  host.addEventListener('fm:show', () => { if (host.isConnected) update(); });
  update();
  return host;
}
