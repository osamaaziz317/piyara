import {activateLicense, clearSession, demo, licenseStatus, network, refreshSession, MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH} from './demo.js';
import {showDisconnect, showPairing} from './network.js';
import {matchesDecimalStep} from './demo-accounting.js';
import {date, money, today, escape, element, icon, mark, modal, confirm, toast, feedbackSound, formatDateInput, parseDateInput, formatGroupedNumber, parseGroupedNumber} from './ui.js';
import {documentRoute, renderDashboard, typeLabel} from './dashboard.js';
import {entrySymbol, renderEntries} from './entries.js';
import {renderSecondary} from './secondary.js';
import {moduleSections} from './workspace-sections.js';

const dateInputSelector = 'input[type="date"], input[name="date"], input[name="from"], input[name="to"], input[data-date-filter], input[data-voucher-date-filter], input[placeholder="DD-MM-YYYY"], input[placeholder="dd-mm-yyyy"]';
function normalizeDateField(event) {
  const input = event.target;
  if (!(input instanceof HTMLInputElement) || !input.matches(dateInputSelector)) return;
  if (event.type === 'keydown' && (event.key !== 'Enter' || event.isComposing)) return;
  const parsed = parseDateInput(input.value);
  if (parsed) input.value = formatDateInput(parsed);
}
document.addEventListener('input', normalizeDateField, true);
document.addEventListener('keydown', normalizeDateField, true);
document.addEventListener('change', normalizeDateField, true);
document.addEventListener('focusout', normalizeDateField, true);

function validateMoneyInput(input) {
  const raw = parseGroupedNumber(input.value);
  let message = '';
  if (raw && !/^(?:\d+(?:\.\d*)?|\.\d+)$/.test(raw)) {
    message = 'Enter a valid amount using digits and an optional decimal point.';
  } else if (raw) {
    const value = Number(raw);
    const min = input.dataset.moneyMin;
    const max = input.dataset.moneyMax;
    const step = input.dataset.moneyStep;
    if (!Number.isFinite(value)) message = 'Enter a valid amount.';
    else if (min !== undefined && min !== '' && value < Number(min)) message = `Amount must be at least ${min}.`;
    else if (max !== undefined && max !== '' && value > Number(max)) message = `Amount must be no more than ${max}.`;
    else if (step && step !== 'any' && !matchesDecimalStep(raw, min || '0', step)) {
      message = `Amount must use increments of ${step}.`;
    }
  }
  input.setCustomValidity(message);
}

document.addEventListener('focusin', event => {
  const input = event.target;
  if (!(input instanceof HTMLInputElement) || !input.matches('[data-money-input]')) return;
  const start = input.value.slice(0, input.selectionStart ?? 0).replace(/,/g, '').length;
  const end = input.value.slice(0, input.selectionEnd ?? 0).replace(/,/g, '').length;
  input.value = parseGroupedNumber(input.value);
  input.setSelectionRange(start, end);
  validateMoneyInput(input);
}, true);
document.addEventListener('input', event => {
  const input = event.target;
  if (input instanceof HTMLInputElement && input.matches('[data-money-input]')) validateMoneyInput(input);
}, true);
document.addEventListener('focusout', event => {
  const input = event.target;
  if (!(input instanceof HTMLInputElement) || !input.matches('[data-money-input]')) return;
  validateMoneyInput(input);
  if (!input.validationMessage && input.value.trim()) input.value = formatGroupedNumber(input.value);
}, true);

const groups = [
  {id: 'dashboard', title: 'Dashboard', symbol: 'dashboard'},
  ...moduleSections,
  {id: 'accounting', title: 'Accounting', symbol: 'book-open', children: [
    ['ledger', 'Party ledger', 'book'], ['trial', 'Trial balance', 'list'],
    ['sub-trial', 'Sub trial balance', 'layers'], ['profit', 'Profit & loss', 'trending-up']
  ]},
  {id: 'lpd', title: 'Late Payments', symbol: 'clock'},
  {id: 'reports', title: 'Reports', symbol: 'chart-column', children: [
    ['financial', 'Financial reports', 'chart-column'], ['cash-statement', 'Cash statement', 'banknote'],
    ['inventory', 'Inventory reports', 'package']
  ]},
  {id: 'setup', title: 'Setup', symbol: 'settings', system: true, children: [
    ['profile', 'Business profile', 'building'], ['settings', 'Business preferences', 'sliders'],
    ['users', 'Users & permissions', 'users'], ['security', 'Security & activity', 'shield'],
    ['backups', 'Backup & restore', 'archive'], ['network', 'Connect computers', 'panels']
  ]},
  {id: 'help', title: 'Help', symbol: 'help-circle', system: true}
];
const rootDefaults = {accounting: 'accounting.ledger', reports: 'reports.financial', setup: 'setup.profile'};
const categories = new Map(groups.map(group => [group.id, group]));
const app = document.querySelector('#application');
const version = '1.3.1';
const tabs = new Map();
const desktop = window.fmDesktop || {};
const isClient = desktop.role === 'client';
const isServer = desktop.role === 'server';
let connection;
let disconnected;
let pairing = false;
let updatingAddress = false;
const expanded = new Set();
const pkClock = new Intl.DateTimeFormat('en-PK', {
  timeZone: 'Asia/Karachi', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
});
document.addEventListener('invalid', () => feedbackSound('error'), true);
let activeSection = null;
let shell = null;
let activePopup = null;
let loginResizeFrame = 0;
let desktopResizeQueue = Promise.resolve();

function groupId(route) {
  return route.split('.')[0];
}
function label(route) {
  const [group, child] = route.split('.');
  return categories.get(group)?.children?.find(([id]) => id === child)?.[1] ?? categories.get(group)?.title ?? route;
}
function routeIcon(route, size) {
  const [group, child] = route.split('.');
  const category = categories.get(group);
  const childSymbol = category?.children?.find(([id]) => id === child)?.[2];
  return icon(entrySymbol(group, child) ?? childSymbol ?? category?.symbol ?? 'file-text', size);
}
function sectionsAllowed(route) {
  const [section, page] = route.split('.');
  if (['dashboard', 'help'].includes(section)) return true;
  if (route === 'setup.network') return isServer && demo.can('setup') && demo.session()?.role === 'Super Admin';
  return demo.can(section === 'lpd' ? 'accounting' : section, 'view', page);
}
function initials(name) {
  return String(name || '?').trim().split(/\s+/).slice(0, 2).map(word => word[0]).join('').toUpperCase();
}
function formattedMoney(value, precision) {
  const settings = demo.settings();
  const decimals = Number(precision ?? settings.decimalPrecision ?? settings.precision ?? 2);
  const currency = settings.currency || 'PKR';
  try {
    return money(value, currency, decimals);
  } catch {
    return money(value);
  }
}
function stopLoginResize() {
  if (loginResizeFrame) cancelAnimationFrame(loginResizeFrame);
  loginResizeFrame = 0;
}

