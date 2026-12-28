import {Page, StalePage} from './browser.js';
import {HotelPage} from './hotels.js';

const SERVICE = 'http://127.0.0.1:8140';
const SITES = {
  flights: {Page, url: 'https://www.google.com/travel/flights?hl=en&gl=us&curr=USD', items: 'flights', offset: 0, filling: 'Filling in your trip'},
  hotels: {Page: HotelPage, url: 'https://www.google.com/travel/hotels?hl=en&gl=us&curr=USD', items: 'places', offset: 48, filling: 'Filling in your stay'},
};
const MAX_DECISIONS = 150;
const MAX_MS = 180_000;
const SETTLE_MS = 500;  // between looks at a finished search while Google updates it
const RELOAD_PAUSE_MS = 5000;  // multiplied by the number of reloads so far

// Each kind of search has its own window, so a flight and a hotel search can run at the same time.
const blank = () => ({
  run: null,
  warm: null,     // the window opened while the request is still being read
  lastTab: null,  // a new search reuses the window of the last one
  view: {status: 'idle', steps: []},
});
const searches = {flights: blank(), hotels: blank()};
const panels = new Set();
const views = () => ({flights: searches.flights.view, hotels: searches.hotels.view});

const publish = (kind, change) => {
  searches[kind].view = {...searches[kind].view, ...change};
  for (const port of panels) port.postMessage(views());
};

chrome.sidePanel?.setPanelBehavior({openPanelOnActionClick: true}).catch(() => {});

chrome.runtime.onConnect.addListener(port => {
  if (port.name !== 'panel' || port.sender?.id !== chrome.runtime.id) return;
  panels.add(port);
  port.postMessage(views());
  port.onDisconnect.addListener(() => panels.delete(port));
  port.onMessage.addListener(message => {
    if (message.type === 'reset') {
      for (const kind in searches) if (!searches[kind].run) publish(kind, {status: 'idle', task: null, steps: []});
      return;
    }
    const kind = message.kind in searches ? message.kind : null;
    if (!kind) return;
    const {run, warm} = searches[kind];
    if (message.type === 'open' && !run && !warm) open(kind);
    if (message.type === 'start' && !run) search(kind, message.task);
    if (message.type === 'wait' && !run) release(kind);
    if (message.type === 'stop') run?.stop('Stopped.');
    if (message.type === 'show') showSearch(kind);
  });
});

chrome.debugger.onDetach.addListener((source, reason) => {
  for (const item of Object.values(searches)) {
    if (!item.run && source.tabId === item.lastTab) item.warm = null;
    if (item.run?.page?.tabId === source.tabId)
      item.run.stop(reason === 'target_closed' ? 'The search window was closed.' : 'Stopped from the Chrome bar.');
  }
});

// Opening the site takes a moment, so it starts as soon as the kind of search is known.
function open(kind) {
  const item = searches[kind], {Page: Site, url, offset} = SITES[kind];
  const opening = item.warm = Site.open(url, item.lastTab, offset).then(page => { item.lastTab = page.tabId; return page; });
  opening.catch(() => { if (item.warm === opening) item.warm = null; });
  return opening;
}

