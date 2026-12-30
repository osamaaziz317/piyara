import { formatDateInput, parseDateInput, parseGroupedNumber } from './ui.js';
import { optionList } from './entry-ui.js';

export function quickExpense(ui, step, day, append) {
  const active = kind => ui.demo.lookup(kind).filter(row => row.active);
  const expenses = active('parties').filter(row => row.accountType === 'Expense');
  const accounts = [...active('cash'), ...active('banks')];
  const methods = active('methods');
  const create = ui.demo.can('coding','add','parties');
  const form = document.createElement('form');
  form.autocomplete = 'off';
  form.className = 'quick-expense';
  form.innerHTML = `<label class="field">Expense account
      <select name="expense" required>${optionList(expenses, null, ui, 'Choose an expense')}
      ${create ? '<option value="@new">+ New expense account</option>' : ''}</select></label>
    <label class="field" data-new-account hidden>New expense name<input name="newName" maxlength="160" placeholder="Tea, fuel, wages…"></label>
    <label class="field">Amount<input name="amount" required type="number" min="${step}" step="${step}" inputmode="decimal"></label>
    <label class="field">Paid from<select name="cashId" required>${optionList(accounts, null, ui, 'Select cash / bank')}</select></label>
    <label class="field">Payment method<select name="methodId" required>${optionList(methods, null, ui, 'Select method')}</select></label>
    <label class="field">Note<input name="narration" maxlength="500" dir="auto"></label>
    <p role="alert" class="inline-error" hidden></p>
    <div class="dialog-actions"><button type="submit" class="btn btn-primary">Add to payment voucher</button></div>`;
  const modal = ui.modal({title:`Quick expense · ${formatDateInput(day)}`, content:form});
  if (day !== ui.today()) {
    const notice = document.createElement('strong');
    notice.className = 'entry-existing';
    notice.textContent = `This expense will be added to ${formatDateInput(day)}. Close this window to change the date.`;
    form.prepend(notice);
  }
  const {expense,newName} = form.elements;
  const alert = form.querySelector('[role="alert"]');
  const submit = form.querySelector('[type="submit"]');
  function toggle() {
    newName.required = expense.value === '@new';
    form.querySelector('[data-new-account]').hidden = !newName.required;
    submit.textContent = newName.required ? 'Create account and add line' : 'Add to payment voucher';
  }
  if (!expenses.length && create) expense.value = '@new';
  if (!expenses.length && !create) {
    alert.textContent = 'Ask an administrator to create an Expense account in Party accounts.';
    alert.hidden = false;
  }
  toggle();
  expense.onchange = toggle;
  (newName.required ? newName : expense).focus();
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    try {
      const {expense, newName, ...line} = Object.fromEntries(new FormData(form));
      line.partyId = expense === '@new' ? (await ui.demo.saveMaster('parties', {
        name:newName.trim(), accountType:'Expense', active:true
      })).id : expense;
      if (!modal.dialog.open) return;
      modal.close();
      append(line);
    } catch (error) {
      alert.textContent = error.message;
      alert.hidden = false;
      submit.disabled = false;
    }
  };
}

export function workingDate(ui, next) {
  const key = 'fm.workingDate.' + ui.demo.session().id;
  if (next) sessionStorage.setItem(key, next);
  const value = sessionStorage.getItem(key);
  return value && value <= ui.today() ? value : ui.today();
}

export async function saveWithWarning(ui, save, data) {
  try {
    return await save(data);
  } catch (error) {
    if (!error.message.startsWith('Possible duplicate.')) throw error;
    if (!await ui.confirm(error.message, {
      title: 'Review duplicate entry', confirmLabel: 'Save both', cancelLabel: 'Check entry'
    })) return null;
    return save({...data, confirmDuplicate: true});
  }
}

