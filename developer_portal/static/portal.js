const licenseRows = document.querySelector('#license-rows');
const refreshButton = document.querySelector('#refresh-licenses');
const refreshStatus = document.querySelector('#refresh-status');
let refreshing = false;
let accessBusy = false;
let changeNumber = 0;
let noticeTimer;
const notice = document.querySelector('#action-status');
function notify(message, error = false) {
  clearTimeout(noticeTimer);
  notice.textContent = message;
  notice.classList.toggle('error', error);
  notice.hidden = false;
  noticeTimer = setTimeout(() => notice.hidden = true, error ? 8500 : 4500);
}

document.addEventListener('click', event => {
  const button = event.target.closest('button');
  if (button?.dataset.open) {
    const dialog = document.getElementById(button.dataset.open);
    for (const item of dialog.querySelectorAll('details')) item.open = false;
    dialog.showModal();
  } else if (button?.hasAttribute('data-close')) {
    button.closest('dialog').close();
  }
});

const passwordDialog = document.querySelector('#change-password');
const passwordForm = passwordDialog.querySelector('form');
const passwordAlert = passwordForm.querySelector('[role=alert]');
passwordDialog.addEventListener('close', () => {
  passwordForm.reset();
  passwordAlert.hidden = true;
});
passwordDialog.addEventListener('cancel', event => {
  if (passwordForm.matches('[aria-busy=true]')) event.preventDefault();
});
passwordForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (passwordForm.matches('[aria-busy=true]')) return;
  const body = new FormData(passwordForm);
  const submit = passwordForm.querySelector('[type=submit]');
  const cancel = passwordForm.querySelector('[data-close]');
  if (body.get('new_password') !== body.get('confirm_password')) {
    passwordAlert.textContent = 'The new passwords do not match.';
    passwordAlert.hidden = false;
    passwordForm.elements.confirm_password.focus();
    return;
  }
  passwordAlert.hidden = true;
  passwordForm.setAttribute('aria-busy', 'true');
  submit.disabled = cancel.disabled = true;
  submit.textContent = 'Saving…';
  try {
    const response = await fetch(passwordForm.action, {method:'POST', body});
    if (response.redirected) return window.location.replace('/login');
    const result = await response.json();
    if (response.ok && result.changed) {
      passwordForm.reset();
      return window.location.replace('/login?changed=1');
    }
    passwordAlert.textContent = result.detail || 'Could not save your password.';
    passwordAlert.hidden = false;
  } catch {
    passwordAlert.textContent = 'Could not confirm the change. Check your connection and sign in again.';
    passwordAlert.hidden = false;
  } finally {
    passwordForm.removeAttribute('aria-busy');
    submit.disabled = cancel.disabled = false;
    submit.textContent = 'Save password';
  }
});

const paymentFilter = document.querySelector('#payment-filter');
const search = document.querySelector('#client-search');
const metrics = document.querySelectorAll('[data-filter]');
let selected = 'all';
function filterPayments() {
  const rows = licenseRows.querySelectorAll('[data-payment]');
  const status = paymentFilter.value;
  const words = search.value.trim().toLowerCase().split(/\s+/);
  const counts = {all:rows.length, online:0, overdue:0, disabled:0};
  let visible = 0;
  const totals = new Map([['All clients', rows.length]]);
  for (const row of rows) {
    const payment = row.dataset.payment;
    totals.set(payment, (totals.get(payment) || 0) + 1);
    const matches = {all:true, online:row.dataset.online === 'yes', overdue:payment === 'Overdue',
      disabled:row.querySelector('.access-toggle').getAttribute('aria-checked') === 'false'};
    for (const key of ['online','overdue','disabled']) if (matches[key]) counts[key]++;
    const text = [row.querySelector('.client-label'), row.querySelector('.last-user')]
      .map(field => field.textContent).join(' ').toLowerCase();
    row.hidden = !matches[selected] || (status !== 'All clients' && payment !== status)
      || !words.every(word => text.includes(word));
    if (!row.hidden) visible++;
  }
  for (const metric of metrics) {
    metric.querySelector('strong').textContent = counts[metric.dataset.filter];
    metric.setAttribute('aria-pressed', String(selected === metric.dataset.filter));
  }
  for (const option of paymentFilter.options) {
    option.textContent = option.value + ' (' + (totals.get(option.value) || 0) + ')';
  }
  document.querySelector('#result-count').textContent = visible === rows.length ? visible : visible + ' of ' + rows.length;
  document.querySelector('#no-payments').hidden = !rows.length || visible > 0;
  paymentFilter.hidden = !rows.length;
  search.parentElement.hidden = !rows.length;
}
function quickFilter(key) {
  selected = key;
  paymentFilter.selectedIndex = 0;
  search.value = '';
  filterPayments();
}
document.querySelector('.overview').hidden = false;
for (const metric of metrics) metric.addEventListener('click', () => quickFilter(metric.dataset.filter));
document.querySelector('#clear-filters').addEventListener('click', () => quickFilter('all'));
search.addEventListener('input', filterPayments);
paymentFilter.addEventListener('change', () => {
  if (selected === 'overdue') selected = 'all';
  filterPayments();
});
filterPayments();

