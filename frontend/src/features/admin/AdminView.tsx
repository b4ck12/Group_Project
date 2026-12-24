import React, { useState } from 'react';
import {
  UserMinus,
  Link2,
  Check,
  Shield,
  Users,
  ArrowRight,
  UserPlus,
  ChevronDown,
} from 'lucide-react';
import { FriendContact, InvitePolicy, MemberRole, TripEvent } from '../../types';
import { CustomSelect } from '../../components/CustomSelect';
import { useTranslation } from '../../i18n/context.ts';

interface AdminViewProps {
  trips: TripEvent[];
  activeTrip: TripEvent;
  activeRole: MemberRole;
  friends: FriendContact[];
  onSelectTrip: (tripId: string) => void;
  onChangeInvitePolicy: (next: InvitePolicy) => void;
  onToggleGuestPreview: (next: boolean) => void;
  onApproveRequest: (reqId: string) => void;
  onRejectRequest: (reqId: string) => void;
  onChangeMemberRole: (memberId: string, role: MemberRole) => void;
  onKickMember: (memberId: string) => void;
  onInviteFriendToRoom: (friendId: string, targetTripId?: string) => void;
  onGoToRoom: () => void;
}

const ROLE_LABEL: Record<MemberRole, string> = {
  host: 'Trưởng nhóm',
  member: 'Thành viên',
  guest: 'Đang xem qua',
};

