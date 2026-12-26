/**
 * The colours and icons of categories and groups. The server only keeps their keys (ft/looks.py has the same ones).
 * Uses the globals of app.js (appData, escapeHtml, usesNotion).
 */
const COLORS = {
  green: '#2f9e64',
  teal: '#12a0a8',
  blue: '#3b82d6',
  indigo: '#5b6ee0',
  purple: '#8b5cd6',
  pink: '#d9488b',
  red: '#e0525f',
  orange: '#e06a2c',
  amber: '#c98a12',
  olive: '#7f8f1f',
  brown: '#b8693d',
  gray: '#7d8697',
};
const ICONS = {
  cart: '<circle cx="9" cy="20" r="1.2"/><circle cx="18" cy="20" r="1.2"/><path d="M2 3h3l2.6 12.4h11L21 7H6"/>',
  bag: '<path d="M6 8h12l1 13H5L6 8zM9 8V6a3 3 0 0 1 6 0v2"/>',
  train: '<rect x="5" y="3" width="14" height="14" rx="3"/><path d="M5 11h14M8 21l2-4M16 21l-2-4"/>',
  send: '<path d="M3 11.5L21 4l-6 17-3.6-7.4L3 11.5z"/>',
  glass: '<path d="M5 4h14l-7 8-7-8zM12 12v8M8 20h8"/>',
  receipt: '<path d="M5 3h14v18l-3-2-2 2-2-2-2 2-2-2-3 2V3zM9 8h6M9 12h6"/>',
  house: '<path d="M3 11l9-8 9 8v10h-6v-6H9v6H3V11z"/>',
  dumbbell: '<path d="M6 7v10M3 9.5v5M18 7v10M21 9.5v5M6 12h12"/>',
  heart: '<path d="M12 20S4 15 4 9a4 4 0 0 1 8-1.6A4 4 0 0 1 20 9c0 6-8 11-8 11z"/>',
  chart: '<path d="M3 17l6-6 4 4 8-9M15 6h6v6"/>',
  card: '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M3 10.5h18"/>',
  fork: '<path d="M7 3v18M4 3v5a3 3 0 0 0 6 0V3M17 21v-7M17 14c-2 0-3-2-3-5s1.5-6 3-6v11z"/>',
  cup: '<path d="M4 9h13v6a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5V9zM17 10h1.500a2.5 2.5 0 0 1 0 5H17M8 3v3M12 3v3"/>',
  car: '<path d="M3 17v-5l2.5-6h13L21 12v5H3zM3 12h18M6 17v2.500M18 17v2.500M7 14.500h.01M17 14.500h.01"/>',
  fuel: '<path d="M4 21V5a2 2 0 0 1 2-2h6a2 2 0 0 1 2 2v16M3 21h12M4 10h10M14 13h2a2 2 0 0 1 2 2v2a1.5 1.5 0 0 0 3 0V9l-3-3"/>',
  plane: '<path d="M10.5 13.500L3 16v-2l7.5-5V4.500a1.5 1.5 0 0 1 3 0V9l7.5 5v2l-7.5-2.500V18l2.5 2v1.500L12 20.5 8 21.500V20l2.5-2v-4.500z"/>',
  bed: '<path d="M3 5v14M3 16h18v3M21 16v-3a3 3 0 0 0-3-3h-7v6M7 12.500h.01"/>',
  shirt: '<path d="M8 3L3 6l2 5 2-1v11h10V10l2 1 2-5-5-3a4 4 0 0 1-8 0z"/>',
  laptop: '<rect x="4" y="5" width="16" height="11" rx="2"/><path d="M2 20h20"/>',
  phone: '<rect x="7" y="2" width="10" height="20" rx="2.5"/><path d="M11 18.500h2"/>',
  bolt: '<path d="M13 2L5 14h6l-1 8 8-12h-6l1-8z"/>',
  drop: '<path d="M12 3s6.5 7 6.5 11.500a6.5 6.5 0 0 1-13 0C5.5 10 12 3 12 3z"/>',
  film: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9l5 3-5 3V9z"/>',
  music: '<circle cx="7" cy="18" r="2.5"/><circle cx="17" cy="16" r="2.5"/><path d="M9.5 18V6l10-2v12"/>',
  game: '<rect x="2" y="7" width="20" height="11" rx="5.5"/><path d="M8 10.500v4M6 12.500h4M15.5 11.500h.01M18 13.500h.01"/>',
  book: '<path d="M12 6c-2-1.5-5-2-9-2v14c4 0 7 .5 9 2 2-1.5 5-2 9-2V4c-4 0-7 .5-9 2zM12 6v14"/>',
  gift: '<path d="M4 12h16v9H4zM3 8h18v4H3zM12 8v13M12 8S9 3 7 5s5 3 5 3 3-5 5-3-5 3-5 3"/>',
  child: '<circle cx="12" cy="12" r="9"/><path d="M8.5 14.500a4.5 4.5 0 0 0 7 0M9 10h.01M15 10h.01"/>',
  paw: '<path d="M12 12c-3 0-5.5 3-5.5 5.500S9 20 12 20s5.5 0 5.5-2.500S15 12 12 12z"/><path d="M5 10.500v.01M9.5 6v.01M14.5 6v.01M19 10.500v.01" stroke-width="3.5"/>',
  wrench: '<path d="M14.5 6.500a4.5 4.5 0 0 1 6-1L17.5 8.500l1 2 2 .5 1-1a4.5 4.5 0 0 1-6 4L8 21.5 3.5 17l7.5-7.500a4.5 4.5 0 0 1 3.5-3z"/>',
  pill: '<rect x="2" y="8" width="20" height="8" rx="4" transform="rotate(-45 12 12)"/><path d="M9.2 9.200l5.6 5.6"/>',
  scissors: '<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><path d="M8 7.500L20 18M8 16.500L20 6"/>',
  coins: '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
  shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z"/>',
  star: '<path d="M12 3l2.7 5.8 6.3.8-4.6 4.4 1.2 6.300L12 17.2 6.4 20.3 7.6 14 3 9.600l6.3-.8L12 3z"/>',
};
/** The first categories of the app, and other usual names. Any other one has its first letter, and a colour that depends on its name. */
const NAMED_LOOKS = {
  Grocery: ['green', 'cart'],
  Shopping: ['pink', 'bag'],
  Transportation: ['blue', 'train'],
  Travel: ['teal', 'send'],
  Entertainment: ['purple', 'glass'],
  Bills: ['amber', 'receipt'],
  Home: ['brown', 'house'],
  Gym: ['orange', 'dumbbell'],
  Wellness: ['red', 'heart'],
  Investment: ['indigo', 'chart'],
  Debts: ['gray', 'card'],
  Groceries: ['green', 'cart'],
  Dining: ['orange', 'fork'],
  Restaurants: ['orange', 'fork'],
  Coffee: ['brown', 'cup'],
  Transit: ['blue', 'train'],
  Car: ['indigo', 'car'],
  Fuel: ['red', 'fuel'],
  Flights: ['teal', 'plane'],
  Clothing: ['pink', 'shirt'],
  Tech: ['gray', 'laptop'],
  Rent: ['brown', 'house'],
  Subscriptions: ['indigo', 'music'],
  Pharmacy: ['red', 'pill'],
  Health: ['red', 'heart'],
  Gifts: ['pink', 'gift'],
  Pets: ['amber', 'paw'],
};
const TINTS = ['blue', 'purple', 'teal', 'amber', 'pink', 'green', 'orange', 'brown'];
const OTHER_LOOK = [COLORS.gray, '<path d="M5 12h.01M12 12h.01M19 12h.01"/>'];

