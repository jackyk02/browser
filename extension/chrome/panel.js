import {describeFlight, iso, parseRequest, sortFlights, sortHotels, trim} from './parse.js';
import {record} from './voice.js';

const SERVICE = 'http://127.0.0.1:8140';
const $ = id => document.getElementById(id);
const today = new Date();
const dayName = value => value ? new Date(`${value}T12:00`).toLocaleDateString('en-US', {weekday: 'long', month: 'long', day: 'numeric'}) : '';
const shortDay = value => new Date(`${value}T12:00`)
  .toLocaleDateString('en-US', {weekday: 'short', month: 'short', day: 'numeric'}).replace(',', '');
const element = (tag, text, className = '') => Object.assign(document.createElement(tag), {textContent: text, className});
const FIRST_HINT = $('request').placeholder;
const roundTrip = () => document.querySelector('[name=type]:checked').value === 'round_trip';

// As Google labels them; the server accepts only these.
const AMENITIES = ['Free Wi-Fi', 'Pool', 'Indoor pool', 'Outdoor pool', 'Hot tub', 'Spa', 'Fitness center', 'Free breakfast',
  'Breakfast', 'Free parking', 'Parking', 'Kitchen', 'Pet-friendly', 'Kid-friendly', 'Air-conditioned', 'Restaurant', 'Bar',
  'Room service', 'Beach access', 'Wheelchair accessible', 'EV charger', 'Patio or deck', 'Outdoor grill'];
$('amenities').append(...AMENITIES.map(name => {
  const label = element('label', '', 'check');
  label.append(Object.assign(document.createElement('input'), {type: 'checkbox', value: name}), ` ${name}`);
  return label;
}));
const SORTS = {
  flights: {google: "Google's order", price: 'Lowest price', leaves: 'Earliest departure', duration: 'Shortest trip'},
  hotels: {google: "Google's order", price: 'Lowest price', rating: 'Highest rating'},
};
const KINDS = {
  flights: {form: 'trip', place: 'destination', site: 'Google Flights', read: readForm, fill: fillForm},
  hotels: {form: 'stay', place: 'location', site: 'Google Hotels', read: readStay, fill: fillStay},
};
// What the panel knows about each search, besides what the background worker reports.
const fresh = () => ({active: false, editing: false, outdated: false, leftOut: [], assumed: []});
const state = {flights: fresh(), hotels: fresh()};
const part = (kind, id) => document.querySelector(`[data-kind=${kind}] [data-id=${id}]`);
const each = action => Object.keys(KINDS).forEach(action);
const active = () => Object.keys(KINDS).filter(kind => state[kind].active);

for (const id of ['date', 'return', 'check-in', 'check-out']) {
  $(id).min = iso(today);
  $(id).max = iso(new Date(today.getFullYear(), today.getMonth(), today.getDate() + 330));
}
for (let hour = 5; hour < 24; hour++) $('before').add(new Option(clock(hour), hour));

function clock(hour) { return `${hour % 12 || 12}:00 ${hour < 12 ? 'AM' : 'PM'}`; }

// --- The trip form is the source of truth: a request only fills it in.
function refresh() {
  const both = roundTrip();
  $('return-field').hidden = !both;
  $('return').required = both;
  $('return').disabled = !both;
  $('date-day').textContent = dayName($('date').value);
  $('return-day').textContent = dayName($('return').value);
  $('return').setCustomValidity(both && $('date').value && $('return').value && $('return').value <= $('date').value ?
    'Choose a day after you leave.' : '');
  $('filter-summary').textContent = filterWords(readForm()).join(', ');
  const stay = readStay();
  $('check-in-day').textContent = dayName(stay.check_in);
  $('check-out-day').textContent = dayName(stay.check_out);
  $('check-out').setCustomValidity(stay.check_in && stay.check_out && stay.check_out <= stay.check_in ? 'Choose a day after you check in.' : '');
  $('amenity-summary').textContent = stay.amenities.join(', ');
}

