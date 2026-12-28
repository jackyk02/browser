// Runs observed actions in one tab. A port of the loop in jev_ultrafast/browser.py;
// the scripts in generated/ are copied from it unchanged.

const DATE = /\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s*(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}\b/i;
const MONTH = /\b(January|February|March|April|May|June|July|August|September|October|November|December)(?:\s+\d{4})?\b/gi;
const DAY = /^[^\S\n]*(?:[1-9]|[12]\d|3[01])[^\S\n]*$/gm;
const NAVIGATION = new Set(['next', 'next month', 'previous', 'previous month', 'done']);
const LAST = -1;

export class StalePage extends Error {}

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const plain = label => String(label || '').trim().toLowerCase().replace(/[. ]+$/, '');
export const dateKey = label => (String(label || '').match(DATE) || [])[0]?.toLowerCase() || null;

export function isCalendar(value) {
  const text = String(value || ''), lower = text.toLowerCase();
  const months = new Set([...text.matchAll(MONTH)].map(match => match[1].toLowerCase()));
  return lower.includes('underlined prices indicate cheapest') ||
    (months.size >= 2 && (lower.includes('done') || (text.match(DAY) || []).length >= 14));
}

const isCalendarNavigation = (action, guard) => NAVIGATION.has(plain(action.label)) && isCalendar(guard?.at(LAST));

// Prices around a date change by themselves; its identity, label and state must not.
export function calendarGuardMatches(action, expected, current) {
  if (!Array.isArray(expected) || !Array.isArray(current) || expected.length !== current.length) return false;
  const date = dateKey(action.label);
  if (date) {
    if (dateKey(expected[2]) !== date || dateKey(current[2]) !== date) return false;
  } else if (!isCalendarNavigation(action, expected) || !isCalendar(current.at(LAST))) return false;
  return same(expected.slice(0, LAST), current.slice(0, LAST));
}

// The same calendar control after the page re-rendered it: only its node differs.
export function calendarReplacementMatches(action, expected, current) {
  if (!Array.isArray(expected) || !Array.isArray(current) || expected.length !== current.length) return false;
  const date = dateKey(action.label);
  const matches = date ? dateKey(current[2]) === date :
    isCalendarNavigation(action, expected) && plain(current[2]) === plain(action.label) && isCalendar(current.at(LAST));
  return matches && current[1] === expected[1] && same(expected.slice(3, LAST), current.slice(3, LAST));
}

export function settleContext(action, page) {
  const context = {action};
  if (action.kind !== 'click' || !Number.isInteger(action.node)) return context;
  if (action.role === 'option') return {...context, option: {label: String(action.label || '').trim()}};
  if (!isCalendar(page.guards?.[action.node]?.at(LAST))) return context;
  const label = plain(action.label), date = dateKey(action.label);
  const kind = date ? 'select_date' :
    ['next', 'next month', 'previous', 'previous month'].includes(label) ? 'navigate' :
    label.startsWith('done') ? 'confirm' : null;
  if (!kind) return context;
  const before = [...new Set(page.actions.map(item => dateKey(item.label)).filter(Boolean))].sort();
  return {...context, calendar: {kind, date, before_dates: before}};
}

export const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const load = async name => (await fetch(chrome.runtime.getURL(`generated/${name}`))).text();
const scripts = Promise.all(['snapshot.js', 'settle.js', 'target.js'].map(load));
const filterScripts = Promise.all(['filter-observe.js', 'filter-clear-airlines.js', 'filter-airline.js', 'filter-act.js'].map(load));

export class Page {
  static site = 'Google Flights';

  constructor(tabId) {
    this.tabId = tabId;
    this.settle = null;
    this.constraints = {};
  }

  static async open(url, lastTab, offset = 0) {
    // A separate window, so the person's own tabs are never controlled.
    const tab = lastTab && await chrome.tabs.get(lastTab).catch(() => null);
    const made = tab ? null : await chrome.windows.create({url: 'about:blank', width: 1140, height: 900});
    // Two searches side by side: keep the second window from covering the first, where the screen allows it.
    if (made && offset) await chrome.windows.update(made.id, {left: (made.left || 0) + offset, top: (made.top || 0) + offset}).catch(() => {});
    const page = new this(tab ? tab.id : made.tabs[0].id);
    await chrome.debugger.attach({tabId: page.tabId}, '1.3');
    try {
      // The page size the model was trained and tested at.
      await page.send('Emulation.setDeviceMetricsOverride',
        {width: 1120, height: 780, deviceScaleFactor: 1, mobile: false});
      await page.send('Emulation.setFocusEmulationEnabled', {enabled: true});
      await page.navigate(url);
      return page;
    } catch (error) {
      await page.release();
      throw error;
    }
  }

  async navigate(url) {
    await this.evaluate('window.__leaving = true').catch(() => {});
    const result = await this.send('Page.navigate', {url});
    if (result.errorText) throw new Error(`${this.constructor.site} could not be opened. Check your connection.`);
    for (let i = 0; i < 300; i++) {
      if (await this.evaluate('location.href !== "about:blank" && !window.__leaving && document.readyState').catch(() => null) === 'complete') break;
      await sleep(50);
    }
  }

  async prepare(task) {
    this.constraints = task.constraints || {};
    return this.observe();
  }

  async snapshot() { return (await scripts)[0]; }

  async press({x, y}) {
    for (const type of ['mousePressed', 'mouseReleased'])
      await this.send('Input.dispatchMouseEvent', {type, x, y, button: 'left', clickCount: 1});
  }

