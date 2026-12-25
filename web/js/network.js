import {network} from './demo.js';
import {element, icon, modal} from './ui.js';

// A connection problem must never replace the workspace or dismiss a draft dialog.
export function showDisconnect(server, retry, changeServer) {
  const content = element('div', 'sp-stack', `
    <p>${changeServer
      ? 'Check that <strong></strong> is on and both computers are on the same Wi-Fi.'
      : 'The FM Solutions service on this computer is unavailable. Check that the service is running in Windows Services.'}</p>
    <p class="muted" role="status">FM Solutions will reconnect automatically. Keep this window open. Unsaved work stays here until your sign-in expires.</p>
    <p class="muted">If a save was interrupted, check your saved records before trying again.</p>
    <div class="dialog-actions">
      ${changeServer ? '<button class="btn btn-secondary" type="button" data-change>Change server</button>' : ''}
      <button class="btn btn-primary" type="button" data-retry>Try again</button>
    </div>`);
  if (changeServer) {
    content.querySelector('strong').textContent = server || 'the Main Server';
    content.querySelector('[data-change]').onclick = changeServer;
  }
  const {dialog} = modal({title: changeServer ? 'Main Server disconnected' : 'Main Server service unavailable', content});
  dialog.querySelector('.dialog-header button').hidden = true;
  dialog.addEventListener('cancel', event => event.preventDefault());
  const button = content.querySelector('[data-retry]');
  button.onclick = async () => {
    button.disabled = true;
    try { await retry(); }
    finally { button.disabled = false; }
  };
  return dialog;
}

export function showPairing(currentHost, onConnected, onCancel) {
  const form = element('form', 'login-form network-form', `
    <p>On the Main Server, open <strong>Setup → Connect computers</strong> and create a pairing code for this laptop.</p>
    <div class="network-discovery">
      <p class="muted" role="status"></p>
      <button type="button" data-discover class="link-button">${icon('refresh',14)} Find servers</button>
    </div>
    <label class="field" hidden>Servers on this Wi-Fi<select name="servers"></select></label>
    <label class="field">Main Server IP address
      <input name="host" placeholder="e.g. 192.168.1.10" required autocomplete="off" spellcheck="false" maxlength="64">
    </label>
    <label class="field">One-time pairing code
      <input name="code" required autocomplete="off" spellcheck="false" maxlength="128">
    </label>
    <p class="inline-error" role="alert" hidden></p>
    <button class="btn btn-primary login-submit" type="submit">Connect to Main Server ${icon('arrow-right',17)}</button>`);
  const {dialog, close} = modal({title: 'Connect this laptop', content: form});
  const {host, code, servers} = form.elements;
  const discover = form.querySelector('[data-discover]');
  const submit = form.querySelector('[type=submit]');
  const status = form.querySelector('[role=status]');
  const error = form.querySelector('[role=alert]');
  const dismiss = dialog.querySelector('.dialog-header button');
  let connected = false;
  dismiss.hidden = !onCancel;
  dialog.addEventListener('cancel', event => {
    if (!onCancel || submit.disabled) event.preventDefault();
  });
  dialog.addEventListener('close', () => {
    if (!connected) onCancel?.();
  }, {once: true});
  host.value = currentHost;
  servers.onchange = () => {
    host.value = servers.value;
    if (host.value) code.focus();
    else host.focus();
  };
  host.oninput = () => { servers.value = ''; };
  discover.onclick = async () => {
    discover.disabled = true;
    status.textContent = 'Looking for Main Servers…';
    try {
      const found = await network.discover();
      if (!dialog.open || submit.disabled) return;
      servers.replaceChildren(new Option('Enter the IP address below', ''));
      for (const item of found) servers.add(new Option(`${item.name} · ${item.host}`, item.host));
      servers.parentElement.hidden = !found.length;
      if (found.length === 1 && !host.value) host.value = found[0].host;
      servers.value = found.some(item => item.host === host.value) ? host.value : '';
      status.textContent = found.length ? 'Select a server or enter its IP.' : 'No servers found. Enter the IP shown on the Main Server.';
    } catch {
      status.textContent = 'Enter the IP shown on the Main Server.';
    } finally {
      discover.disabled = false;
    }
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    submit.disabled = dismiss.disabled = servers.disabled = host.disabled = code.disabled = true;
    error.hidden = true;
    try {
      const result = await network.pair(host.value.trim(), code.value.trim());
      connected = true;
      close();
      onConnected(result);
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
      submit.disabled = dismiss.disabled = servers.disabled = host.disabled = code.disabled = false;
      code.focus();
      code.select();
    }
  };
  discover.click();
  host.focus();
}
