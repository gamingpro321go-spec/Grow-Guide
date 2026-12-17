// Shared option lists.
//
// The crop and animal suggestion lists that used to live here are gone on purpose:
// what to grow depends on soil, water and state, so it is asked for per farm rather
// than shipped as a default.

export const SOILS = [
  'Not sure', 'Red soil', 'Black soil', 'Sandy soil', 'Clay soil', 'Laterite soil', 'Alluvial soil',
];


export const DEFAULT_LOC = 'Namakkal, Tamil Nadu';

// Colour cue for each kind of problem, resolved against the theme at use site.
export const PROBLEM_TONE = {
  fungal: 'sun',
  bacterial: 'bad',
  viral: 'bad',
  pest: 'sun',
  deficiency: 'tint',
  disorder: 'mute',
};