function resizeDesktopWindow(request) {
  if (!desktop.windowToken) return Promise.resolve();
  const operation = desktopResizeQueue.catch(() => {}).then(async () => {
    const response = await fetch('/window', {
      method: 'POST',
      headers: {'X-FM-Desktop': desktop.windowToken, 'Content-Type': 'application/json'},
      body: JSON.stringify(request)
    });
    if (!response.ok) throw new Error(`Could not resize the application window (${response.status}).`);
  });
  desktopResizeQueue = operation;
  return operation;
}

function clearWorkspace() {
  stopLoginResize();
  document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
  shell = null;
  activePopup = null;
  activeSection = null;
  tabs.clear();
  expanded.clear();
  document.querySelector('#toasts').replaceChildren();
}

function renderLogin() {
  clearWorkspace();
  document.title = 'FM Solutions | Sign in';
  const clients = demo.clients();
  const formView = element('main', 'login-view', `
    <div class="login-frame">
      <aside class="login-art">
        <div class="login-brand">${mark()}<div><strong>FM Solutions</strong><small>Wholesale management</small></div></div>
        <div><h2>Wholesale Management &amp; Accounting</h2><footer>Developed by Fahad Masood<br><a href="tel:03263833835">0326 3833835</a></footer></div>
      </aside>
      <section class="login-form-side" aria-labelledby="login-heading">
        <h1 id="login-heading">Sign in</h1>
        <p>Select your business and enter your credentials.</p>
        <form autocomplete="off" class="login-form">
          <label class="field"><span>Business</span><select name="business" required>${clients.map(client => `<option value="${escape(client.id)}">${escape(client.name)}</option>`).join('')}</select></label>
          <label class="field"><span>Username</span><input name="username" autocomplete="off" required maxlength="80" placeholder="Enter username"></label>
          <div class="field"><label for="login-password">Password</label><div class="password-field">
            <input id="login-password" name="password" type="password" autocomplete="off" required placeholder="Enter password">
            <button class="btn btn-ghost btn-icon" data-password type="button" aria-label="Show password" aria-pressed="false">${icon('eye', 18)}</button>
          </div></div>
          <div class="login-options"><label class="field-check"><input name="remember" type="checkbox"> Remember username</label>
            ${isClient ? '<button class="link-button" type="button" data-change-server>Change server</button>' : ''}
          </div>
          <p class="inline-error" role="alert" hidden></p>
          <button class="btn btn-primary login-submit" type="submit">Sign in ${icon('arrow-right', 17)}</button>
        </form>
      </section>
    </div>`);
  app.replaceChildren(formView);
  formView.querySelector('[data-change-server]')?.addEventListener('click', changeServer);
  const loginFrame = formView.querySelector('.login-frame');
  const resizeLoginWindow = () => {
    loginResizeFrame = 0;
    resizeDesktopWindow({
      action: 'resize-login',
      width: loginFrame.offsetWidth,
      height: loginFrame.offsetHeight,
      viewportWidth: window.innerWidth,
      viewportHeight: window.innerHeight
    }).catch(failure => {
      console.error(failure);
      toast(failure.message, 'error');
    });
  };
  const form = formView.querySelector('form');
  const {username, password, business, remember: saveName} = form.elements;
  username.value = demo.remembered();
  saveName.checked = Boolean(username.value);
  const error = form.querySelector('.inline-error');
  const submit = form.querySelector('[type="submit"]');
  loginResizeFrame = requestAnimationFrame(() => {
    loginResizeFrame = requestAnimationFrame(resizeLoginWindow);
  });
  formView.querySelector('[data-password]').onclick = event => {
    const button = event.currentTarget;
    const showing = password.type === 'password';
    password.type = showing ? 'text' : 'password';
    button.innerHTML = icon(showing ? 'eye-off' : 'eye', 18);
    button.setAttribute('aria-label', showing ? 'Hide password' : 'Show password');
    button.setAttribute('aria-pressed', String(showing));
  };
  password.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    const controls = [...form.elements];
    controls.forEach(control => { control.disabled = true; });
    form.setAttribute('aria-busy', 'true');
    error.hidden = true;
    try {
      await demo.signIn(business.value, username.value, password.value, saveName.checked);
      stopLoginResize();
      await desktopResizeQueue.catch(() => {});
      let resizeFailure = null;
      try {
        await resizeDesktopWindow({action: 'maximize'});
      } catch (failure) {
        resizeFailure = failure;
      }
      if (form.isConnected) renderShell();
      if (resizeFailure) toast(resizeFailure.message, 'error');
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      controls.forEach(control => { control.disabled = false; });
      form.removeAttribute('aria-busy');
      if (!error.hidden && form.isConnected) {
        password.focus();
        password.select();
      }
    }
  };
  business.focus({preventScroll: true});
}

function navigation() {
  const renderGroup = (group) => {
    const isExpanded = expanded.has(group.id);
    if (!sectionsAllowed(group.id)) {
      return `<div class="nav-row"><button class="nav-link" type="button" disabled aria-label="Setup, administrator access required">
        <span class="nav-icon">${icon('lock', 17)}</span>Setup
      </button></div>`;
    }
    const links = group.children?.filter(([key]) => sectionsAllowed(`${group.id}.${key}`)).map(([key, name]) => {
      const route = `${group.id}.${key}`;
      return `<button class="nav-link" type="button" data-nav="${route}">${escape(name)}</button>`;
    }).join('');
    const disclosure = `data-toggle="${group.id}" aria-controls="nav-${group.id}" aria-expanded="${isExpanded}"`;
    return `<div class="nav-block">
      <div class="nav-row${links ? ' nav-root' : ''}" data-nav-row="${group.id}">
        <button class="nav-link" type="button" ${links ? disclosure : `data-nav="${group.id}"`}><span class="nav-icon">${icon(group.symbol, 17)}</span>${escape(group.title)}</button>
        ${links ? `<button class="nav-toggle" type="button" ${disclosure} aria-label="${escape(group.title)} sections">${icon('chevron-right', 14)}</button>` : ''}
      </div>
      ${links ? `<div class="nav-children" id="nav-${group.id}" ${isExpanded ? '' : 'hidden'}>${links}</div>` : ''}
    </div>`;
  };
  const showLockedSetup = demo.settings().hideSetup === false;
  const visible = groups.filter(group => sectionsAllowed(group.id) || (group.id === 'setup' && showLockedSetup));
  return `<p class="nav-label">Workspace</p>${visible.filter(group => !group.system).map(renderGroup).join('')}
    <p class="nav-label secondary-label">System</p>${visible.filter(group => group.system).map(renderGroup).join('')}`;
}

