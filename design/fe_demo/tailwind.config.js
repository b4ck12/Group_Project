/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  corePlugins: {
    preflight: false,
  },
  theme: {
    extend: {
      colors: {
        canvas: '#faf7f2',
        surface: '#f4efe6',
        cream: '#f4efe6',
        pureWhite: '#ffffff',
        navy: '#12305c',
        ochre: '#d99726',
        terracotta: '#bf5431',
        moss: '#264e41',
        ash: '#e6dfd3',
        ink: '#182230',
        graphite: '#3e4c59',
        muted: '#52606d',
        heart: '#e11d48'
      },
      fontFamily: {
        serif: ['"Be Vietnam Pro"', 'system-ui', 'sans-serif'],
        display: ['"Be Vietnam Pro"', 'system-ui', 'sans-serif'],
        sans: ['"Be Vietnam Pro"', 'system-ui', 'sans-serif'],
        mono: ['"Be Vietnam Pro"', 'system-ui', 'sans-serif']
      }
    },
  },
  plugins: [],
}
