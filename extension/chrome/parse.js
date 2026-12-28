// Turns a typed request into trip fields. The person checks them before searching.

const MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];
const DAYS = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];
const month = `(${MONTHS.map(name => `${name}|${name.slice(0, 3)}`).join('|')}|sept)\\.?`;
const END = `(?=\\s+(?:on|for|departing|leaving|today|tomorrow|this|next|in|with|under|nonstop|direct|round|return|returning|one|${DAYS.join('|')}|${month}\\s+\\d|\\d)|\\s*[,.;!?]|\\s*$)`;

export const iso = date => [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(n => String(n).padStart(2, '0')).join('-');
const addDays = (date, days) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);

function parseDate(text, today) {
  const start = addDays(today, 0);
  let match = text.match(/\b(\d{4})-(\d{2})-(\d{2})\b/);
  if (match) return valid(+match[1], match[2] - 1, +match[3]);
  if (/\btomorrow\b/i.test(text)) return addDays(start, 1);
  if (/\btoday\b/i.test(text)) return start;
  const first = text.match(new RegExp(`\\b${month}\\s+(\\d{1,2})(?:st|nd|rd|th)?\\b(?:,?\\s+(\\d{4}))?`, 'i'));
  const second = text.match(new RegExp(`\\b(\\d{1,2})(?:st|nd|rd|th)?\\s+(?:of\\s+)?${month}(?:,?\\s+(\\d{4}))?\\b`, 'i'));
  match = first ? [first[1], first[2], first[3]] : second ? [second[2], second[1], second[3]] : null;
  if (match) {
    const index = MONTHS.findIndex(name => name.startsWith(match[0].toLowerCase().slice(0, 3)));
    const date = valid(match[2] ? +match[2] : start.getFullYear(), index, +match[1]);
    return date && !match[2] && date < start ? valid(start.getFullYear() + 1, index, +match[1]) : date;
  }
  match = text.match(new RegExp(`\\b(?:on|this|next)\\s+(${DAYS.join('|')})\\b`, 'i'));
  if (match && !/\bnext\s/i.test(match[0])) {
    return addDays(start, (DAYS.indexOf(match[1].toLowerCase()) - start.getDay() + 7) % 7 || 7);
  }
  return null;  // "next Friday" means different days to different people, so ask
}

function valid(year, index, day) {
  const date = new Date(year, index, day);
  return date.getFullYear() === year && date.getMonth() === index && date.getDate() === day ? date : null;
}

export function parseRequest(text, today = new Date()) {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  const route = clean.match(new RegExp(`\\bfrom\\s+(.+?)\\s+to\\s+(.+?)${END}`, 'i')) ||
    clean.match(new RegExp(`^(?:(?:find|show|search|get|me|a|the|cheap|cheapest|nonstop|direct|one[- ]way|round[- ]?trip|flights?|for)\\s+)*(.+?)\\s+to\\s+(.+?)${END}`, 'i'));
  const date = parseDate(clean, today);
  const ignored = [
    [/\b(nonstop|non-stop|direct)\b/i, 'nonstop only'],
    [/\b(round[- ]?trip|return(?:ing)?)\b/i, 'return flights'],
    [/\b(under|below|less than|max(?:imum)?)\s*\$?\d/i, 'price limits'],
    [/\b(business|first)[- ]class\b/i, 'cabin class'],
    [/\b([2-9]|two|three|four|five)\s+(people|adults|passengers|travell?ers)\b/i, 'more than one passenger'],
  ].filter(([pattern]) => pattern.test(clean)).map(([, name]) => name);
  return {origin: route?.[1].trim() || '', destination: route?.[2].trim() || '', date: date ? iso(date) : '', ignored};
}

// Reads the description Google Flights gives each result. Falls back to the whole text.
export function describeFlight(label) {
  const read = pattern => label.match(pattern)?.[1]?.replace(/\s+/g, ' ').trim();
  const dollars = read(/From ([\d,]+) US dollars/i);
  return {
    price: dollars ? `$${dollars}` : read(/From (.+?)(?: round trip total)?\./i), airline: read(/flight with (.+?)\./i),
    stops: read(/\b(Nonstop|\d+ stops?)\b/i),
    leaves: read(/Leaves .+? at (\d{1,2}:\d{2}\s*[AP]M)/i), arrives: read(/arrives at .+? at (\d{1,2}:\d{2}\s*[AP]M)/i),
    duration: read(/Total duration (.+?)\./i), label: label.replace(/\s*Select flight\s*$/i, ''),
  };
}

const usd = price => /^(US)?\$/.test(price || '') ? Number(price.replace(/[^\d]/g, '')) : null;
// Google is not asked about price, and may not offer a hotel class, so the list is trimmed here.
export function trim(hotels, {max_price_usd: limit, stars = []}) {
  const shown = hotels.filter(hotel => !(limit && usd(hotel.price) > limit) &&
    (!stars.length || !hotel.stars || stars.includes(Number(hotel.stars[0]))));
  return {shown, hidden: hotels.length - shown.length};
}
export const sortHotels = (hotels, by) => by === 'price' ? hotels.toSorted((a, b) => (usd(a.price) ?? Infinity) - (usd(b.price) ?? Infinity) || 0) :
  by === 'rating' ? hotels.toSorted((a, b) => (Number(b.rating) || 0) - (Number(a.rating) || 0)) : hotels;

const minutes = {
  price: flight => Number(flight.price?.replace(/[^\d]/g, '')) || Infinity,
  duration: flight => (Number(flight.duration?.match(/(\d+) hr/)?.[1] || 0) * 60 + Number(flight.duration?.match(/(\d+) min/)?.[1] || 0)) || Infinity,
  leaves: flight => {
    const [, hour, minute, half] = flight.leaves?.match(/(\d+):(\d+)\s*([AP])/i) || [];
    return hour ? (hour % 12 + (half.toUpperCase() === 'P' ? 12 : 0)) * 60 + Number(minute) : Infinity;
  },
};
export const sortFlights = (flights, by) => minutes[by] ? flights.toSorted((a, b) => minutes[by](a) - minutes[by](b) || 0) : flights;
