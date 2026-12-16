/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        // Restrained agricultural palette: green, neutral, white.
        foundry: {
          50: '#f3f8f4',
          100: '#e3efe6',
          200: '#c7dfce',
          300: '#9cc5a9',
          400: '#6aa37d',
          500: '#47855c',
          600: '#346a47',
          700: '#2a543a',
          800: '#244430',
          900: '#1f3929',
        },
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
    },
  },
  plugins: [],
}
