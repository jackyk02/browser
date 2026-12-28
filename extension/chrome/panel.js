import {describeFlight, iso, parseRequest, sortFlights} from './parse.js';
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

for (const id of ['date', 'return']) {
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
  $('filter-summary').textContent = filterWords(readForm().constraints).join(', ');
}

function filterWords({nonstop, max_price_usd: price, airline, carry_on_bags: bag, departure_before_hour: hour}) {
  return [nonstop && 'nonstop', price && `up to $${price.toLocaleString('en-US')}`, airline, bag && 'carry-on',
    hour && `leaving by ${clock(hour)}`].filter(Boolean);
}

function readForm() {
  return {
    origin: $('origin').value.trim(), destination: $('destination').value.trim(), date: $('date').value,
    return: roundTrip() ? $('return').value : null,
    constraints: {
      nonstop: $('nonstop').checked, max_price_usd: Number($('price').value) || null, airline: $('airline').value.trim() || null,
      carry_on_bags: $('carry-on').checked ? 1 : null, departure_before_hour: Number($('before').value) || null,
    },
  };
}

function fillForm(trip) {
  const filters = trip.constraints;
  document.querySelector(`[name=type][value=${trip.trip}]`).checked = true;
  for (const key of ['origin', 'destination', 'date', 'return']) $(key).value = trip[key] || '';
  $('nonstop').checked = Boolean(filters.nonstop);
  $('carry-on').checked = Boolean(filters.carry_on_bags);
  $('price').value = filters.max_price_usd || '';
  $('airline').value = filters.airline || '';
  const hour = filters.departure_before_hour;
  if (hour && ![...$('before').options].some(option => option.value === String(hour))) $('before').add(new Option(clock(hour), hour), 1);
  $('before').value = hour || '';
  $('filters').open = Object.values(filters).some(Boolean);
  refresh();
}

const QUESTIONS = {origin: 'Where are you leaving from?', destination: 'Where are you going?', date: 'What day do you leave?',
  return: 'What day do you come back?'};
const missing = () => Object.keys(QUESTIONS).filter(key => key === 'return' ? roundTrip() && !$('return').value : !$(key).value.trim());

$('trip').addEventListener('input', () => { assumed = []; refresh(); hide(); show(); });
$('swap').addEventListener('click', () => {
  [$('origin').value, $('destination').value] = [$('destination').value, $('origin').value];
  hide();
  show();
});
$('request').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); $('ask').requestSubmit(); }
});

$('ask').addEventListener('submit', event => {
  event.preventDefault();
  say($('request').value.trim());
});

let busy = false, asked = '', leftOut = [], assumed = [];
const status = text => { $('reading').hidden = !text; $('reading').textContent = text; };
const post = (path, type, body) => fetch(SERVICE + path, {method: 'POST', signal: AbortSignal.timeout(60_000),
  headers: {'Content-Type': type}, body}).then(async response => {
  const result = await response.json();
  if (!response.ok) throw Object.assign(new Error(result.error), {shown: true});
  return result;
});

// One message, typed or spoken: update the trip, then search or ask for what is missing.
async function say(text) {
  if (!text || busy || view.status === 'running') return;
  busy = true;
  port.postMessage({type: 'open'});  // open Google Flights while the request is being read
  show();
  status('Working out your trip');
  try {
    const form = readForm(), started = form.origin || form.destination || form.date;
    const trip = await post('/request', 'application/json', JSON.stringify({text, today: iso(new Date()), asked,
      trip: started ? {...form, trip: roundTrip() ? 'round_trip' : 'one_way'} : null}));
    fillForm(trip);
    leftOut = [...new Set([...leftOut, ...trip.unsupported])];
    $('request').value = '';
    status(`You said: ${text}`);
    assumed = trip.assumed;
    if ($('destination').value.trim()) start();
    else {
      hide();
      port.postMessage({type: 'wait'});
    }
  } catch (error) {
    const trip = parseRequest(text);  // simple built-in reading when the server cannot help
    if (trip.origin || trip.destination) fillForm({...trip, trip: 'one_way', return: '', constraints: {}});
    editing = true;
    port.postMessage({type: 'wait'});
    status(error.shown ? error.message : 'Your request could not be read. Fill in the details below.');
    checkConnection();
  } finally {
    busy = false;
    show();
    $('request').focus();
  }
}

function start() {
  editing = hidden = false;
  asked = '';
  $('sort').value = 'google';
  const task = readForm();
  view = {status: 'running', task, message: 'Opening Google Flights'};
  port.postMessage({type: 'start', task});
}

function hide() { hidden = true; }  // the last results no longer match the trip above them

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
  fillForm({trip: 'one_way', constraints: {}});
  leftOut = assumed = [];
  editing = false;
  hide();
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
let port, view = {status: 'idle'}, editing = false, hidden = false;
function connect() {
  port = chrome.runtime.connect({name: 'panel'});
  port.onMessage.addListener(next => { view = next; show(); });
  port.onDisconnect.addListener(() => setTimeout(connect, 200));  // Chrome restarts idle workers
}
connect();
$('trip').addEventListener('submit', event => {
  event.preventDefault();
  start();
});
$('stop').addEventListener('click', () => port.postMessage({type: 'stop'}));
$('edit').addEventListener('click', () => {
  editing = !editing;
  show();
  if (editing) $('origin').focus();
});
$('show').addEventListener('click', () => port.postMessage({type: 'show'}));
$('sort').addEventListener('change', showFlights);