function renderShell(initialRoute = 'dashboard') {
  const session = demo.session();
  if (!session) {
    renderLogin();
    return;
  }
  clearWorkspace();
  const name = session.name || session.username;
  const role = session.roleLabel || session.role || '';
  shell = element('div', 'workspace', `
    <aside class="sidebar">
      <div class="side-brand">${mark()}<div><strong>FM Solutions</strong><small>Wholesale &amp; Accounting</small></div></div>
      <nav class="side-navigation" aria-label="Main navigation">${navigation()}</nav>
      <div class="side-footer"><div class="side-client"><span class="side-client-icon">${icon('building', 17)}</span>
        <div><strong data-business></strong><small data-client></small></div>
      </div></div>
    </aside>
    <div class="workspace-main">
      <header class="workspace-header">
      <div class="topbar">
        <div class="top-left">
          <button class="btn btn-ghost btn-icon mobile-toggle" type="button" data-mobile aria-label="Main navigation" aria-expanded="false">${icon('menu',19)}</button>
          <div class="top-breadcrumb"><span data-crumb>Workspace</span>${icon('chevron-right',13)}<strong data-route-title></strong></div>
        </div>
        <div class="top-right">
          <button class="btn global-search" data-search type="button" aria-label="Search workspace">${icon('search', 16)}<span>Search workspace</span><kbd>Ctrl K</kbd></button>
          <div class="popup-wrapper">
            <button type="button" class="btn btn-ghost btn-icon notice-button" data-popup="notices" aria-label="Notifications" aria-expanded="false">${icon('bell',19)}<i data-notice-dot hidden></i></button>
            <div class="popup notice-popup" data-menu="notices" hidden></div>
          </div>
          <div class="popup-wrapper">
            <button type="button" class="btn btn-ghost window-button" data-popup="window" aria-label="Window" title="Window" aria-expanded="false">${icon('panels',18)}<span>Window</span></button>
            <div class="popup" data-menu="window" hidden></div>
          </div>
          <div class="top-rule" aria-hidden="true"></div>
          <div class="popup-wrapper">
            <button type="button" class="avatar-button" data-popup="user" aria-label="User menu" aria-expanded="false">
              <span class="avatar">${escape(initials(name))}</span><span class="avatar-meta"><strong class="avatar-name">${escape(name)}</strong><small class="avatar-role">${escape(role)} · ${escape(session.username)}</small></span>
              ${icon('chevron-down', 13)}
            </button>
            <div class="popup" data-menu="user" hidden>
              <h3>${escape(name)}</h3><p class="popup-detail">@${escape(session.username)} · ${escape(role)}</p>
              <hr class="popup-separator">
              <button type="button" data-change-password>${icon('lock',16)} Change password</button>
              <button type="button" data-logout>${icon('log-out',16)} Sign out or switch business</button>
            </div>
          </div>
        </div>
      </div>
      <div class="statusbar" aria-label="Workspace status">
        <span><i class="session-dot" aria-hidden="true"></i><span data-status-client></span></span>
        <span>${icon('calendar',13)} <span data-fy></span></span>
        <span class="chip chip-amber" data-unsaved hidden>Unsaved changes</span>
        <span>${icon('clock',13)} <time data-clock></time> PKT</span>
        <span><span data-network-label></span> <b aria-hidden="true">·</b> v${version}</span>
      </div>
      <nav class="work-tabs no-print" aria-label="Open pages" hidden></nav>
      </header>
      <main id="workspace-content" aria-label="Workspace"></main>
    </div>`);
  app.replaceChildren(shell);
  shell.querySelector('.work-tabs').addEventListener('click', event => {
    const button = event.target.closest('button');
    if (button?.dataset.open) go(button.dataset.open);
    if (button?.dataset.close) closeSection(tabs.get(button.dataset.close));
  });
  shell.querySelector('.side-navigation').addEventListener('click', event => {
    const trigger = event.target.closest('[data-toggle], [data-nav]');
    if (!trigger) return;
    if ('toggle' in trigger.dataset) toggleGroup(trigger.dataset.toggle);
    else {
      const route = trigger.dataset.nav;
      go(route, ['accounting.ledger', 'reports.cash-statement'].includes(route) ? {} : undefined);
    }
  });
  shell.querySelector('.topbar').addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button) return;
    if ('mobile' in button.dataset) {
      button.setAttribute('aria-expanded', String(shell.classList.toggle('menu-open')));
    } else if ('search' in button.dataset) {
      closePopup();
      openSearch();
    } else if ('popup' in button.dataset) {
      togglePopup(button);
    } else if ('changePassword' in button.dataset) {
      closePopup(true);
      openPasswordChange();
    } else if ('logout' in button.dataset) {
      closePopup();
      signOut();
    } else if ('windowAction' in button.dataset) {
      const action = button.dataset.windowAction;
      closePopup();
      windowAction(action);
    } else if ('noticeRoute' in button.dataset) {
      closePopup();
      go(button.dataset.noticeRoute, button.dataset.noticeRoute === 'coding.items' ? {lowStock: true} : undefined);
    }
  });
  syncIdentity();
  go(initialRoute);
}

function syncIdentity() {
  const profile = demo.profile();
  const settings = demo.settings();
  const session = demo.session();
  const client = demo.clients().find(entry => entry.id === session.clientId);
  const business = profile.name || profile.businessName || client?.name || session.clientId;
  const clientId = profile.code || profile.clientCode || session.clientId;
  shell.querySelector('[data-business]').textContent = business;
  shell.querySelector('[data-client]').textContent = `Client ${String(clientId).toUpperCase()}`;
  shell.querySelector('[data-status-client]').textContent = `${business} · ${clientId}`;
  shell.querySelector('[data-fy]').textContent = `FY ${profile.financialYear || settings.financialYear || '—'}`;
  syncNetworkLabel();
  updateClock();
}

function syncNetworkLabel() {
  if (!shell) return;
  const label = shell.querySelector('[data-network-label]');
  if (isClient) label.textContent = disconnected?.dialog.open ? 'Client · Offline' : `Client · Connected to ${connection?.serverName || connection?.host || 'Main Server'}`;
  else if (isServer) label.textContent = 'Main Server · ' + (disconnected?.dialog.open || connection?.connected === false ? 'Offline' : 'Online');
  else label.textContent = desktop.ip || 'Local preview';
}

