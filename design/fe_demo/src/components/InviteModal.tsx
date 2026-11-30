import React, { useState } from 'react';
import { X, Link2, Check, Users } from 'lucide-react';

interface InviteModalProps {
  roomTitle: string;
  onClose: () => void;
}

export const InviteModal: React.FC<InviteModalProps> = ({ roomTitle, onClose }) => {
  const [copied, setCopied] = useState(false);
  const inviteUrl = 'https://tripmate.app/join/hoian-3n2d-k9x2';

  const handleCopy = () => {
    navigator.clipboard?.writeText(inviteUrl).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-2xl max-w-md w-full p-6 space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-surface border border-ash text-navy flex items-center justify-center">
              <Users className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-base font-medium text-ink">Mời thành viên vào phòng</h3>
              <p className="text-[12px] text-muted">{roomTitle}</p>
            </div>
          </div>
          <button type="button" onClick={onClose} className="p-1.5 rounded-lg hover:bg-surface">
            <X className="w-4 h-4 text-graphite" />
          </button>
        </div>

        <p className="text-[13px] text-graphite leading-relaxed">
          Mọi người có liên kết dưới đây đều có thể vào phòng chat và bỏ phiếu chọn quán; chỉ Trưởng phòng mới có quyền bấm chốt lịch cuối.
        </p>

        <div className="flex items-center gap-2 p-2 rounded-xl bg-canvas border border-[#dfd7c9]">
          <Link2 className="w-4 h-4 text-muted shrink-0 ml-1" />
          <input
            type="text"
            readOnly
            value={inviteUrl}
            className="flex-1 bg-transparent text-[12px] font-mono text-ink outline-none"
          />
          <button
            type="button"
            onClick={handleCopy}
            className="px-3 py-1.5 rounded-lg bg-navy text-pureWhite text-[12px] font-medium inline-flex items-center gap-1"
          >
            {copied ? <Check className="w-3.5 h-3.5" /> : null}
            {copied ? 'Đã sao chép' : 'Sao chép'}
          </button>
        </div>

        <div className="pt-3 border-t border-ash space-y-2">
          <p className="text-[12px] font-medium text-muted">Thành viên trong phòng (3)</p>
          <div className="text-[13px] flex items-center justify-between py-0.5">
            <span className="font-medium text-ink">An (Bạn)</span>
            <span className="px-2.5 py-0.5 rounded-full bg-surface border border-ash text-navy text-[11px] font-medium">Trưởng phòng</span>
          </div>
          <div className="text-[13px] flex items-center justify-between py-0.5">
            <span className="text-ink">Minh</span>
            <span className="px-2.5 py-0.5 rounded-full bg-canvas border border-ash text-muted text-[11px]">Thành viên</span>
          </div>
          <div className="text-[13px] flex items-center justify-between py-0.5">
            <span className="text-ink">Huyền</span>
            <span className="px-2.5 py-0.5 rounded-full bg-canvas border border-ash text-muted text-[11px]">Thành viên</span>
          </div>
        </div>
      </div>
    </div>
  );
};
