import {Page, StalePage} from './browser.js';

const SERVICE = 'http://127.0.0.1:8140';
const FLIGHTS = 'https://www.google.com/travel/flights?hl=en&gl=us&curr=USD';
const MAX_DECISIONS = 150;
const MAX_MS = 180_000;
const SETTLE_MS = 500;  // between looks at a finished search while Google updates it
const RELOAD_PAUSE_MS = 5000;  // multiplied by the number of reloads so far

let run = null;
let warm = null;     // the window opened while the request is still being read
let lastTab = null;  // a new search reuses the window of the last one
let view = {status: 'idle', steps: []};
const panels = new Set();

const publish = change => {
  view = {...view, ...change};
  for (const port of panels) port.postMessage(view);
};

chrome.sidePanel?.setPanelBehavior({openPanelOnActionClick: true}).catch(() => {});

chrome.runtime.onConnect.addListener(port => {
  if (port.name !== 'panel' || port.sender?.id !== chrome.runtime.id) return;
  panels.add(port);
  port.postMessage(view);
  port.onDisconnect.addListener(() => panels.delete(port));
  port.onMessage.addListener(message => {
    if (message.type === 'open' && !run && !warm) open();
    if (message.type === 'start' && !run) search(message.task);
    if (message.type === 'wait' && !run) release();
    if (message.type === 'stop') run?.stop('Stopped.');
    if (message.type === 'show') showSearch();
  });
});

chrome.debugger.onDetach.addListener((source, reason) => {
  if (!run && source.tabId === lastTab) warm = null;
  if (run?.page?.tabId !== source.tabId) return;
  run.stop(reason === 'target_closed' ? 'The search window was closed.' : 'Stopped from the Chrome bar.');
});

// Opening the site takes a moment, so it starts as soon as the person has asked.
function open() {
  const opening = warm = Page.open(FLIGHTS, lastTab).then(page => { lastTab = page.tabId; return page; });
  opening.catch(() => { if (warm === opening) warm = null; });
  return opening;
}

async function release() {
  const opening = warm;
  warm = null;
  await opening?.then(page => page.release(), () => {});
}

async function ask(body, signal) {
  let response;
  try {
    response = await fetch(`${SERVICE}/step`, {method: 'POST', signal,
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  } catch (error) {
    if (signal.aborted) throw error;
    throw new Error('Cannot reach the model. Is the connection to the server open?');
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'The model service failed.');
  return result;
}

// Independent of the model: this build searches and never opens, selects or buys anything.
export function forbidden(action) {
  return action.role === 'link' || /select flight|sign in|\bbook\b|\bbuy\b|checkout|\bpay\b/i.test(action.label);
}

const pause = (ms, signal) => new Promise(resolve => {
  const timer = setTimeout(resolve, ms);
  signal.addEventListener('abort', () => { clearTimeout(timer); resolve(); }, {once: true});
});

async function showSearch() {
  const tab = view.tabId && await chrome.tabs.get(view.tabId).catch(() => null);
  if (!tab) return publish({message: 'The search window is closed. Search again to reopen it.'});
  await chrome.windows.update(tab.windowId, {focused: true, state: 'normal'});
}

const describe = (action, text) => action.kind === 'fill' ? `Type “${text}” in ${action.label.trim()}` :
  action.kind === 'wait' ? 'Wait for the page' : action.kind === 'scroll' ? action.label : `Click ${action.label.trim()}`;

const content = page => JSON.stringify([page.url, page.text, page.actions, page.scroll]);

async function search(task) {
  const abort = new AbortController(), {signal} = abort;
  const current = run = {page: null, reason: null, stop(reason) { this.reason ??= reason; abort.abort(); }};
  const timer = setTimeout(() => current.stop('This search took too long.'), MAX_MS);
  const started = Date.now(), history = [];
  const step = text => publish({steps: [...view.steps, text]});
  let outcome;
  publish({status: 'running', task, steps: [], corrected: 0, located: false, message: 'Opening Google Flights', flights: [], checks: {}, reason: null, tabId: null});
  try {
    const opening = warm ?? open();
    warm = null;
    current.page = await opening;
    publish({tabId: current.page.tabId});
    current.page.constraints = task.constraints || {};
    let page = await current.page.observe();
    if (!task.origin) {  // Google fills in the person's own city when it knows it
      const origin = page.actions.find(action => action.label.trim().startsWith('Where from?'))?.value?.trim();
      if (origin) publish({task: task = {...task, origin}, located: true});
      else outcome = {status: 'stopped', reason: 'no_origin', message: 'Google did not say which city you are in.'};
    }
    publish({message: 'Filling in your trip'});
    for (let i = 0; i < MAX_DECISIONS && !outcome; i++) {
      if (signal.aborted) break;
      const reply = await ask({task, page: {url: page.url, title: page.title, text: page.text, actions: page.actions},
        history}, signal);
      if (reply.type === 'done') { outcome = {status: 'done', message: 'Flights found', ...reply}; break; }
      if (reply.type === 'stop') { outcome = {status: 'stopped', message: reply.message, reason: reply.reason};
        if (Object.keys(reply.checks || {}).length) outcome.checks = reply.checks; break; }
      if (Object.keys(reply.checks || {}).length) publish({checks: reply.checks});
      if (reply.corrected) publish({corrected: view.corrected + reply.corrected});
      if (reply.settle) publish({message: 'Waiting for Google to update the flights'});
      const action = page.actions.find(item => item.id === reply.id);
      if (!action || forbidden(action)) {
        outcome = {status: 'stopped', reason: 'forbidden', message: 'Stopped: the next step was outside a flight search.'};
        break;
      }
      if (signal.aborted) break;
      const before = content(page);
      try {
        await current.page.act(action, page, reply.text);
      } catch (error) {
        if (!(error instanceof StalePage)) throw error;
        page = await current.page.observe();  // nothing was clicked; look again and decide again
        continue;
      }
      // Record the action before looking at its result, so it can never be repeated by mistake.
      history.push({action: action.label, kind: action.kind, text: reply.text, page_changed: null});
      if (action.kind !== 'wait') step(describe(action, reply.text));
      if (reply.settle) await pause(SETTLE_MS, signal);
      if (action.label.trim().toLowerCase() === 'reload') {
        const reloads = history.filter(item => item.action.trim().toLowerCase() === 'reload').length;
        publish({message: 'Google did not load results. Waiting before looking again'});
        await pause(RELOAD_PAUSE_MS * reloads, signal);
        publish({message: 'Loading flights'});
      }
      page = await current.page.observe();
      history.at(-1).page_changed = content(page) !== before;
    }
    outcome ??= {status: 'stopped', message: current.reason || 'This search took too many steps.'};
  } catch (error) {
    outcome = current.reason ? {status: 'stopped', message: current.reason} : {status: 'error', message: error.message};
  } finally {
    clearTimeout(timer);
    await current.page?.release();
    run = null;
    publish({...outcome, seconds: (Date.now() - started) / 1000});
  }
}