  async selectAll() {
    const key = {key: 'a', code: 'KeyA', modifiers: 2};
    await this.send('Input.dispatchKeyEvent', {type: 'keyDown', ...key, commands: ['selectAll']});
    await this.send('Input.dispatchKeyEvent', {type: 'keyUp', ...key});
  }

  send(method, params = {}) {
    return chrome.debugger.sendCommand({tabId: this.tabId}, method, params);
  }

  async evaluate(expression, awaitPromise = false) {
    const response = await this.send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise});
    if (response.exceptionDetails) throw new StalePage('The page changed while it was being read');
    return response.result?.value;
  }

  async observe() {
    const [, settle] = await scripts, snapshot = await this.snapshot();
    if (this.settle) {
      const context = this.settle;
      this.settle = null;
      await this.evaluate(`${settle}(${JSON.stringify(context)})`, true).catch(() => {});  // navigation can interrupt it
    }
    for (let i = 0; i < 100; i++) {
      const page = await this.evaluate(snapshot).catch(() => null);
      if (page) return this.addFilters(page);
      await sleep(50);
    }
    throw new Error('The page did not finish loading.');
  }

  // Radios, sliders and airline checkboxes that the plain page reader cannot operate.
  async addFilters(page) {
    const {max_price_usd: price, departure_before_hour: hour} = this.constraints;
    if (!Object.values(this.constraints).some(Boolean)) return page;
    const [read] = await filterScripts;
    const found = await this.evaluate(`${read}(${JSON.stringify(price ?? null)},${JSON.stringify(hour ?? null)})`).catch(() => null) || [];
    const end = page.actions.findIndex(action => ['scroll', 'wait'].includes(action.kind));
    page.actions.splice(end < 0 ? page.actions.length : end, 0, ...found);
    if (!found.length) return page;
    const guards = await this.evaluate(`(() => { const c=window.__jevFast; return ${JSON.stringify([...new Set(found.map(action => action.node))])}
      .map(node => [node, c.guard(c.nodes.get(node))]); })()`).catch(() => []);
    for (const [node, guard] of guards || []) page.guards[node] = guard;
    return page;
  }

  async setFilter(action) {
    const [, clearAirlines, chooseAirline, choose] = await filterScripts;
    if (action.constraint_airline) {
      if (!await this.evaluate(clearAirlines)) throw new StalePage('The airline list is not available');
      const checked = `Boolean(window.__jevFast?.nodes.get(${action.node})?.checked)`;
      for (let i = 0; await this.evaluate(checked); i++) {
        if (i === 20) throw new StalePage('The airline list did not clear');
        await sleep(50);
      }
    }
    if (!await this.evaluate(`${action.constraint_airline ? chooseAirline : choose}(${JSON.stringify(action)})`))
      throw new StalePage('The filter was not applied');
    await sleep(400);  // let Google store the filter before the dialog can be closed
  }

  async fresh(page, action) {
    if (!['click', 'select'].includes(action.kind)) {
      return same(await this.evaluate(`(() => { const state=${await this.snapshot()}; return state?.marker ?? null; })()`), page.marker);
    }
    if (!Number.isInteger(action.node)) return false;
    const expected = page.guards[action.node];
    const current = await this.evaluate(
      `(() => { const c=window.__jevFast; return c ? [c.pageKey(),c.guard(c.nodes.get(${action.node}))] : null; })()`);
    if (same(current, [page.page_key, expected]) || calendarGuardMatches(action, expected, current?.[1])) return true;
    if (!dateKey(action.label) && !isCalendarNavigation(action, expected)) return false;
    const candidates = await this.evaluate(`(() => {
      const c=window.__jevFast; if (!c) return [];
      return [...document.querySelectorAll('button,[role="button"],[role="gridcell"],[role="checkbox"]')].map(e => {
        const guard=c.guard(e); if (!guard) return null;
        if (!c.ids.has(e)) c.ids.set(e,c.next++);
        const id=c.ids.get(e); c.nodes.set(id,e); return [id,guard];
      }).filter(Boolean); })()`) || [];
    const matches = candidates.filter(item => calendarReplacementMatches(action, expected, item[1]));
    if (matches.length !== 1) return false;
    action.node = matches[0][0];
    return true;
  }

  async act(action, page, text) {
    if (!await this.fresh(page, action)) throw new StalePage('The page changed since this decision');
    if (action.kind === 'wait') return sleep(100);
    if (Object.keys(action).some(key => key.startsWith('constraint_'))) return this.setFilter(action);
    const context = settleContext(action, page);
    if (action.kind === 'scroll') {
      await this.send('Input.dispatchMouseEvent', {type: 'mouseWheel', x: 550, y: 650, deltaX: 0, deltaY: action.delta});
    } else {
      const [, , locate] = await scripts;
      const target = await this.evaluate(`${locate}(${JSON.stringify(action)})`);
      if (!target || target.calendarDebug) throw new StalePage('The control moved or is covered');
      if (action.kind !== 'select') await this.press(target);
      if (action.kind === 'fill') {
        await this.selectAll();
        await this.send('Input.insertText', {text});
      }
    }
    this.settle = context;
  }

  async release() {
    await this.send('Emulation.clearDeviceMetricsOverride').catch(() => {});
    await chrome.debugger.detach({tabId: this.tabId}).catch(() => {});
  }
}
