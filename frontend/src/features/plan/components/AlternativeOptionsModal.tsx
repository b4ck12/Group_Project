import { useState } from 'react';
import { Button, Modal } from '../../../components/ui/index.ts';
import type { BackupOption } from '../../../types/consensus.ts';

export interface AlternativeOptionsModalProps {
  open: boolean;
  stopName: string;
  options: BackupOption[];
  isLocked: boolean;
  onSelectReplacement: (opt: BackupOption) => void;
  onFetchMore: (preferenceNote: string) => void;
  onClose: () => void;
}

/**
 * AlternativeOptionsModal (TASK-315).
 * 1-Click Backup Swap modal with Google Maps link & AI fetch-more input.
 */
export function AlternativeOptionsModal({
  open,
  stopName,
  options,
  isLocked,
  onSelectReplacement,
  onFetchMore,
  onClose,
}: AlternativeOptionsModalProps) {
  const [extraNote, setExtraNote] = useState('');

  return (
    <Modal open={open} title={`Đổi điểm dự phòng · ${stopName}`} onClose={onClose} maxWidthClass="max-w-2xl">
      <div className="space-y-3 max-h-[65vh] overflow-y-auto">
        {isLocked && (
          <div className="px-3 py-2 rounded-[8px] bg-[#faf7f2] border border-[#e6dfd3] text-[12.5px] text-[#182230]">
            Đổi điểm sẽ cập nhật lịch trình sang Bản 3.
          </div>
        )}

        <div className="divide-y divide-[#e6dfd3]">
          {options.map((opt) => (
            <div
              key={`${opt.option_index}-${opt.place_ref_id}`}
              className="py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
            >
              <div className="space-y-1 min-w-0">
                <div className="flex items-center gap-2 text-[12px] text-[#52606d]">
                  <span className="font-semibold text-[#12305c]">Dự phòng #{opt.option_index}</span>
                  <span>· {opt.distance_km.toFixed(1)} km</span>
                  <span>· {opt.estimated_cost.toLocaleString('vi-VN')}đ</span>
                </div>
                <h4 className="text-[14px] font-semibold text-[#182230]">{opt.place_name}</h4>
                <a
                  href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(opt.place_name)}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-block text-[12px] font-medium text-[#12305c] hover:underline"
                >
                  Google Maps
                </a>
              </div>

              <Button size="sm" onClick={() => onSelectReplacement(opt)}>
                Chọn đổi ngay
              </Button>
            </div>
          ))}
        </div>

        <div className="pt-3 border-t border-[#e6dfd3] space-y-2">
          <label className="block text-[12.5px] font-medium text-[#182230]">
            Nhắn thêm yêu cầu để tìm quán dự phòng khác gần đó:
          </label>
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={extraNote}
              onChange={(e) => setExtraNote(e.target.value)}
              placeholder="Ví dụ: ưu tiên quán yên tĩnh, có mái che..."
              className="flex-1 h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px] text-[#182230] focus:outline-none focus:border-[#12305c]"
            />
            <Button
              size="md"
              onClick={() => {
                onFetchMore(extraNote.trim() || 'Ưu tiên địa điểm có mái che gần trung tâm');
                setExtraNote('');
              }}
            >
              Gợi ý thêm
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
