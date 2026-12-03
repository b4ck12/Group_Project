import React, { useState } from 'react';
import {
  X,
  Link2,
  Check,
  Users,
  Shield,
  UserPlus,
  UserMinus,
  ChevronDown,
} from 'lucide-react';
import { FriendContact, InvitePolicy, JoinRequest, MemberRole, RoomMember, TripEvent } from '../types';

interface InviteModalProps {
  roomTitle: string;
  activeTripId: string;
  initialTab?: 'room' | 'requests' | 'friends';
  trips: TripEvent[];
  members: RoomMember[];
  joinRequests: JoinRequest[];
  invitePolicy: InvitePolicy;
  allowGuestPreview: boolean;
  activeRole: MemberRole;
  friends: FriendContact[];
  onChangeInvitePolicy: (next: InvitePolicy) => void;
  onToggleGuestPreview: (next: boolean) => void;
  onSimulateJoinRequest: (name?: string, note?: string) => void;
  onApproveRequest: (reqId: string) => void;
  onRejectRequest: (reqId: string) => void;
  onChangeMemberRole: (memberId: string, role: MemberRole) => void;
  onKickMember: (memberId: string) => void;
  onAcceptFriend: (friendId: string) => void;
  onRemoveFriend: (friendId: string) => void;
  onAddFriend: (name: string, note?: string) => void;
  onInviteFriendToRoom: (friendId: string, targetTripId?: string) => void;
  onClose: () => void;
}

const ROLE_LABEL: Record<MemberRole, string> = {
  host: 'Trưởng nhóm',
  member: 'Thành viên',
  guest: 'Đang xem qua',
};