function toggleGroup(id, force) {
  const children = shell.querySelector(`#nav-${id}`);
  if (!children) return;
  const next = force ?? !expanded.has(id);
  if (next) expanded.add(id);
  else expanded.delete(id);
  children.hidden = !next;
  shell.querySelectorAll(`[data-toggle="${id}"]`).forEach(button => {
    button.setAttribute('aria-expanded', String(next));
  });
}

function syncNavigation(route) {
  const id = groupId(route);
  shell.querySelector('[data-crumb]').textContent = route.includes('.') ? label(id) : 'Workspace';
  shell.querySelector('[data-route-title]').innerHTML = `${routeIcon(route, 15)}<span>${escape(label(route))}</span>`;
  shell.querySelectorAll('[data-nav-row]').forEach(row => {
    row.classList.toggle('selected', row.dataset.navRow === id);
    row.classList.toggle('current', row.dataset.navRow === route);
  });
  shell.querySelectorAll('[data-nav]').forEach(button => {
    const isCurrent = button.dataset.nav === route;
    button.classList.toggle('current', isCurrent && route.includes('.'));
    if (isCurrent) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  shell.classList.remove('menu-open');
  shell.querySelector('[data-mobile]').setAttribute('aria-expanded', 'false');
}

function updateDraftIndicator() {
  if (!shell) return;
  const chip = shell.querySelector('[data-unsaved]');
  const pending = [...tabs.values()].filter(tab => tab.dirty);
  chip.hidden = !pending.length;
  chip.textContent = pending.some(tab => !tab.draftSaved) ? 'Unsaved changes' : 'Draft saved · not posted';
}

function updateUnsavedStatus() {
  if (!shell) return;
  updateDraftIndicator();
  const bar = shell.querySelector('.work-tabs');
  bar.hidden = tabs.size < 2;
  bar.innerHTML = [...tabs.values()].map(({route, dirty}) => `
    <span class="work-tab ${route === activeSection?.route ? 'selected' : ''}">
      <button type="button" data-open="${escape(route)}" ${route === activeSection?.route ? 'aria-current="page"' : ''}>
        ${routeIcon(route,14)}${escape(label(route))}${dirty ? ' •' : ''}
      </button>
      ${route === 'dashboard' ? '' : `<button type="button" aria-label="Close ${escape(label(route))}" data-close="${escape(route)}">×</button>`}
    </span>`).join('');
  bar.querySelector('.selected')?.scrollIntoView({block:'nearest', inline:'nearest'});
}

function createSection(route, params = {}) {
  const section = {route, params, actions: {}, node: null, dirty: false, lastFocus: null, revision:demo.revision()};
  const ui = {
    go, params, demo, toast, confirm, icon, escape, date, today, modal,
    money: formattedMoney,
    sectionHeadingIcon: `<span class="section-heading-icon">${routeIcon(route, 22)}</span>`,
    refresh: () => !section.closing && refreshSection(section),
    closeAsDraft: () => closeSection(section, 'draft'),
    setDraftSaved: saved => {
      section.draftSaved = saved;
      if (tabs.get(route) === section) updateDraftIndicator();
    },
    canRestore: () => canLeaveSection(),
    afterRestore: () => {
      tabs.clear();
      go('dashboard');
    },
    returnToLedger: () => {
      if (activeSection !== section || !tabs.has('accounting.ledger')) return false;
      tabs.delete(route);
      go('accounting.ledger');
      return true;
    },
    setActions: actions => { section.actions = actions; },
    setDirty: dirty => {
      if (section.dirty === Boolean(dirty)) return;
      section.dirty = Boolean(dirty);
      section.draftSaved = false;
      if (tabs.get(route) === section) updateUnsavedStatus();
    }
  };
  try {
    if (route === 'dashboard') section.node = renderDashboard(ui);
    else if (['coding', 'financial', 'inventory'].includes(groupId(route))) section.node = renderEntries(route, ui);
    else section.node = renderSecondary(route, ui);
    if (!(section.node instanceof HTMLElement)) throw new Error('This section could not be loaded.');
  } catch (error) {
    console.error(error);
    section.node = element('section', 'page', `<div class="page-header"><h1>${ui.sectionHeadingIcon}${escape(label(route))}</h1></div><div class="inline-error" role="alert">${escape(error.message)}</div>`);
  }
  section.node.dataset.section = route;
  section.node.addEventListener('focusin', event => { section.lastFocus = event.target; });
  return section;
}

function canLeaveSection(section = [...tabs.values()].find(tab => tab.dirty)) {
  if (!section?.dirty) return true;
  toast(`Close the ${label(section.route)} tab with × to choose what to do with your changes.`, 'info');
  return false;
}

async function go(request, params, reload = false) {
  if (!shell || !demo.session()) return;
  const route = rootDefaults[request] || request;
  if (!sectionsAllowed(route)) {
    toast('Your role does not have access to this section.', 'error');
    return;
  }
  const previous = activeSection;
  const tab = tabs.get(route);
  const changed = tab && tab.revision !== demo.revision();
  const differentParams = params && (params.fresh || params.id || JSON.stringify(params) !== JSON.stringify(tab?.params));
  if (tab?.dirty && params?.fresh && !params.id && !params.expense) {
    toast(`Your unfinished ${label(route)} is still open. Use F3 to start a new entry.`, 'info');
    return go(route);
  }
  const replace = !tab || reload || differentParams || route === 'dashboard' ||
    (changed && !tab.dirty && !tab.actions.preserveEntry && !(route === 'accounting.ledger' && tab.params.id) && !route.startsWith('reports.'));
  if (replace || previous !== tab) {
    if (replace && tab && !canLeaveSection(tab)) return;
    const group = groupId(route);
    if (previous && groupId(previous.route) !== group) {
      for (const id of expanded) if (id !== group) toggleGroup(id, false);
    }
    document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
    if (previous) previous.scroll = window.scrollY;
    activeSection = replace ? createSection(route, params ?? tab?.params) : tab;
    tabs.set(route, activeSection);
    shell.querySelector('#workspace-content').replaceChildren(activeSection.node);
    if (!replace && changed) {
      tab.node.dispatchEvent(new Event('fm:sync'));
      tab.revision = demo.revision();
    }
    window.scrollTo(0, activeSection.scroll || 0);
  }
  if (route.includes('.')) toggleGroup(groupId(route), true);
  document.title = `FM Solutions | ${label(route)}`;
  syncIdentity();
  syncNavigation(route);
  updateUnsavedStatus();
  syncNoticeDot();
  const section = activeSection;
  section.node.dispatchEvent(new Event('fm:show'));
  if (!document.querySelector('dialog[open]') && !section.node.contains(document.activeElement)) {
    const target = section.lastFocus instanceof HTMLElement && section.node.contains(section.lastFocus)
      ? section.lastFocus : section.node.querySelector('h1');
    if (target?.tagName === 'H1') target.tabIndex = -1;
    target?.focus({preventScroll: true});
  }
}

function refreshSection(section) {
  if (section && section === activeSection) return go(section.route, section.params, true);
}

function chooseTabClose(section) {
  const {saveDraft, preserveEntry} = section.actions;
  const content = element('div', 'tab-close-options', `
    <p>${saveDraft
      ? 'A draft reopens the next time you open this tab. Only posting updates your books.'
      : 'Save your changes or discard them before closing this tab.'}</p>
    ${saveDraft ? '<button type="button" class="btn btn-primary" data-choice="draft">Save draft &amp; close</button>' : ''}
    <button type="button" class="btn btn-secondary" data-choice="save">${preserveEntry ? 'Post' : 'Save'} &amp; close</button>
    <button type="button" class="btn btn-secondary" data-choice="cancel" autofocus>Keep editing</button>
    <button type="button" class="btn btn-ghost" data-choice="discard">Discard &amp; close</button>`);
  const {dialog} = modal({title: `Close ${label(section.route)}?`, content});
  return new Promise(resolve => {
    content.onclick = event => {
      const choice = event.target.closest('[data-choice]')?.dataset.choice;
      if (choice) dialog.close(choice);
    };
    dialog.addEventListener('close', () => resolve(dialog.returnValue || 'cancel'), {once:true});
  });
}

async function closeSection(section = activeSection, choice) {
  if (!section || section.route === 'dashboard' || section.closing || tabs.get(section.route) !== section) return false;
  if (section.actions.busy?.()) {
    toast('Please wait for the current save to finish.', 'info');
    return false;
  }
  section.closing = true;
  try {
    if (section.dirty) {
      choice ??= await chooseTabClose(section);
      if (choice === 'cancel' || tabs.get(section.route) !== section) return false;
      if (choice === 'save') {
        // Validation needs a mounted form, including when closing a background tab.
        if (section !== activeSection) await go(section.route);
        if (activeSection !== section) return false;
        await section.actions.save?.();
        if (section.dirty) return false;
      } else {
        // Finish date normalization before taking the snapshot. A later blur must
        // not schedule an autosave that recreates a discarded draft.
        if (section.node.contains(document.activeElement)) document.activeElement.blur();
        section.node.inert = true;
        const done = choice === 'draft' ? await section.actions.saveDraft?.()
          : !section.actions.discard || await section.actions.discard();
        if (!done) {
          toast(`Could not ${choice === 'draft' ? 'save' : 'discard'} the draft. The tab is still open.`, 'error');
          return false;
        }
        if (choice === 'draft') toast(`Draft saved. Open ${label(section.route)} to continue.`);
      }
    }
    if (tabs.get(section.route) !== section) return !tabs.has(section.route);
    tabs.delete(section.route);
    if (section === activeSection) await go([...tabs.keys()].at(-1) || 'dashboard');
    else updateUnsavedStatus();
    return true;
  } catch (error) {
    toast(error.message, 'error');
    return false;
  } finally {
    section.node.inert = false;
    section.closing = false;
  }
}

async function finishOpenTabs() {
  for (const tab of [...tabs.values()]) {
    if (tab.dirty && !await closeSection(tab)) return false;
  }
  return canLeaveSection();
}

async function signOut() {
  if (!await finishOpenTabs()) return;
  await demo.signOut();
  renderLogin();
}

function openPasswordChange() {
  const content = element('form', 'password-change-form', `
    <label class="field"><span>Current password</span><input name="currentPassword" type="password" autocomplete="off" required autofocus></label>
    <label class="field"><span>New password</span><input name="newPassword" type="password" autocomplete="new-password" minlength="${MIN_PASSWORD_LENGTH}" maxlength="${MAX_PASSWORD_LENGTH * 2}" required>
      <small>Use at least ${MIN_PASSWORD_LENGTH} characters.</small></label>
    <label class="field"><span>Confirm new password</span><input name="confirmPassword" type="password" autocomplete="new-password" maxlength="${MAX_PASSWORD_LENGTH * 2}" required></label>
    <p class="inline-error" role="alert" hidden></p>
    <div class="dialog-actions"><button type="button" class="btn btn-secondary" data-cancel>Cancel</button>
      <button type="submit" class="btn btn-primary">Save password <kbd>F6</kbd></button></div>`);
  const {dialog, close} = modal({title: 'Change password', content});
  const form = content.elements;
  const error = content.querySelector('.inline-error');
  const submit = content.querySelector('[type="submit"]');
  const cancel = content.querySelector('[data-cancel]');
  const closeButton = dialog.querySelector('.dialog-header button');
  cancel.onclick = close;
  dialog.addEventListener('cancel', event => {
    if (submit.disabled) event.preventDefault();
  });
  content.addEventListener('keydown', event => {
    if (event.key !== 'F6' && !((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's')) return;
    event.preventDefault();
    content.requestSubmit();
  });
  content.addEventListener('submit', async event => {
    event.preventDefault();
    if (submit.disabled) return;
    error.hidden = true;
    if (form.newPassword.value !== form.confirmPassword.value) {
      error.textContent = 'The new passwords do not match.';
      error.hidden = false;
      form.confirmPassword.focus();
      return;
    }
    const controls = [...form, closeButton];
    controls.forEach(control => { control.disabled = true; });
    try {
      await demo.changePassword(form.currentPassword.value, form.newPassword.value);
      close();
      toast('Password changed.');
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      controls.forEach(control => { control.disabled = false; });
    }
  });
}

function updateClock() {
  const clock = shell?.querySelector('[data-clock]');
  if (clock) {
    clock.dateTime = new Date().toISOString();
    clock.textContent = `${date(new Date())} · ${pkClock.format(new Date())}`;
  }
}

function notifications() {
  const notices = [];
  if (demo.can('accounting')) {
    const payments = demo.overdue();
    const overdue = payments.filter(row => row.status === 'overdue');
    const soon = payments.filter(row => row.status === 'due-soon');
    if (overdue.length) notices.push(['lpd', 'alert-circle', `${overdue.length} overdue invoice${overdue.length === 1 ? '' : 's'}`, `${formattedMoney(overdue.reduce((total, row) => total + row.outstanding, 0))} past due`]);
    if (soon.length) notices.push(['lpd', 'clock', `${soon.length} payment${soon.length === 1 ? '' : 's'} due soon`, 'View outstanding customer invoices']);
  }
  if (sectionsAllowed('coding.items') && demo.can('inventory')) {
    const low = demo.list('items').filter(item => item.active !== false && item.stock <= item.minimumStock);
    if (low.length) notices.push(['coding.items', 'package', `${low.length} low stock item${low.length === 1 ? '' : 's'}`, low.slice(0, 3).map(item => item.name).join(', ')]);
  }
  return notices;
}

function syncNoticeDot() {
  const dot = shell.querySelector('[data-notice-dot]');
  try {
    dot.hidden = !notifications().length;
  } catch (error) {
    dot.hidden = true;
    console.error(error);
  }
}

function closePopup(restore = false) {
  if (!activePopup) return;
  activePopup.menu.hidden = true;
  activePopup.trigger.setAttribute('aria-expanded', 'false');
  if (restore) activePopup.trigger.focus();
  activePopup = null;
}

const windowItems = [
  ['minimize', 'Minimize', 'minimize'], ['maximize', 'Maximize', 'maximize'], ['restore', 'Restore', 'panels'],
  ['fullscreen', 'Full screen', 'maximize'],
  ['close-section', 'Close section', 'x'], ['close-window', 'Close window', 'log-out']
];

function togglePopup(button) {
  if (activePopup?.trigger === button) {
    closePopup(true);
    return;
  }
  closePopup();
  const name = button.dataset.popup;
  const menu = shell.querySelector(`[data-menu="${name}"]`);
  if (name === 'notices') {
    const rows = notifications();
    menu.innerHTML = `<h3>Notifications</h3><hr class="popup-separator">${rows.map(([route, symbol, title, detail]) => `
      <button class="notice-line" type="button" data-notice-route="${route}">${icon(symbol,16)}<span><strong>${escape(title)}</strong><small>${escape(detail)}</small></span></button>`).join('') || '<p class="popup-detail">You are up to date.</p>'}`;
  } else if (name === 'window') {
    menu.innerHTML = '<h3>Window</h3>' + windowItems.map(([key, title, symbol], index) => `
      ${index === 4 ? '<hr class="popup-separator">' : ''}<button type="button" data-window-action="${key}">${icon(symbol,16)}${title}</button>`).join('');
  }
  menu.hidden = false;
  button.setAttribute('aria-expanded', 'true');
  activePopup = {menu, trigger: button};
  menu.querySelector('button')?.focus();
}

async function windowAction(action) {
  if (action === 'close-section') return closeSection();
  if (action === 'fullscreen') {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch (error) {
      toast(error.message, 'error');
    }
    return;
  }
  if (action === 'close-window') {
    if (!await finishOpenTabs()) return;
    await demo.signOut();
  }
  if (action === 'restore' && document.fullscreenElement) await document.exitFullscreen();
  if (desktop.windowToken) {
    try {
      const response = await fetch('/window', {
        method: 'POST', headers: {'X-FM-Desktop': desktop.windowToken, 'Content-Type': 'text/plain'}, body: action
      });
      if (response.ok) return;
    } catch {}
  }
  if (action === 'maximize') shell.classList.add('focus-mode');
  if (action === 'restore') {
    shell.classList.remove('focus-mode');
  }
  if (action === 'minimize') toast('Use the title bar to minimize the application.', 'info');
  if (action === 'close-window') {
    window.close();
    if (!window.closed) renderLogin();
  }
}

function openSearch() {
  if (!shell || document.querySelector('dialog[open]')) return;
  const content = element('div', 'workspace-search-dialog', `
    <label class="field"><span>Parties, items, invoices and vouchers</span><input type="search" placeholder="Type a name, code or document number" class="search-dialog-input" autofocus></label>
    <div class="global-results"></div>`);
  const box = modal({title: 'Search workspace', content});
  const input = content.querySelector('input');
  const list = content.querySelector('.global-results');
  const entries = [];
  const normalize = value => value.normalize('NFC').toLocaleLowerCase('en-PK');
  function refreshSearch() {
    entries.length = 0;
    for (const [kind, title, symbol] of [['parties', 'Party account', 'users'], ['items', 'Item', 'package']]) {
      const route = `coding.${kind}`;
      if (!sectionsAllowed(route)) continue;
      entries.push(...demo.list(kind).map(record => ({
        primary: record.name, urdu: record.urdu, detail: `${title} · ${record.code}`, symbol, route, id: record.id,
        match: normalize(`${record.name} ${record.urdu} ${record.code} ${record.barcode || ''}`)
      })));
    }
    renderResults();
  }
  let selected = -1;
  let matches = [];

  function pick(index) {
    const result = matches[index];
    if (!result) return;
    box.close();
    go(result.route, {id: result.id});
  }

  let searchNumber = 0;
  async function renderResults() {
    const request = ++searchNumber;
    const words = normalize(input.value).trim().split(/\s+/).filter(Boolean);
    matches = words.length ? entries.filter(entry => words.every(word => entry.match.includes(word))).slice(0, 16) : [];
    if (words.length && matches.length < 16 && (demo.can('financial') || demo.can('inventory'))) {
      let documents;
      try {
        documents = (await demo.browsePage({search:input.value, size:16-matches.length})).rows;
      } catch (error) {
        if (request === searchNumber) list.textContent = error.message;
        return;
      }
      if (request !== searchNumber) return;
      matches.push(...documents.map(d => ({primary:d.number,detail:typeLabel(d.kind)+' · '+date(d.date),
        symbol:'file-text',route:documentRoute(d.kind),id:d.id})));
    }
    selected = -1;
    list.innerHTML = matches.length ? matches.map((entry, index) => `
      <button type="button" class="global-result" data-index="${index}">
        <span class="feature-icon tint-blue">${icon(entry.symbol,16)}</span><span><strong>${escape(entry.primary)} ${entry.urdu ? `<bdi class="urdu" dir="rtl" lang="ur">${escape(entry.urdu)}</bdi>` : ''}</strong><small>${escape(entry.detail)}</small></span>
        ${icon('chevron-right',15)}
      </button>`).join('') : `<p class="empty" role="status">${words.length ? 'No matches in this workspace.' : 'Search in English or Urdu.'}</p>`;
  }

  input.oninput = renderResults;
  input.onkeydown = event => {
    if (!matches.length) return;
    if (event.key === 'Enter') {
      event.preventDefault();
      pick(Math.max(0, selected));
    } else if (['ArrowDown', 'ArrowUp'].includes(event.key)) {
      event.preventDefault();
      selected = (selected + (event.key === 'ArrowDown' ? 1 : selected < 0 ? 0 : -1) + matches.length) % matches.length;
      [...list.children].forEach((button, index) => button.classList.toggle('search-selected', index === selected));
      list.children[selected].scrollIntoView({block: 'nearest'});
    }
  };
  list.onclick = event => {
    const result = event.target.closest('[data-index]');
    if (result) pick(Number(result.dataset.index));
  };
  box.dialog.addEventListener('fm:sync', refreshSearch);
  refreshSearch();
}

function enterNext(event) {
  const field = event.target;
  const form = field.closest('form');
  if (!form || !field.matches('input:not([type=button]):not([type=submit]):not([type=file]), select')) return;
  const focusable = [...form.querySelectorAll('input:not([type=hidden]):not([type=button]):not([type=submit]), select, textarea')].filter(control =>
    !control.disabled && !control.readOnly && control.tabIndex >= 0 && control.getClientRects().length
  );
  if (!focusable.includes(field)) return;
  const next = focusable[focusable.indexOf(field) + 1];
  if (next) {
    event.preventDefault();
    next.focus();
    if (next.matches('input[type=text], input[type=number]')) next.select();
  } else if (form.querySelector('[type=submit]')) {
    event.preventDefault();
    form.requestSubmit();
  }
}

document.addEventListener('click', event => {
  if (activePopup && !event.target.closest('.popup-wrapper')) closePopup();
  if (shell?.classList.contains('menu-open') && !event.target.closest('.sidebar') && !event.target.closest('[data-mobile]')) {
    shell.classList.remove('menu-open');
    shell.querySelector('[data-mobile]').setAttribute('aria-expanded', 'false');
  }
});

document.addEventListener('keydown', event => {
  if (event.defaultPrevented || event.isComposing) return;
  const modifier = event.ctrlKey || event.metaKey;
  if (event.key === 'Enter' && !modifier && !event.altKey) enterNext(event);
  if (event.defaultPrevented || !shell || document.querySelector('dialog[open]')) return;
  if (event.key === 'Escape' && activePopup) {
    event.preventDefault();
    closePopup(true);
    return;
  }
  if (activePopup && ['ArrowDown', 'ArrowUp'].includes(event.key)) {
    const buttons = [...activePopup.menu.querySelectorAll('button:not(:disabled)')];
    if (!buttons.length) return;
    event.preventDefault();
    const index = buttons.indexOf(document.activeElement);
    buttons[(index + (event.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length].focus();
    return;
  }
  if (modifier && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    openSearch();
    return;
  }
  const action = modifier
    ? {s: 'save', f: 'search'}[event.key.toLowerCase()]
    : {F2: 'search', F3: 'add', F4: 'edit', F5: 'refresh', F6: 'save', F7: 'print', F8: 'remove', Escape: 'escape'}[event.key];
  if (!action) return;
  const run = activeSection?.actions[action] || {
    search: openSearch, refresh: () => refreshSection(activeSection), escape: closeSection
  }[action];
  if (!run) return;
  event.preventDefault();
  if (!event.repeat && !activeSection?.closing) run();
});

for (const name of ['pointerdown', 'keydown']) {
  document.addEventListener(name, () => {
    if (shell && !disconnected?.dialog.open && !pairing) demo.touch?.();
  }, {passive: true});
}
window.addEventListener('beforeunload', event => {
  if (![...tabs.values()].some(tab => tab.dirty)) return;
  event.preventDefault();
  event.returnValue = '';
});
window.addEventListener('resize', () => {
  if (!disconnected?.dialog.open) activeSection?.node.dispatchEvent(new Event('fm:show'));
});
setInterval(() => {
  if (!shell || disconnected?.dialog.open || pairing) return;
  if (!demo.session()) {
    renderLogin();
    toast('Session ended. Sign in to continue.', 'info');
  } else updateClock();
}, 1000);
function renderFirstOwner(claim) {
  const view = element('main','login-view',`
    <section class="login-form-side">
      ${mark()}
      <h1>Set your shop owner password</h1>
      <p>Choose an owner password to open your books and enter your business details.</p>
      <form autocomplete="off" class="login-form">
        <label class="field">Owner password<input required type="password" name="password" minlength="8" maxlength="256" autocomplete="new-password"></label>
        <label class="field">Confirm password<input required type="password" name="confirm" autocomplete="new-password"></label>
        <p class="inline-error" role="alert"></p>
        <button class="btn btn-primary" type="submit">Open FM Solutions</button>
      </form>
    </section>`);
  app.replaceChildren(view);
  const form = view.querySelector('form');
  form.onsubmit = async event => {
    event.preventDefault();
    const button = form.querySelector('button');
    button.disabled = true;
    try {
      if (form.password.value !== form.confirm.value) throw new Error('Passwords differ.');
      const session = await demo.claimOwner(claim,form.password.value);
      if (!form.isConnected) return;
      history.replaceState(null,'',location.pathname);
      renderShell('setup.profile');
      toast('Owner sign-in: '+session.username);
      resizeDesktopWindow({action:'maximize'}).catch(error => toast(error.message,'error'));
    } catch (error) { form.querySelector('[role=alert]').textContent = error.message; }
    finally { button.disabled = false; }
  };
}

let displayedAccess;
let refreshJob;
const offlineNotice = element('p', 'license-offline', '');
offlineNotice.hidden = true;
offlineNotice.setAttribute('role', 'status');
app.after(offlineNotice);

function showRestrictedAccess({state, portal_url: suggestedPortalUrl}) {
  if (displayedAccess === state) return;
  displayedAccess = state;
  clearSession();
  clearWorkspace();
  offlineNotice.hidden = true;
  const activating = !isClient && state === 'activation_required';
  const moving = !isClient && state === 'verification_required' && Boolean(suggestedPortalUrl);
  const title = isClient ? 'Waiting for the Main Server' : activating ? 'Activate FM Solutions' : state === 'disabled' ? 'Access suspended' : 'Verify your license';
  const instructions = isClient
    ? 'Ask the owner to activate or verify FM Solutions on the Main Server. This laptop will reconnect automatically.'
    : activating
    ? 'Check the portal URL or paste your provider’s login link, then enter the code. The portal receives your username and app status.'
    : state === 'disabled'
      ? 'Contact your software provider to restore access. FM Solutions checks for changes automatically.'
      : moving
        ? 'Reconnect to verify automatically. If your provider moved the portal, enter the new URL and a fresh code.'
        : 'Connect to the internet. FM Solutions will verify access automatically.';
  document.title = `FM Solutions | ${title}`;
  const view = element('main', 'login-view', `
    <section class="login-form-side license-card" aria-labelledby="license-heading">
      ${mark()}
      <h1 id="license-heading" tabindex="-1">${title}</h1>
      <p>${instructions}</p>
      ${isClient ? '<button type="button" class="link-button" data-change-server>Change server</button>' : ''}
      ${activating || moving ? `
        <form autocomplete="off" class="login-form">
          <label class="field">Developer portal URL
            <input name="portalUrl" type="url" required maxlength="2048" autocomplete="off" spellcheck="false" placeholder="https://licenses.example.com">
          </label>
          <label class="field">Activation code
            <input name="code" required maxlength="128" autocomplete="off" spellcheck="false">
          </label>
          <p class="inline-error" role="alert" hidden></p>
          <button class="btn btn-primary" type="submit">Activate</button>
        </form>` : ''}
    </section>`);
  app.replaceChildren(view);
  view.querySelector('[data-change-server]')?.addEventListener('click', changeServer);
  if (!activating && !moving) {
    view.querySelector('h1').focus();
    return;
  }
  const form = view.querySelector('form');
  const button = form.querySelector('button');
  const error = form.querySelector('[role="alert"]');
  const portalUrl = form.elements.portalUrl;
  portalUrl.value = suggestedPortalUrl || '';
  (portalUrl.value && !moving ? form.elements.code : portalUrl).focus();
  form.onsubmit = async event => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    error.hidden = true;
    try {
      await activateLicense(form.elements.code.value.trim(), portalUrl.value.trim());
      await refresh();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
    } finally {
      button.disabled = false;
    }
  };
}

window.addEventListener('fm:license-locked', event => showRestrictedAccess(event.detail));

function showWorkspaceLogin() {
  if (demo.session()) {
    renderShell();
    resizeDesktopWindow({action: 'maximize'}).catch(failure => {
      console.error(failure);
      toast(failure.message, 'error');
    });
  } else {
    const claim = new URLSearchParams(location.hash.slice(1)).get('owner-setup');
    if (claim && !isClient) renderFirstOwner(claim);
    else renderLogin();
  }
}

function changeServer() {
  startPairing(true);
}

async function startPairing(changing) {
  if (pairing) return;
  pairing = true;
  if (changing && shell && !await confirm('Pairing again signs you out and discards any unsaved work. Continue?', {
    title: 'Pair with a Main Server', confirmLabel: 'Continue', danger: true
  })) {
    pairing = false;
    return;
  }
  if (!changing) {
    document.title = 'FM Solutions | Connect this laptop';
    app.replaceChildren(element('main', 'login-view', ''));
  }
  showPairing(connection?.host || '', result => {
    clearSession();
    clearWorkspace();
    app.replaceChildren();
    displayedAccess = undefined;
    connection = result;
    pairing = false;
    refresh();
  }, changing ? () => { pairing = false; refresh(); } : null);
}

function lostConnection() {
  if ((!isServer && !isClient) || disconnected?.dialog.open || pairing) return;
  disconnected = showDisconnect(connection, refresh, isClient ? changeServer : null, updateServerAddress);
  syncNetworkLabel();
}
window.addEventListener('fm:disconnected', lostConnection);

async function updateServerAddress(host) {
  // Wait for the current retry before changing the peer. A verified address
  // change retains the session, pending request keys and any open forms.
  updatingAddress = true;
  try {
    await refreshJob;
    if (!disconnected?.dialog.open || !connection?.paired) return;
    connection = await network.updateServerAddress(host);
  } catch (error) {
    if (error.status !== 409) throw error;
    connection = {paired: false, connected: false};
    disconnected.markUnpaired();
    return;
  } finally {
    updatingAddress = false;
  }
  await refresh();
}

function refreshSharedData() {
  if (!activeSection || !demo.session()) return;
  const section = activeSection;
  syncIdentity();
  syncNoticeDot();
  document.querySelectorAll('dialog[open]').forEach(dialog => dialog.dispatchEvent(new Event('fm:sync')));
  if (section.route === 'dashboard') {
    // Update totals and recent transactions without closing a search or password dialog.
    const period = section.node.querySelector('.chart-period')?.value;
    activeSection = createSection('dashboard');
    tabs.set('dashboard', activeSection);
    section.node.replaceWith(activeSection.node);
    const select = activeSection.node.querySelector('.chart-period');
    if (select && period) {
      select.value = period;
      select.dispatchEvent(new Event('change'));
    }
  } else {
    section.node.dispatchEvent(new Event('fm:sync'));
  }
  activeSection.node.dispatchEvent(new Event('fm:show'));
}

async function refreshDesktop() {
  if ((isServer || isClient) && (!connection?.paired || disconnected?.dialog.open)) {
    const status = await network.status();
    if (pairing) return;
    connection = status;
    if (isClient && !connection.paired && !displayedAccess) {
      disconnected?.dialog.close();
      startPairing(false);
      return;
    }
    if (!connection.connected) {
      if (isClient && !connection.paired && disconnected?.dialog.open) disconnected.markUnpaired();
      else lostConnection();
      return;
    }
    syncNetworkLabel();
  }
  const access = await licenseStatus();
  if (pairing) return;
  if (access.state !== 'enabled') {
    disconnected?.dialog.close();
    showRestrictedAccess(access);
    return;
  }
  const message = access.offline && access.expires_at
    ? `Offline access ends ${new Date(access.expires_at * 1000).toLocaleString()}.` : '';
  if (offlineNotice.textContent !== message) offlineNotice.textContent = message;
  offlineNotice.hidden = !message;
  if (displayedAccess !== 'enabled') {
    await refreshSession();
    if (pairing) return;
    displayedAccess = 'enabled';
    showWorkspaceLogin();
  } else if (shell) {
    const changed = await refreshSession(true);
    if (pairing) return;
    const reconnected = disconnected?.dialog.open;
    disconnected?.dialog.close();
    syncNetworkLabel();
    const newDay = activeSection?.route === 'dashboard' && activeSection.node.dataset.calendarDay &&
      activeSection.node.dataset.calendarDay !== today();
    if (newDay || ((changed || reconnected) && (isClient || isServer))) refreshSharedData();
  } else disconnected?.dialog.close();
}

function refresh() {
  if (refreshJob || pairing || updatingAddress) return refreshJob;
  if (isClient && disconnected?.dialog.open && connection?.paired === false) return;
  refreshJob = refreshDesktop().catch(error => {
    if ((isServer || isClient) && error.status === 502) return lostConnection();
    if (!displayedAccess) app.textContent = 'Could not open FM Solutions. ' + error.message;
    else if (error.status !== 423) console.error(error.message);
  }).finally(() => { refreshJob = undefined; });
  return refreshJob;
}
refresh();
setInterval(refresh, isClient || isServer ? 2500 : 5000);
