import React, { useState } from 'react';
import {
  X,
  Link2,
  Check,
  Shield,
  UserPlus,
  UserMinus,
  ChevronDown,
  LogOut,
  Trash2,
} from 'lucide-react';
import { FriendContact, InvitePolicy, JoinRequest, MemberRole, RoomMember, TripEvent } from '../../types';
import { useTranslation } from '../../i18n/context.ts';

interface InviteModalProps {
  roomTitle: string;
  activeTripId: string;
  inviteCode?: string;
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
  onLeaveRoom?: () => Promise<void> | void;
  onDeleteRoom?: () => Promise<void> | void;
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
  inviteCode,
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
  onSimulateJoinRequest: _onSimulateJoinRequest,
  onApproveRequest,
  onRejectRequest,
  onKickMember,
  onLeaveRoom,
  onDeleteRoom,
  onInviteFriendToRoom,
  onClose,
}) => {
  const { t, locale } = useTranslation();
  const isEn = locale === 'en';
  const [modalTab, setModalTab] = useState<'room' | 'requests' | 'friends'>(initialTab);
  const [copied, setCopied] = useState(false);
  const [copiedCode, setCopiedCode] = useState(false);
  const [openPickerFriendId, setOpenPickerFriendId] = useState<string | null>(null);
  const [confirmingLeave, setConfirmingLeave] = useState(false);
  const [isLeaving, setIsLeaving] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);

  const roleLabels: Record<MemberRole, string> = {
    host: isEn ? 'Host' : ROLE_LABEL.host,
    member: isEn ? 'Member' : ROLE_LABEL.member,
    guest: isEn ? 'Guest' : ROLE_LABEL.guest,
  };

  const origin = typeof window !== 'undefined' ? window.location.origin : 'https://tripmate.app';
  const shortCode = inviteCode || `TM-${activeTripId.replace(/[^a-zA-Z0-9]/g, '').slice(0, 6).toUpperCase()}`;
  const inviteUrl = `${origin}/join/${shortCode}?mode=${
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

  const handleCopyCode = () => {
    navigator.clipboard?.writeText(shortCode).catch(() => {});
    setCopiedCode(true);
    setTimeout(() => setCopiedCode(false), 2000);
  };

  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-2xl max-w-lg w-full max-h-[88vh] flex flex-col overflow-hidden">
        <div className="px-6 pt-5 pb-0 shrink-0 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h3 className="text-[16px] font-semibold text-ink">
                {isEn ? 'Room Settings' : 'Quản lý phòng'}
              </h3>
              <p className="text-[12px] text-muted mt-0.5">{roomTitle}</p>
            </div>
            <button type="button" onClick={onClose} className="p-1.5 rounded-lg hover:bg-surface">
              <X className="w-4 h-4 text-graphite" />
            </button>
          </div>

          <div role="tablist" aria-label={isEn ? 'Room Settings' : 'Quản lý phòng'} className="flex items-center gap-5">
            <button
              type="button"
              role="tab"
              aria-selected={modalTab === 'room'}
              onClick={() => setModalTab('room')}
              className={`pb-2 text-[13px] border-b-2 transition-colors ${
                modalTab === 'room'
                  ? 'border-navy text-ink font-semibold'
                  : 'border-transparent text-muted hover:text-ink font-medium'
              }`}
            >
              {isEn ? 'Access & Members' : 'Chế độ & Thành viên'} ({members.length})
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={modalTab === 'requests'}
              onClick={() => setModalTab('requests')}
              className={`pb-2 text-[13px] border-b-2 transition-colors inline-flex items-center gap-1.5 ${
                modalTab === 'requests'
                  ? 'border-navy text-ink font-semibold'
                  : 'border-transparent text-muted hover:text-ink font-medium'
              }`}
            >
              <span>{t('modals.inviteTabRequests')}</span>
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
              className={`pb-2 text-[13px] border-b-2 transition-colors ${
                modalTab === 'friends'
                  ? 'border-navy text-ink font-semibold'
                  : 'border-transparent text-muted hover:text-ink font-medium'
              }`}
            >
              {t('modals.inviteTabFriends')} ({acceptedFriends.length})
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto tm-scroll px-6 py-5 space-y-6 bg-pureWhite">
          {modalTab === 'room' && (
            <>
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12.5px] font-semibold text-ink inline-flex items-center gap-1.5">
                    <Shield className="w-3.5 h-3.5 text-navy" />
                    <span>{isEn ? 'Room access' : 'Chế độ vào phòng'}</span>
                  </span>
                  {!isHost && (
                    <span className="text-[11.5px] text-muted">
                      {isEn ? 'Host only' : 'Chỉ Trưởng nhóm chỉnh'}
                    </span>
                  )}
                </div>

                <div role="radiogroup" aria-label={isEn ? 'Room access' : 'Chế độ vào phòng'} className="space-y-1">
                  <button
                    type="button"
                    role="radio"
                    aria-checked={invitePolicy === 'OPEN_FRIENDS'}
                    disabled={!isHost}
                    onClick={() => onChangeInvitePolicy('OPEN_FRIENDS')}
                    className={`w-full text-left px-2.5 py-2 -mx-2.5 rounded-[8px] flex items-start gap-2.5 transition-colors hover:bg-canvas/70 ${
                      !isHost ? 'opacity-70 cursor-not-allowed' : ''
                    }`}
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
                      <span className="block text-[13px] font-medium text-ink">
                        {isEn ? 'Open · Friends join directly' : 'Phòng mở · Bạn bè tự vào'}
                      </span>
                      <span className="block text-[11.5px] text-muted">
                        {isEn
                          ? 'Anyone with the code or link joins immediately.'
                          : 'Bạn bè tự vào thẳng phòng không cần chờ duyệt.'}
                      </span>
                    </span>
                  </button>

                  <button
                    type="button"
                    role="radio"
                    aria-checked={invitePolicy === 'APPROVAL_REQUIRED'}
                    disabled={!isHost}
                    onClick={() => onChangeInvitePolicy('APPROVAL_REQUIRED')}
                    className={`w-full text-left px-2.5 py-2 -mx-2.5 rounded-[8px] flex items-start gap-2.5 transition-colors hover:bg-canvas/70 ${
                      !isHost ? 'opacity-70 cursor-not-allowed' : ''
                    }`}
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
                      <span className="block text-[13px] font-medium text-ink">
                        {isEn ? 'Private · Host approval required' : 'Phòng kín · Cần duyệt khi vào'}
                      </span>
                      <span className="block text-[11.5px] text-muted">
                        {isEn
                          ? 'Requests must be approved by the host.'
                          : 'Người xin vào cần Trưởng nhóm xác nhận.'}
                      </span>
                    </span>
                  </button>
                </div>

                <div className="pt-1 flex items-center justify-between gap-3">
                  <span className="text-[13px] text-ink">
                    {isEn ? 'Allow guests to preview itinerary' : 'Cho người xin vào xem qua lịch trình'}
                  </span>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={allowGuestPreview}
                    aria-label={isEn ? 'Allow guests to preview itinerary' : 'Cho người xin vào xem qua lịch trình'}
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
              </div>

              <div className="space-y-3">
                <div className="flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <span className="block text-[11.5px] text-muted">
                      {isEn ? 'Invite Code' : 'Mã mời'}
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
                    {copiedCode ? <Check className="w-3.5 h-3.5 text-moss" /> : null}
                    {copiedCode ? (isEn ? 'Copied' : 'Đã chép') : isEn ? 'Copy code' : 'Chép mã'}
                  </button>
                </div>

                <div className="space-y-1">
                  <span className="block text-[11.5px] text-muted">
                    {isEn ? 'Invite Link' : 'Link mời'}
                  </span>
                  <div className="flex items-center gap-2">
                    <Link2 className="w-3.5 h-3.5 text-muted shrink-0" />
                    <input
                      type="text"
                      readOnly
                      value={inviteUrl}
                      className="flex-1 bg-transparent text-[12px] font-mono text-muted outline-none min-w-0 truncate"
                    />
                    <button
                      type="button"
                      onClick={handleCopy}
                      className="h-8 px-3 rounded-[7px] bg-navy text-canvas hover:bg-navy/90 text-[12px] font-medium inline-flex items-center gap-1 shrink-0 transition-colors"
                    >
                      {copied ? <Check className="w-3.5 h-3.5" /> : null}
                      {copied ? (isEn ? 'Copied' : 'Đã chép') : isEn ? 'Copy link' : 'Chép link'}
                    </button>
                  </div>
                </div>
              </div>

              <div className="space-y-2">
                <p className="text-[12.5px] font-semibold text-ink">
                  {isEn ? 'Members' : 'Thành viên trong phòng'} ({members.length})
                </p>
                <div className="space-y-1">
                  {members.map((m) => (
                    <div
                      key={m.id}
                      className="px-2.5 py-2 -mx-2.5 rounded-[8px] hover:bg-canvas/70 transition-colors flex flex-wrap items-center justify-between gap-2"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="text-[13.5px] font-medium text-ink">{m.name}</span>
                          <span className="text-[12px] text-muted">· {roleLabels[m.role]}</span>
                        </div>
                        {m.note && <p className="text-[11.5px] text-muted mt-0.5 truncate">{m.note}</p>}
                      </div>

                      {isHost && m.role !== 'host' && (
                        <button
                          type="button"
                          onClick={() => onKickMember(m.id)}
                          className="h-8 px-2 rounded-[7px] text-terracotta hover:bg-terracotta/10 text-[12px] font-medium inline-flex items-center gap-1"
                        >
                          <UserMinus className="w-3.5 h-3.5" />
                          <span>{isEn ? 'Remove' : 'Mời rời'}</span>
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              {(onLeaveRoom || (isHost && onDeleteRoom)) && activeRole !== 'guest' && (
                <div className="pt-2 space-y-2.5">
                  <div className="flex flex-wrap items-center gap-2">
                    {onLeaveRoom && !confirmingLeave && !confirmingDelete && (
                      <button
                        type="button"
                        onClick={() => setConfirmingLeave(true)}
                        className="h-9 px-3 -ml-3 rounded-[8px] text-[13px] font-medium text-terracotta hover:bg-terracotta/10 inline-flex items-center gap-2 transition-colors"
                      >
                        <LogOut className="w-3.5 h-3.5" />
                        <span>{isEn ? 'Leave room' : 'Rời khỏi nhóm'}</span>
                      </button>
                    )}
                    {isHost && onDeleteRoom && !confirmingLeave && !confirmingDelete && (
                      <button
                        type="button"
                        onClick={() => setConfirmingDelete(true)}
                        className="h-9 px-3 rounded-[8px] text-[13px] font-medium text-terracotta hover:bg-terracotta/10 inline-flex items-center gap-2 transition-colors"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                        <span>{isEn ? 'Delete room' : 'Xóa phòng'}</span>
                      </button>
                    )}
                  </div>

                  {confirmingLeave && onLeaveRoom && (
                    <div className="space-y-2.5">
                      <p className="text-[12.5px] text-muted">
                        {isHost
                          ? members.length > 1
                            ? isEn
                              ? 'Host role will automatically transfer to the next member.'
                              : 'Quyền Trưởng nhóm sẽ tự chuyển cho thành viên tiếp theo.'
                            : isEn
                            ? 'You are the last member. Leaving will delete this empty room.'
                            : 'Bạn là thành viên cuối cùng. Rời nhóm sẽ giải tán phòng này.'
                          : isEn
                          ? 'Are you sure you want to leave this trip room?'
                          : 'Bạn có chắc muốn rời khỏi phòng chuyến đi này?'}
                      </p>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          disabled={isLeaving}
                          onClick={async () => {
                            setIsLeaving(true);
                            try {
                              await onLeaveRoom();
                              onClose();
                            } finally {
                              setIsLeaving(false);
                              setConfirmingLeave(false);
                            }
                          }}
                          className="h-8 px-3.5 rounded-[7px] bg-terracotta text-pureWhite hover:bg-terracotta/90 text-[12.5px] font-medium transition-colors disabled:opacity-60"
                        >
                          {isLeaving
                            ? isEn
                              ? 'Leaving...'
                              : 'Đang rời...'
                            : isEn
                            ? 'Confirm leave'
                            : 'Xác nhận rời nhóm'}
                        </button>
                        <button
                          type="button"
                          disabled={isLeaving}
                          onClick={() => setConfirmingLeave(false)}
                          className="h-8 px-3 rounded-[7px] hover:bg-canvas text-[12.5px] font-medium text-muted hover:text-ink transition-colors"
                        >
                          {isEn ? 'Cancel' : 'Hủy'}
                        </button>
                      </div>
                    </div>
                  )}

                  {confirmingDelete && isHost && onDeleteRoom && (
                    <div className="space-y-2.5">
                      <p className="text-[12.5px] text-muted">
                        {isEn
                          ? 'Permanently delete this trip room for all members?'
                          : 'Xóa vĩnh viễn phòng chuyến đi này cho tất cả thành viên?'}
                      </p>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          disabled={isDeleting}
                          onClick={async () => {
                            setIsDeleting(true);
                            try {
                              await onDeleteRoom();
                              onClose();
                            } finally {
                              setIsDeleting(false);
                              setConfirmingDelete(false);
                            }
                          }}
                          className="h-8 px-3.5 rounded-[7px] bg-terracotta text-pureWhite hover:bg-terracotta/90 text-[12.5px] font-medium transition-colors disabled:opacity-60"
                        >
                          {isDeleting
                            ? isEn
                              ? 'Deleting...'
                              : 'Đang xóa...'
                            : isEn
                            ? 'Confirm delete'
                            : 'Xác nhận xóa phòng'}
                        </button>
                        <button
                          type="button"
                          disabled={isDeleting}
                          onClick={() => setConfirmingDelete(false)}
                          className="h-8 px-3 rounded-[7px] hover:bg-canvas text-[12.5px] font-medium text-muted hover:text-ink transition-colors"
                        >
                          {isEn ? 'Cancel' : 'Hủy'}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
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