function isEditingLicense() {
  return accessBusy || document.querySelector('dialog[open]') || licenseRows.querySelector('details[open]')
    || (licenseRows.contains(document.activeElement) && document.activeElement.matches(':focus-visible:not(.access-toggle)'));
}

function updated() {
  refreshStatus.textContent = 'Updated ' + new Date().toLocaleTimeString('en-PK',
    {timeZone:'Asia/Karachi', hour:'numeric', minute:'2-digit', second:'2-digit'}) + ' PKT';
  refreshStatus.classList.remove('failed');
}
updated();
async function refreshLicenses(manual = false) {
  if (refreshing || accessBusy || (!manual && isEditingLicense())) return;
  const snapshot = changeNumber;
  refreshing = true;
  if (manual) refreshButton.disabled = true;
  try {
    const response = await fetch('/', {cache: 'no-store'});
    if (!response.ok) throw new Error('Unable to refresh licenses.');
    if (response.redirected) {
      window.location.assign(response.url);
      return;
    }
    const documentResponse = new DOMParser().parseFromString(await response.text(), 'text/html');
    const newRows = documentResponse.querySelector('#license-rows');
    if (!newRows) throw new Error('Unable to refresh licenses.');
    if (snapshot !== changeNumber || accessBusy || document.querySelector('dialog[open]') || (!manual && isEditingLicense())) return;
    const focusId = document.activeElement.closest('.access-toggle')?.closest('tr').id;
    licenseRows.replaceChildren(...newRows.childNodes);
    filterPayments();
    if (focusId) document.getElementById(focusId)?.querySelector('.access-toggle')?.focus({preventScroll:true});
    updated();
    if (manual) notify('Client list refreshed.');
  } catch {
    refreshStatus.textContent = 'Refresh failed. Showing the last available status.';
    refreshStatus.classList.add('failed');
  } finally {
    refreshing = false;
    refreshButton.disabled = false;
  }
}

refreshButton.hidden = false;
refreshButton.addEventListener('click', () => refreshLicenses(true));
window.setInterval(() => {
  if (!document.hidden) refreshLicenses();
}, 15000);

const accessDialog = document.querySelector('#access-confirm');
const confirmAccess = document.querySelector('#confirm-access');
licenseRows.addEventListener('submit', event => {
  const form = event.target;
  if (!form.matches('.toggle-form')) return;
  event.preventDefault();
  if (accessBusy || accessDialog.open) return;
  const row = form.closest('tr');
  const client = row.querySelector('.client-label').textContent;
  const enable = form.elements.enabled.value === 'true';
  const action = enable ? 'Enable access' : 'Disable access';
  document.querySelector('#access-title').textContent = action + ' for ' + client + '?';
  document.querySelector('#access-description').textContent = enable
    ? 'The client can use the software after the next successful check. Payment dates stay the same.'
    : 'The app will lock on its next check. An offline device may keep working for up to seven days. Client records will stay intact.';
  confirmAccess.textContent = action;
  confirmAccess.classList.toggle('danger', !enable);
  confirmAccess.onclick = async () => {
    const button = form.querySelector('button');
    accessBusy = true;
    changeNumber++;
    accessDialog.close();
    button.disabled = true;
    button.setAttribute('aria-busy','true');
    const label = button.querySelector('.access-label');
    const previous = label.textContent;
    label.textContent = 'Saving…';
    let retry = false;
    try {
      const response = await fetch(form.action, {method:'POST', body:new FormData(form), headers:{Accept:'application/json'}});
      if (response.redirected) return window.location.assign('/login');
      const result = await response.json();
      if (!response.ok || typeof result.enabled !== 'boolean') {
        label.textContent = previous;
        notify(result.detail || 'Could not update access.', true);
        retry = true;
        return;
      }
      button.setAttribute('aria-checked', String(result.enabled));
      label.textContent = result.enabled ? 'Enabled' : 'Disabled';
      form.elements.enabled.value = String(!result.enabled);
      form.elements.expected_version.value = result.version;
      const pending = row.querySelector('.pending');
      pending.hidden = !result.pending;
      pending.textContent = result.pending || '';
      filterPayments();
      notify(client + ' · Access ' + label.textContent.toLowerCase() + (result.pending ? ' · ' + result.pending : ''));
    } catch {
      label.textContent = previous;
      notify('Access change unconfirmed. Refresh before trying again.', true);
      retry = true;
    } finally {
      button.disabled = false;
      accessBusy = false;
      button.removeAttribute('aria-busy');
      if (retry) refreshLicenses();
      else if (row.hidden) document.querySelector('[aria-pressed=true]').focus();
      else button.focus({preventScroll:true});
    }
  };
  accessDialog.showModal();
});

