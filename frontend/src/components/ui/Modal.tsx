import { useEffect, type ReactNode } from 'react';

export interface ModalProps {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  maxWidthClass?: string;
}

/**
 * Accessible Modal dialog with Escape key & backdrop close (TASK-011).
 */
export function Modal({
  open,
  title,
  onClose,
  children,
  maxWidthClass = 'max-w-lg',
}: ModalProps) {
  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 bg-[#182230]/35 backdrop-blur-xs flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
        className={`bg-[#ffffff] w-full ${maxWidthClass} rounded-[16px] border border-[#dfd7c9] shadow-[rgba(24,34,48,0.12)_0px_8px_24px_-4px] p-5 sm:p-6`}
      >
        <div className="flex items-center justify-between gap-3 pb-3 border-b border-[#e6dfd3]">
          <h3 className="text-[16px] font-semibold text-[#182230]">{title}</h3>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng hộp thoại"
            className="w-8 h-8 rounded-[8px] text-[#52606d] hover:text-[#182230] hover:bg-[#f4efe6] inline-flex items-center justify-center"
          >
            ✕
          </button>
        </div>
        <div className="pt-4">{children}</div>
      </div>
    </div>
  );
}
