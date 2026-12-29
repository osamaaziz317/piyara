(() => {
  const dialog = document.querySelector('#two-step');
  const form = dialog.querySelector('form');
  const submit = form.querySelector('[type=submit]');
  const cancel = form.querySelector('[data-close]');
  const alert = form.querySelector('[role=alert]');
  const begin = form.querySelector('#begin-setup');
  const password = form.querySelector('#setup-password');
  const confirm = form.querySelector('#confirm-setup');
  const qr = form.querySelector('#setup-qr');
  const key = form.querySelector('#setup-key');
  const codes = form.querySelector('#recovery-codes');

  function resetSetup() {
    form.reset();
    alert.hidden = true;
    if (!confirm) return;
    confirm.hidden = confirm.disabled = true;
    begin.hidden = password.disabled = false;
    qr.firstElementChild.removeAttribute('d');
    key.textContent = '';
    codes.replaceChildren();
    submit.textContent = 'Start setup';
  }

  dialog.addEventListener('close', resetSetup);
  window.addEventListener('pagehide', resetSetup);
  dialog.addEventListener('cancel', event => {
    if (submit.disabled) event.preventDefault();
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const action = !confirm ? 'disable' : confirm.hidden ? 'begin' : 'enable';
    const body = new FormData(form);
    body.set('action', action);
    submit.disabled = cancel.disabled = true;
    alert.hidden = true;
    try {
      const response = await fetch(form.action, {method: 'POST', body});
      if (response.redirected) return location.replace('/login');
      const data = await response.json();
      if (!response.ok) {
        alert.textContent = data.detail || 'Please try again.';
        alert.hidden = false;
        alert.scrollIntoView({block: 'nearest'});
        return;
      }
      if (data.changed) {
        resetSetup();
        return location.replace('/login?two_step=' + (action === 'enable' ? 'on' : 'off'));
      }
      if (!dialog.open) return;
      form.reset();
      begin.hidden = password.disabled = true;
      qr.setAttribute('viewBox', `0 0 ${data.size} ${data.size}`);
      qr.firstElementChild.setAttribute('d', data.path);
      key.textContent = data.key;
      for (const value of data.codes) {
        const code = document.createElement('code');
        code.textContent = value;
        codes.append(code);
      }
      confirm.hidden = confirm.disabled = false;
      submit.textContent = 'Turn on two-step';
      dialog.scrollTop = 0;
    } catch {
      alert.textContent = 'Could not confirm the change. Reload the portal to check your settings.';
      alert.hidden = false;
    } finally {
      submit.disabled = cancel.disabled = false;
    }
  });
})();
