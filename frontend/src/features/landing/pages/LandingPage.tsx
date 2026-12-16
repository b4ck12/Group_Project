import { useState } from 'react';
import { Button, Card } from '../../../components/ui/index.ts';
import { LanguageToggle } from '../../../i18n/index.tsx';
import { useTranslation } from '../../../i18n/context.ts';
import type { EventScope } from '../../../types/event.ts';

export interface LandingPageProps {
  onEnterDemo: (scope: EventScope) => void;
  onOpenAuth: (mode: 'login' | 'signup') => void;
}

/**
 * Landing Page & Hero Showcase (TASK-114).
 * Synchronized with design/fe_demo Warm Linen / Warm Sand / Deep Navy aesthetic.
 */
export function LandingPage({ onEnterDemo, onOpenAuth }: LandingPageProps) {
  const { t } = useTranslation();
  const [scope, setScope] = useState<EventScope>('VACATION');

  const steps = [
    { title: t('landing.step1Title'), desc: t('landing.step1Desc') },
    { title: t('landing.step2Title'), desc: t('landing.step2Desc') },
    { title: t('landing.step3Title'), desc: t('landing.step3Desc') },
  ];

  return (
    <div className="min-h-screen bg-[#faf7f2] text-[#182230] flex flex-col">
      <header className="h-[60px] px-5 sm:px-10 border-b border-[#e6dfd3] bg-[#ffffff] flex items-center justify-between gap-4">
        <div className="flex items-center gap-2 font-semibold text-[16px] text-[#12305c]">
          <span>{t('app.name')}</span>
        </div>
        <div className="flex items-center gap-2">
          <LanguageToggle />
          <Button variant="secondary" size="sm" onClick={() => onOpenAuth('signup')}>
            {t('nav.signup')}
          </Button>
          <Button variant="primary" size="sm" onClick={() => onOpenAuth('login')}>
            {t('nav.login')}
          </Button>
        </div>
      </header>

      <main className="flex-1 max-w-[1100px] w-full mx-auto px-5 sm:px-8 py-12 space-y-12">
        <section className="text-center space-y-5 max-w-3xl mx-auto">
          <div className="inline-flex items-center gap-1 p-1 rounded-[10px] bg-[#f4efe6] border border-[#dfd7c9]">
            <button
              type="button"
              onClick={() => setScope('VACATION')}
              className={`px-3.5 py-1.5 rounded-[8px] text-[13px] font-medium transition-colors ${
                scope === 'VACATION'
                  ? 'bg-[#12305c] text-[#ffffff]'
                  : 'text-[#52606d] hover:text-[#182230]'
              }`}
            >
              {t('landing.scopeVacation')}
            </button>
            <button
              type="button"
              onClick={() => setScope('DAY_HANGOUT')}
              className={`px-3.5 py-1.5 rounded-[8px] text-[13px] font-medium transition-colors ${
                scope === 'DAY_HANGOUT'
                  ? 'bg-[#12305c] text-[#ffffff]'
                  : 'text-[#52606d] hover:text-[#182230]'
              }`}
            >
              {t('landing.scopeDayHangout')}
            </button>
          </div>

          <h1 className="text-[32px] sm:text-[44px] font-semibold tracking-[-0.03em] leading-[1.15] text-[#182230]">
            {t('landing.heroTitle')}
          </h1>
          <p className="text-[15px] sm:text-[17px] text-[#3e4c59] leading-relaxed">
            {t('landing.heroSubtitle')}
          </p>

          <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
            <Button variant="primary" size="lg" onClick={() => onEnterDemo(scope)}>
              {t('landing.ctaStart')}
            </Button>
            <Button variant="secondary" size="lg" onClick={() => onOpenAuth('signup')}>
              {t('landing.ctaSignup')}
            </Button>
          </div>
        </section>

        <section className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {steps.map((step) => (
            <Card key={step.title} tone="pure" className="p-5 space-y-2">
              <h3 className="text-[15px] font-semibold text-[#12305c]">{step.title}</h3>
              <p className="text-[13.5px] text-[#3e4c59] leading-relaxed">{step.desc}</p>
            </Card>
          ))}
        </section>
      </main>
    </div>
  );
}
