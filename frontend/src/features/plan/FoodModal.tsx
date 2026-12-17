import React from 'react';
import { Utensils, X, MapPin, ExternalLink } from 'lucide-react';
import { Stop } from '../../types';
import { useTranslation } from '../../i18n/context.ts';

interface FoodModalProps {
  stop: Stop;
  onClose: () => void;
}

export const FoodModal: React.FC<FoodModalProps> = ({ stop, onClose }) => {
  const { t } = useTranslation();
  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite w-full max-w-lg rounded-2xl border border-[#dfd7c9] p-6 relative">
        <button
          type="button"
          onClick={onClose}
          className="absolute top-4 right-4 p-1.5 rounded-lg text-muted hover:text-ink hover:bg-surface"
        >
          <X className="w-4 h-4" />
        </button>

        <div className="flex items-center gap-2 mb-1 text-muted text-[12px] font-medium">
          <Utensils className="w-3.5 h-3.5 text-terracotta" />
          <span>{t('modals.foodSubtitle')}</span>
        </div>
        <h3 className="text-lg font-medium text-ink tracking-tight">{stop.name}</h3>
        <p className="text-[13px] text-muted mt-0.5 flex flex-wrap items-center gap-2">
          <span>{stop.address}</span>
          {stop.address && (
            <a
              href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent([stop.name, stop.address].filter(Boolean).join(', '))}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-[12px] font-medium text-navy hover:underline"
            >
              <MapPin className="w-3 h-3" />
              <span>Google Maps</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          )}
        </p>

        <div className="my-5 border-y border-ash divide-y divide-ash">
          {stop.dishes && stop.dishes.map((dish, i) => (
            <div key={i} className="py-3 flex items-start justify-between gap-3">
              <div>
                <h5 className="font-medium text-[14px] text-ink">{dish.name}</h5>
                <p className="text-[12px] text-graphite mt-0.5">{dish.note}</p>
              </div>
              <span className="font-mono font-medium text-[13px] text-navy shrink-0">{dish.price}</span>
            </div>
          ))}
        </div>

        <button
          type="button"
          onClick={onClose}
          className="w-full h-10 rounded-xl bg-navy hover:bg-navy/90 text-pureWhite font-medium text-[13px] transition-colors"
        >
          {t('modals.foodConfirm')}
        </button>
      </div>
    </div>
  );
};
