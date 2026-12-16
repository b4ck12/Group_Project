import { useState, type ReactNode } from 'react';
import {
  DICTIONARIES,
  I18nContext,
  resolveTranslationPath,
  useTranslation,
  type I18nContextValue,
  type Locale,
} from './context.ts';

/**
 * Lightweight Bilingual i18n Provider (TASK-115: Tiếng Việt & English).
 */
export function I18nProvider({
  initialLocale = 'vi',
  children,
}: {
  initialLocale?: Locale;
  children: ReactNode;
}) {
  const [locale, setLocale] = useState<Locale>(initialLocale);

  const value: I18nContextValue = {
    locale,
    setLocale,
    toggleLocale: () => setLocale((prev) => (prev === 'vi' ? 'en' : 'vi')),
    t: (key: string) => resolveTranslationPath(DICTIONARIES[locale], key),
  };

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function LanguageToggle({ className = '' }: { className?: string }) {
  const { locale, toggleLocale } = useTranslation();
  return (
    <button
      type="button"
      onClick={toggleLocale}
      aria-label="Chuyển ngôn ngữ / Switch language"
      className={`h-9 px-3 rounded-[8px] border border-[#dfd7c9] bg-[#ffffff] hover:bg-[#f4efe6] text-[12.5px] font-medium text-[#182230] transition-colors ${className}`}
    >
      {locale === 'vi' ? 'VI · Tiếng Việt' : 'EN · English'}
    </button>
  );
}
