import { useEffect, useState, type ReactNode } from 'react';
import {
  DICTIONARIES,
  I18nContext,
  resolveTranslationPath,
  useTranslation,
  type I18nContextValue,
  type Locale,
} from './context.ts';

const LOCALE_STORAGE_KEY = 'tripmate_locale';

function getInitialLocale(fallback: Locale): Locale {
  try {
    const saved = localStorage.getItem(LOCALE_STORAGE_KEY);
    if (saved === 'vi' || saved === 'en') return saved;
  } catch {
    // Ignore storage access errors
  }
  return fallback;
}

/**
 * Lightweight Bilingual i18n Provider (Tiếng Việt & English).
 */
export function I18nProvider({
  initialLocale = 'vi',
  children,
}: {
  initialLocale?: Locale;
  children: ReactNode;
}) {
  const [locale, setLocaleState] = useState<Locale>(() => getInitialLocale(initialLocale));

  const setLocale = (next: Locale) => {
    setLocaleState(next);
    try {
      localStorage.setItem(LOCALE_STORAGE_KEY, next);
    } catch {
      // Ignore storage access errors
    }
  };

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const value: I18nContextValue = {
    locale,
    setLocale,
    toggleLocale: () => setLocale(locale === 'vi' ? 'en' : 'vi'),
    t: (key: string) => resolveTranslationPath(DICTIONARIES[locale], key),
  };

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function LanguageToggle({
  className = '',
  compact = false,
}: {
  className?: string;
  compact?: boolean;
}) {
  const { locale, setLocale } = useTranslation();
  return (
    <div
      role="group"
      aria-label="Chuyển ngôn ngữ / Switch language"
      className={`inline-flex items-center rounded-[8px] border border-[#dfd7c9] bg-[#ffffff] p-0.5 text-[11.5px] font-semibold ${className}`}
    >
      <button
        type="button"
        onClick={() => setLocale('vi')}
        aria-pressed={locale === 'vi'}
        className={`px-2 py-1 rounded-[6px] transition-colors ${
          locale === 'vi' ? 'bg-[#12305c] text-[#faf7f2]' : 'text-[#52606d] hover:text-[#182230]'
        }`}
      >
        {compact ? 'VI' : 'VI · Tiếng Việt'}
      </button>
      <button
        type="button"
        onClick={() => setLocale('en')}
        aria-pressed={locale === 'en'}
        className={`px-2 py-1 rounded-[6px] transition-colors ${
          locale === 'en' ? 'bg-[#12305c] text-[#faf7f2]' : 'text-[#52606d] hover:text-[#182230]'
        }`}
      >
        {compact ? 'EN' : 'EN · English'}
      </button>
    </div>
  );
}
