import {element, escape, mark} from './ui.js';

const screens = {
  checking: ['Checking access', 'Connecting to the FM Solutions licensing service.'],
  activation_required: ['Activate FM Solutions', 'Enter the activation code provided for this workstation.'],
  disabled: ['FM Solutions is locked', 'Access to FM Solutions has been disabled for this workstation. Contact your software provider.'],
  expired: ['Connection needed', 'Connect to the internet to verify access. FM Solutions will check again automatically.'],
  credential_invalid: ['Activate FM Solutions again', 'Ask your software provider for a new activation code for this workstation.'],
};

export function isLicenseStatus(value) {
  return Number.isInteger(value?.epoch) && (value.state === 'enabled' || Object.hasOwn(screens, value.state));
}

async function licenseRequest(path, options) {
  const response = await fetch(path, {cache: 'no-store', ...options});
  const status = await response.json();
  if (!response.ok) throw new Error(status.error || 'Could not verify FM Solutions access.');
  if (!isLicenseStatus(status)) throw new Error('Could not read FM Solutions access status.');
  return status;
}

export function readLicense() {
  return licenseRequest('/license/status');
}

export function activateLicense(code) {
  return licenseRequest('/license/activate', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-FM-Request': 'desktop'},
    body: JSON.stringify({code}),
  });
}

export function licenseScreen({state, error}, activate) {
  const [title, description] = screens[state];
  const needsCode = state === 'activation_required' || state === 'credential_invalid';
  document.title = title.includes('FM Solutions') ? title : `FM Solutions | ${title}`;
  const screen = element('main', 'login-view license-view', `
    <section class="login-form-side card license-card" aria-labelledby="license-heading">
      <div class="login-brand">${mark()}<strong>FM Solutions</strong></div>
      <h1 id="license-heading" tabindex="-1">${escape(title)}</h1>
      <p>${escape(description)}</p>
      ${needsCode ? `<form class="login-form">
        <label class="field"><span>Activation code</span><input name="code" type="text" required maxlength="256" autocomplete="off" spellcheck="false"></label>
        <p class="inline-error" role="alert" hidden></p>
        <button class="btn btn-primary login-submit" type="submit">Activate</button>
      </form>` : ''}
      ${error ? `<p role="status">${escape(error)}</p>` : ''}
    </section>`);
  const form = screen.querySelector('form');
  if (form) form.onsubmit = async event => {
    event.preventDefault();
    const input = form.elements.code;
    const button = form.querySelector('button');
    const feedback = form.querySelector('[role="alert"]');
    if (button.disabled) return;
    input.disabled = true;
    button.disabled = true;
    feedback.hidden = true;
    form.setAttribute('aria-busy', 'true');
    try {
      await activate(input.value.trim());
    } catch (failure) {
      feedback.textContent = failure.message;
      feedback.hidden = false;
    } finally {
      form.removeAttribute('aria-busy');
      input.disabled = false;
      button.disabled = false;
      if (screen.isConnected && !feedback.hidden) input.focus();
    }
  };
  return screen;
}
