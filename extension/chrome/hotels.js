// Google Hotels needs more care than Flights: its calendar and filter sheet redraw themselves
// between reading and clicking. This ports lodging_fresh and lodging_act from
// experiments/google_lodging/runner.py and runs the same page scripts, from generated/hotels.json.
import {Page, StalePage, dateKey, sleep} from './browser.js';

const scripts = fetch(chrome.runtime.getURL('generated/hotels.json')).then(response => response.json());
const fold = value => String(value || '').replace(/\s+/g, ' ').trim().toLowerCase();
const longDay = iso => new Date(`${iso}T12:00:00Z`).toLocaleDateString('en-US',
  {weekday: 'long', month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC'});
const city = location => fold(location.split(',')[0]);

async function until(ms, check, every = 20) {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(every)) {
    const value = await check();
    if (value) return value;
  }
  return null;
}

export class HotelPage extends Page {
  static site = 'Google Hotels';

  async prepare(task) {
    this.task = task;
    this.days = {[fold(longDay(task.check_in))]: task.check_in, [fold(longDay(task.check_out))]: task.check_out};
    const {snapshot} = await scripts;
    this.reader = snapshot.replaceAll('__DATES__', () => JSON.stringify([task.check_in, task.check_out]))
      .replaceAll('__DATE_NAMES__', () => JSON.stringify({[task.check_in]: longDay(task.check_in), [task.check_out]: longDay(task.check_out)}))
      .replaceAll('__FILTERS__', String(this.filtered()));
    let page = await this.form();
    for (let i = 0; task.surface === 'vacation_rentals' && page.selected_surface !== 'Vacation rentals' && i < 3; i++) {
      const tab = page.actions.find(action => action.label.trim() === 'Vacation rentals');
      if (!tab) break;
      await this.act(tab, page).catch(error => { if (!(error instanceof StalePage)) throw error; });
      page = await this.form();
    }
    return page;
  }

  snapshot() { return this.reader; }

  // The search form, or whatever Google shows instead of it.
  async form() {
    let page;
    await until(15_000, async () => {
      page = await this.observe();
      const labels = page.actions.map(action => action.label.trim());
      return !page.url.startsWith('https://www.google.com/travel/') ||
        labels.includes('Search for places, hotels and more') && labels.includes('Open Check-in');
    }, 250);
    return page;
  }

  async observe() {
    const page = await super.observe();
    page.selected_surface = (await this.evaluate((await scripts).surface).catch(() => null))?.selected_surface ?? null;
    return page;
  }

  async run(name, args) { return this.evaluate(`${(await scripts)[name]}(${JSON.stringify(args)})`); }
  async check(name) { return this.evaluate((await scripts)[name]); }

  dayOf(action) {
    const label = fold(action.label);
    return Object.entries(this.days).find(([name]) => label.includes(name))?.[1] ?? null;
  }

  async fresh(page, action) {
    const label = fold(action.label).replace(/[. ]+$/, ''), iso = this.dayOf(action);
    if (action.kind !== 'click' || action.role === 'option' || !iso && label !== 'done') return super.fresh(page, action);
    const live = await this.run('rebind', {iso, dateLabel: iso ? fold(longDay(iso)) : '', done: label === 'done',
      option: null, node: action.node, url: page.url});
    if (!Number.isInteger(live)) return false;
    action.node = live;
    return true;
  }

  async act(action, page, text, {retry = false} = {}) {
    const label = fold(action.label).replace(/[. ]+$/, ''), iso = this.dayOf(action);
    const click = action.kind === 'click', option = action.role === 'option';
    const asked = click && ['checkbox', 'radio'].includes(action.role);
    const names = `[...document.querySelectorAll('[role="option"]')].map(e=>String(e.innerText||e.textContent||'')).join('\\n')`;
    const shown = action.kind === 'fill' && retry ? await this.evaluate(names) : null;

    if (click && label === 'close dialog' && this.filtered()) return this.closeFilters();
    if (asked) {
      if (!await this.run('chooseFilter', label)) throw new StalePage('The filter changed');
      await this.evaluate('scrollTo(0,0)');  // the click can scroll the filter list itself out of view
      return this.settled();
    }
    if (iso && click) return this.chooseDay(iso);
    if (click && ['next', 'previous'].includes(label) &&
        await this.evaluate(`!!document.querySelector('[role="grid"] [role="gridcell"]')`)) return this.turn(action, page, label);
    if (action.kind === 'lodging_filter_scroll') {
      if (!await this.fresh(page, action) || !await this.run('scrollFilters', {node: action.node, delta: action.delta}))
        throw new StalePage('The filter list did not scroll');
      return this.settled();
    }

    const mark = option && label.includes(city(this.task.location)) ? await this.check('refreshMark') : null;
    await super.act(action, page, text);
    if (mark) await this.refreshed(mark);
    if (action.kind === 'fill') await this.checkTyped(action, text);
    if (shown !== null) await until(2500, async () => { const now = await this.evaluate(names); return now && now !== shown; }, 30);
    if (option) await this.placeSettled(label);
    if (click && (label === 'check-in' || label.includes('open check-in'))) await this.calendarOpened();
    if (click && (label === 'all filters' || /^(amenities|guest rating|property type),/.test(label)))
      await until(1000, () => this.check('filtersOpen'));
    if (click) await this.evaluate('scrollTo(0,0)');  // a click can scroll the form or the filter list out of view
  }

  settled() { this.settle = null; }
  filtered() {
    const {amenities, min_rating: rating, stars} = this.task;
    return Boolean(amenities.length || rating || stars.length);
  }

  async closeFilters() {
    const target = await this.check('closeDialog');
    if (!target) throw new StalePage('The filter list changed');
    await this.press(target);
    this.settled();
    await until(250, () => this.evaluate(
      `![...document.querySelectorAll('dialog,[role="dialog"]')].find(e=>/close dialog/i.test(e.innerText||''))`));
    await this.evaluate('scrollTo(0,0)');
  }

  async chooseDay(iso) {
    const target = await this.run('date', {iso, dateLabel: fold(longDay(iso))});
    if (!target) throw new StalePage('The day moved');
    await this.press(target);
    await this.evaluate(`window.__lodgingSelectedDates=window.__lodgingSelectedDates||[];` +
      `window.__lodgingSelectedDates.push(${JSON.stringify(iso)});window.__lodgingFastCalendar=true`);
    this.settled();
    await sleep(80);
  }

  // Page through the calendar, then wait until its dates stop moving.
  async turn(action, page, label) {
    if (!await this.fresh(page, action)) throw new StalePage('The calendar changed');
    const names = Object.keys(this.days), before = await this.run('calendarState', names);
    if (!await this.run('calendarMove', {node: action.node, label})) throw new StalePage('The calendar button moved');
    let last = null, since = null, requested = false;
    await until(1000, async () => {
      const state = await this.run('calendarState', names);
      requested = Boolean(state.requested);
      if (state.signature && state.signature !== before.signature && state.signature === last) {
        since ??= Date.now();
        return Date.now() - since >= (requested ? 120 : 60);
      }
      last = state.signature;
      since = null;
      return false;
    });
    if (!requested && !await this.check('calendarOpen')) await this.reopen();
    const open = requested || await this.check('calendarOpen');
    await this.evaluate(`window.__lodgingFastCalendar=${Boolean(open)}`);
    this.settled();
  }

  // A late refresh can replace the form and close the calendar that was just opened.
  async reopen() {
    if (await until(3000, () => this.check('reopenCalendar'), 50)) return until(1200, () => this.check('calendarOpen'));
  }

  async calendarOpened() {
    if (await until(1200, () => this.check('calendarOpen')) || await this.reopen())
      await this.evaluate('window.__lodgingSelectedDates=[];window.__lodgingFastCalendar=true');
  }

  async refreshed(mark) {
    let last = null, since = null;
    await until(1500, async () => {
      const now = await this.run('refreshed', mark).catch(() => null);
      if (!now || now.timeOrigin === mark.timeOrigin && !now.travelRpc.length || now.ready === 'loading') return false;
      const key = JSON.stringify(now);
      if (key !== last) { last = key; since = Date.now(); }
      return Date.now() - since >= 80;
    });
  }

  async placeSettled(label) {
    const moves = this.task.surface === 'vacation_rentals' && !/\b(?:vacation\s+)?rentals?\b/.test(label);
    let last = null, since = null;
    await until(moves ? 1000 : 750, async () => {
      const now = await this.check('placeChosen').catch(() => null);
      if (!now || !now.committed || !now.value || now.expanded || !now.checkin) { since = null; return false; }
      const key = JSON.stringify([now.url, now.value, now.surface]);
      if (key !== last) { last = key; since = null; return false; }
      since ??= Date.now();
      return Date.now() - since >= (moves ? 200 : 100);
    });
  }

  // Google's own suggestion sometimes survives being selected and typed over.
  async checkTyped(action, text) {
    if (await this.evaluate(`String(window.__jevFast?.nodes.get(${action.node})?.value || '')`) === text) return;
    await this.selectAll();
    for (const type of ['keyDown', 'keyUp'])
      await this.send('Input.dispatchKeyEvent', {type, key: 'Backspace', code: 'Backspace', windowsVirtualKeyCode: 8});
    await this.send('Input.insertText', {text});
  }

  // Back to Vacation rentals with the same place, days and guests, which Google keeps in "ts".
  async restoreRentals() {
    const url = new URL(await this.evaluate('location.href'));
    if (url.origin !== 'https://www.google.com' || url.pathname !== '/travel/search' || !url.searchParams.get('ts'))
      throw new Error('Google left the vacation rental search.');
    url.searchParams.set('q', `${this.task.location} vacation rentals`);
    url.searchParams.set('ictx', '3');
    await this.navigate(url.href);
    return this.form();
  }

  // Prices arrive after the list does.
  async listings() {
    let found = [];
    await until(4000, async () => {
      found = await this.evaluate(`(${readHotels})()`).catch(() => []) || [];
      return found.length > 1 && found.filter(hotel => hotel.price).length >= found.length / 2;
    }, 200);
    return found;
  }
}

// Runs in the page. Each result card is the largest box around exactly one heading.
function readHotels() {
  const heads = 'h1,h2,h3,[role="heading"]', clean = value => String(value || '').replace(/\s+/g, ' ').trim();
  const hotels = new Map();
  for (const heading of document.querySelectorAll(heads)) {
    const name = clean(heading.textContent);
    if (!name || name.length > 120 || !heading.checkVisibility()) continue;
    let card = heading;
    while (card.parentElement && card.parentElement.querySelectorAll(heads).length === 1) card = card.parentElement;
    const text = clean(card.innerText);
    let sponsored = false;  // an advertised row starts with that word; the whole page may too, but it also counts results
    for (let box = card; box && box !== document.body && !sponsored; box = box.parentElement) {
      const words = clean(box.innerText);
      if (/\d (results?|properties)\b/i.test(words)) break;
      sponsored = /^sponsored\b/i.test(words);
    }
    if (sponsored) continue;
    const labels = [...card.querySelectorAll('[aria-label]')].map(item => item.getAttribute('aria-label')).join(' . ');
    const price = text.match(/(?:US\$|[$€£¥₹]|\b[A-Z]{3}\s?)\s?\d[\d,]*/)?.[0];
    const rating = labels.match(/([1-5](?:\.\d)?) out of 5/)?.[1] || text.replace(name, '').match(/\b([1-5]\.\d)\b/)?.[1];
    if (!price && !rating) continue;
    if (!hotels.has(name)) hotels.set(name, {name, price: price || '', rating: rating || '',
      stars: text.match(/\b[1-5]-star\b/i)?.[0] || ''});
  }
  return [...hotels.values()].slice(0, 25);
}
