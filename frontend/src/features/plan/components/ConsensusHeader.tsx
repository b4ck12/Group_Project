import { Button } from '../../../components/ui/index.ts';
import { useTranslation } from '../../../i18n/context.ts';

export interface ConsensusHeaderProps {
  title: string;
  isHost: boolean;
  isFinalLocked: boolean;
  planVersionLabel: string;
  onFinalLock: () => void;
  onExportPdf: () => void;
  onExportIcs: () => void;
  onOpenHistory: () => void;
}

/**
 * ConsensusHeader (TASK-316).
 * Host-only Final Lock button + balanced equal-weight Xuất PDF and Lưu lịch (.ics) buttons.
 */
export function ConsensusHeader({
  title,
  isHost,
  isFinalLocked,
  planVersionLabel,
  onFinalLock,
  onExportPdf,
  onExportIcs,
  onOpenHistory,
}: ConsensusHeaderProps) {
  const { t } = useTranslation();

  return (
    <div className="border-b border-[#e6dfd3] bg-[#ffffff] shrink-0">
      <div className="h-[48px] px-3.5 flex items-center justify-between gap-2">
        <h3 className="text-[14px] font-semibold text-[#182230] truncate">{title}</h3>
        <div className="flex items-center gap-1.5 shrink-0">
          <Button size="sm" variant="ghost" onClick={onOpenHistory}>
            Lịch sử ({planVersionLabel})
          </Button>
          {!isFinalLocked && (
            <Button size="sm" disabled={!isHost} onClick={onFinalLock}>
              {isHost ? t('plan.finalLock') : 'Chỉ Host'}
            </Button>
          )}
        </div>
      </div>

      {isFinalLocked && (
        <div className="px-3.5 py-2 border-t border-[#e6dfd3] bg-[#264e41]/5 flex flex-wrap items-center justify-between gap-2 text-[12px]">
          <span className="font-medium text-[#264e41]">✓ Đã khóa lịch trình cuối</span>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="secondary" onClick={onExportPdf}>
              {t('plan.exportPdf')}
            </Button>
            <Button size="sm" variant="secondary" onClick={onExportIcs}>
              {t('plan.exportIcs')}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
