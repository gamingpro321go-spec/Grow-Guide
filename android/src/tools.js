// The calculators.
//
// Every one of these runs on the phone with no API call, which matters twice over:
// it costs the farmer nothing, and it works when there is no signal in the field.
//
// Each tool declares its inputs and a `run` that returns rows to display plus an
// optional honest note. Nothing here invents an agronomic constant quietly — where
// a figure is a rule of thumb it says so in the result.
//
// Deliberately absent: any medicine or chemical dosing calculator. Getting that
// wrong kills animals and people, and the right answer comes from a vet or the
// product label, not from arithmetic in an app.

const n = (v) => {
  const x = parseFloat(String(v ?? '').replace(/[^0-9.]/g, ''));
  return Number.isFinite(x) ? x : 0;
};

const round = (x, dp = 1) => {
  if (!Number.isFinite(x)) return '0';
  const r = Math.round(x * 10 ** dp) / 10 ** dp;
  return String(r);
};

// Acres are the unit most farmers here actually use, so everything converts to it.
const TO_ACRE = { acre: 1, hectare: 2.4711, cent: 0.01, guntha: 0.025 };

export const ACRE_UNITS = Object.keys(TO_ACRE);

/* ─────────────────────────── farming ─────────────────────────── */

const farming = [
  {
    key: 'plants',
    title: 'Plants per acre',
    what: 'How many plants fit, from your row and plant spacing',
    icon: 'stages',
    inputs: [
      { key: 'row', label: 'Distance between rows', unit: 'metres', value: '2' },
      { key: 'plant', label: 'Distance between plants', unit: 'metres', value: '2' },
      { key: 'area', label: 'Area', unit: 'acres', value: '1' },
    ],
    run: (v) => {
      const row = n(v.row), plant = n(v.plant), area = n(v.area);
      if (row <= 0 || plant <= 0) return { rows: [], note: 'Enter both spacings as more than zero.' };
      const perHa = 10000 / (row * plant);
      const perAcre = perHa / 2.4711;
      return {
        rows: [
          ['Plants per acre', round(perAcre, 0)],
          ['Plants in your area', round(perAcre * area, 0)],
          ['Plants per hectare', round(perHa, 0)],
        ],
        note: 'A square planting pattern. Triangular planting fits about 15% more, and borders and paths will take a little off.',
      };
    },
  },
  {
    key: 'fertiliser',
    title: 'Fertiliser per plant',
    what: 'Split a per-acre dose across your actual plants',
    icon: 'leaf',
    inputs: [
      { key: 'dose', label: 'Recommended dose', unit: 'kg per acre', value: '50' },
      { key: 'plants', label: 'Number of plants', unit: 'plants', value: '100' },
      { key: 'splits', label: 'Number of splits in the year', unit: 'times', value: '2' },
    ],
    run: (v) => {
      const dose = n(v.dose), plants = n(v.plants), splits = Math.max(1, n(v.splits));
      if (plants <= 0) return { rows: [], note: 'Enter how many plants you have.' };
      const perPlant = (dose * 1000) / plants;
      return {
        rows: [
          ['Per plant, per year', round(perPlant, 0) + ' g'],
          ['Per plant, each split', round(perPlant / splits, 0) + ' g'],
          ['Total for all plants', round(dose, 1) + ' kg'],
        ],
        note: 'Confirm the dose itself with your soil test or KVK — this only divides the dose you were given.',
      };
    },
  },
  {
    key: 'water',
    title: 'Irrigation water',
    what: 'How many litres a depth of watering needs',
    icon: 'drop',
    inputs: [
      { key: 'area', label: 'Area', unit: 'acres', value: '1' },
      { key: 'depth', label: 'Depth of water to apply', unit: 'mm', value: '25' },
      { key: 'eff', label: 'System efficiency', unit: '% (drip 90, sprinkler 75, flood 50)', value: '90' },
    ],
    run: (v) => {
      const area = n(v.area), depth = n(v.depth), eff = Math.min(100, Math.max(1, n(v.eff)));
      // 1 mm over 1 hectare is 10,000 litres.
      const litresNet = depth * 10000 * (area * 0.4047);
      const litresGross = litresNet / (eff / 100);
      return {
        rows: [
          ['Water the crop needs', round(litresNet, 0) + ' L'],
          ['Water you must pump', round(litresGross, 0) + ' L'],
          ['In tanker loads (5,000 L)', round(litresGross / 5000, 1)],
        ],
        note: 'Net need times your system efficiency. Flood irrigation wastes about half, which is why the pumped figure is higher.',
      };
    },
  },
  {
    key: 'seed',
    title: 'Seed needed',
    what: 'Seed quantity for your area, with a margin for failures',
    icon: 'leaf',
    inputs: [
      { key: 'rate', label: 'Seed rate', unit: 'kg per acre', value: '8' },
      { key: 'area', label: 'Area', unit: 'acres', value: '1' },
      { key: 'germ', label: 'Expected germination', unit: '%', value: '85' },
    ],
    run: (v) => {
      const rate = n(v.rate), area = n(v.area), germ = Math.min(100, Math.max(1, n(v.germ)));
      const base = rate * area;
      return {
        rows: [
          ['Seed at the stated rate', round(base, 2) + ' kg'],
          ['Allowing for germination', round(base / (germ / 100), 2) + ' kg'],
          ['Buy, with 10% spare', round((base / (germ / 100)) * 1.1, 2) + ' kg'],
        ],
        note: 'Germination below about 70% usually means old or badly stored seed — test a hundred seeds on a wet cloth before buying a lot.',
      };
    },
  },
  {
    key: 'income',
    title: 'Yield and income',
    what: 'What a harvest is worth after costs',
    icon: 'money',
    inputs: [
      { key: 'yield', label: 'Expected yield', unit: 'kg per acre', value: '2000' },
      { key: 'area', label: 'Area', unit: 'acres', value: '1' },
      { key: 'price', label: 'Price you expect', unit: '₹ per kg', value: '20' },
      { key: 'cost', label: 'Your total cost', unit: '₹ per acre', value: '25000' },
    ],
    run: (v) => {
      const y = n(v.yield), area = n(v.area), price = n(v.price), cost = n(v.cost);
      const gross = y * area * price;
      const total = cost * area;
      const profit = gross - total;
      return {
        rows: [
          ['Total harvest', round(y * area, 0) + ' kg'],
          ['Gross income', '₹' + round(gross, 0)],
          ['Total cost', '₹' + round(total, 0)],
          [profit >= 0 ? 'Profit' : 'Loss', '₹' + round(Math.abs(profit), 0)],
          ['Break-even price', '₹' + round(y > 0 ? cost / y : 0, 2) + ' per kg'],
        ],
        note: 'The break-even price is the number worth remembering — below it you lose money on every kilo you sell.',
      };
    },
  },
];