function readStay() {
  return {
    kind: 'hotels', surface: document.querySelector('[name=surface]:checked').value, location: $('location').value.trim(),
    check_in: $('check-in').value, check_out: $('check-out').value, adults: Number($('adults').value) || 0,
    min_rating: Number($('rating').value) || null, area: $('location').dataset.area === $('location').value.trim(),
    stars: $('stars').value ? $('stars').value.split(',').map(Number) : [], max_price_usd: Number($('night-price').value) || null,
    amenities: [...$('amenities').querySelectorAll(':checked')].map(box => box.value),
  };
}

function fillStay(stay) {
  document.querySelector(`[name=surface][value=${stay.surface || 'hotels'}]`).checked = true;
  $('location').value = stay.location || '';
  $('location').dataset.area = stay.area ? stay.location : '-';  // an island or region, until the person changes it
  const stars = String(stay.stars || '');
  if (![...$('stars').options].some(option => option.value === stars)) $('stars').add(new Option(`${stars.replaceAll(',', '-, ')}-star`, stars));
  $('stars').value = stars;
  $('check-in').value = stay.check_in || '';
  $('check-out').value = stay.check_out || '';
  $('adults').value = stay.adults || 2;
  $('rating').value = stay.min_rating || '';
  $('night-price').value = stay.max_price_usd || '';
  for (const box of $('amenities').querySelectorAll('input')) box.checked = (stay.amenities || []).includes(box.value);
  $('amenity-list').open = Boolean(stay.amenities?.length);
  refresh();
}

const stayWords = ({amenities, stars, min_rating: rating, max_price_usd: price}) => [stars?.length && `${stars.join('- or ')}-star`, ...amenities, rating && `rated ${rating.toFixed(1)} or higher`,
  price && `up to $${price.toLocaleString('en-US')} a night`].filter(Boolean);

function filterWords({cabin, constraints}) {
  const {nonstop, max_price_usd: price, airline, carry_on_bags: bag, departure_before_hour: hour} = constraints || {};
  return [cabin && cabin !== 'economy' && `${cabin} class`, nonstop && 'nonstop', price && `up to $${price.toLocaleString('en-US')}`, airline, bag && 'carry-on',
    hour && `leaving by ${clock(hour)}`].filter(Boolean);
}

function readForm() {
  return {
    origin: $('origin').value.trim(), destination: $('destination').value.trim(), date: $('date').value,
    return: roundTrip() ? $('return').value : null, trip: roundTrip() ? 'round_trip' : 'one_way', cabin: $('cabin').value,
    constraints: {
      nonstop: $('nonstop').checked, max_price_usd: Number($('price').value) || null, airline: $('airline').value.trim() || null,
      carry_on_bags: $('carry-on').checked ? 1 : null, departure_before_hour: Number($('before').value) || null,
    },
  };
}

function fillForm(trip) {
  const filters = trip.constraints || {};
  document.querySelector(`[name=type][value=${trip.trip || (trip.return ? 'round_trip' : 'one_way')}]`).checked = true;
  for (const key of ['origin', 'destination', 'date', 'return']) $(key).value = trip[key] || '';
  $('cabin').value = trip.cabin || 'economy';
  $('nonstop').checked = Boolean(filters.nonstop);
  $('carry-on').checked = Boolean(filters.carry_on_bags);
  $('price').value = filters.max_price_usd || '';
  $('airline').value = filters.airline || '';
  const hour = filters.departure_before_hour;
  if (hour && ![...$('before').options].some(option => option.value === String(hour))) $('before').add(new Option(clock(hour), hour), 1);
  $('before').value = hour || '';
  $('filters').open = Object.values(filters).some(Boolean) || $('cabin').value !== 'economy';
  refresh();
}

