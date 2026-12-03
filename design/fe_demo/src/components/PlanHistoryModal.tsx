import React from 'react';
import { X, History, CheckCircle2, CloudRain, Lock, ArrowRight } from 'lucide-react';
import { PlanVersionSnapshot, StopStatus } from '../types';

interface PlanHistoryModalProps {
  versions: PlanVersionSnapshot[];
  onClose: () => void;
}

const statusLabelMap: Record<StopStatus, { label: string; style: string }> = {
  INITIAL_PROPOSED: { label: 'Đề xuất ban đầu', style: 'bg-surface text-muted border-ash' },
  VOTING_OPEN: { label: 'Đang bình chọn', style: 'bg-surface text-ink border-[#dfd7c9]' },
  SELECTED_AFTER_VOTE: { label: 'Đã chọn (Bản 1)', style: 'bg-moss/10 text-moss border-moss/25' },
  FINALIZED_LOCKED: { label: 'Đã chốt (Bản 2)', style: 'bg-navy text-pureWhite border-navy' },
  ONGOING_ACTIVE: { label: 'Đang thực hiện', style: 'bg-surface text-navy border-[#dfd7c9]' },
  ADAPTED_ON_TRIP: { label: 'Điểm thay thế (Bản 3)', style: 'bg-moss text-pureWhite border-moss' },
  SKIPPED_ON_TRIP: { label: 'Bỏ qua khi mưa', style: 'bg-terracotta/10 text-terracotta border-terracotta/25 line-through' },
};

const planStatusLabelMap: Record<PlanVersionSnapshot['status'], string> = {
  VOTING: 'Đang chọn',
  FINALIZED: 'Đã chốt',
  ONGOING: 'Đang diễn ra',
};

export const PlanHistoryModal: React.FC<PlanHistoryModalProps> = ({ versions, onClose }) => {
  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-2xl max-w-4xl w-full max-h-[88vh] flex flex-col overflow-hidden">
        <div className="px-6 py-4 bg-pureWhite border-b border-ash flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-surface border border-ash text-navy flex items-center justify-center shrink-0">
              <History className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-base font-medium text-ink leading-tight">Nhật ký phiên bản lịch trình</h3>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-surface transition-colors text-graphite"
            aria-label="Đóng hộp thoại lịch sử"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="overflow-y-auto tm-scroll divide-y divide-[#dfd7c9] bg-pureWhite">
          {versions.map((ver, idx) => (
            <div key={ver.version} className="px-6 py-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <span
                    className={`px-2.5 py-0.5 rounded-[6px] text-[12px] font-mono font-medium ${
                      ver.status === 'ONGOING'
                        ? 'bg-terracotta/15 text-terracotta'
                        : ver.status === 'FINALIZED'
                        ? 'bg-navy text-pureWhite'
                        : 'bg-moss/15 text-moss'
                    }`}
                  >
                    Lịch trình {ver.version} · {planStatusLabelMap[ver.status]}
                  </span>
                  <h4 className="text-[14px] font-medium text-ink">{ver.stageLabel}</h4>
                </div>
                <span className="text-[12px] font-mono text-muted flex items-center gap-1">
                  {ver.status === 'FINALIZED' && <Lock className="w-3.5 h-3.5 text-navy" />}
                  {ver.status === 'ONGOING' && <CloudRain className="w-3.5 h-3.5 text-terracotta" />}
                  {ver.status === 'VOTING' && <CheckCircle2 className="w-3.5 h-3.5 text-moss" />}
                  {ver.createdAt}
                </span>
              </div>

              <p className="text-[13px] text-graphite">{ver.note}</p>

              <div className="border-t border-ash divide-y divide-ash">
                {ver.day1Summary.map((item, sIdx) => {
                  const badge = statusLabelMap[item.status] || statusLabelMap.INITIAL_PROPOSED;
                  return (
                    <div
                      key={sIdx}
                      className={`py-2 text-[13px] flex items-center justify-between gap-3 ${
                        item.status === 'SKIPPED_ON_TRIP' ? 'opacity-70' : ''
                      }`}
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <span className="font-mono text-[11px] text-muted shrink-0 w-24">{item.time}</span>
                        <span className={`font-medium truncate ${item.status === 'SKIPPED_ON_TRIP' ? 'line-through text-terracotta' : 'text-ink'}`}>
                          {item.name}
                        </span>
                      </div>
                      <span className={`px-2 py-0.5 rounded-[6px] border text-[11px] font-medium whitespace-nowrap ${badge.style}`}>
                        {badge.label}
                      </span>
                    </div>
                  );
                })}
              </div>

              {ver.rejectedCandidates && ver.rejectedCandidates.length > 0 && (
                <div className="pt-2 border-t border-ash">
                  <p className="text-[12px] font-medium text-muted mb-1">
                    Các lựa chọn không chốt ({ver.rejectedCandidates.length})
                  </p>
                  <ul className="text-[12px] text-graphite space-y-0.5 list-disc pl-4">
                    {ver.rejectedCandidates.map((r, rIdx) => (
                      <li key={rIdx}>{r}</li>
                    ))}
                  </ul>
                </div>
              )}

              {idx < versions.length - 1 && (
                <div className="flex items-center text-[11px] font-mono text-muted pt-1">
                  <ArrowRight className="w-3 h-3 mr-1 rotate-90" /> Bản kế tiếp (vẫn giữ bản này)
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