export const InviteModal: React.FC<InviteModalProps> = ({
  roomTitle,
  activeTripId,
  initialTab = 'room',
  trips,
  members,
  joinRequests,
  invitePolicy,
  allowGuestPreview,
  activeRole,
  friends,
  onChangeInvitePolicy,
  onToggleGuestPreview,
  onSimulateJoinRequest,
  onApproveRequest,
  onRejectRequest,
  onKickMember,
  onInviteFriendToRoom,
  onClose,
}) => {
  const [modalTab, setModalTab] = useState<'room' | 'requests' | 'friends'>(initialTab);
  const [copied, setCopied] = useState(false);
  const [guestName, setGuestName] = useState('');
  const [guestNote, setGuestNote] = useState('');
  const [openPickerFriendId, setOpenPickerFriendId] = useState<string | null>(null);

  const inviteUrl = `https://tripmate.app/join/${activeTripId}?mode=${
    invitePolicy === 'OPEN_FRIENDS' ? 'open' : 'approval'
  }`;

  const isHost = activeRole === 'host';
  const pendingRequests = joinRequests.filter((r) => r.status === 'pending');
  const acceptedFriends = friends.filter((f) => f.status === 'accepted');

  const handleCopy = () => {
    navigator.clipboard?.writeText(inviteUrl).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-2xl max-w-lg w-full max-h-[88vh] flex flex-col overflow-hidden">
        <div className="px-6 pt-4 pb-0 border-b border-ash shrink-0 space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-xl bg-surface border border-ash text-navy flex items-center justify-center">
                <Users className="w-4 h-4" />
              </div>
              <div>
                <h3 className="text-base font-medium text-ink">Thành viên &amp; Mời vào phòng</h3>
                <p className="text-[12px] text-muted">{roomTitle}</p>
              </div>
            </div>
            <button type="button" onClick={onClose} className="p-1.5 rounded-lg hover:bg-surface">
              <X className="w-4 h-4 text-graphite" />
            </button>
          </div>

          <div role="tablist" aria-label="Quản lý phòng" className="flex items-center gap-5">
            <button
              type="button"
              role="tab"
              aria-selected={modalTab === 'room'}
              onClick={() => setModalTab('room')}
              className={`pb-2.5 text-[13px] border-b-2 transition-colors ${
                modalTab === 'room'
                  ? 'border-navy text-ink font-semibold'
                  : 'border-transparent text-muted hover:text-ink font-medium'
              }`}
            >
              Chế độ &amp; Thành viên ({members.length})
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={modalTab === 'requests'}
              onClick={() => setModalTab('requests')}
              className={`pb-2.5 text-[13px] border-b-2 transition-colors inline-flex items-center gap-1.5 ${
                modalTab === 'requests'
                  ? 'border-navy text-ink font-semibold'
                  : 'border-transparent text-muted hover:text-ink font-medium'
              }`}
            >
              <span>Xin vào phòng</span>
              {pendingRequests.length > 0 && (
                <span className="px-1.5 py-0.5 rounded-full bg-terracotta text-pureWhite text-[10px] font-semibold">
                  {pendingRequests.length}
                </span>
              )}
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={modalTab === 'friends'}
              onClick={() => setModalTab('friends')}
              className={`pb-2.5 text-[13px] border-b-2 transition-colors ${
                modalTab === 'friends'
                  ? 'border-navy text-ink font-semibold'
                  : 'border-transparent text-muted hover:text-ink font-medium'
              }`}
            >
              Mời bạn ({acceptedFriends.length})
            </button>
          </div>
        </div>

        {/* Outer Modal is the ONLY card frame */}
        <div className="flex-1 overflow-y-auto tm-scroll p-6 space-y-6 bg-pureWhite">
          {modalTab === 'room' && (
            <>
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13px] font-semibold text-ink inline-flex items-center gap-1.5">
                    <Shield className="w-4 h-4 text-navy" />
                    <span>Chế độ vào phòng</span>
                  </span>
                  {!isHost && <span className="text-[12px] text-muted">Chỉ Trưởng nhóm chỉnh</span>}
                </div>

                <div role="radiogroup" aria-label="Chế độ vào phòng" className="space-y-1">
                  <button
                    type="button"
                    role="radio"
                    aria-checked={invitePolicy === 'OPEN_FRIENDS'}
                    disabled={!isHost}
                    onClick={() => onChangeInvitePolicy('OPEN_FRIENDS')}
                    className={`w-full text-left px-3 py-2 -mx-3 rounded-[8px] flex items-start gap-2.5 transition-colors ${
                      invitePolicy === 'OPEN_FRIENDS' ? 'bg-navy/[0.06]' : 'hover:bg-canvas'
                    } ${!isHost ? 'opacity-70 cursor-not-allowed' : ''}`}
                  >
                    <span
                      className={`mt-0.5 w-4 h-4 rounded-full border-2 flex items-center justify-center shrink-0 ${
                        invitePolicy === 'OPEN_FRIENDS' ? 'border-navy' : 'border-graphite/35'
                      }`}
                    >
                      {invitePolicy === 'OPEN_FRIENDS' && (
                        <span className="w-2 h-2 rounded-full bg-navy" />
                      )}
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[13px] font-semibold text-ink">
                        Phòng mở · Bạn bè tự vào
                      </span>
                      <span className="block text-[11.5px] text-muted">
                        Bạn bè tự vào thẳng phòng không cần chờ duyệt.
                      </span>
                    </span>
                  </button>

                  <button
                    type="button"
                    role="radio"
                    aria-checked={invitePolicy === 'APPROVAL_REQUIRED'}
                    disabled={!isHost}
                    onClick={() => onChangeInvitePolicy('APPROVAL_REQUIRED')}
                    className={`w-full text-left px-3 py-2 -mx-3 rounded-[8px] flex items-start gap-2.5 transition-colors ${
                      invitePolicy === 'APPROVAL_REQUIRED' ? 'bg-navy/[0.06]' : 'hover:bg-canvas'
                    } ${!isHost ? 'opacity-70 cursor-not-allowed' : ''}`}
                  >
                    <span
                      className={`mt-0.5 w-4 h-4 rounded-full border-2 flex items-center justify-center shrink-0 ${
                        invitePolicy === 'APPROVAL_REQUIRED' ? 'border-navy' : 'border-graphite/35'
                      }`}
                    >
                      {invitePolicy === 'APPROVAL_REQUIRED' && (
                        <span className="w-2 h-2 rounded-full bg-navy" />
                      )}
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[13px] font-semibold text-ink">
                        Phòng kín · Cần duyệt khi vào
                      </span>
                      <span className="block text-[11.5px] text-muted">
                        Người xin vào cần Trưởng nhóm xác nhận.
                      </span>
                    </span>
                  </button>
                </div>

                <div className="pt-1 flex items-center justify-between gap-3">
                  <span className="text-[13px] font-medium text-ink">
                    Cho người xin vào xem qua lịch trình
                  </span>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={allowGuestPreview}
                    aria-label="Cho người xin vào xem qua lịch trình"
                    disabled={!isHost}
                    onClick={() => onToggleGuestPreview(!allowGuestPreview)}
                    className={`w-11 h-6 rounded-full p-0.5 transition-colors shrink-0 ${
                      allowGuestPreview ? 'bg-navy' : 'bg-[#d6cfc2]'
                    } ${!isHost ? 'opacity-65 cursor-not-allowed' : ''}`}
                  >
                    <span
                      className={`block w-5 h-5 rounded-full bg-pureWhite transition-transform ${
                        allowGuestPreview ? 'translate-x-5' : 'translate-x-0'
                      }`}
                    />
                  </button>
                </div>

                <div className="flex items-center gap-2 pt-1">
                  <Link2 className="w-4 h-4 text-muted shrink-0" />
                  <input
                    type="text"
                    readOnly
                    value={inviteUrl}
                    className="flex-1 bg-transparent text-[12px] font-mono text-ink outline-none min-w-0"
                  />
                  <button
                    type="button"
                    onClick={handleCopy}
                    className="px-3 py-1.5 rounded-[7px] bg-navy text-pureWhite text-[12px] font-medium inline-flex items-center gap-1 shrink-0"
                  >
                    {copied ? <Check className="w-3.5 h-3.5" /> : null}
                    {copied ? 'Đã sao chép' : 'Sao chép'}
                  </button>
                </div>
              </div>

              <div className="space-y-2">
                <p className="text-[13px] font-semibold text-ink">
                  Thành viên trong phòng ({members.length})
                </p>
                <div className="space-y-1">
                  {members.map((m) => (
                    <div
                      key={m.id}
                      className="px-2.5 py-2 -mx-2 rounded-[8px] hover:bg-canvas transition-colors flex flex-wrap items-center justify-between gap-2"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-[13.5px] font-medium text-ink">{m.name}</span>
                          <span className="text-[12px] text-muted">· {ROLE_LABEL[m.role]}</span>
                        </div>
                        {m.note && <p className="text-[12px] text-muted mt-0.5 truncate">{m.note}</p>}
                      </div>

                      {isHost && m.role !== 'host' && (
                        <button
                          type="button"
                          onClick={() => onKickMember(m.id)}
                          className="h-8 px-2 rounded-[7px] text-terracotta hover:bg-terracotta/10 text-[12px] font-medium inline-flex items-center gap-1"
                        >
                          <UserMinus className="w-3.5 h-3.5" />
                          <span>Mời rời</span>
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}

          {modalTab === 'requests' && (
            <div className="space-y-4">
              {pendingRequests.length === 0 ? (
                <p className="text-[13px] text-muted py-4 text-center">
                  Hiện không có yêu cầu xin vào phòng nào.
                </p>
              ) : (
                <div className="space-y-3">
                  {pendingRequests.map((req) => (
                    <div key={req.id} className="flex items-start gap-2.5">
                      <div className="w-9 h-9 rounded-full bg-navy/10 text-navy text-[11px] font-semibold flex items-center justify-center shrink-0">
                        {req.name.slice(0, 2).toUpperCase()}
                      </div>
                      <div className="flex-1 min-w-0 space-y-2">
                        <div>
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[13.5px] font-semibold text-ink truncate">
                              {req.name}
                            </span>
                            <span className="text-[11.5px] text-muted shrink-0">
                              {req.requestedAt}
                            </span>
                          </div>
                          <p className="text-[12px] text-muted truncate">{req.note}</p>
                        </div>
                        {isHost && (
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => onApproveRequest(req.id)}
                              className="flex-1 h-8 px-3 rounded-[7px] bg-navy hover:bg-navyLight text-pureWhite text-[12px] font-medium transition-colors"
                            >
                              Xác nhận
                            </button>
                            <button
                              type="button"
                              onClick={() => onRejectRequest(req.id)}
                              className="flex-1 h-8 px-3 rounded-[7px] bg-surface hover:bg-ash/60 text-ink text-[12px] font-medium transition-colors"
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

              <div className="flex flex-col sm:flex-row gap-2 pt-2">
                <input
                  type="text"
                  value={guestName}
                  onChange={(e) => setGuestName(e.target.value)}
                  placeholder="Tên người xin vào..."
                  className="flex-1 h-9 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                />
                <input
                  type="text"
                  value={guestNote}
                  onChange={(e) => setGuestNote(e.target.value)}
                  placeholder="Lời nhắn..."
                  className="flex-1 h-9 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                />
                <button
                  type="button"
                  onClick={() => {
                    onSimulateJoinRequest(guestName.trim() || undefined, guestNote.trim() || undefined);
                    setGuestName('');
                    setGuestNote('');
                  }}
                  className="h-9 px-3 rounded-[8px] bg-surface hover:bg-ash/60 text-ink text-[12px] font-medium shrink-0"
                >
                  Gửi thử
                </button>
              </div>
            </div>
          )}

          {modalTab === 'friends' && (
            <div className="space-y-4">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px] font-semibold text-ink inline-flex items-center gap-1.5">
                  <UserPlus className="w-4 h-4 text-navy" />
                  <span>Chọn bạn bè để mời vào phòng</span>
                </span>
              </div>

              <div className="space-y-1">
                {acceptedFriends.map((fr) => {
                  const inRoom = members.some(
                    (m) => m.name.startsWith(fr.name) && m.role !== 'guest'
                  );
                  const isPickerOpen = openPickerFriendId === fr.id;

                  return (
                    <div
                      key={fr.id}
                      className="relative px-2 py-2 -mx-2 rounded-[8px] hover:bg-canvas flex items-center justify-between gap-2"
                    >
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="relative shrink-0">
                          <div className="w-8 h-8 rounded-full bg-navy/10 text-navy text-[10.5px] font-semibold flex items-center justify-center">
                            {fr.name.slice(0, 2).toUpperCase()}
                          </div>
                          {fr.online && (
                            <span className="absolute -bottom-0.5 -right-0.5 w-2 h-2 rounded-full bg-moss ring-2 ring-pureWhite" />
                          )}
                        </div>
                        <div className="min-w-0">
                          <span className="text-[13.5px] font-medium text-ink block truncate">
                            {fr.name}
                          </span>
                          <span className="text-[11.5px] text-muted block truncate">{fr.note}</span>
                        </div>
                      </div>

                      <div className="flex items-center gap-1.5 shrink-0">
                        {inRoom ? (
                          <span className="text-[11.5px] text-moss font-medium px-1.5">Đã vào</span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => onInviteFriendToRoom(fr.id, activeTripId)}
                            className="h-8 px-2.5 rounded-[7px] bg-navy text-pureWhite text-[11.5px] font-medium"
                          >
                            Mời vào
                          </button>
                        )}
                        <div className="relative">
                          <button
                            type="button"
                            onClick={() =>
                              setOpenPickerFriendId(isPickerOpen ? null : fr.id)
                            }
                            aria-label={`Chọn phòng để mời ${fr.name}`}
                            className="h-8 px-2 rounded-[7px] bg-surface hover:bg-ash/60 text-ink text-[11.5px] font-medium inline-flex items-center gap-0.5"
                          >
                            <span>Phòng</span>
                            <ChevronDown className="w-3 h-3" />
                          </button>

                          {isPickerOpen && (
                            <div className="absolute right-0 mt-1 w-56 rounded-[9px] bg-pureWhite border border-[#dfd7c9] shadow-lg z-40 p-1 space-y-0.5">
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
                                      setOpenPickerFriendId(null);
                                    }}
                                    className={`w-full px-2 py-1.5 rounded-[6px] text-left flex items-center justify-between gap-2 text-[12px] ${
                                      already ? 'text-muted' : 'text-ink hover:bg-surface'
                                    }`}
                                  >
                                    <span className="truncate">{trip.title.split('·')[0].trim()}</span>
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
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
