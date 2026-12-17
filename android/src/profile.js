// The grower's own details.
//
// There is no server behind this app — guides come straight from the Claude API with
// the user's own key — so the profile lives on the phone and "signing in" means
// claiming an identity locally, not authenticating against anything. If a backend is
// added later, the seam is here: swap `load`/`save` for API calls and keep the rest
// of the app untouched.
import { store } from './store';

const KEY = 'profile';

export const EXPERIENCE = [
  { value: 'new', label: 'Just starting' },
  { value: 'some', label: 'A few seasons' },
  { value: 'veteran', label: 'Many years' },
];

export const LAND_UNITS = ['acre', 'hectare', 'cent', 'guntha'];

// Water is the single biggest thing that decides whether a crop suits a farm,
// so it is asked for explicitly rather than inferred from the district.
export const WATER = [
  'Not sure', 'Borewell', 'Open well', 'Canal', 'River or stream',
  'Farm pond', 'Rain-fed only', 'Tanker',
];

export const IRRIGATION = [
  'Not sure', 'Drip', 'Sprinkler', 'Flood', 'Furrow', 'Hand watering', 'None',
];

export const EMPTY = {
  name: '',
  phone: '',
  village: '',
  district: 'Namakkal, Tamil Nadu',
  land: '',
  landUnit: 'acre',
  experience: 'some',
  soil: 'Not sure',
  water: 'Not sure',
  irrigation: 'Not sure',
  crops: [],
  animals: [],
  joinedAt: null,
  onboarded: false,
};

export const profileStore = {
  async load() {
    const p = await store.get(KEY, null);
    return { ...EMPTY, ...(p || {}) };
  },
  save(p) {
    return store.set(KEY, p);
  },
  clear() {
    return store.set(KEY, { ...EMPTY });
  },
};

// What the app calls the grower. Falls back to something warm rather than blank.
export function displayName(p) {
  return (p?.name || '').trim() || 'Farmer';
}

// The line under their name on the profile card.
export function farmLine(p) {
  const bits = [];
  if (p?.land) bits.push(`${p.land} ${p.landUnit}${Number(p.land) === 1 ? '' : 's'}`);
  if (p?.village) bits.push(p.village);
  else if (p?.district) bits.push(p.district);
  return bits.join(' · ');
}

// Greeting by time of day — small touch, but it makes the app feel like it
// knows the person rather than serving everyone the same screen.
export function greeting() {
  const h = new Date().getHours();
  if (h < 12) return 'Good morning';
  if (h < 17) return 'Good afternoon';
  return 'Good evening';
}
