import React, { useState } from 'react';
import { X, RefreshCw, Plus, MapPin, ShieldCheck, ExternalLink } from 'lucide-react';
import { BackupOption } from '../../types';
import { useTranslation } from '../../i18n/context.ts';

interface AlternativeOptionsModalProps {
  stopName: string;
  options: BackupOption[];
  isLocked: boolean;
  onSelectReplacement: (opt: BackupOption) => void;
  onFetchMore: (preferenceNote: string) => void;
  onClose: () => void;
}

export const AlternativeOptionsModal: React.FC<AlternativeOptionsModalProps> = ({
  stopName,
  options,
  isLocked,
  onSelectReplacement,
  onFetchMore,
  onClose,
}) => {
  const { t } = useTranslation();
  const [extraNote, setExtraNote] = useState('');
  const [hasFetchedMore, setHasFetchedMore] = useState(false);

  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-2xl max-w-2xl w-full max-h-[85vh] flex flex-col overflow-hidden">
        <div className="px-6 py-4 bg-pureWhite border-b border-ash flex items-center justify-between">
          <div>
            <p className="text-[12px] font-medium text-terracotta">{t('modals.backupSubtitle')}</p>
            <h3 className="text-base font-medium text-ink">{t('modals.backupTitlePrefix')} {stopName}</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-surface transition-colors"
            aria-label="Đóng rổ dự phòng"
          >
            <X className="w-5 h-5 text-graphite" />
          </button>
        </div>

        <div className="overflow-y-auto tm-scroll divide-y divide-[#dfd7c9] bg-pureWhite">
          {isLocked && (
            <div className="px-6 py-2.5 bg-canvas/60 text-[12.5px] text-ink">
              Đổi điểm sẽ cập nhật sang Bản 3.
            </div>
          )}

          {options.length === 0 && (
            <div className="px-6 py-6 text-center space-y-1.5 bg-pureWhite">
              <p className="text-[13.5px] font-medium text-ink">
                Chưa có điểm dự phòng sẵn cho chặng này
              </p>
              <p className="text-[12.5px] text-muted">
                Nhập tiêu chí bên dưới rồi bấm &quot;+ Gợi ý thêm&quot; để @TripMate tìm các địa điểm thật gần đây.
              </p>
            </div>
          )}

          {options.map((opt, idx) => (
            <div
              key={idx}
              className="px-6 py-4 hover:bg-canvas/50 transition-colors flex flex-col sm:flex-row gap-3 items-start sm:items-center justify-between"
            >
              <div className="space-y-1 flex-1">
                <div className="flex items-center gap-2 flex-wrap text-[12px]">
                  <span className="font-mono font-medium text-navy">
                    Dự phòng #{idx + 1}
                  </span>
                  {opt.isIndoorBackup && (
                    <span className="text-moss font-medium inline-flex items-center gap-1">
                      · <ShieldCheck className="w-3 h-3" /> {t('modals.backupIndoor')}
                    </span>
                  )}
                  {opt.cost && <span className="font-mono font-medium text-moss">· {opt.cost}</span>}
                </div>
                <h4 className="text-[14px] font-medium text-ink">{opt.name}</h4>
                <p className="text-[13px] text-graphite">{opt.reason}</p>
                <p className="text-[12px] text-muted flex flex-wrap items-center gap-1.5">
                  <MapPin className="w-3.5 h-3.5 text-terracotta shrink-0" />
                  <span>{opt.address || opt.name}</span>
                  <a
                    href={
                      typeof opt.lat === 'number' &&
                      typeof opt.lng === 'number' &&
                      Number.isFinite(opt.lat) &&
                      Number.isFinite(opt.lng) &&
                      (opt.lat !== 0 || opt.lng !== 0)
                        ? `https://www.google.com/maps/search/?api=1&query=${opt.lat.toFixed(6)},${opt.lng.toFixed(6)}`
                        : `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(
                            [opt.name, opt.address].filter(Boolean).join(', ')
                          )}`
                    }
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-navy hover:underline font-medium ml-1"
                  >
                    <span>Google Maps</span>
                    <ExternalLink className="w-3 h-3" />
                  </a>
                </p>
              </div>

              <button
                type="button"
                onClick={() => onSelectReplacement(opt)}
                className="h-9 px-3.5 rounded-[8px] bg-navy hover:bg-navy/90 text-pureWhite text-[12px] font-medium inline-flex items-center gap-1.5 shrink-0"
              >
                <RefreshCw className="w-3.5 h-3.5" /> {t('modals.backupSwapBtn')}
              </button>
            </div>
          ))}

          <div className="px-6 py-4 space-y-2 bg-canvas/40">
            <label className="block text-[13px] font-medium text-ink">
              {t('modals.backupPromptLabel')}
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={extraNote}
                onChange={(e) => setExtraNote(e.target.value)}
                placeholder={t('modals.backupPromptPlaceholder')}
                className="flex-1 h-10 px-3.5 text-[13px] rounded-[8px] border border-[#dfd7c9] bg-pureWhite text-ink placeholder:text-muted focus:outline-none focus:border-navy"
              />
              <button
                type="button"
                onClick={() => {
                  onFetchMore(extraNote || 'Ưu tiên địa điểm có mái che gần trung tâm');
                  setHasFetchedMore(true);
                  setExtraNote('');
                }}
                className="h-10 px-4 rounded-[8px] bg-moss text-pureWhite text-[13px] font-medium inline-flex items-center gap-1.5 shrink-0"
              >
                <Plus className="w-4 h-4" /> Gợi ý thêm
              </button>
            </div>
            {hasFetchedMore && (
              <p className="text-[12px] text-moss font-medium">
                Đã thêm quán mới vào danh sách trên.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
