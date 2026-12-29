// Desktop service facade. Server transactions own all durable state.
import { today } from './ui.js';
export { calculateDocumentTotals } from './demo-accounting.js';
export { MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH } from './credentials.js';

let state;
let lastTouch = 0;
let sessionGeneration = 0;
const cache = new Map();
const pending = new Map();
const headers = {'Content-Type': 'application/json', 'X-FM-Request': 'desktop'};

export function clearSession() {
  state = undefined;
  lastTouch = 0;
  sessionGeneration++;
  cache.clear();
  pending.clear();
}

function requestError(status, reply) {
  if (status === 401 && state?.session) {
    state.session = null;
    sessionGeneration++;
    cache.clear();
  }
  if (status === 423 && reply.license) {
    window.dispatchEvent(new CustomEvent('fm:license-locked', {detail: reply.license}));
  }
  if (status === 502) window.dispatchEvent(new Event('fm:disconnected'));
  const error = new Error(reply.error || 'Database request failed.');
  error.status = status;
  return error;
}

async function send(payload) {
  const generation = sessionGeneration;
  const response = await fetch('/api', {method: 'POST', headers, body: JSON.stringify(payload), cache: 'no-store'});
  const reply = await response.json();
  if (generation !== sessionGeneration) throw new Error('This request ended when access changed.');
  if (!response.ok) throw requestError(response.status, reply);
  return reply;
}

export async function licenseStatus() {
  return (await send({op: 'licenseStatus'})).value;
}

export async function activateLicense(code, portalUrl) {
  return (await send({op: 'activateLicense', code, portalUrl})).value;
}

export const network = {
  async status() { return (await send({op: 'networkStatus'})).value; },
  async discover() { return (await send({op: 'discoverServers'})).value; },
  async updateServerAddress(host) { return (await send({op: 'updateServerAddress', host})).value; },
  async pair(host, code) { return (await send({op: 'pairServer', host, code})).value; },
  async pairingInfo() { return (await send({op: 'pairingInfo'})).value; },
};

function install(next) {
  const sessionChanged = state?.session?.id !== next.session?.id;
  if (sessionChanged) sessionGeneration++;
  if (sessionChanged || state?.revision !== next.revision) cache.clear();
  state = next;
  return state.session;
}

export async function refreshSession(poll = false) {
  const before = state;
  if (poll && before) {
    const {value} = await send({op:'status'});
    if (state !== before || (value.sessionId === before.session?.id && value.revision === before.revision)) return;
  }
  const reply = await send({op:'bootstrap'});
  if (before !== state) return;
  install(reply.value);
  return before?.revision !== state.revision;
}

// Cache repeated lookups in memory for one database revision.
function read(op, args, cached = true) {
  const key = JSON.stringify([op, args, op === 'dashboard' || op === 'overdue' ? today() : null]);
  if (cached && cache.has(key)) return cache.get(key);
  const request = new XMLHttpRequest();
  request.open('POST', '/api', false);
  for (const [name,value] of Object.entries(headers)) request.setRequestHeader(name,value);
  request.send(JSON.stringify({op,args}));
  const reply = JSON.parse(request.responseText);
  if (request.status !== 200) throw requestError(request.status, reply);
  if (cached && reply.revision === state.revision) cache.set(key,reply.value);
  return reply.value;
}

function readReport(...args) {
  const key = JSON.stringify(['reportData', args]);
  if (cache.has(key)) return cache.get(key);
  const revision = state.revision;
  const discard = () => { if (cache.get(key) === request) cache.delete(key); };
  const request = send({op: 'reportData', args}).then(reply => {
    if (reply.revision !== revision) discard();
    return reply.value;
  }, error => {
    discard();
    throw error;
  });
  cache.set(key, request);
  return request;
}

async function write(op,args,revision = state.revision) {
  const signature = JSON.stringify([state.session.id, op, args]);
  let item = pending.get(signature);
  if (!item) {
    item = {key:crypto.randomUUID(), revision};
    pending.set(signature,item);
  }
  if (item.work) return item.work;
  item.work = (async () => {
    try {
      const reply = await send({op,args,revision:item.revision,key:item.key});
      cache.clear();
      state = {...state, revision:reply.revision};
      if (op === 'saveProfile') state.profile = reply.value;
      if (op === 'saveSettings') state.settings = reply.value;
      if (op === 'restore') await refreshSession();
      pending.delete(signature);
      return reply.value;
    } catch (error) {
      item.work = null;
      if (error.status && error.status < 500) pending.delete(signature);
      throw error;
    }
  })();
  return item.work;
}

export const demo = {
  clients: () => state.clients,
  session: () => state?.session,
  remembered: () => state.remembered,
  profile: () => state.profile,
  settings: () => state.settings,
  revision: () => state.revision,
  finance: () => state.finance,
  draftEnabled: () => state.drafts,
  entryDraft: kind => read('entryDraft', [kind], false),
  saveDraft: async (...args) => (await send({op:'saveDraft', args})).value,
  entryParty: async (...args) => (await send({op:'entryParty', args})).value,
  itemRates: async (...args) => (await send({op:'itemRates', args})).value,
  registerTotals: async (...args) => (await send({op:'registerTotals', args})).value,
  can: (section, action = 'view', page) => Boolean(state.grants[section]?.includes(action) &&
    (!page || (state.pages?.[section]?.includes(page) ?? true))),
  canReport: id => state.reports.includes(id),
  canViewSalesmanPayments: () => state.salesmanAccess,
  async claimOwner(claim,password) { return install((await send({op:'claimOwner',claim,args:[password]})).value); },
  async signIn(...args) { return install((await send({op:'signIn',args})).value); },
  async signOut() { pending.clear(); install((await send({op:'signOut'})).value); },
  async lockSetup() { await send({op:'lockSetup'}); cache.clear(); },
  async verifyPassword(password) { return (await send({op:'verifyPassword',args:[password]})).value; },
  async previewOpening(draft) { return (await send({op:'previewOpening',args:[draft]})).value; },
  async touch() {
    if (Date.now()-lastTouch < 5000) return;
    lastTouch = Date.now();
    try { await send({op:'touch'}); } catch (error) { console.error(error.message); }
  },
  browse: filters => read('browse',[filters],false),
  async browsePage(filters) { return (await send({op:'browse',args:[filters]})).value; },
  reportData: readReport,
};
for (const op of ['list','lookup','dashboard','stockFor','nextCode','nextNumber','paymentPayees','salesmanPayments',
  'cashStatement','ledger','profit','trialBalance','overdue','snapshot','users','audit','loginHistory']) {
  demo[op] = (...args) => read(op,args,!['snapshot','audit','loginHistory'].includes(op));
}
demo.backupInfo = () => read('backupInfo', [], false);
for (const op of ['saveMaster','removeMaster','saveDocument','cancelDocument','restore','saveSettings','saveProfile','saveUser','changePassword']) {
  demo[op] = (...args) => write(op,args);
}