export const AdminView: React.FC<AdminViewProps> = ({
  trips,
  activeTrip,
  activeRole,
  friends,
  onSelectTrip,
  onChangeInvitePolicy,
  onToggleGuestPreview: _onToggleGuestPreview,
  onApproveRequest,
  onRejectRequest,
  onKickMember,
  onInviteFriendToRoom,
  onGoToRoom,
}) => {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const [rightTab, setRightTab] = useState<'members' | 'invite'>('members');
  const [openRoomMenuForId, setOpenRoomMenuForId] = useState<string | null>(null);

  const isHost = activeRole === 'host';
  const pendingRequests = activeTrip.joinRequests.filter((r) => r.status === 'pending');
  const acceptedFriends = friends.filter((f) => f.status === 'accepted');

  const totalStops =
    activeTrip.day1Stops.length + activeTrip.day2Stops.length + activeTrip.day3Stops.length;
  const confirmedStops = [
    ...activeTrip.day1Stops,
    ...activeTrip.day2Stops,
    ...activeTrip.day3Stops,
  ].filter((s) => s.isSlotConfirmed).length;

  const [copiedCode, setCopiedCode] = useState(false);
  const origin = typeof window !== 'undefined' ? window.location.origin : 'https://tripmate.app';
  const shortCode =
    activeTrip.inviteCode ||
    `TM-${activeTrip.id.replace(/[^a-zA-Z0-9]/g, '').slice(0, 6).toUpperCase()}`;
  const inviteUrl = `${origin}/join/${shortCode}`;

  const handleCopy = () => {
    navigator.clipboard?.writeText(inviteUrl).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const handleCopyCode = () => {
    navigator.clipboard?.writeText(shortCode).catch(() => {});
    setCopiedCode(true);
    setTimeout(() => setCopiedCode(false), 1800);
  };

  return (
    <div className="max-w-[1280px] w-full mx-auto px-5 sm:px-8 lg:px-20 py-10 space-y-7">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-[28px] lg:text-[34px] font-semibold text-ink tracking-[-0.025em] leading-tight">
            {t('admin.roomAdminTitle')}
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <CustomSelect
            value={activeTrip.id}
            onChange={onSelectTrip}
            ariaLabel="Chọn chuyến đi cần quản lý"
            options={trips.map((t) => ({ value: t.id, label: t.title }))}
            className="min-w-[230px]"
          />

          <button
            type="button"
            onClick={onGoToRoom}
            className="h-10 px-4 rounded-[8px] bg-navy text-canvas text-[14px] font-medium inline-flex items-center gap-1.5"
          >
            <span>{t('trips.enterRoom')}</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Summary Strip */}
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-5 sm:p-6 grid grid-cols-1 sm:grid-cols-3 gap-6">
        <div>
          <span className="text-[13px] text-muted block">Vai trò của bạn</span>
          <strong className="text-[22px] font-semibold text-ink block mt-0.5">
            {ROLE_LABEL[activeRole]}
          </strong>
        </div>

        <div>
          <span className="text-[13px] text-muted block">Thành viên trong phòng</span>
          <strong className="text-[22px] font-semibold text-navy block mt-0.5">
            {activeTrip.members.filter((m) => m.role !== 'guest').length} thành viên
          </strong>
        </div>

        <div>
          <span className="text-[13px] text-muted block">Tiến độ lịch trình</span>
          <strong className="text-[22px] font-semibold text-moss block mt-0.5">
            {confirmedStops}/{totalStops} điểm đã chốt
          </strong>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Left Outer Card: Room Access Policy & Pending Join Requests */}
        <section className="lg:col-span-5 bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-6 space-y-6">
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h3 className="text-[15px] font-semibold text-ink inline-flex items-center gap-2">
                <Shield className="w-4 h-4 text-navy" />
                <span>Chế độ vào phòng</span>
              </h3>
              {!isHost && (
                <span className="text-[12px] text-muted">Chỉ Trưởng nhóm chỉnh</span>
              )}
            </div>

            <div role="radiogroup" aria-label="Chế độ vào phòng" className="space-y-1.5">
              <button
                type="button"
                role="radio"
                aria-checked={activeTrip.invitePolicy !== 'OPEN_FRIENDS'}
                disabled={!isHost}
                onClick={() =>
                  onChangeInvitePolicy(
                    activeTrip.invitePolicy === 'FRIENDS_AUTO'
                      ? 'FRIENDS_AUTO'
                      : 'APPROVAL_REQUIRED'
                  )
                }
                className={`w-full text-left px-3 py-2.5 -mx-3 rounded-[8px] flex items-start gap-3 transition-colors ${
                  activeTrip.invitePolicy !== 'OPEN_FRIENDS'
                    ? 'bg-navy/[0.06]'
                    : 'hover:bg-canvas'
                } ${!isHost ? 'opacity-70 cursor-not-allowed' : ''}`}
              >
                <span
                  className={`mt-0.5 w-4 h-4 rounded-full border-2 flex items-center justify-center shrink-0 ${
                    activeTrip.invitePolicy !== 'OPEN_FRIENDS'
                      ? 'border-navy'
                      : 'border-graphite/35'
                  }`}
                >
                  {activeTrip.invitePolicy !== 'OPEN_FRIENDS' && (
                    <span className="w-2 h-2 rounded-full bg-navy" />
                  )}
                </span>
                <span className="min-w-0">
                  <span className="block text-[13.5px] font-semibold text-ink">
                    Phòng kín · Cần duyệt khi vào
                  </span>
                  <span className="block text-[12px] text-muted mt-0.5">
                    Người xin vào qua mã hoặc link cần Trưởng nhóm xác nhận.
                  </span>
                </span>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={activeTrip.invitePolicy === 'OPEN_FRIENDS'}
                disabled={!isHost}
                onClick={() => onChangeInvitePolicy('OPEN_FRIENDS')}
                className={`w-full text-left px-3 py-2.5 -mx-3 rounded-[8px] flex items-start gap-3 transition-colors ${
                  activeTrip.invitePolicy === 'OPEN_FRIENDS'
                    ? 'bg-navy/[0.06]'
                    : 'hover:bg-canvas'
                } ${!isHost ? 'opacity-70 cursor-not-allowed' : ''}`}
              >
                <span
                  className={`mt-0.5 w-4 h-4 rounded-full border-2 flex items-center justify-center shrink-0 ${
                    activeTrip.invitePolicy === 'OPEN_FRIENDS'
                      ? 'border-navy'
                      : 'border-graphite/35'
                  }`}
                >
                  {activeTrip.invitePolicy === 'OPEN_FRIENDS' && (
                    <span className="w-2 h-2 rounded-full bg-navy" />
                  )}
                </span>
                <span className="min-w-0">
                  <span className="block text-[13.5px] font-semibold text-ink">
                    Phòng mở · Vào ngay bằng mã / link
                  </span>
                  <span className="block text-[12px] text-muted mt-0.5">
                    Bất kỳ ai có mã mời hoặc link mời đều vào thẳng phòng.
                  </span>
                </span>
              </button>
            </div>

            {activeTrip.invitePolicy !== 'OPEN_FRIENDS' && (
              <div className="pt-2 flex items-center justify-between gap-3 border-t border-ash">
                <div className="min-w-0">
                  <span className="block text-[13.5px] font-medium text-ink">
                    Bạn bè trong nhóm tự vào
                  </span>
                  <span className="block text-[12px] text-muted">
                    Bạn bè của thành viên trong phòng tự do vào, không cần xin phép.
                  </span>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={activeTrip.invitePolicy === 'FRIENDS_AUTO'}
                  aria-label="Bạn bè trong nhóm tự vào"
                  disabled={!isHost}
                  onClick={() =>
                    onChangeInvitePolicy(
                      activeTrip.invitePolicy === 'FRIENDS_AUTO'
                        ? 'APPROVAL_REQUIRED'
                        : 'FRIENDS_AUTO'
                    )
                  }
                  className={`w-11 h-6 rounded-full p-0.5 transition-colors shrink-0 ${
                    activeTrip.invitePolicy === 'FRIENDS_AUTO' ? 'bg-navy' : 'bg-[#d6cfc2]'
                  } ${!isHost ? 'opacity-65 cursor-not-allowed' : ''}`}
                >
                  <span
                    className={`block w-5 h-5 rounded-full bg-pureWhite transition-transform ${
                      activeTrip.invitePolicy === 'FRIENDS_AUTO' ? 'translate-x-5' : 'translate-x-0'
                    }`}
                  />
                </button>
              </div>
            )}

            <div className="space-y-3 pt-3 border-t border-ash">
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <span className="block text-[11.5px] text-muted">
                    Mã mời
                  </span>
                  <span className="text-[14px] font-mono font-semibold text-navy tracking-wider">
                    {shortCode}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={handleCopyCode}
                  className="h-8 px-3 rounded-[7px] hover:bg-canvas text-ink text-[12px] font-medium inline-flex items-center gap-1 shrink-0 transition-colors"
                >
                  {copiedCode && <Check className="w-3.5 h-3.5 text-moss" />}
                  <span>{copiedCode ? 'Đã chép mã' : 'Chép mã'}</span>
                </button>
              </div>

              <div className="space-y-1">
                <span className="block text-[11.5px] text-muted">
                  Link mời
                </span>
                <div className="flex items-center gap-2">
                  <Link2 className="w-3.5 h-3.5 text-muted shrink-0" />
                  <input
                    type="text"
                    readOnly
                    value={inviteUrl}
                    className="flex-1 bg-transparent text-[12px] text-muted outline-none min-w-0 font-mono truncate"
                  />
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="h-8 px-3 rounded-[7px] bg-navy hover:bg-navy/90 text-canvas text-[12px] font-medium inline-flex items-center gap-1 shrink-0 transition-colors"
                  >
                    {copied && <Check className="w-3.5 h-3.5" />}
                    <span>{copied ? 'Đã chép' : 'Chép link'}</span>
                  </button>
                </div>
              </div>
            </div>
          </div>

          <div className="space-y-3 pt-1">
            <h3 className="text-[15px] font-semibold text-ink">
              Yêu cầu vào phòng ({pendingRequests.length})
            </h3>
            {pendingRequests.length === 0 ? (
              <p className="text-[13px] text-muted">Chưa có yêu cầu nào đang chờ.</p>
            ) : (
              <div className="space-y-3">
                {pendingRequests.map((req) => (
                  <div key={req.id} className="flex items-start gap-3 py-1">
                    <div className="w-10 h-10 rounded-full bg-navy/10 text-navy text-[12px] font-semibold flex items-center justify-center shrink-0">
                      {req.name.slice(0, 2).toUpperCase()}
                    </div>
                    <div className="flex-1 min-w-0 space-y-2">
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <strong className="text-[14px] font-semibold text-ink truncate">
                            {req.name}
                          </strong>
                          <span className="text-[12px] text-muted shrink-0">{req.requestedAt}</span>
                        </div>
                        <p className="text-[12.5px] text-muted truncate">{req.note}</p>
                      </div>
                      {isHost && (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => onApproveRequest(req.id)}
                            className="flex-1 h-8 px-3 rounded-[7px] bg-navy hover:bg-navyLight text-pureWhite text-[12.5px] font-medium transition-colors"
                          >
                            Xác nhận
                          </button>
                          <button
                            type="button"
                            onClick={() => onRejectRequest(req.id)}
                            className="flex-1 h-8 px-3 rounded-[7px] bg-surface hover:bg-ash/60 text-ink text-[12.5px] font-medium transition-colors"
                          >
                            Xóa
                          </button>
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Right Outer Card: Clean Tabs separating Room Members vs Invite Friends */}
        <section className="lg:col-span-7 bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-6 space-y-5">
          <div className="border-b border-ash">
            <div role="tablist" aria-label="Thành viên và mời bạn" className="flex items-center gap-6">
              <button
                type="button"
                role="tab"
                aria-selected={rightTab === 'members'}
                onClick={() => setRightTab('members')}
                className={`pb-3 text-[14px] border-b-2 transition-colors inline-flex items-center gap-2 ${
                  rightTab === 'members'
                    ? 'border-navy text-ink font-semibold'
                    : 'border-transparent text-muted hover:text-ink font-medium'
                }`}
              >
                <Users className="w-4 h-4" />
                <span>Thành viên phòng ({activeTrip.members.length})</span>
              </button>

              <button
                type="button"
                role="tab"
                aria-selected={rightTab === 'invite'}
                onClick={() => setRightTab('invite')}
                className={`pb-3 text-[14px] border-b-2 transition-colors inline-flex items-center gap-2 ${
                  rightTab === 'invite'
                    ? 'border-navy text-ink font-semibold'
                    : 'border-transparent text-muted hover:text-ink font-medium'
                }`}
              >
                <UserPlus className="w-4 h-4" />
                <span>Mời bạn bè ({acceptedFriends.length})</span>
              </button>
            </div>
          </div>

          {rightTab === 'members' ? (
            <div className="space-y-1">
              {activeTrip.members.map((m) => (
                <div
                  key={m.id}
                  className="px-2.5 py-2.5 -mx-2.5 rounded-[8px] hover:bg-canvas/75 transition-colors flex flex-wrap items-center justify-between gap-3"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-9 h-9 rounded-full bg-navy text-canvas text-[11px] font-semibold flex items-center justify-center shrink-0">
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
                    <button
                      type="button"
                      onClick={() => onKickMember(m.id)}
                      className="h-8 px-2.5 rounded-[7px] text-terracotta hover:bg-terracotta/10 text-[12px] font-medium inline-flex items-center gap-1 transition-colors"
                    >
                      <UserMinus className="w-3.5 h-3.5" />
                      <span>Mời rời</span>
                    </button>
                  ) : (
                    <span className="text-[12px] text-muted">{m.joinedAt}</span>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="space-y-1">
              {acceptedFriends.map((fr) => {
                const inActiveRoom = activeTrip.members.some(
                  (m) => m.name.startsWith(fr.name) && m.role !== 'guest'
                );
                const isRoomPickerOpen = openRoomMenuForId === fr.id;

                return (
                  <div
                    key={fr.id}
                    className="relative px-2.5 py-2.5 -mx-2.5 rounded-[8px] hover:bg-canvas/75 transition-colors flex items-center justify-between gap-3"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="relative shrink-0">
                        <div className="w-9 h-9 rounded-full bg-navy/10 text-navy text-[11px] font-semibold flex items-center justify-center">
                          {fr.name.slice(0, 2).toUpperCase()}
                        </div>
                        {fr.online && (
                          <span className="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-moss ring-2 ring-pureWhite" />
                        )}
                      </div>
                      <div className="min-w-0">
                        <span className="text-[14px] font-medium text-ink block truncate">
                          {fr.name}
                        </span>
                        <span className="text-[12px] text-muted block truncate">
                          {fr.note || (fr.online ? 'Đang trực tuyến' : 'Ngoại tuyến')}
                        </span>
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0">
                      {inActiveRoom ? (
                        <span className="text-[12px] text-moss font-medium px-2">Trong phòng này</span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => onInviteFriendToRoom(fr.id, activeTrip.id)}
                          className="h-8 px-3 rounded-[7px] bg-navy text-pureWhite text-[12px] font-medium transition-colors"
                        >
                          Mời vào phòng
                        </button>
                      )}

                      <div className="relative">
                        <button
                          type="button"
                          onClick={() =>
                            setOpenRoomMenuForId(isRoomPickerOpen ? null : fr.id)
                          }
                          title="Chọn phòng khác để mời"
                          aria-label={`Chọn phòng để mời ${fr.name}`}
                          className="h-8 px-2 rounded-[7px] bg-surface hover:bg-ash/60 text-ink text-[12px] font-medium inline-flex items-center gap-1 transition-colors"
                        >
                          <span>Phòng khác</span>
                          <ChevronDown className="w-3.5 h-3.5" />
                        </button>

                        {isRoomPickerOpen && (
                          <div className="absolute right-0 mt-1.5 w-64 rounded-[10px] bg-pureWhite border border-[#dfd7c9] shadow-lg z-40 p-1.5 space-y-0.5">
                            {trips.map((trip) => {
                              const already = trip.members.some(
                                (m) => m.name.startsWith(fr.name) && m.role !== 'guest'
                              );
                              return (
                                <button
                                  key={trip.id}
                                  type="button"
                                  disabled={already}
                                  onClick={() => {
                                    onInviteFriendToRoom(fr.id, trip.id);
                                    setOpenRoomMenuForId(null);
                                  }}
                                  className={`w-full px-2.5 py-1.5 rounded-[6px] text-left flex items-center justify-between gap-2 text-[12.5px] ${
                                    already ? 'text-muted' : 'text-ink hover:bg-surface'
                                  }`}
                                >
                                  <span className="truncate font-medium">
                                    {trip.title.split('·')[0].trim()}
                                  </span>
                                  <span className={already ? 'text-moss text-[11px]' : 'text-navy text-[11px] font-semibold'}>
                                    {already ? 'Đã vào' : 'Mời'}
                                  </span>
                                </button>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
