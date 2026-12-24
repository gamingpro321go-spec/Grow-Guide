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
      },
      animation: {
        'fade-up': 'fadeUp 0.4s cubic-bezier(0.22, 1, 0.36, 1) both',
        'scale-in': 'scaleIn 0.22s cubic-bezier(0.22, 1, 0.36, 1) both',
        shimmer: 'shimmer 1.6s linear infinite',
        float: 'float 9s ease-in-out infinite',
        'pulse-soft': 'pulseSoft 2.4s ease-in-out infinite',
      },
    },
  },
  plugins: [],
}
