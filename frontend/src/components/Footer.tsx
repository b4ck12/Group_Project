import React from 'react';
import { useTranslation } from '../i18n/context.ts';

interface FooterProps {
  onEnterDemo: () => void;
  variant?: 'landing' | 'compact';
}

export const Footer: React.FC<FooterProps> = ({ onEnterDemo, variant = 'landing' }) => {
  const { t } = useTranslation();

  if (variant === 'compact') {
    return (
      <footer className="bg-[#f4efe6] border-t border-[#dfd7c9] px-6 py-4 text-[12.5px] text-[#52606d]">
        <div className="max-w-[1280px] mx-auto flex flex-wrap items-center justify-between gap-3">
          <span>&copy; 2026 TripMate · {t('footer.brandLede')}</span>
          <div className="flex flex-wrap items-center gap-5">
            <a href="/privacy.html" className="hover:text-[#182230] transition-colors">{t('footer.privacy')}</a>
            <a href="/terms.html" className="hover:text-[#182230] transition-colors">{t('footer.terms')}</a>
            <a href="/credits.html" className="hover:text-[#182230] transition-colors">{t('footer.credits')}</a>
          </div>
        </div>
      </footer>
    );
  }

  return (
    <footer className="footer closing ground-surface">
      <div className="wrap">
        <div className="closing__cta close--type">
            <div className="section-head" style={{ marginBottom: 0 }}>
              <h2 id="close-h">{t('footer.ctaTitle')}</h2>
              <p className="t-lead">
                {t('footer.ctaDesc')}
              </p>
            </div>
          <div className="btn-row">
            <button type="button" className="btn btn--primary" onClick={onEnterDemo}>
              {t('nav.createRoom')}
            </button>
          </div>
        </div>

        <div className="closing__links">
          <div className="grid">
            <div className="span-4 stack-4">
              <p className="footer__lede">{t('footer.brandLede')}</p>
            </div>
            <div className="span-2 start-6 footer__col">
              <h3>{t('footer.colExplore')}</h3>
              <ul>
                <li><a href="#workspace">{t('footer.explore1')}</a></li>
                <li><a href="#destinations">{t('footer.explore2')}</a></li>
                <li><a href="#features">{t('footer.explore3')}</a></li>
              </ul>
            </div>
            <div className="span-2 footer__col">
              <h3>{t('footer.colScope')}</h3>
              <ul>
                <li><a href="#workspace" onClick={onEnterDemo}>{t('footer.scope1')}</a></li>
                <li><a href="#spotlight">{t('footer.scope2')}</a></li>
                <li><a href="#destinations">{t('footer.scope3')}</a></li>
              </ul>
            </div>
            <div className="span-3 footer__col">
              <h3>{t('footer.colInfo')}</h3>
              <ul>
                <li><a href="/privacy.html">{t('footer.info1')}</a></li>
                <li><a href="/terms.html">{t('footer.info2')}</a></li>
                <li><a href="/credits.html">{t('footer.info3')}</a></li>
              </ul>
            </div>
          </div>

          <div className="footer__legal">
            <span>&copy; 2026 TripMate</span>
            <span className="flex items-center gap-4">
              <a href="/privacy.html">{t('footer.privacy')}</a>
              <a href="/terms.html">{t('footer.terms')}</a>
            </span>
            <a className="credits" href="/credits.html">
              {t('footer.credits')}
            </a>
          </div>
        </div>
      </div>
    </footer>
  );
};
