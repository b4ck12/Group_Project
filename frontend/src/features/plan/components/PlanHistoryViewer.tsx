import { Card, Modal } from '../../../components/ui/index.ts';
import type { PlanStageHistoryResponse } from '../../../types/plan.ts';

export interface PlanHistoryViewerProps {
  open: boolean;
  history: PlanStageHistoryResponse;
  onClose: () => void;
}

/**
 * PlanHistoryViewer (TASK-409).
 * Compares non-destructive 4-stage plan versions (v1 Initial -> v2 Finalized -> v3 Ongoing).
 */
export function PlanHistoryViewer({ open, history, onClose }: PlanHistoryViewerProps) {
  return (
    <Modal open={open} title="Lịch sử phiên bản kế hoạch (v1 → v2 → v3)" onClose={onClose} maxWidthClass="max-w-3xl">
      <div className="space-y-4 max-h-[70vh] overflow-y-auto">
        <div className="space-y-2">
          <h4 className="text-[13px] font-semibold text-[#12305c]">Chuỗi phiên bản bất biến</h4>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
            {history.version_chain.map((ver) => (
              <Card key={ver.id} tone="nested" className="p-3 space-y-1">
                <div className="flex items-center justify-between text-[12px]">
                  <span className="font-semibold text-[#182230]">v{ver.version_number}</span>
                  <span className="px-2 py-0.5 rounded-full bg-[#ffffff] border border-[#dfd7c9] text-[11px] font-medium text-[#264e41]">
                    {ver.status}
                  </span>
                </div>
                <p className="text-[12.5px] font-medium text-[#182230] truncate">{ver.title}</p>
                {ver.change_summary && (
                  <p className="text-[11.5px] text-[#52606d]">{ver.change_summary}</p>
                )}
              </Card>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Card tone="pure" className="p-3 space-y-1.5">
            <h5 className="text-[12.5px] font-semibold text-[#264e41]">
              Điểm đã chốt ({history.finalized_stops.length})
            </h5>
            {history.finalized_stops.map((s) => (
              <div key={s.id} className="text-[12.5px] text-[#3e4c59]">
                • {s.place_name}
              </div>
            ))}
          </Card>

          <Card tone="pure" className="p-3 space-y-1.5">
            <h5 className="text-[12.5px] font-semibold text-[#bf5431]">
              Thích ứng / Bỏ qua ({history.ongoing_stops.length + history.rejected_or_skipped_stops.length})
            </h5>
            {history.ongoing_stops.map((s) => (
              <div key={s.id} className="text-[12.5px] text-[#264e41]">
                ✓ Mới: {s.place_name}
              </div>
            ))}
            {history.rejected_or_skipped_stops.map((s) => (
              <div key={s.id} className="text-[12.5px] line-through text-[#bf5431]">
                ✕ {s.place_name} {s.change_reason ? `(${s.change_reason})` : ''}
              </div>
            ))}
          </Card>
        </div>
      </div>
    </Modal>
  );
}
