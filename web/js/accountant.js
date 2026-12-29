import { formatDateInput, parseDateInput, parseGroupedNumber, formatGroupedNumber } from './ui.js';

// Paper totals are checks for this session only. They never become voucher lines.
export function registerCheck(ui, form, kind, editing, precision) {
  const box = form.querySelector('[data-register-check]');
  const sides = [['receipt','Jama'], ['payment','Banam']].filter(([side]) => ui.demo.can('financial','view',side));
  box.innerHTML = sides.map(([side,title]) => `<div data-side="${side}">
    <label>Manual ${title}<input type="text" inputmode="decimal" data-money-input data-money-min="0"
      data-money-step="${10 ** -precision}" placeholder="Optional"></label>
    <span>${side === kind ? 'Software' : 'Posted'} <b></b></span>
    <output aria-live="polite"></output></div>`).join('');
  const rows = [...box.children];
  let current, key, saved, units;
  const storage = side => ['fm.register', ui.demo.session().id, current, side].join('/');
  function draw() {
    for (const row of rows) {
      const side = row.dataset.side;
      const input = row.querySelector('input');
      const output = row.querySelector('output');
      input.disabled = !current;
      output.textContent = '';
      row.querySelector('b').textContent = '—';
      if (!saved) continue;
      const total = Math.round(saved[side] * 10000) + (side === kind ? units : 0);
      row.querySelector('b').textContent = ui.money(total / 10000, precision);
      if (!input.value.trim()) continue;
      if (!input.validity.valid || !Number.isFinite(Number(parseGroupedNumber(input.value)))) {
        output.textContent = 'Check amount';
        output.dataset.match = 'false';
        continue;
      }
      const diff = Math.round(Number(parseGroupedNumber(input.value)) * 10000) - total;
      output.dataset.match = String(!diff);
      output.textContent = diff ? `${ui.money(Math.abs(diff) / 10000, precision)} ${diff > 0 ? 'short' : 'over'}` : '✓ Matched';
    }
  }
  box.addEventListener('input', event => {
    const input = event.target;
    if (!current) return;
    sessionStorage.setItem(storage(input.closest('[data-side]').dataset.side), parseGroupedNumber(input.value));
    draw();
  });
  return value => {
    units = value;
    const day = parseDateInput(form.elements.date.value);
    current = day && day <= ui.today() ? day : null;
    const request = [current, ui.demo.revision()].join('/');
    if (key !== request) {
      key = request;
      saved = null;
      if (current) ui.demo.registerTotals(current, editing || null).then(result => {
        if (request === key) { saved = result; draw(); }
      }).catch(() => {
        if (request !== key) return;
        key = null;
        rows[0].querySelector('output').textContent = 'Totals unavailable';
      });
    }
    for (const row of rows) {
      const field = row.querySelector('input');
      if (document.activeElement !== field) {
        field.value = current ? formatGroupedNumber(sessionStorage.getItem(storage(row.dataset.side)) || '') : '';
        field.setCustomValidity('');
      }
    }
    draw();
  };
}

export function rateHints(ui, form, kind, editing) {
  let key, values, request;
  const number = new Intl.NumberFormat('en-PK', {maximumFractionDigits:4});
  const price = entry => entry ? `${number.format(entry.rate)} (${formatDateInput(entry.date)})` : '—';
  function draw() {
    const items = ui.demo.lookup('items');
    for (const row of form.querySelectorAll('tr[data-item-id]')) {
      const output = row.querySelector('[data-rate-info]');
      const id = row.dataset.itemId;
      if (!id) { output.hidden = true; continue; }
      output.hidden = false;
      const info = values?.[id];
      if (!info) {
        output.textContent = values ? 'Rate history unavailable' : 'Checking rates…';
        continue;
      }
      const item = items.find(item => item.id === id);
      const cost = info.purchase?.rate ?? item?.purchasePrice;
      const input = row.querySelector('[data-line-input="rate"]');
      const below = kind !== 'purchase' && !!input.value && Number(parseGroupedNumber(input.value)) < cost;
      const parts = [`Stock ${number.format(info.stock)}`, `Normal sale ${number.format(item?.salePrice ?? 0)}`,
        info.purchase ? `Last purchase ${price(info.purchase)}` : `Purchase rate ${number.format(cost ?? 0)}`];
      if (ui.demo.can('inventory','view','sale') || ui.demo.can('inventory','view','counter')) parts.push(`Last sale ${price(info.sale)}`);
      if (form.elements.partyId.value) parts.push(`${kind === 'purchase' ? 'Supplier' : 'Customer'} last ${price(info.party)}`);
      output.textContent = (below ? 'Below purchase rate · ' : '') + parts.join('  ·  ');
      output.classList.toggle('below-cost', below);
    }
  }
  return () => {
    const ids = [...new Set([...form.querySelectorAll('tr[data-item-id]')].map(row => row.dataset.itemId).filter(Boolean))];
    const day = parseDateInput(form.elements.date.value);
    const args = [kind, ids, form.elements.partyId.value, form.elements.warehouseId.value, day, editing || null];
    const next = JSON.stringify([ui.demo.revision(), ...args]);
    if (key !== next) {
      key = next;
      clearTimeout(request);
      values = null;
      if (ids.length && day && day <= ui.today()) {
        request = setTimeout(async () => {
          try {
            const result = await ui.demo.itemRates(...args);
            if (key === next) { values = result; draw(); }
          } catch {
            if (key === next) { values = {}; draw(); }
          }
        }, 90);
      } else values = {};
    }
    if (ids.length) draw();
  };
}
