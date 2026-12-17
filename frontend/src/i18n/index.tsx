import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Check, ChevronDown, Globe } from 'lucide-react';
import {
  DICTIONARIES,
  I18nContext,
  resolveTranslationPath,
  useTranslation,
  type I18nContextValue,
  type Locale,
} from './context.ts';

const LOCALE_STORAGE_KEY = 'tripmate_locale';

const LANGUAGE_OPTIONS: { code: Locale; label: string; short: string; nativeNote: string }[] = [
  { code: 'vi', label: 'Tiếng Việt', short: 'VI', nativeNote: 'Việt Nam' },
  { code: 'en', label: 'English', short: 'EN', nativeNote: 'International' },
];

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
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [open]);

  const currentOption = LANGUAGE_OPTIONS.find((opt) => opt.code === locale) || LANGUAGE_OPTIONS[0];

  return (
    <div ref={containerRef} className={`relative inline-block ${className}`}>
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label="Chọn ngôn ngữ / Select language"
        style={
          compact
            ? { border: 0, background: 'transparent', boxShadow: 'none' }
            : { boxShadow: 'none' }
        }
        className={`inline-flex items-center gap-1.5 transition-colors ${
          compact
            ? 'h-9 px-2 text-[14px] font-medium text-[#182230] hover:text-[#12305c]'
            : 'h-9 px-3 rounded-[8px] border border-[#dfd7c9] bg-[#ffffff] hover:bg-[#f4efe6] text-[13px] font-medium text-[#182230]'
        }`}
      >
        <Globe className="w-3.5 h-3.5 text-[#52606d] shrink-0" />
        <span>{compact ? currentOption.short : currentOption.label}</span>
        <ChevronDown
          className={`w-3.5 h-3.5 text-[#52606d] transition-transform duration-150 ${
            open ? 'rotate-180' : ''
          }`}
        />
      </button>

      {open && (
        <div
          role="listbox"
          aria-label="Ngôn ngữ hiển thị"
          className="absolute right-0 mt-2 w-44 rounded-[10px] bg-[#ffffff] border border-[#dfd7c9] shadow-[0_8px_24px_rgba(24,34,48,0.08)] p-1 z-50 space-y-0.5"
        >
          {LANGUAGE_OPTIONS.map((opt) => {
            const isActive = opt.code === locale;
            return (
              <button
                key={opt.code}
                type="button"
                role="option"
                aria-selected={isActive}
                onClick={() => {
                  setLocale(opt.code);
                  setOpen(false);
                }}
                style={{
                  border: 0,
                  boxShadow: 'none',
                  background: isActive ? '#f4efe6' : 'transparent',
                }}
                className={`w-full px-2.5 py-2 rounded-[7px] text-left flex items-center justify-between gap-2 transition-colors hover:bg-[#faf7f2] ${
                  isActive ? 'text-[#12305c] font-semibold' : 'text-[#182230] font-normal'
                }`}
              >
                <div className="min-w-0">
                  <span className="block text-[13px] leading-tight">{opt.label}</span>
                  <span className="block text-[11px] text-[#52606d] leading-tight mt-0.5 font-normal">
                    {opt.short} · {opt.nativeNote}
                  </span>
                </div>
                {isActive && <Check className="w-3.5 h-3.5 text-[#12305c] shrink-0" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
