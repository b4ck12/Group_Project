import { createContext, useContext } from 'react';
import vi from '../locales/vi.json';
import en from '../locales/en.json';

export type Locale = 'vi' | 'en';

export const DICTIONARIES: Record<Locale, Record<string, unknown>> = {
  vi,
  en,
};

export function resolveTranslationPath(obj: Record<string, unknown>, key: string): string {
  const parts = key.split('.');
  let current: unknown = obj;
  for (const part of parts) {
    if (current && typeof current === 'object' && part in current) {
      current = (current as Record<string, unknown>)[part];
    } else {
      return key;
    }
  }
  return typeof current === 'string' ? current : key;
}

export interface I18nContextValue {
  locale: Locale;
  setLocale: (next: Locale) => void;
  toggleLocale: () => void;
  t: (key: string) => string;
}

export const I18nContext = createContext<I18nContextValue | null>(null);

export function useTranslation(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    return {
      locale: 'vi',
      setLocale: () => {},
      toggleLocale: () => {},
      t: (key: string) => resolveTranslationPath(vi, key),
    };
  }
  return ctx;
}