const FILTERS = {
  nonstop: ['Nonstop only', 'nonstop_filter_active'], max_price_usd: ['Price limit', 'price_filter_active'],
  airline: ['Airline', 'airline_filter_active'], carry_on_bags: ['Carry-on bag', 'carry_on_bag_filter_active'],
  departure_before_hour: ['Departure time', 'departure_time_filter_active'],
};

// Every tick comes from checking the page itself, not from the model saying it is done.
function progress({task, checks = {}}) {
  return [
    [task.return ? 'Round trip' : 'One way', checks[task.return ? 'round_trip' : 'one_way']],
    [`${task.origin} to ${task.destination}`, checks.origin && checks.destination],
    [task.return ? `${shortDay(task.date)} to ${shortDay(task.return)}` : shortDay(task.date), checks.date && (!task.return || checks.return)],
    ...Object.entries(FILTERS).filter(([key]) => task.constraints?.[key]).map(([, [name, check]]) => [name, checks[check]]),
    ['Matching flights', checks.results && Object.values(checks).every(Boolean)],
  ];
}

function show() {
  const running = view.status === 'running', done = view.status === 'done';
  const {task} = view;
  if (task && !hidden && !busy && !$('destination').value) {  // the panel was closed and opened again
    fillForm({...task, trip: task.return ? 'round_trip' : 'one_way'});
  }
  if (view.located && !hidden && !busy) $('origin').value ||= task.origin;
  const form = readForm(), known = Boolean(form.origin || form.destination || form.date), gaps = known ? missing() : [];
  document.body.dataset.status = busy ? 'reading' : view.status;
  asked = gaps.map(key => QUESTIONS[key]).join(' ');
  $('prompt').textContent = running ? 'Searching' : asked || (known ? 'Anything to change?' : 'Where do you want to go?');
  $('request').placeholder = gaps.length ? 'Type or say the answer' : known ? 'Leave a day later, only Delta, under $400' : FIRST_HINT;
  $('request').disabled = $('read').disabled = $('mic').disabled = running || busy;
  $('left-out').hidden = !leftOut.length;
  $('left-out').textContent = `Not searchable yet, so left out: ${leftOut.join('; ')}.`;
  const guesses = [view.located && !hidden && `leaving from ${task.origin}, where Google says you are`, ...assumed].filter(Boolean);
  $('assumed').hidden = !guesses.length || !known || busy;
  $('assumed').textContent = `You did not say, so this assumes ${guesses.join(' and ')}. Tell me if that is wrong.`;
  $('summary').hidden = !known;
  $('summary-route').textContent = `${form.origin || (running ? 'Your city' : 'Somewhere')} to ${form.destination || 'somewhere'}`;
  $('summary-detail').textContent = [form.date && (form.return ? `${shortDay(form.date)} to ${shortDay(form.return)}` : shortDay(form.date)),
    roundTrip() ? 'round trip' : 'one way', ...filterWords(form.constraints)].filter(Boolean).join(', ');
  $('stop').hidden = !running;
  $('edit').hidden = $('new').hidden = running;
  $('edit').textContent = editing ? 'Hide details' : 'Edit details';
  $('edit').setAttribute('aria-expanded', editing);
  $('trip').hidden = !editing || running;
  $('outcome').hidden = view.status === 'idle' || hidden || busy;
  if (view.status === 'idle') return;
  $('message').textContent = view.message || '';
  $('message').dataset.status = view.status;
  $('progress').hidden = done;
  $('progress').replaceChildren(...progress(view).map(([text, ok]) => {
    const item = element('li', text, ok ? 'ok' : '');
    item.append(element('span', ok ? ' (checked)' : ' (not yet)', 'hidden'));
    return item;
  }));
  const detail = done ? `${task.return ? 'These are outbound flights; prices cover the round trip. ' : ''}Checked against ${filterWords(task.constraints || {}).length ? 'your route, dates and filters' : 'your route and dates'}.` : '';
  $('detail').hidden = !detail;
  $('detail').textContent = detail;
  $('results-bar').hidden = !done;
  showFlights();
  $('log').hidden = !view.steps?.length;
  $('steps').replaceChildren(...(view.steps || []).map(text => element('li', text)));
  $('corrected').hidden = !view.corrected;
  $('corrected').textContent = `${view.corrected} ${view.corrected === 1 ? 'choice was' : 'choices were'} rejected for not matching your trip.`;
}

function showFlights() {
  $('flights').replaceChildren(...sortFlights((view.flights || []).map(describeFlight), $('sort').value).map(flight => {
    const item = element('li', '', 'flight');
    if (!flight.price || !flight.leaves || !flight.arrives) { item.append(element('span', flight.label)); return item; }
    item.append(element('b', `${flight.leaves} to ${flight.arrives}`), element('b', flight.price),
      element('span', [flight.airline, flight.stops].filter(Boolean).join(', ')), element('span', flight.duration || ''));
    return item;
  }));
}
refresh();
show();