const nameLook = (name) => NAMED_LOOKS[name] || [TINTS[[...name].reduce((n, c) => (n * 31 + c.codePointAt(0)) % 9973, 7) % TINTS.length], 'letter'];
const letterIcon = (name) => `<text x="12" y="18.5" text-anchor="middle" font-size="19" font-weight="700" fill="currentColor" stroke="none">${escapeHtml([...(name.trim() || '?')][0].toUpperCase())}</text>`;
/** [colour, drawing] of some keys, as `badge` wants it. */
const drawLook = (name, color, icon) => { const [c, i] = nameLook(name); return [COLORS[color] || COLORS[c], ICONS[icon || i] || letterIcon(name)]; };
/** The keys that a category or a group has now: {color, icon}. */
const keysOf = (name, x) => { const [color, icon] = nameLook(name); return { color: (x && x.color) || color, icon: (x && x.icon) || icon }; };

const categoryNamed = (name) => appData.categories.find(c => c.category === name) || appData.archived.categories.find(c => c.category === name);
function lookOf(category) {
  if (!category || category === 'Uncategorized') return OTHER_LOOK;
  if (usesNotion() && !NAMED_LOOKS[category]) return OTHER_LOOK;
  const { color, icon } = keysOf(category, categoryNamed(category));
  return drawLook(category, color, icon);
}
