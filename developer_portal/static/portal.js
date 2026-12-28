const licenseRows = document.querySelector('#license-rows');
const refreshButton = document.querySelector('#refresh-licenses');
const refreshStatus = document.querySelector('#refresh-status');
let refreshing = false;

const paymentFilter = document.querySelector('#payment-filter');
function filterPayments() {
  const rows = licenseRows.querySelectorAll('[data-payment]');
  const status = paymentFilter.value;
  const totals = new Map([['All clients', rows.length]]);
  for (const row of rows) {
    const payment = row.dataset.payment;
    totals.set(payment, (totals.get(payment) || 0) + 1);
    row.hidden = status !== 'All clients' && payment !== status;
  }
  for (const option of paymentFilter.options) {
    option.textContent = option.value + ' (' + (totals.get(option.value) || 0) + ')';
  }
  document.querySelector('#no-payments').hidden = !rows.length || totals.has(status);
  paymentFilter.hidden = !rows.length;
}
paymentFilter.addEventListener('change', filterPayments);
filterPayments();

function isEditingLicense() {
  return licenseRows.contains(document.activeElement) || licenseRows.querySelector('details[open]');
}

async function refreshLicenses(manual = false) {
  if (refreshing || (!manual && isEditingLicense())) return;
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
    if (!manual && isEditingLicense()) return;
    licenseRows.replaceChildren(...newRows.childNodes);
    filterPayments();
    if (manual) refreshStatus.textContent = 'Licenses refreshed.';
  } catch {
    if (manual) refreshStatus.textContent = 'Could not refresh licenses. Try again.';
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

const copyButton = document.querySelector('#copy-code');
if (copyButton && navigator.clipboard) {
  const copyStatus = document.querySelector('#copy-status');
  copyButton.hidden = false;
  copyButton.addEventListener('click', async () => {
    const code = document.querySelector('#activation-code');
    try {
      await navigator.clipboard.writeText(code.textContent.trim());
      copyButton.textContent = 'Copied';
      copyStatus.textContent = 'Activation code copied.';
    } catch {
      const range = document.createRange();
      range.selectNodeContents(code);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      copyStatus.textContent = 'Code selected. Copy it to your clipboard.';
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
