const licenseRows = document.querySelector('#license-rows');
const refreshButton = document.querySelector('#refresh-licenses');
const refreshStatus = document.querySelector('#refresh-status');
let refreshing = false;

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
    if (licenseRows.innerHTML !== newRows.innerHTML) licenseRows.replaceChildren(...newRows.childNodes);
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
