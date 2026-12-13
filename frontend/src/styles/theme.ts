/**
 * TripMate AI Design Tokens (TASK-009)
 * Synchronized with docs/06-design/design-tokens.md, design/DESIGN.md, and design/fe_demo.
 */

export const themeTokens = {
  colors: {
    brand: {
      navy: '#12305c',
      teal: '#186c8e',
      ochre: '#d99726',
    },
    surface: {
      canvas: '#faf7f2',
      sand: '#f4efe6',
      pure: '#ffffff',
      border: '#dfd7c9',
      ash: '#e6dfd3',
    },
    content: {
      ink: '#182230',
      graphite: '#3e4c59',
      muted: '#52606d',
    },
    consensus: {
      moss: '#264e41',
      terracotta: '#bf5431',
      ochre: '#d99726',
      heart: '#e11d48',
    },
  },
  fontFamily: {
    sans: ['"Be Vietnam Pro"', 'system-ui', '-apple-system', 'sans-serif'],
    display: ['"Be Vietnam Pro"', 'system-ui', 'sans-serif'],
    mono: ['"Be Vietnam Pro"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
  },
  radius: {
    pill: '9999px',
    modal: '16px',
    card: '12px',
    control: '8px',
    sm: '4px',
  },
  shadow: {
    hairline: 'rgba(24, 34, 48, 0.08) 0px 0px 0px 1px',
    card: '0 1px 2px rgba(24, 34, 48, 0.04)',
    floating:
      'rgba(24, 34, 48, 0.08) 0px 0px 0px 1px, rgba(24, 34, 48, 0.12) 0px 8px 24px -4px',
  },
} as const;

export type ThemeTokens = typeof themeTokens;