const QUESTIONS = {origin: 'Where are you leaving from?', destination: 'Where are you going?', date: 'What day do you leave?',
  return: 'What day do you come back?', location: 'Which city do you want to stay in?'};
const missing = kind => kind === 'hotels' ? ($('location').value.trim() ? [] : ['location']) :
  ['origin', 'destination', 'date', 'return'].filter(key => key === 'return' ? roundTrip() && !$(key).value : !$(key).value.trim());

each(kind => $(KINDS[kind].form).addEventListener('input', () => {
  state[kind].assumed = [];
  state[kind].outdated = true;  // the last results no longer match the details above them
  refresh();
  show();
}));
$('swap').addEventListener('click', () => {
  [$('origin').value, $('destination').value] = [$('destination').value, $('origin').value];
  state.flights.outdated = true;
  show();
});
$('request').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); $('ask').requestSubmit(); }
});

$('ask').addEventListener('submit', event => {
  event.preventDefault();
  say($('request').value.trim());
});

let busy = false, asked = '';
const status = text => { $('reading').hidden = !text; $('reading').textContent = text; };
const post = (path, type, body) => fetch(SERVICE + path, {method: 'POST', signal: AbortSignal.timeout(60_000),
  headers: {'Content-Type': type}, body}).then(async response => {
  const result = await response.json();
  if (!response.ok) throw Object.assign(new Error(result.error), {shown: true});
  return result;
});

const running = () => Object.values(views).some(view => view.status === 'running');

// One message, typed or spoken. It can ask for flights, a place to stay or both; each part is read
// and searched on its own, so neither waits for the other.
async function say(text) {
  if (!text || busy || running()) return;
  busy = true;
  show();
  status('Working out your trip');
  const before = active(), send = extra => post('/request', 'application/json', JSON.stringify({text, today: iso(new Date()), asked,
    trip: before.includes('flights') ? readForm() : null, stay: before.includes('hotels') ? readStay() : null, ...extra}));
  try {
    const {kinds} = await send();
    for (const kind of kinds) port.postMessage({type: 'open', kind});  // open Google while the details are being read
    const results = await Promise.allSettled(kinds.map(async kind => {
      const result = await send({kind, both: kinds.length > 1}).catch(error => {
        port.postMessage({type: 'wait', kind});
        throw error;
      });
      const known = state[kind];
      Object.assign(known, {active: true, assumed: result.assumed, leftOut: [...new Set([...known.leftOut, ...result.unsupported])]});
      KINDS[kind].fill(result);
      if ($(KINDS[kind].place).value.trim()) start(kind);
      else {
        known.outdated = true;
        port.postMessage({type: 'wait', kind});
      }
      show();
    }));
    const failed = results.find(result => result.status === 'rejected');
    if (failed && results.length === 1) throw failed.reason;
    $('request').value = '';
    status(failed ? `You said: ${text}. One part could not be read, so only the other was searched.` : `You said: ${text}`);
  } catch (error) {
    const trip = parseRequest(text);  // simple built-in reading when the server cannot help
    const kind = before.length === 1 ? before[0] : /\b(hotel|hostel|apartment|rental|airbnb|room)/i.test(text) ? 'hotels' : 'flights';
    if (kind === 'flights' && (trip.origin || trip.destination)) fillForm({...trip, return: ''});
    Object.assign(state[kind], {active: true, editing: true, outdated: true});
    status(error.shown ? error.message : 'Your request could not be read. Fill in the details below.');
    checkConnection();
  } finally {
    busy = false;
    show();
    $('request').focus();
  }
}

function start(kind) {
  Object.assign(state[kind], {active: true, editing: false, outdated: false});
  asked = '';
  part(kind, 'sort').value = 'google';
  const task = KINDS[kind].read();
  views[kind] = {status: 'running', task, message: `Opening ${KINDS[kind].site}`};
  port.postMessage({type: 'start', kind, task});
}

