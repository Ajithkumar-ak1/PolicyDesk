const c = (n) => `rgb(var(--${n}) / <alpha-value>)`
/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        bg: c('bg'), surface: c('surface'), ink: c('ink'), muted: c('muted'), line: c('line'),
        brand: c('brand'), 'brand-ink': c('brand-ink'), hl: c('hl'), 'hl-ink': c('hl-ink'), tint: c('tint'),
        ok: c('ok'), 'ok-bg': c('ok-bg'), warn: c('warn'), 'warn-bg': c('warn-bg'), bad: c('bad'), 'bad-bg': c('bad-bg'),
      },
      fontFamily: {
        display: ['"Bricolage Grotesque Variable"', 'Georgia', 'serif'],
        sans: ['"Hanken Grotesk Variable"', 'system-ui', 'sans-serif'],
      },
      borderRadius: { '2xl': '1.125rem', '3xl': '2rem' },
      boxShadow: { lift: '0 40px 80px -40px rgba(30,30,120,.45)' },
    },
  },
  plugins: [],
}