for (const copyButton of document.querySelectorAll('[data-copy]')) {
  const original = copyButton.textContent;
  copyButton.hidden = false;
  copyButton.addEventListener('click', async () => {
    const code = document.getElementById(copyButton.dataset.copy);
    try {
      await navigator.clipboard.writeText(code.textContent.trim());
      copyButton.textContent = 'Copied';
      notify(original === 'Copy URL' ? 'Portal URL copied.' : 'Activation code copied.');
      setTimeout(() => copyButton.textContent = original, 1800);
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      notify('Text selected. Copy it to your clipboard.');
    }
  });
}

const restoreDialog = document.querySelector('#restore-backup');
const restoreForm = restoreDialog.querySelector('form');
const restoreInput = restoreForm.elements.file;
const restoreSubmit = restoreForm.querySelector('[type=submit]');
const restoreCancel = restoreForm.querySelector('[data-cancel]');
const restoreError = restoreForm.querySelector('[role=alert]');
const restorePreview = restoreForm.querySelector('.backup-preview');
const backupResult = document.querySelector('#backup-result');

document.querySelector('#open-restore').addEventListener('click', () => {
  restoreForm.reset();
  restorePreview.hidden = true;
  restoreError.hidden = true;
  restoreSubmit.disabled = true;
  restoreDialog.showModal();
});
restoreCancel.addEventListener('click', () => restoreDialog.close());
restoreDialog.addEventListener('cancel', event => {
  if (restoreCancel.disabled) event.preventDefault();
});

restoreInput.addEventListener('change', async () => {
  const file = restoreInput.files[0];
  restoreSubmit.disabled = true;
  restorePreview.hidden = true;
  restoreError.hidden = true;
  if (!file) return;
  try {
    if (file.size > 5 * 1024 * 1024) throw new Error();
    const {backup} = JSON.parse(await file.text());
    if (file !== restoreInput.files[0]) return;
    if (backup.format !== 'fm-client-licenses-v1' || !Array.isArray(backup.licenses)) throw new Error();
    const date = new Date(backup.created_at).toLocaleString();
    const count = backup.licenses.length;
    restorePreview.textContent = `${count} ${count === 1 ? 'license' : 'licenses'} · ${date} · ${backup.portal_url}`;
    restorePreview.hidden = false;
    restoreSubmit.disabled = false;
  } catch {
    if (file !== restoreInput.files[0]) return;
    restoreError.textContent = 'Choose an FM Solutions JSON backup of 5 MB or less.';
    restoreError.hidden = false;
  }
});

restoreForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (restoreSubmit.disabled) return;
  const body = new FormData(restoreForm);
  restoreError.hidden = true;
  restoreSubmit.disabled = restoreCancel.disabled = restoreInput.disabled = true;
  restoreSubmit.textContent = 'Restoring…';
  try {
    const response = await fetch(restoreForm.action, {method: 'POST', body});
    if (response.redirected) {
      window.location.assign('/login');
      return;
    }
    const result = await response.json();
    if (!response.ok) {
      restoreError.textContent = result.detail || 'The backup could not be restored.';
      restoreError.hidden = false;
      return;
    }
    restoreDialog.close();
    restoreForm.reset();
    backupResult.querySelector('p').textContent =
      `Restore complete. ${result.added} added, ${result.skipped} skipped. Existing licenses are unchanged.`;
    document.querySelector('#desktop-migration').hidden = !result.different_portal;
    backupResult.hidden = false;
    await refreshLicenses(true);
  } catch {
    restoreError.textContent = 'Could not confirm the restore. Refresh the client list before retrying.';
    restoreError.hidden = false;
  } finally {
    restoreSubmit.disabled = restoreCancel.disabled = restoreInput.disabled = false;
    restoreSubmit.textContent = 'Restore clients';
  }
});