let recording = null;
$('mic').addEventListener('click', async () => {
  if (recording) return recording.abort();
  if (busy) return;
  const {state} = await navigator.permissions.query({name: 'microphone'});
  if (state !== 'granted') {
    status('Allow the microphone in the tab that opened, then press Speak again.');
    return chrome.tabs.create({url: chrome.runtime.getURL('microphone.html')});
  }
  recording = new AbortController();
  $('mic').setAttribute('aria-pressed', 'true');
  $('mic-text').textContent = 'Listening';
  status('Say your trip. It stops by itself when you pause.');
  let text = '', problem = '';
  try {
    const audio = await record({signal: recording.signal, onLevel: level => $('mic').style.setProperty('--level', Math.min(1, level * 12))});
    status('Writing down what you said');
    ({text} = await post('/voice', 'audio/wav', audio));
    if (!text) problem = 'Nothing was heard. Press Speak and try again.';
  } catch (error) {
    problem = error.shown ? error.message : error.name === 'NotFoundError' ? 'No microphone was found.' :
      'Voice did not work. Type your trip instead.';
  } finally {
    recording = null;
    $('mic').setAttribute('aria-pressed', 'false');
    $('mic-text').textContent = 'Speak';
    $('mic').style.removeProperty('--level');
  }
  if (problem) return status(problem);
  $('request').value = text;
  await say(text);
});

$('new').addEventListener('click', () => {
  each(kind => {
    KINDS[kind].fill({});
    state[kind] = fresh();
    views[kind] = {status: 'idle'};
  });
  port.postMessage({type: 'reset'});
  status('');
  show();
  $('request').focus();
});

async function checkConnection() {
  const ready = await fetch(`${SERVICE}/health`, {signal: AbortSignal.timeout(6000)}).then(response => response.ok, () => false);
  $('offline').hidden = ready;
}
$('retry').addEventListener('click', checkConnection);
checkConnection();

// --- The search runs in the background worker, so closing the panel does not lose it.
let port, views = {flights: {status: 'idle'}, hotels: {status: 'idle'}};
function connect() {
  port = chrome.runtime.connect({name: 'panel'});
  port.onMessage.addListener(next => { views = next; show(); });
  port.onDisconnect.addListener(() => setTimeout(connect, 200));  // Chrome restarts idle workers
}
connect();
each(kind => {
  const {form} = KINDS[kind];
  part(kind, 'sort').append(...Object.entries(SORTS[kind]).map(([value, text]) => new Option(text, value)));
  $(form).addEventListener('submit', event => { event.preventDefault(); start(kind); show(); });
  part(kind, 'stop').addEventListener('click', () => port.postMessage({type: 'stop', kind}));
  part(kind, 'show').addEventListener('click', () => port.postMessage({type: 'show', kind}));
  part(kind, 'sort').addEventListener('change', () => showResults(kind));
  part(kind, 'edit').addEventListener('click', () => {
    state[kind].editing = !state[kind].editing;
    show();
    if (state[kind].editing) $(form).querySelector('input:not([type=radio])').focus();
  });
});
part('flights', 'more').addEventListener('click', () =>
  say(`Find a hotel in ${views.flights.task.destination} for the same dates, just for me`));

const FILTERS = {
  nonstop: ['Nonstop only', 'nonstop_filter_active'], max_price_usd: ['Price limit', 'price_filter_active'],
  airline: ['Airline', 'airline_filter_active'], carry_on_bags: ['Carry-on bag', 'carry_on_bag_filter_active'],
  departure_before_hour: ['Departure time', 'departure_time_filter_active'],
};

const asksFilters = task => task.amenities.length || task.min_rating || task.stars.length && !task.class_not_offered;
const people = count => count === 1 ? '1 adult' : `${count} adults`;

