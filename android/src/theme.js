// One source of truth for colour, type and spacing.
// The scale follows Apple's Human Interface Guidelines so every screen in the app
// lines up on the same rhythm: 17pt body, hairline rules, inset grouped cards.

const GREEN = { light: '#19683C', dark: '#43D27C' };

export const LIGHT = {
  mode: 'light',
  // Grouped background sits *behind* cards, so cards read as raised paper.
  bg: '#F2F2F7',
  bgElevated: '#FFFFFF',
  card: '#FFFFFF',
  cardAlt: '#F9F9FB',
  ink: '#000000',
  ink2: '#3C3C43',
  mute: 'rgba(60,60,67,0.6)',
  faint: 'rgba(60,60,67,0.3)',
  line: 'rgba(60,60,67,0.18)',
  fill: 'rgba(118,118,128,0.12)',
  tint: GREEN.light,
  tintSoft: '#E6F2EA',
  onTint: '#FFFFFF',
  sun: '#C77700',
  bad: '#D70015',
  scrim: 'rgba(0,0,0,0.4)',
  shadow: '#000000',
  shadowOpacity: 0.08,
  barBg: '#F7F7F9',
};

export const DARK = {
  mode: 'dark',
  bg: '#000000',
  bgElevated: '#1C1C1E',
  card: '#1C1C1E',
  cardAlt: '#2C2C2E',
  ink: '#FFFFFF',
  ink2: '#EBEBF5',
  mute: 'rgba(235,235,245,0.6)',
  faint: 'rgba(235,235,245,0.3)',
  line: 'rgba(84,84,88,0.65)',
  fill: 'rgba(118,118,128,0.24)',
  tint: GREEN.dark,
  tintSoft: '#13291D',
  onTint: '#04150A',
  sun: '#FFB224',
  bad: '#FF453A',
  scrim: 'rgba(0,0,0,0.6)',
  shadow: '#000000',
  shadowOpacity: 0.4,
  barBg: '#161618',
};

// 4pt grid. Naming is by role, not size, so spacing stays consistent when tuned.
export const sp = { xs: 4, sm: 8, md: 12, lg: 16, xl: 20, xxl: 28, huge: 40 };

export const radius = { xs: 6, sm: 8, md: 12, lg: 16, xl: 22, pill: 999 };

// Apple's text styles. `lh` is line height, `ls` letter spacing — the tight
// tracking on large text is what makes big type look typeset rather than blown up.
export const type = {
  large:    { fontSize: 34, lineHeight: 41, fontWeight: '700', letterSpacing: 0.37 },
  display:  { fontSize: 40, lineHeight: 46, fontWeight: '700', letterSpacing: -0.6 },
  title1:   { fontSize: 28, lineHeight: 34, fontWeight: '700', letterSpacing: 0.36 },
  title2:   { fontSize: 22, lineHeight: 28, fontWeight: '700', letterSpacing: 0.35 },
  title3:   { fontSize: 20, lineHeight: 25, fontWeight: '600', letterSpacing: 0.38 },
  headline: { fontSize: 17, lineHeight: 22, fontWeight: '600', letterSpacing: -0.41 },
  body:     { fontSize: 17, lineHeight: 24, fontWeight: '400', letterSpacing: -0.41 },
  callout:  { fontSize: 16, lineHeight: 22, fontWeight: '400', letterSpacing: -0.32 },
  subhead:  { fontSize: 15, lineHeight: 20, fontWeight: '400', letterSpacing: -0.24 },
  footnote: { fontSize: 13, lineHeight: 18, fontWeight: '400', letterSpacing: -0.08 },
  caption:  { fontSize: 12, lineHeight: 16, fontWeight: '400', letterSpacing: 0 },
};

// A card lift that stays subtle on both platforms.
export function lift(c, level = 1) {
  return {
    shadowColor: c.shadow,
    shadowOpacity: c.shadowOpacity,
    shadowRadius: level * 10,
    shadowOffset: { width: 0, height: level * 3 },
    elevation: c.mode === 'dark' ? 0 : level * 2,
  };
}