async function release(kind) {
  const opening = searches[kind].warm;
  searches[kind].warm = null;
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
const STAY = /^(open )?(search for places|check-(in|out)\b)|^number of travelers\b|^(add|remove) (adult|traveler)\b|^done\b|^(next|previous)$|^close dialog$|^all filters\b|\b(amenities|guest rating)\b|day, [a-z]+ \d{1,2}, \d{4}/i;
export function forbidden(action, kind) {
  if (kind === 'hotels' && !['option', 'checkbox', 'radio'].includes(action.role) && ['click', 'fill'].includes(action.kind) &&
    !STAY.test(action.label.trim())) return true;
  return action.role === 'link' || /select flight|sign in|\bbook\b|\bbuy\b|checkout|\bpay\b/i.test(action.label);
}

const pause = (ms, signal) => new Promise(resolve => {
  const timer = setTimeout(resolve, ms);
  signal.addEventListener('abort', () => { clearTimeout(timer); resolve(); }, {once: true});
});

async function showSearch(kind) {
  const {tabId} = searches[kind].view, tab = tabId && await chrome.tabs.get(tabId).catch(() => null);
  if (!tab) return publish(kind, {message: 'The search window is closed. Search again to reopen it.'});
  await chrome.windows.update(tab.windowId, {focused: true, state: 'normal'});
}

const describe = (action, text) => action.kind === 'fill' ? `Type “${text}” in ${action.label.trim()}` :
  action.kind === 'wait' ? 'Wait for the page' : ['scroll', 'lodging_filter_scroll'].includes(action.kind) ? action.label : `Click ${action.label.trim()}`;

const content = page => JSON.stringify([page.url, page.text, page.actions, page.scroll]);

async function search(kind, task) {
  const abort = new AbortController(), {signal} = abort;
  const item = searches[kind], site = SITES[kind];
  const current = item.run = {page: null, reason: null, stop(reason) { this.reason ??= reason; abort.abort(); }};
  const timer = setTimeout(() => current.stop('This search took too long.'), MAX_MS);
  const started = Date.now(), history = [];
  const step = text => publish(kind, {steps: [...item.view.steps, text]});
  let outcome;
  publish(kind, {status: 'running', task, steps: [], corrected: 0, located: false, message: `Opening ${site.Page.site}`, flights: [], hotels: [], checks: {}, reason: null, tabId: null});
  try {
    const opening = item.warm ?? open(kind);
    item.warm = null;
    current.page = await opening;
    publish(kind, {tabId: current.page.tabId});
    let page = await current.page.prepare(task);
    if (kind === 'flights' && !task.origin) {  // Google fills in the person's own city when it knows it
      const origin = page.actions.find(action => action.label.trim().startsWith('Where from?'))?.value?.trim();
      if (origin) publish(kind, {task: task = {...task, origin}, located: true});
      else outcome = {status: 'stopped', reason: 'no_origin', message: 'Google did not say which city you are in.'};
    }
    publish(kind, {message: site.filling});
    for (let i = 0; i < MAX_DECISIONS && !outcome; i++) {
      if (signal.aborted) break;
      const reply = await ask({task, page: {url: page.url, title: page.title, text: page.text, actions: page.actions,
        selected_surface: page.selected_surface}, history}, signal);
      if (reply.type === 'done') {
        outcome = {status: 'done', message: kind === 'hotels' ? 'Places found' : 'Flights found', ...reply};
        if (kind === 'hotels') outcome.hotels = await current.page.listings();
        break;
      }
      if (reply.type === 'stop') { outcome = {status: 'stopped', message: reply.message, reason: reply.reason};
        if (Object.keys(reply.checks || {}).length) outcome.checks = reply.checks; break; }
      if (Object.keys(reply.checks || {}).length) publish(kind, {checks: reply.checks});
      if (reply.corrected) publish(kind, {corrected: item.view.corrected + reply.corrected});
      if (reply.type === 'restore') {
        history.push({action: 'Return to Vacation rentals', kind: 'restore', text: null, page_changed: true});
        step('Return to Vacation rentals');
        page = await current.page.restoreRentals();
        continue;
      }
      if (reply.settle) publish(kind, {message: `Waiting for Google to update the ${site.items}`});
      if (reply.class_not_offered) publish(kind, {task: task = {...task, class_not_offered: true}});
      const action = page.actions.find(item => item.id === reply.id);
      if (!action || forbidden(action, kind)) {
        outcome = {status: 'stopped', reason: 'forbidden', message: 'Stopped: the next step was outside this search.'};
        break;
      }
      if (signal.aborted) break;
      const before = content(page);
      try {
        await current.page.act(action, page, reply.text, {retry: reply.retry});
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
        publish(kind, {message: 'Google did not load results. Waiting before looking again'});
        await pause(RELOAD_PAUSE_MS * reloads, signal);
        publish(kind, {message: 'Loading flights'});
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
    item.run = null;
    publish(kind, {...outcome, seconds: (Date.now() - started) / 1000});
  }
}