// Every tick comes from checking the page itself, not from the model saying it is done.
function progress({task, checks = {}}) {
  if (task.kind === 'hotels') return [
    [task.surface === 'hotels' ? 'Hotels' : 'Vacation rentals', checks.surface],
    [task.location, checks.location],
    [`${shortDay(task.check_in)} to ${shortDay(task.check_out)}`, checks.check_in && checks.check_out],
    [people(task.adults), checks.adults],
    ...(asksFilters(task) ? [[stayWords({...task, stars: task.class_not_offered ? [] : task.stars, max_price_usd: null}).join(', '), checks.filters && checks.adults]] : []),
    ['Matching places', Object.keys(checks).length && Object.values(checks).every(Boolean)],
  ];
  return [
    [task.return ? 'Round trip' : 'One way', checks[task.return ? 'round_trip' : 'one_way']],
    [`${task.origin} to ${task.destination}`, checks.origin && checks.destination],
    [task.return ? `${shortDay(task.date)} to ${shortDay(task.return)}` : shortDay(task.date), checks.date && (!task.return || checks.return)],
    ...(task.cabin && task.cabin !== 'economy' ? [[`${task.cabin[0].toUpperCase()}${task.cabin.slice(1)} class`, checks.cabin]] : []),
    ...Object.entries(FILTERS).filter(([key]) => task.constraints?.[key]).map(([, [name, check]]) => [name, checks[check]]),
    ['Matching flights', checks.results && Object.values(checks).every(Boolean)],
  ];
}

function show() {
  each(kind => {
    const {task} = views[kind];
    if (task && !state[kind].active && !busy) {  // the panel was closed and opened again
      state[kind].active = true;
      KINDS[kind].fill(task);
    }
  });
  if (views.flights.located && !state.flights.outdated && !busy) $('origin').value ||= views.flights.task.origin;
  const now = running(), known = active(), gaps = known.flatMap(missing);
  document.body.dataset.status = now ? 'running' : busy ? 'reading' : known.length ? 'ready' : 'idle';
  asked = gaps.map(key => QUESTIONS[key]).join(' ');
  $('prompt').textContent = now ? 'Searching' : asked || (known.length ? 'Anything to change?' : 'Where do you want to go or stay?');
  $('request').placeholder = gaps.length ? 'Type or say the answer' : !known.length ? FIRST_HINT :
    known.includes('hotels') ? 'Stay a night longer, with breakfast, under $200' : 'Leave a day later, only Delta, or: a hotel there too';
  $('request').disabled = $('read').disabled = $('mic').disabled = now || busy;
  $('new').hidden = !known.length || now || busy;
  each(showSearch);
}

const between = (from, to) => from && (to ? `${shortDay(from)} to ${shortDay(to)}` : shortDay(from));

