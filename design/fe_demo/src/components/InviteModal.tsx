import React, { useState } from 'react';
import {
  X,
  Link2,
  Check,
  Users,
  Shield,
  UserPlus,
  UserMinus,
  Eye,
  CheckCircle2,
  XCircle,
} from 'lucide-react';
import { JoinRequest, MemberRole, RoomMember } from '../types';

interface InviteModalProps {
  roomTitle: string;
  members: RoomMember[];
  joinRequests: JoinRequest[];
  invitePolicy: 'APPROVAL_REQUIRED' | 'VIEWER_ONLY';
  activeRole: MemberRole;
  onChangeInvitePolicy: (next: 'APPROVAL_REQUIRED' | 'VIEWER_ONLY') => void;
  onSimulateJoinRequest: (name?: string, note?: string) => void;
  onApproveRequest: (reqId: string, grantRole: 'member' | 'viewer') => void;
  onRejectRequest: (reqId: string) => void;
  onChangeMemberRole: (memberId: string, role: MemberRole) => void;
  onKickMember: (memberId: string) => void;
  onClose: () => void;
}

export const InviteModal: React.FC<InviteModalProps> = ({
  roomTitle,
  members,
  joinRequests,
  invitePolicy,
  activeRole,
  onChangeInvitePolicy,
  onSimulateJoinRequest,
  onApproveRequest,
  onRejectRequest,
  onChangeMemberRole,
  onKickMember,
  onClose,
}) => {
  const [copied, setCopied] = useState(false);
  const [guestName, setGuestName] = useState('');
  const [guestNote, setGuestNote] = useState('');
  const inviteUrl = 'https://tripmate.app/join/hoian-3n2d?mode=approval';

  const isHost = activeRole === 'host';
  const pendingRequests = joinRequests.filter((r) => r.status === 'pending');

  const handleCopy = () => {
    navigator.clipboard?.writeText(inviteUrl).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-2xl max-w-lg w-full max-h-[88vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-6 py-4 border-b border-ash flex items-start justify-between gap-3 shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-surface border border-ash text-navy flex items-center justify-center">
              <Users className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-base font-medium text-ink">Thành viên &amp; Phân quyền phòng</h3>
              <p className="text-[12px] text-muted">{roomTitle}</p>
            </div>
          </div>
          <button type="button" onClick={onClose} className="p-1.5 rounded-lg hover:bg-surface">
            <X className="w-4 h-4 text-graphite" />
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 overflow-y-auto tm-scroll p-6 space-y-5">
          {/* Invite Policy Control (No wide-open unrestricted link) */}
          <div className="p-3.5 rounded-xl bg-canvas border border-[#dfd7c9] space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12px] font-medium text-ink inline-flex items-center gap-1.5">
                <Shield className="w-3.5 h-3.5 text-navy" />
                <span>Chính sách link mời (Kiểm soát truy cập)</span>
              </span>
              <span className="px-2 py-0.5 rounded-full bg-surface border border-ash text-[11px] font-medium text-navy">
                Không mở tự do
              </span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <button
                type="button"
                disabled={!isHost}
                onClick={() => onChangeInvitePolicy('APPROVAL_REQUIRED')}
                className={`px-3 py-2 rounded-lg border text-left text-[12px] transition-colors ${
                  invitePolicy === 'APPROVAL_REQUIRED'
                    ? 'bg-pureWhite border-navy text-ink font-medium'
                    : 'bg-pureWhite/60 border-ash text-graphite'
                } ${!isHost ? 'opacity-75 cursor-not-allowed' : ''}`}
              >
                <div className="font-medium text-ink">Xin phép vào nhóm</div>
                <div className="text-[11px] text-muted mt-0.5">Phải được Trưởng nhóm duyệt</div>
              </button>

              <button
                type="button"
                disabled={!isHost}
                onClick={() => onChangeInvitePolicy('VIEWER_ONLY')}
                className={`px-3 py-2 rounded-lg border text-left text-[12px] transition-colors ${
                  invitePolicy === 'VIEWER_ONLY'
                    ? 'bg-pureWhite border-navy text-ink font-medium'
                    : 'bg-pureWhite/60 border-ash text-graphite'
                } ${!isHost ? 'opacity-75 cursor-not-allowed' : ''}`}
              >
                <div className="font-medium text-ink">Mặc định Chỉ xem</div>
                <div className="text-[11px] text-muted mt-0.5">Chỉ xem lịch, không được bình chọn</div>
              </button>
            </div>

            <div className="flex items-center gap-2 p-2 rounded-xl bg-pureWhite border border-[#dfd7c9]">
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
          </div>

          {/* Simulate Request to Join (useful for testing/demoing access control) */}
          <div className="p-3.5 rounded-xl bg-surface/60 border border-ash space-y-2">
            <p className="text-[12px] font-medium text-ink inline-flex items-center gap-1.5">
              <UserPlus className="w-3.5 h-3.5 text-navy" />
              <span>Gửi yêu cầu tham gia mới</span>
            </p>
            <div className="flex flex-col sm:flex-row gap-2">
              <input
                type="text"
                value={guestName}
                onChange={(e) => setGuestName(e.target.value)}
                placeholder="Tên người xin vào (VD: Ngọc Hà)"
                className="flex-1 h-9 px-3 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12px] text-ink focus:outline-none focus:border-navy"
              />
              <input
                type="text"
                value={guestNote}
                onChange={(e) => setGuestNote(e.target.value)}
                placeholder="Lời nhắn xin vào..."
                className="flex-1 h-9 px-3 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12px] text-ink focus:outline-none focus:border-navy"
              />
              <button
                type="button"
                onClick={() => {
                  onSimulateJoinRequest(guestName.trim() || undefined, guestNote.trim() || undefined);
                  setGuestName('');
                  setGuestNote('');
                }}
                className="h-9 px-3 rounded-lg bg-navy text-pureWhite text-[12px] font-medium shrink-0"
              >
                Gửi yêu cầu
              </button>
            </div>
          </div>

          {/* Pending Approval Queue (Host Approve / Reject) */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <p className="text-[12px] font-medium text-ink">
                Yêu cầu chờ phê duyệt ({pendingRequests.length})
              </p>
              {!isHost && (
                <span className="text-[11px] text-muted">Chỉ Trưởng nhóm có quyền duyệt</span>
              )}
            </div>

            {pendingRequests.length === 0 ? (
              <p className="text-[12px] text-muted p-3 rounded-xl bg-canvas border border-ash">
                Hiện không có yêu cầu tham gia nào đang chờ.
              </p>
            ) : (
              pendingRequests.map((req) => (
                <div
                  key={req.id}
                  className="p-3 rounded-xl bg-canvas border border-ochre/35 flex flex-wrap items-center justify-between gap-2.5"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="text-[13px] font-medium text-ink">{req.name}</span>
                      <span className="text-[11px] text-muted">· {req.requestedAt}</span>
                    </div>
                    <p className="text-[12px] text-graphite mt-0.5">{req.note}</p>
                  </div>

                  {isHost && (
                    <div className="flex items-center gap-1.5 shrink-0">
                      <button
                        type="button"
                        onClick={() => onApproveRequest(req.id, 'member')}
                        className="h-8 px-2.5 rounded-lg bg-moss text-pureWhite text-[11px] font-medium inline-flex items-center gap-1"
                        title="Duyệt làm Thành viên (được bình chọn & bình luận)"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        <span>Duyệt Thành viên</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => onApproveRequest(req.id, 'viewer')}
                        className="h-8 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-ink text-[11px] font-medium inline-flex items-center gap-1"
                        title="Chỉ cho phép xem lịch trình"
                      >
                        <Eye className="w-3.5 h-3.5" />
                        <span>Chỉ xem</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => onRejectRequest(req.id)}
                        className="h-8 px-2.5 rounded-lg bg-pureWhite border border-terracotta/40 text-terracotta text-[11px] font-medium inline-flex items-center gap-1"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        <span>Từ chối</span>
                      </button>
                    </div>
                  )}
                </div>
              ))
            )}
          </div>

          {/* Current Room Members + Role Switch + Kick */}
          <div className="pt-3 border-t border-ash space-y-2">
            <p className="text-[12px] font-medium text-muted">
              Thành viên trong phòng ({members.length})
            </p>
            {members.map((m) => (
              <div
                key={m.id}
                className="p-2.5 rounded-xl bg-canvas/70 border border-ash flex flex-wrap items-center justify-between gap-2"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-[13px] font-medium text-ink">{m.name}</span>
                    {m.role === 'host' && (
                      <span className="px-2 py-0.5 rounded-full bg-navy text-pureWhite text-[10px] font-medium">
                        Trưởng nhóm
                      </span>
                    )}
                    {m.role === 'member' && (
                      <span className="px-2 py-0.5 rounded-full bg-surface border border-ash text-ink text-[10px]">
                        Thành viên
                      </span>
                    )}
                    {m.role === 'viewer' && (
                      <span className="px-2 py-0.5 rounded-full bg-pureWhite border border-ash text-muted text-[10px] inline-flex items-center gap-1">
                        <Eye className="w-3 h-3" /> Chỉ xem
                      </span>
                    )}
                  </div>
                  {m.note && <p className="text-[11px] text-muted mt-0.5">{m.note}</p>}
                </div>

                {isHost && m.role !== 'host' && (
                  <div className="flex items-center gap-1.5">
                    <select
                      value={m.role}
                      onChange={(e) => onChangeMemberRole(m.id, e.target.value as MemberRole)}
                      aria-label={`Đổi quyền cho ${m.name}`}
                      className="h-7 px-2 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[11px] text-ink"
                    >
                      <option value="member">Thành viên</option>
                      <option value="viewer">Chỉ xem</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => onKickMember(m.id)}
                      className="h-7 px-2 rounded-lg bg-pureWhite border border-terracotta/40 text-terracotta hover:bg-terracotta/10 text-[11px] font-medium inline-flex items-center gap-1"
                      title={`Mời ${m.name} rời phòng`}
                    >
                      <UserMinus className="w-3 h-3" />
                      <span>Mời rời</span>
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
