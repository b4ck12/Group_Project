import { useState } from 'react';
import { Button, Modal } from '../../../components/ui/index.ts';

export interface RoomMemberItem {
  id: string;
  name: string;
  role: 'HOST' | 'MEMBER' | 'GUEST';
}

export interface JoinRequestItem {
  id: string;
  name: string;
  note: string;
}

export interface InviteModalProps {
  open: boolean;
  roomTitle: string;
  inviteCode: string;
  isHost: boolean;
  members: RoomMemberItem[];
  joinRequests: JoinRequestItem[];
  onApproveRequest: (id: string) => void;
  onRejectRequest: (id: string) => void;
  onClose: () => void;
}

/**
 * InviteModal (TASK-214).
 * Shareable invite link copy, member list (Host crown), and pending join-request approval.
 */
export function InviteModal({
  open,
  roomTitle,
  inviteCode,
  isHost,
  members,
  joinRequests,
  onApproveRequest,
  onRejectRequest,
  onClose,
}: InviteModalProps) {
  const [copied, setCopied] = useState(false);
  const inviteLink = `${typeof window !== 'undefined' ? window.location.origin : ''}/join/${inviteCode}`;

  const handleCopy = () => {
    if (typeof navigator !== 'undefined' && navigator.clipboard) {
      navigator.clipboard.writeText(inviteLink).catch(() => {});
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <Modal open={open} title={`Quản lý & Mời bạn · ${roomTitle}`} onClose={onClose}>
      <div className="space-y-4">
        <div className="p-3 rounded-[10px] bg-[#faf7f2] border border-[#dfd7c9] flex items-center justify-between gap-2">
          <div className="min-w-0">
            <span className="text-[11.5px] text-[#52606d] block">Link mời tham gia phòng</span>
            <span className="text-[13px] font-medium text-[#12305c] truncate block">{inviteLink}</span>
          </div>
          <Button size="sm" onClick={handleCopy}>
            {copied ? 'Đã sao chép' : 'Sao chép'}
          </Button>
        </div>

        <div className="space-y-1.5">
          <h4 className="text-[13px] font-semibold text-[#182230]">
            Thành viên ({members.length})
          </h4>
          <div className="divide-y divide-[#e6dfd3] border border-[#e6dfd3] rounded-[10px]">
            {members.map((m) => (
              <div key={m.id} className="px-3 py-2 flex items-center justify-between text-[13px]">
                <span className="font-medium text-[#182230] flex items-center gap-1.5">
                  {m.role === 'HOST' && <span title="Trưởng nhóm">👑</span>}
                  <span>{m.name}</span>
                </span>
                <span className="text-[11.5px] text-[#52606d]">
                  {m.role === 'HOST' ? 'Trưởng nhóm' : m.role === 'MEMBER' ? 'Thành viên' : 'Khách'}
                </span>
              </div>
            ))}
          </div>
        </div>

        {isHost && joinRequests.length > 0 && (
          <div className="space-y-1.5">
            <h4 className="text-[13px] font-semibold text-[#bf5431]">
              Yêu cầu xin tham gia ({joinRequests.length})
            </h4>
            <div className="space-y-2">
              {joinRequests.map((req) => (
                <div
                  key={req.id}
                  className="p-2.5 rounded-[10px] bg-[#faf7f2] border border-[#dfd7c9] flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium text-[#182230]">{req.name}</div>
                    <div className="text-[12px] text-[#52606d] truncate">{req.note}</div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <Button size="sm" onClick={() => onApproveRequest(req.id)}>
                      Duyệt
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => onRejectRequest(req.id)}>
                      Từ chối
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