function showSearch(kind) {
  const {active, editing, outdated, leftOut, assumed} = state[kind], view = views[kind], {task} = view;
  const now = view.status === 'running', done = view.status === 'done', stale = outdated || view.status === 'idle';
  document.querySelector(`[data-kind=${kind}]`).hidden = !active;
  if (!active) return;
  if (kind === 'flights') {
    const form = readForm();
    part(kind, 'title').textContent = `${form.origin || (now ? 'Your city' : 'Somewhere')} to ${form.destination || 'somewhere'}`;
    part(kind, 'summary').textContent = [between(form.date, form.return), roundTrip() ? 'round trip' : 'one way', ...filterWords(form)].filter(Boolean).join(', ');
  } else {
    const stay = readStay();
    part(kind, 'title').textContent = `${stay.surface === 'hotels' ? 'Hotels' : 'Vacation rentals'} in ${stay.location || 'somewhere'}`;
    part(kind, 'summary').textContent = [between(stay.check_in, stay.check_out), people(stay.adults), ...stayWords(stay)].filter(Boolean).join(', ');
  }
  const guesses = [view.located && !stale && `leaving from ${task.origin}, where Google says you are`, ...assumed].filter(Boolean);
  part(kind, 'assumed').hidden = !guesses.length;
  part(kind, 'assumed').textContent = `You did not say, so this assumes ${new Intl.ListFormat('en').format(guesses)}. Tell me if that is wrong.`;
  part(kind, 'left-out').hidden = !leftOut.length;
  part(kind, 'left-out').textContent = `Not searchable yet, so left out: ${leftOut.join('; ')}.`;
  part(kind, 'stop').hidden = !now;
  part(kind, 'edit').hidden = now;
  part(kind, 'edit').textContent = editing ? 'Hide details' : 'Edit details';
  part(kind, 'edit').setAttribute('aria-expanded', editing);
  part(kind, 'show').hidden = stale || !view.tabId;
  $(KINDS[kind].form).hidden = !editing || now;
  part(kind, 'outcome').hidden = stale;
  if (stale) return;
  part(kind, 'message').textContent = view.message || '';
  part(kind, 'message').dataset.status = view.status;
  part(kind, 'progress').hidden = done;
  part(kind, 'progress').replaceChildren(...progress(view).map(([text, ok]) => {
    const item = element('li', text, ok ? 'ok' : '');
    item.append(element('span', ok ? ' (checked)' : ' (not yet)', 'hidden'));
    return item;
  }));
  part(kind, 'sorting').hidden = !done;
  part(kind, 'more').hidden = !done || kind === 'hotels' || !task.return || state.hotels.active;
  part(kind, 'more').textContent = `Find a hotel in ${task.destination} for these dates`;
  showResults(kind);
  part(kind, 'log').hidden = !view.steps?.length;
  part(kind, 'steps').replaceChildren(...(view.steps || []).map(text => element('li', text)));
  part(kind, 'corrected').hidden = !view.corrected;
  part(kind, 'corrected').textContent = `${view.corrected} ${view.corrected === 1 ? 'choice was' : 'choices were'} rejected for not matching your trip.`;
}

function showResults(kind) {
  const view = views[kind], done = view.status === 'done', order = part(kind, 'sort').value;
  const {rows, detail} = !done ? {rows: [], detail: ''} : kind === 'hotels' ? hotelResults(view, order) : flightResults(view, order);
  part(kind, 'results').replaceChildren(...rows);
  part(kind, 'detail').hidden = !detail;
  part(kind, 'detail').textContent = detail;
}

function row(...cells) {
  const item = element('li', '', 'flight');
  item.append(...cells);
  return item;
}

function hotelResults({hotels = [], task}, order) {
  const {shown, hidden} = trim(hotels, task), limit = task.max_price_usd;
  const not = [task.class_not_offered && 'hotel class', limit && 'price'].filter(Boolean).join(' or ');
  return {
    rows: sortHotels(shown, order).map(({name, price, rating, stars}) => row(element('b', name), element('b', price || 'No price'),
      element('span', [rating && `Rated ${rating} of 5`, stars].filter(Boolean).join(', ')), element('span', ''))),
    detail: ['Checked against your place, dates, guests and filters.',
      !hotels.length && 'The list could not be read here. It is in the Google window.',
      not && hotels.length && `Google was not asked about ${not}, so ${hidden} of the first ${hotels.length} places are hidden here for not matching.`,
    ].filter(Boolean).join(' '),
  };
}

function flightResults({flights = [], task}, order) {
  return {
    rows: sortFlights(flights.map(describeFlight), order).map(flight => !flight.price || !flight.leaves || !flight.arrives ?
      row(element('span', flight.label)) :
      row(element('b', `${flight.leaves} to ${flight.arrives}`), element('b', flight.price),
        element('span', [flight.airline, flight.stops].filter(Boolean).join(', ')), element('span', flight.duration || ''))),
    detail: `${task.return ? 'These are outbound flights; prices cover the round trip. ' : ''}Checked against ${filterWords(task).length ? 'your route, dates and filters' : 'your route and dates'}.`,
  };
}
refresh();
show();
