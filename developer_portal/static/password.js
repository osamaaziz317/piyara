for (const button of document.querySelectorAll('[data-reveal]')) {
  const input = document.getElementById(button.dataset.reveal);
  const label = input.labels[0].textContent.toLowerCase();
  function reveal(show) {
    input.type = show ? 'text' : 'password';
    button.setAttribute('aria-label', (show ? 'Hide ' : 'Show ') + label);
    button.classList.toggle('revealed', show);
  }
  button.hidden = false;
  button.addEventListener('click', () => reveal(input.type === 'password'));
  input.form.addEventListener('reset', () => reveal(false));
}
