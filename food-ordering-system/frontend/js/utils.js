export const money = (v) => 'RM ' + Number(v || 0).toFixed(2);

export function dateTime(v) {
  if (!v) return '';
  const d = new Date(String(v).replace(' ', 'T'));
  return d.toLocaleString('en-MY', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });
}

export const STATUS = {
  pending_payment: { label: 'Awaiting payment', tone: 'warn' },
  placed: { label: 'Order placed', tone: 'info' },
  preparing: { label: 'Preparing', tone: 'info' },
  ready: { label: 'Ready', tone: 'good' },
  completed: { label: 'Completed', tone: 'muted' },
  cancelled: { label: 'Cancelled', tone: 'bad' },
};

export const METHODS = [
  { id: 'ewallet', label: 'E-wallet', hint: 'Touch \'n Go, GrabPay, Boost' },
  { id: 'card', label: 'Credit or debit card', hint: 'Visa, Mastercard' },
  { id: 'online_banking', label: 'Online banking', hint: 'FPX' },
];

// Food emoji stand in for photos until the manager uploads one.
const EMOJI = [[/ice cream/i, '🍨'], [/salmon|fish/i, '🐟'], [/burger/i, '🍔'], [/fries/i, '🍟'], [/chicken|wing/i, '🍗'],
  [/noodle|\bmee\b/i, '🍜'], [/rice|nasi/i, '🍛'], [/salad/i, '🥗'], [/\btea\b|\bteh\b/i, '🍵'], [/juice|orange/i, '🍊'],
  [/water/i, '💧'], [/cake|chocolate/i, '🍰'], [/pudding|mango/i, '🍮']];
export const cssUrl = (u) => 'url("' + String(u).replace(/["\\\n]/g, encodeURIComponent) + '")';
// Real photos for dishes we have one for (see img/menu/CREDITS.md). A manager-uploaded image always wins.
const PHOTOS = [[/nasi lemak/i, 'nasi-lemak'], [/chicken chop/i, 'chicken-chop'], [/mee goreng/i, 'mee-goreng'],
  [/fried rice/i, 'fried-rice'], [/chicken wing/i, 'chicken-wings'], [/teh tarik/i, 'teh-tarik'],
  // Drop a JPG with these names into frontend/img/menu/ and it appears automatically (emoji stays until then).
  [/burger/i, 'beef-burger'], [/salmon/i, 'salmon-bowl'], [/fries/i, 'french-fries'], [/salad/i, 'garden-salad'],
  [/lemon tea/i, 'iced-lemon-tea'], [/orange juice/i, 'orange-juice'], [/water/i, 'mineral-water'],
  [/lava cake/i, 'lava-cake'], [/mango pudding/i, 'mango-pudding'], [/ice cream/i, 'vanilla-ice-cream']];
export function photoFor(item) {
  if (item.image_url) return item.image_url;
  const hit = PHOTOS.find(([re]) => re.test(item.name));
  return hit ? `img/menu/${hit[1]}.jpg` : null;
}
export function emojiFor(item) {
  const hit = EMOJI.find(([re]) => re.test(item.name));
  if (hit) return hit[1];
  return { Mains: '🍽️', 'Side Dishes': '🥘', Drinks: '🥤', Desserts: '🍨' }[item.category_name] || '🍴';
}

export function localDate(offsetDays = 0) {
  const d = new Date(); d.setDate(d.getDate() + offsetDays);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
export function dayLabel(offset) {
  if (offset === 0) return 'Today';
  if (offset === 1) return 'Tomorrow';
  const d = new Date(); d.setDate(d.getDate() + offset);
  return d.toLocaleDateString('en-MY', { weekday: 'short', day: 'numeric', month: 'short' });
}

export function debounce(fn, ms = 300) {
  let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

export const slotLabel = (s) => (s ? `${s.start} - ${s.end}` : '');
