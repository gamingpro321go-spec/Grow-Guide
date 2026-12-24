/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        foundry: {
          50: '#f0f9f3',
          100: '#daf0e1',
          200: '#b7e0c5',
          300: '#86c89e',
          400: '#53aa74',
          500: '#318d56',
          600: '#227143',
          700: '#1c5a36',
          800: '#18482d',
          900: '#143b25',
          950: '#0a2114',
        },
        // Tilled earth: the ground every page stands on.
        soil: {
          50: '#faf6f1',
          100: '#f0e6da',
          200: '#e0cbb3',
          300: '#cbab86',
          400: '#b58a60',
          500: '#a0714a',
          600: '#8a5c3d',
          700: '#6f4833',
          800: '#573a2b',
          900: '#3f2b20',
          950: '#271a14',
        },
        // Ripe wheat / late-afternoon field light.
        harvest: {
          50: '#fdf8ed',
          100: '#faeecd',
          200: '#f4da97',
          300: '#edc062',
          400: '#e7a63c',
          500: '#d9871f',
          600: '#bc661a',
          700: '#9c4918',
          800: '#7f3a19',
          900: '#683118',
          950: '#3b180a',
        },
      },
      fontFamily: {
        sans: [
          'Inter',
          '-apple-system',
          'BlinkMacSystemFont',
          'SF Pro Display',
          'ui-sans-serif',
          'system-ui',
          'sans-serif',
        ],
        mono: ['JetBrains Mono', 'SF Mono', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
      boxShadow: {
        apple:
          '0 1px 2px rgba(15, 23, 18, 0.04), 0 4px 16px -4px rgba(15, 23, 18, 0.06), inset 0 1px 0 rgba(255, 255, 255, 0.8)',
        'apple-lg':
          '0 2px 6px rgba(15, 23, 18, 0.05), 0 16px 40px -12px rgba(15, 23, 18, 0.14), inset 0 1px 0 rgba(255, 255, 255, 0.9)',
        'apple-pill':
          '0 1px 2px rgba(15, 23, 18, 0.05), inset 0 1px 0 rgba(255, 255, 255, 0.9)',
        glow: '0 6px 20px -6px rgba(34, 113, 67, 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.25)',
        // A furrow pressed into the page.
        furrow:
          'inset 0 1px 2px rgba(39, 26, 20, 0.18), inset 0 -1px 0 rgba(255, 255, 255, 0.35)',
        soil: '0 8px 24px -10px rgba(87, 58, 43, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.55)',
      },
      transitionTimingFunction: {
        spring: 'cubic-bezier(0.22, 1, 0.36, 1)',
      },
      keyframes: {
        fadeUp: {
          '0%': { opacity: '0', transform: 'translateY(8px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
        scaleIn: {
          '0%': { opacity: '0', transform: 'scale(0.96)' },
          '100%': { opacity: '1', transform: 'scale(1)' },
        },
        shimmer: {
          '0%': { backgroundPosition: '-200% 0' },
          '100%': { backgroundPosition: '200% 0' },
        },
        float: {
          '0%, 100%': { transform: 'translateY(0px) scale(1)' },
          '50%': { transform: 'translateY(-14px) scale(1.04)' },
        },
        pulseSoft: {
          '0%, 100%': { opacity: '1' },
          '50%': { opacity: '0.45' },
        },
        // Stalks bending in the field breeze.
        sway: {
          '0%, 100%': { transform: 'rotate(-3.5deg)' },
          '50%': { transform: 'rotate(3.5deg)' },
        },
        // A seedling pushing up out of the soil.
        sprout: {
          '0%': { transform: 'translateY(6px) scaleY(0.6)', opacity: '0' },
          '60%': { transform: 'translateY(-1px) scaleY(1.04)', opacity: '1' },
          '100%': { transform: 'translateY(0) scaleY(1)', opacity: '1' },
        },
        // Loose crumbs of earth kicked up by the worm.
        crumb: {
          '0%': { transform: 'translate(0, 0) scale(0.4)', opacity: '0' },
          '35%': { opacity: '0.9' },
          '100%': { transform: 'translate(var(--crumb-x, 6px), -9px) scale(1)', opacity: '0' },
        },
        // Clouds drifting over the back forty.
        drift: {
          '0%': { transform: 'translateX(-12%)' },
          '100%': { transform: 'translateX(112%)' },
        },
      },
      animation: {
        'fade-up': 'fadeUp 0.4s cubic-bezier(0.22, 1, 0.36, 1) both',
        'scale-in': 'scaleIn 0.22s cubic-bezier(0.22, 1, 0.36, 1) both',
        shimmer: 'shimmer 1.6s linear infinite',
        float: 'float 9s ease-in-out infinite',
        'pulse-soft': 'pulseSoft 2.4s ease-in-out infinite',
        sway: 'sway 3.8s ease-in-out infinite',
        'sway-slow': 'sway 6.2s ease-in-out infinite',
        sprout: 'sprout 0.7s cubic-bezier(0.22, 1, 0.36, 1) both',
        crumb: 'crumb 1.6s ease-out infinite',
        drift: 'drift 34s linear infinite',
      },
    },
  },
  plugins: [],
}
