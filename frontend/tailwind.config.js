/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Manrope', 'Inter', 'system-ui', 'sans-serif'],
        serif: ['Newsreader', 'Georgia', 'serif'],
      },
      colors: {
        rm: {
          bg: 'var(--rm-bg)',
          surface: 'var(--rm-surface)',
          primary: 'var(--rm-primary)',
          'primary-hover': 'var(--rm-primary-hover)',
          accent: 'var(--rm-accent)',
          text: 'var(--rm-text)',
          muted: 'var(--rm-text-muted)',
          border: 'var(--rm-border)',
        },
        forest: {
          50: '#F2F6F4',
          100: '#E2EBE6',
          200: '#C5D7CE',
          300: '#91B6A2',
          400: '#688578',
          600: '#2E5246',
          700: '#203B32',
          800: '#172D26',
          900: '#111815',
        },
      },
      boxShadow: {
        card: '0 1px 2px rgba(24, 35, 32, 0.04)',
        soft: '0 10px 30px -12px rgba(24, 35, 32, 0.14)',
      },
    },
  },
  plugins: [],
}