// Keep one recoverable draft per staff member and transaction type. Writes are
// serialized so a slow response cannot overwrite a newer version or a posted bill.
export function draftStore(ui, kind, entry) {
  const enabled = ui.demo.draftEnabled();
  const session = ui.demo.session().id;
  const saved = enabled && ui.demo.entryDraft(kind);
  let version = saved?.version ?? null;
  let timer, pending = Promise.resolve();
  let generation = 0;
  const status = (message, saved = false) => {
    ui.setDraftSaved?.(saved);
    const label = entry.querySelector('[data-draft-status]');
    if (label) label.textContent = message;
  };
  function write(value) {
    const current = ++generation;
    pending = pending.then(async () => {
      if (session !== ui.demo.session()?.id) return false;
      if (!value && !version) return true;
      try {
        version = await ui.demo.saveDraft(kind, version, value);
        if (session !== ui.demo.session()?.id || current !== generation) return false;
        if (value && !version) throw new Error('No confirmation received.');
        status(value ? 'Draft saved · not posted' : '', Boolean(value));
        return true;
      } catch (error) {
        if (current === generation) status((value ? 'Draft not saved. ' : 'Draft not discarded. ') + error.message);
        return false;
      }
    });
    return pending;
  }
  return {
    enabled,
    recovered: saved?.draft,
    schedule(snapshot) {
      if (!enabled) return;
      clearTimeout(timer);
      generation++;
      status(snapshot ? 'Saving draft…' : '');
      timer = setTimeout(() => write(snapshot?.() ?? null), 350);
    },
    saveNow(snapshot) {
      if (!enabled) return false;
      clearTimeout(timer);
      status('Saving draft…');
      return write(snapshot());
    },
    async beforePost() {
      clearTimeout(timer);
      await pending;
      return version;
    },
    posted() {
      clearTimeout(timer);
      version = null;
      status('');
    },
    discard() {
      clearTimeout(timer);
      return enabled ? write(null) : true;
    }
  };
}

export function partyPreview(ui, form, kind, editing) {
  const cache = new Map();
  let serial = 0;
  const amount = value => Number(parseGroupedNumber(value || '0')) || 0;
  const money = value => {
    const units = Math.round(value * 10000);
    return ui.money(Math.abs(units) / 10000) + (units < 0 ? ' Cr' : units > 0 ? ' Dr' : '');
  };
  return function update(remaining = 0) {
    if (!ui.demo.finance()) return;
    const date = parseDateInput(form.elements.date.value);
    const turn = ++serial;
    const deltas = new Map();
    const active = form.querySelector('.active-line') || form.querySelector('[data-voucher-line]');
    for (const panel of form.querySelectorAll('[data-party-preview]')) {
      const row = panel.closest('[data-voucher-line]') || form;
      const party = row.querySelector('[name="partyId"]')?.value;
      const output = panel.querySelector('output');
      const chooser = panel.querySelector('[data-bills]');
      const ref = row.querySelector('[name="reference"]');
      if (!party || !date || date > ui.today()) {
        panel.hidden = true;
        continue;
      }
      panel.hidden = false;
      const value = amount(row.querySelector('[name="amount"]')?.value);
      const delta = kind === 'receipt' ? -value : kind === 'payment' ? value :
        (['purchase','sale-return'].includes(kind) ? -remaining : remaining);
      const before = deltas.get(party) || 0;
      deltas.set(party, before + delta);
      // Only the active row shows its bill list on the compact register.
      if (active && active !== row && window.matchMedia('(min-width:1050px)').matches) {
        panel.hidden = true;
        continue;
      }
      const key = JSON.stringify([party,date,ui.demo.revision()]);
      if (!cache.has(key)) {
        output.textContent = 'Loading balance…';
        cache.set(key, ui.demo.entryParty(kind, party, date, editing || null));
      }
      cache.get(key).then(info => {
        if (turn !== serial || !form.isConnected) return;
        if (!info) { panel.hidden = true; return; }
        const prior = info.balance + before;
        output.textContent = `Previous  ${money(prior)}   ·   New balance  ${money(prior + delta)}`;
        if (!chooser) return;
        const bill = info.bills.find(b => b.number.toLowerCase() === ref.value.trim().toLowerCase());
        if (chooser.dataset.key !== key) {
          chooser.dataset.key = key;
          chooser.replaceChildren(new Option(info.bills.length ? 'Auto · oldest bill first' : 'No unpaid bills', ''));
          for (const b of info.bills) chooser.add(new Option(`${b.number} · ${formatDateInput(b.date)} · ${ui.money(b.outstanding)}`, b.number));
        }
        chooser.value = bill?.number || '';
        panel.querySelector('[data-advance]').hidden = !ref.value.trim();
        const hint = panel.querySelector('[data-excess]');
        hint.textContent = bill && value > bill.outstanding ? `Extra payment  ${ui.money(value - bill.outstanding)}` : '';
      }).catch(() => {
        cache.delete(key);
        if (turn === serial) output.textContent = 'Balance unavailable. Check the ledger.';
      });
    }
  };
}

export function previewPanel(kind, line = {}) {
  return `<div class="entry-party-summary entry-field-wide" data-party-preview hidden>
    <output></output>
    ${kind === 'receipt' ? `<label>Unpaid bills<select data-bills></select></label>
      <label data-advance hidden>Extra payment<select name="carryForward">
        <option value="yes">Apply to next bill</option>
        <option value="no" ${line.carryForward === false || line.carryForward === 'no' ? 'selected' : ''}>Keep on account</option>
      </select></label><span data-excess></span>` : ''}
  </div>`;
}
