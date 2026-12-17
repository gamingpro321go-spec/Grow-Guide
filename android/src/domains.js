// The app has three parts, and almost everything else keys off this file.
//
// Crops and livestock are the same shape underneath: something living that moves
// through stages, needs feeding and water at each one, and gets specific diseases.
// That let one guide schema and one set of screens serve both — only the words,
// icons and prompt change. Research is genuinely different and has its own screens.
//
// Note what is NOT here any more: a list of crops and animals to suggest. Shipping
// one meant every farmer in the country was nudged towards the same coconut and the
// same Jersey cow, regardless of their soil, water or state. Suggestions are now
// asked for against the farm the person actually described.

export const DOMAINS = ['farming', 'livestock', 'research'];

export const DOMAIN = {
  farming: {
    key: 'farming',
    label: 'Farming',
    icon: 'leaf',
    // What a "subject" is called in this domain.
    noun: 'crop',
    nounPlural: 'crops',
    searchPlaceholder: 'Any plant, tree or crop',
    searchTitle: 'Find a crop',
    // Tab labels for the two middle tabs.
    stagesTab: 'Stages',
    problemsTab: 'Problems',
    stagesTitle: 'Stages',
    problemsTitle: 'Problems',
    feedTitle: 'What to feed, most important first',
  },

  livestock: {
    key: 'livestock',
    label: 'Livestock',
    icon: 'livestock',
    noun: 'animal',
    nounPlural: 'animals',
    searchPlaceholder: 'Any animal, breed or bird',
    searchTitle: 'Find an animal',
    stagesTab: 'Care',
    problemsTab: 'Health',
    stagesTitle: 'Life stages',
    problemsTitle: 'Health',
    feedTitle: 'What to feed at this stage',
  },

  research: {
    key: 'research',
    label: 'Research',
    icon: 'flask',
    noun: 'idea',
    nounPlural: 'ideas',
    searchPlaceholder: 'What do you want to solve or make?',
    searchTitle: 'Start a study',
    stagesTab: 'Compare',
    problemsTab: 'Risks',
    stagesTitle: 'Compare',
    problemsTitle: 'Risks',
    suggest: [
      'A cheaper source of a nutrient I keep buying',
      'Natural pest control for what I grow',
      'Better fodder for my animals in summer',
      'Compost that breaks down faster',
      'A variety that handles less water',
      'Cut my feed or fertiliser cost',
    ],
  },
};

export const isGuideDomain = (d) => d === 'farming' || d === 'livestock';

// Minerals are shown by name in the farming guide; livestock feeds use the same
// element codes where a mineral matters (calcium for layers, for instance).
export const domainOf = (key) => DOMAIN[key] || DOMAIN.farming;
