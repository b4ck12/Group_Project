import { Button } from '../../../components/ui/index.ts';

export interface AdaptationToastProps {
  visible: boolean;
  message: string;
  actionLabel?: string;
  onAction: () => void;
  onDismiss: () => void;
}

/**
 * Dynamic On-The-Go Alert & Swap Notification Toast (TASK-408).
 * Appears when weather/rain adaptation occurs (e.g. 15:30 rain swap v2 -> v3).
 */
export function AdaptationToast({
  visible,
  message,
  actionLabel = 'Xem & Đổi Ngay',
  onAction,
  onDismiss,
}: AdaptationToastProps) {
  if (!visible) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed top-5 left-1/2 -translate-x-1/2 z-50 max-w-[92vw] sm:max-w-xl px-4 py-2.5 rounded-full bg-[#fef3c7] border border-[#f59e0b] shadow-[rgba(24,34,48,0.12)_0px_8px_24px_-4px] flex flex-wrap items-center gap-2.5 text-[12.5px] text-[#182230]"
    >
      <span className="font-medium">{message}</span>
      <Button size="sm" onClick={onAction}>
        {actionLabel}
      </Button>
      <button
        type="button"
        onClick={onDismiss}
        aria-label="Đóng thông báo"
        className="text-[#52606d] hover:text-[#182230] px-1"
      >
        ✕
      </button>
    </div>
  );
}
