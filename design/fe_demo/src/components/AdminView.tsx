import React, { useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  Eye,
  UserMinus,
  Link2,
  Check,
  Shield,
  Users,
  ArrowRight,
} from 'lucide-react';
import { MemberRole, TripEvent } from '../types';

interface AdminViewProps {
  trips: TripEvent[];
  activeTrip: TripEvent;
  activeRole: MemberRole;
  onSelectTrip: (tripId: string) => void;
  onChangeInvitePolicy: (next: 'APPROVAL_REQUIRED' | 'VIEWER_ONLY') => void;
  onApproveRequest: (reqId: string, grantRole: 'member' | 'viewer') => void;
  onRejectRequest: (reqId: string) => void;
  onChangeMemberRole: (memberId: string, role: MemberRole) => void;
  onKickMember: (memberId: string) => void;
  onGoToRoom: () => void;
}

const ROLE_LABEL: Record<MemberRole, string> = {
  host: 'Trưởng nhóm',
  member: 'Thành viên',
  viewer: 'Chỉ xem',
};

export const AdminView: React.FC<AdminViewProps> = ({
  trips,
  activeTrip,
  activeRole,
  onSelectTrip,
  onChangeInvitePolicy,
  onApproveRequest,
  onRejectRequest,
  onChangeMemberRole,
  onKickMember,
  onGoToRoom,
}) => {
  const [copied, setCopied] = useState(false);
  const isHost = activeRole === 'host';
  const pendingRequests = activeTrip.joinRequests.filter((r) => r.status === 'pending');
  const totalStops =
    activeTrip.day1Stops.length + activeTrip.day2Stops.length + activeTrip.day3Stops.length;
  const confirmedStops = [...activeTrip.day1Stops, ...activeTrip.day2Stops, ...activeTrip.day3Stops].filter(
    (s) => s.isSlotConfirmed
  ).length;

  const inviteUrl = `https://tripmate.app/join/${activeTrip.id}`;

  const handleCopy = () => {
    navigator.clipboard?.writeText(inviteUrl).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="max-w-[1280px] w-full mx-auto px-5 sm:px-8 lg:px-20 py-10 space-y-8">
      {/* Clean Header without extra horizontal divider clutter */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-[28px] lg:text-[34px] font-semibold text-ink tracking-[-0.025em] leading-tight">
            Quản lý chuyến đi
          </h2>
          <p className="text-[15px] text-muted mt-1">
            Quản lý thành viên, quyền tham gia và trạng thái phòng của nhóm.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={activeTrip.id}
            onChange={(e) => onSelectTrip(e.target.value)}
            aria-label="Chọn chuyến đi cần quản lý"
            className="h-10 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink"
          >
            {trips.map((t) => (
              <option key={t.id} value={t.id}>
                {t.title}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={onGoToRoom}
            className="h-10 px-4 rounded-[8px] bg-navy text-canvas text-[14px] font-medium inline-flex items-center gap-1.5"
          >
            <span>Vào phòng</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Concise Trip Overview Cards (Travel-first, NO tech latency/cache numbers, NO extra lines) */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="p-5 rounded-[12px] bg-pureWhite border border-[#dfd7c9]">
          <span className="text-[13px] text-muted block">Vai trò của bạn</span>
          <strong className="text-[22px] font-semibold text-ink block mt-1">
            {ROLE_LABEL[activeRole]}
          </strong>
        </div>

        <div className="p-5 rounded-[12px] bg-pureWhite border border-[#dfd7c9]">
          <span className="text-[13px] text-muted block">Thành viên trong phòng</span>
          <strong className="text-[22px] font-semibold text-navy block mt-1">
            {activeTrip.members.length} thành viên
          </strong>
        </div>

        <div className="p-5 rounded-[12px] bg-pureWhite border border-[#dfd7c9]">
          <span className="text-[13px] text-muted block">Tiến độ lịch trình</span>
          <strong className="text-[22px] font-semibold text-moss block mt-1">
            {confirmedStops}/{totalStops} điểm đã chốt
          </strong>
        </div>
      </div>

      {/* Main Host / Trip Control Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left: Access Policy & Pending Join Requests */}
        <section className="lg:col-span-5 bg-pureWhite p-6 rounded-[12px] border border-[#dfd7c9] space-y-5">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-[16px] font-medium text-ink inline-flex items-center gap-1.5">
                <Shield className="w-4 h-4 text-navy" />
                <span>Chính sách tham gia phòng</span>
              </h3>
              {!isHost && (
                <span className="text-[12px] text-muted">Chỉ Trưởng nhóm chỉnh</span>
              )}
            </div>

            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                disabled={!isHost}
                onClick={() => onChangeInvitePolicy('APPROVAL_REQUIRED')}
                className={`p-3 rounded-[8px] border text-left text-[13px] transition-colors ${
                  activeTrip.invitePolicy === 'APPROVAL_REQUIRED'
                    ? 'border-navy bg-canvas text-ink font-medium'
                    : 'border-ash bg-pureWhite text-muted'
                } ${!isHost ? 'opacity-70 cursor-not-allowed' : ''}`}
              >
                Xin phép vào
              </button>
              <button
                type="button"
                disabled={!isHost}
                onClick={() => onChangeInvitePolicy('VIEWER_ONLY')}
                className={`p-3 rounded-[8px] border text-left text-[13px] transition-colors ${
                  activeTrip.invitePolicy === 'VIEWER_ONLY'
                    ? 'border-navy bg-canvas text-ink font-medium'
                    : 'border-ash bg-pureWhite text-muted'
                } ${!isHost ? 'opacity-70 cursor-not-allowed' : ''}`}
              >
                Mặc định Chỉ xem
              </button>
            </div>

            <div className="flex items-center gap-2 p-2 rounded-[8px] bg-canvas border border-[#dfd7c9]">
              <Link2 className="w-4 h-4 text-muted shrink-0 ml-1" />
              <input
                type="text"
                readOnly
                value={inviteUrl}
                className="flex-1 bg-transparent text-[13px] text-ink outline-none min-w-0"
              />
              <button
                type="button"
                onClick={handleCopy}
                className="h-8 px-3 rounded-[6px] bg-navy text-canvas text-[12px] font-medium inline-flex items-center gap-1 shrink-0"
              >
                {copied && <Check className="w-3.5 h-3.5" />}
                <span>{copied ? 'Đã chép' : 'Sao chép'}</span>
              </button>
            </div>
          </div>

          <div className="space-y-2.5 pt-2">
            <h3 className="text-[15px] font-medium text-ink">
              Yêu cầu chờ phê duyệt ({pendingRequests.length})
            </h3>
            {pendingRequests.length === 0 ? (
              <p className="text-[13px] text-muted py-2">
                Không có yêu cầu nào đang chờ.
              </p>
            ) : (
              <div className="space-y-2.5">
                {pendingRequests.map((req) => (
                  <div
                    key={req.id}
                    className="p-3.5 rounded-[8px] bg-canvas border border-[#dfd7c9] space-y-2"
                  >
                    <div className="flex items-center justify-between text-[13px]">
                      <strong className="text-ink font-medium">{req.name}</strong>
                      <span className="text-[12px] text-muted">{req.requestedAt}</span>
                    </div>
                    <p className="text-[13px] text-graphite">{req.note}</p>
                    {isHost && (
                      <div className="flex flex-wrap items-center gap-1.5 pt-1">
                        <button
                          type="button"
                          onClick={() => onApproveRequest(req.id, 'member')}
                          className="h-8 px-2.5 rounded-[6px] bg-moss text-pureWhite text-[12px] font-medium inline-flex items-center gap-1"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          <span>Duyệt Thành viên</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => onApproveRequest(req.id, 'viewer')}
                          className="h-8 px-2.5 rounded-[6px] bg-pureWhite border border-[#dfd7c9] text-ink text-[12px] font-medium inline-flex items-center gap-1"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          <span>Chỉ xem</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => onRejectRequest(req.id)}
                          className="h-8 px-2.5 rounded-[6px] bg-pureWhite border border-terracotta/40 text-terracotta text-[12px] font-medium inline-flex items-center gap-1"
                        >
                          <XCircle className="w-3.5 h-3.5" />
                          <span>Từ chối</span>
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Right: Member Roster Management */}
        <section className="lg:col-span-7 bg-pureWhite p-6 rounded-[12px] border border-[#dfd7c9] space-y-4">
          <div className="flex items-center justify-between">
            <h3 className="text-[16px] font-medium text-ink inline-flex items-center gap-2">
              <Users className="w-4 h-4 text-navy" />
              <span>Danh sách thành viên ({activeTrip.members.length})</span>
            </h3>
            <span className="text-[13px] text-muted">{activeTrip.planVersionLabel}</span>
          </div>

          <div className="space-y-2.5">
            {activeTrip.members.map((m) => (
              <div
                key={m.id}
                className="p-3.5 rounded-[10px] bg-canvas flex flex-wrap items-center justify-between gap-3"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-9 h-9 rounded-full bg-navy text-canvas text-[12px] font-semibold flex items-center justify-center shrink-0">
                    {m.name.slice(0, 2).toUpperCase()}
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-[14px] font-medium text-ink truncate">{m.name}</span>
                      <span className="text-[12px] text-muted">· {ROLE_LABEL[m.role]}</span>
                    </div>
                    {m.note && <p className="text-[12px] text-graphite truncate">{m.note}</p>}
                  </div>
                </div>

                {isHost && m.role !== 'host' ? (
                  <div className="flex items-center gap-2 shrink-0">
                    <select
                      value={m.role}
                      onChange={(e) => onChangeMemberRole(m.id, e.target.value as MemberRole)}
                      aria-label={`Đổi quyền cho ${m.name}`}
                      className="h-8 px-2.5 rounded-[6px] bg-pureWhite border border-[#dfd7c9] text-[12px] text-ink"
                    >
                      <option value="member">Thành viên</option>
                      <option value="viewer">Chỉ xem</option>
                    </select>
                    <button
                      type="button"
                      onClick={() => onKickMember(m.id)}
                      className="h-8 px-2.5 rounded-[6px] bg-pureWhite border border-terracotta/40 text-terracotta hover:bg-terracotta/10 text-[12px] font-medium inline-flex items-center gap-1"
                    >
                      <UserMinus className="w-3.5 h-3.5" />
                      <span>Mời rời</span>
                    </button>
                  </div>
                ) : (
                  <span className="text-[12px] text-muted">{m.joinedAt}</span>
                )}
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
};
