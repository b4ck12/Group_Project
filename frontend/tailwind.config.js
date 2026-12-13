/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#faf7f2',
        surface: '#f4efe6',
        cream: '#f4efe6',
        pureWhite: '#ffffff',
        navy: '#12305c',
        teal: '#186c8e',
        ochre: '#d99726',
        terracotta: '#bf5431',
        moss: '#264e41',
        ash: '#e6dfd3',
        borderWarm: '#dfd7c9',
        ink: '#182230',
        graphite: '#3e4c59',
        muted: '#52606d',
        heart: '#e11d48',
      },
      fontFamily: {
        sans: ['"Be Vietnam Pro"', 'system-ui', 'sans-serif'],
        display: ['"Be Vietnam Pro"', 'system-ui', 'sans-serif'],
        mono: ['"Be Vietnam Pro"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      borderRadius: {
        pill: '9999px',
        modal: '16px',
        card: '12px',
        control: '8px',
      },
      boxShadow: {
        hairline: 'rgba(24, 34, 48, 0.08) 0px 0px 0px 1px',
        card: '0 1px 2px rgba(24, 34, 48, 0.04)',
        floating:
          'rgba(24, 34, 48, 0.08) 0px 0px 0px 1px, rgba(24, 34, 48, 0.12) 0px 8px 24px -4px',
      },
    },
  },
  plugins: [],
};
