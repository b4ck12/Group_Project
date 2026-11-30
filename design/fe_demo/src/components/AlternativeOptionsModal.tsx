import React, { useState } from 'react';
import { X, RefreshCw, Plus, MapPin, ShieldCheck } from 'lucide-react';
import { BackupOption } from '../types';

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
  const [extraNote, setExtraNote] = useState('');
  const [hasFetchedMore, setHasFetchedMore] = useState(false);

  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-2xl max-w-2xl w-full max-h-[85vh] flex flex-col overflow-hidden">
        <div className="px-6 py-4 bg-pureWhite border-b border-ash flex items-center justify-between">
          <div>
            <p className="text-[12px] font-medium text-terracotta">Điểm dự phòng gần đó</p>
            <h3 className="text-base font-medium text-ink">Đổi thay thế cho: {stopName}</h3>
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

        <div className="p-5 overflow-y-auto tm-scroll space-y-3.5 bg-canvas">
          {isLocked && (
            <div className="p-3 rounded-xl bg-pureWhite border border-[#dfd7c9] text-[13px] text-ink">
              Lịch trình đã khóa (v2). Chọn điểm mới sẽ tạo bản cập nhật v3 mà vẫn giữ lại lịch cũ.
            </div>
          )}

          <div className="space-y-2.5">
            {options.map((opt, idx) => (
              <div
                key={idx}
                className="p-4 rounded-xl border border-[#dfd7c9] bg-pureWhite hover:border-navy/40 transition-colors flex flex-col sm:flex-row gap-3 items-start sm:items-center justify-between"
              >
                <div className="space-y-1 flex-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="px-2.5 py-0.5 rounded-full bg-surface border border-ash text-[11px] font-mono font-medium text-navy">
                      Dự phòng #{idx + 1}
                    </span>
                    {opt.isIndoorBackup && (
                      <span className="px-2.5 py-0.5 rounded-full bg-moss/10 text-moss text-[11px] font-medium inline-flex items-center gap-1">
                        <ShieldCheck className="w-3 h-3" /> Có mái che
                      </span>
                    )}
                    {opt.cost && <span className="text-[12px] font-mono font-medium text-moss">{opt.cost}</span>}
                  </div>
                  <h4 className="text-[14px] font-medium text-ink">{opt.name}</h4>
                  <p className="text-[13px] text-graphite">{opt.reason}</p>
                  <p className="text-[12px] text-muted flex items-center gap-1">
                    <MapPin className="w-3.5 h-3.5 text-terracotta shrink-0" /> {opt.address}
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => onSelectReplacement(opt)}
                  className="h-9 px-3.5 rounded-xl bg-navy hover:bg-navy/90 text-pureWhite text-[12px] font-medium inline-flex items-center gap-1.5 shrink-0"
                >
                  <RefreshCw className="w-3.5 h-3.5" /> Chọn đổi ngay
                </button>
              </div>
            ))}
          </div>

          <div className="pt-3 border-t border-ash space-y-2">
            <label className="block text-[13px] font-medium text-ink">
              Chưa ưng các quán trên? Nhắn thêm yêu cầu để tìm quán khác gần đó:
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={extraNote}
                onChange={(e) => setExtraNote(e.target.value)}
                placeholder="Ví dụ: ưu tiên quán yên tĩnh, có điều hòa và trà thảo mộc"
                className="flex-1 h-10 px-3.5 text-[13px] rounded-xl border border-[#dfd7c9] bg-pureWhite text-ink placeholder:text-muted focus:outline-none focus:border-navy"
              />
              <button
                type="button"
                onClick={() => {
                  onFetchMore(extraNote || 'Ưu tiên địa điểm có mái che gần trung tâm');
                  setHasFetchedMore(true);
                  setExtraNote('');
                }}
                className="h-10 px-4 rounded-xl bg-moss text-pureWhite text-[13px] font-medium inline-flex items-center gap-1.5 shrink-0"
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