/* ─────────────────────────── livestock ─────────────────────────── */

// Gestation lengths are well-established averages, not guesses.
export const GESTATION = [
  { animal: 'Cow (cattle)', days: 283 },
  { animal: 'Buffalo', days: 310 },
  { animal: 'Goat', days: 150 },
  { animal: 'Sheep', days: 147 },
  { animal: 'Pig', days: 114 },
  { animal: 'Rabbit', days: 31 },
  { animal: 'Dog', days: 63 },
  { animal: 'Hen (egg incubation)', days: 21 },
  { animal: 'Duck (egg incubation)', days: 28 },
  { animal: 'Turkey (egg incubation)', days: 28 },
  { animal: 'Quail (egg incubation)', days: 17 },
];

const livestock = [
  {
    key: 'due',
    title: 'Due date',
    what: 'When a mating or a set of eggs is due',
    icon: 'check',
    inputs: [
      { key: 'animal', label: 'Animal', type: 'pick', options: GESTATION.map((g) => g.animal), value: 'Goat' },
      { key: 'date', label: 'Date of mating or setting', type: 'date', value: '' },
    ],
    run: (v) => {
      const entry = GESTATION.find((g) => g.animal === v.animal) || GESTATION[2];
      const start = v.date ? new Date(v.date) : new Date();
      if (Number.isNaN(start.getTime())) return { rows: [], note: 'Enter the date as day/month/year.' };
      const due = new Date(start.getTime() + entry.days * 86400000);
      const watch = new Date(due.getTime() - 7 * 86400000);
      const fmt = (d) => d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
      const left = Math.ceil((due - new Date()) / 86400000);
      return {
        rows: [
          ['Gestation', entry.days + ' days'],
          ['Due around', fmt(due)],
          ['Start watching from', fmt(watch)],
          ['Days from today', left >= 0 ? left + ' days' : 'already passed'],
        ],
        note: 'An average — a few days either side is normal. Separate the mother into a clean, quiet pen from the watch date.',
      };
    },
  },
  {
    key: 'feed',
    title: 'Daily feed',
    what: 'Dry matter, green fodder and concentrate for one animal',
    icon: 'leaf',
    inputs: [
      { key: 'weight', label: 'Body weight', unit: 'kg', value: '300' },
      { key: 'pct', label: 'Dry matter', unit: '% of body weight (2.5 is typical)', value: '2.5' },
      { key: 'milk', label: 'Milk yield, if milking', unit: 'litres per day', value: '0' },
      { key: 'count', label: 'Number of animals', unit: 'animals', value: '1' },
    ],
    run: (v) => {
      const w = n(v.weight), pct = n(v.pct), milk = n(v.milk), count = Math.max(1, n(v.count));
      const dm = w * (pct / 100);
      // A widely used field rule: roughly 400 g of concentrate per litre of milk,
      // on top of the maintenance ration.
      const conc = milk * 0.4;
      const green = dm * 0.6 / 0.2; // green fodder is roughly 20% dry matter
      const dry = dm * 0.4 / 0.9;   // dry fodder is roughly 90% dry matter
      return {
        rows: [
          ['Dry matter per animal', round(dm, 1) + ' kg'],
          ['Green fodder', round(green, 1) + ' kg'],
          ['Dry fodder (straw/hay)', round(dry, 1) + ' kg'],
          ['Concentrate for milk', round(conc, 2) + ' kg'],
          ['For all animals, green', round(green * count, 1) + ' kg'],
          ['For all animals, concentrate', round(conc * count, 2) + ' kg'],
        ],
        note: 'Rules of thumb used across Indian extension practice. Growing, pregnant and heavily milking animals need more — ask your vet to tune it.',
      };
    },
  },
  {
    key: 'waterneed',
    title: 'Daily water',
    what: 'How much clean water your animals need',
    icon: 'drop',
    inputs: [
      { key: 'kind', label: 'Animal', type: 'pick', value: 'Cattle (adult)', options: [
        'Cattle (adult)', 'Buffalo (adult)', 'Goat or sheep', 'Pig', 'Poultry (per bird)', 'Rabbit',
      ] },
      { key: 'count', label: 'How many', unit: 'animals', value: '5' },
      { key: 'hot', label: 'Hot weather?', type: 'toggle', value: 'yes' },
    ],
    run: (v) => {
      // Litres per head per day, typical ranges.
      const base = {
        'Cattle (adult)': [40, 60],
        'Buffalo (adult)': [50, 70],
        'Goat or sheep': [4, 8],
        'Pig': [10, 20],
        'Poultry (per bird)': [0.2, 0.35],
        'Rabbit': [0.3, 0.6],
      }[v.kind] || [40, 60];
      const count = Math.max(1, n(v.count));
      const hot = v.hot === 'yes';
      const low = base[0] * count * (hot ? 1.3 : 1);
      const high = base[1] * count * (hot ? 1.3 : 1);
      return {
        rows: [
          ['Per animal per day', round(base[0] * (hot ? 1.3 : 1), 1) + '–' + round(base[1] * (hot ? 1.3 : 1), 1) + ' L'],
          ['For all of them', round(low, 0) + '–' + round(high, 0) + ' L'],
          ['Trough to fill twice a day', round(high / 2, 0) + ' L each time'],
        ],
        note: hot
          ? 'Increased by about a third for hot weather. Milking animals drink far more — about 3 litres extra for every litre of milk.'
          : 'Milking animals drink about 3 litres extra for every litre of milk they give. Water should be clean and never run out.',
      };
    },
  },
  {
    key: 'space',
    title: 'Shed space',
    what: 'Floor and yard area your animals need',
    icon: 'pin',
    inputs: [
      { key: 'kind', label: 'Animal', type: 'pick', value: 'Cattle (adult)', options: [
        'Cattle (adult)', 'Buffalo (adult)', 'Goat or sheep', 'Pig', 'Poultry (deep litter)', 'Rabbit',
      ] },
      { key: 'count', label: 'How many', unit: 'animals', value: '5' },
    ],
    run: (v) => {
      // Covered area and open yard per head, in square metres.
      const base = {
        'Cattle (adult)': [3.5, 7],
        'Buffalo (adult)': [4, 8],
        'Goat or sheep': [1, 2],
        'Pig': [2, 3],
        'Poultry (deep litter)': [0.1, 0.1],
        'Rabbit': [0.3, 0.2],
      }[v.kind] || [3.5, 7];
      const count = Math.max(1, n(v.count));
      return {
        rows: [
          ['Covered shed per animal', round(base[0], 2) + ' m²'],
          ['Open yard per animal', round(base[1], 2) + ' m²'],
          ['Total covered shed', round(base[0] * count, 1) + ' m²'],
          ['Total open yard', round(base[1] * count, 1) + ' m²'],
        ],
        note: 'Standard extension figures. Crowding is the fastest way to spread disease, so build for the herd you expect, not the one you have.',
      };
    },
  },
  {
    key: 'fodder',
    title: 'Fodder plot needed',
    what: 'How much land to grow your own green fodder',
    icon: 'stages',
    inputs: [
      { key: 'need', label: 'Green fodder needed', unit: 'kg per day (all animals)', value: '100' },
      { key: 'yield', label: 'Fodder yield', unit: 'tonnes per acre per year', value: '40' },
    ],
    run: (v) => {
      const need = n(v.need), y = n(v.yield);
      if (y <= 0) return { rows: [], note: 'Enter the yield you expect per acre.' };
      const perYear = need * 365;
      const acres = perYear / (y * 1000);
      return {
        rows: [
          ['Fodder needed per year', round(perYear / 1000, 1) + ' tonnes'],
          ['Land needed', round(acres, 2) + ' acres'],
          ['With 20% spare', round(acres * 1.2, 2) + ' acres'],
        ],
        note: 'Napier hybrids yield roughly 40–80 tonnes an acre a year under irrigation; rain-fed fodder yields far less. Use your own figure if you have one.',
      };
    },
  },
  {
    key: 'milk',
    title: 'Milk income',
    what: 'What a milking animal earns after feed',
    icon: 'money',
    inputs: [
      { key: 'milk', label: 'Milk per day', unit: 'litres', value: '8' },
      { key: 'price', label: 'Price', unit: '₹ per litre', value: '35' },
      { key: 'feed', label: 'Feed cost', unit: '₹ per day', value: '150' },
      { key: 'count', label: 'Number of animals', unit: 'animals', value: '1' },
      { key: 'days', label: 'Days in milk per year', unit: 'days', value: '270' },
    ],
    run: (v) => {
      const milk = n(v.milk), price = n(v.price), feed = n(v.feed);
      const count = Math.max(1, n(v.count)), days = n(v.days);
      const perDay = (milk * price - feed) * count;
      return {
        rows: [
          ['Income per day', '₹' + round(milk * price * count, 0)],
          ['Feed cost per day', '₹' + round(feed * count, 0)],
          [perDay >= 0 ? 'Margin per day' : 'Loss per day', '₹' + round(Math.abs(perDay), 0)],
          ['Over the lactation', '₹' + round(perDay * days, 0)],
          ['Break-even milk price', '₹' + round(milk > 0 ? feed / milk : 0, 2) + ' per litre'],
        ],
        note: 'Feed is the big cost but not the only one — labour, veterinary care and breeding are on top of this.',
      };
    },
  },
  {
    key: 'eggs',
    title: 'Egg production',
    what: 'Laying rate and what the flock earns',
    icon: 'check',
    inputs: [
      { key: 'birds', label: 'Number of hens', unit: 'birds', value: '50' },
      { key: 'rate', label: 'Laying rate', unit: '% (how many lay each day)', value: '70' },
      { key: 'price', label: 'Price per egg', unit: '₹', value: '6' },
      { key: 'feed', label: 'Feed per bird', unit: 'g per day', value: '110' },
      { key: 'feedprice', label: 'Feed price', unit: '₹ per kg', value: '35' },
    ],
    run: (v) => {
      const birds = n(v.birds), rate = Math.min(100, n(v.rate));
      const price = n(v.price), feed = n(v.feed), fp = n(v.feedprice);
      const eggs = birds * (rate / 100);
      const feedKg = (birds * feed) / 1000;
      const income = eggs * price;
      const cost = feedKg * fp;
      return {
        rows: [
          ['Eggs per day', round(eggs, 0)],
          ['Eggs per month', round(eggs * 30, 0)],
          ['Feed per day', round(feedKg, 2) + ' kg'],
          ['Income per day', '₹' + round(income, 0)],
          ['Feed cost per day', '₹' + round(cost, 0)],
          [income - cost >= 0 ? 'Margin per day' : 'Loss per day', '₹' + round(Math.abs(income - cost), 0)],
        ],
        note: 'A good layer flock sustains 70–80%. A sudden drop usually means heat, water running out, a parasite load or a scare — check those before changing feed.',
      };
    },
  },
  {
    key: 'herd',
    title: 'Herd growth',
    what: 'How your numbers grow over the years',
    icon: 'livestock',
    inputs: [
      { key: 'females', label: 'Breeding females now', unit: 'animals', value: '10' },
      { key: 'litter', label: 'Young per birth', unit: 'animals', value: '1.6' },
      { key: 'perYear', label: 'Births per female per year', unit: 'times', value: '1.5' },
      { key: 'survive', label: 'Young surviving', unit: '%', value: '85' },
      { key: 'years', label: 'Years ahead', unit: 'years', value: '3' },
    ],
    run: (v) => {
      const f = n(v.females), litter = n(v.litter), per = n(v.perYear);
      const surv = Math.min(100, n(v.survive)) / 100, years = Math.min(10, Math.max(1, n(v.years)));
      const rows = [];
      let herd = f;
      for (let y = 1; y <= years; y++) {
        const born = herd * per * litter * surv;
        herd = herd + born;
        rows.push(['After year ' + y, round(herd, 0) + ' animals']);
      }
      return {
        rows: [['Starting breeding females', round(f, 0)], ...rows],
        note: 'Assumes every surviving young animal is kept and about half become breeders. Real herds grow more slowly once you sell, cull and lose some.',
      };
    },
  },
];

export const TOOLS = { farming, livestock };

export function toolsFor(domain) {
  return TOOLS[domain] || TOOLS.farming;
}

export { n as toNumber, round as roundTo, TO_ACRE };
