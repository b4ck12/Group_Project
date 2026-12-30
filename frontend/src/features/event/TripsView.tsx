import React, { useState, useMemo, useCallback } from 'react';
import {
  Search,
  Plus,
  ArrowRight,
  KeyRound,
  BookOpen,
  Clock,
} from 'lucide-react';
import { InvitePolicy, MemberRole, TripEvent } from '../../types';
import type { MyJoinRequestDto } from '../../lib/apiClient';
import { CustomSelect } from '../../components/CustomSelect';
import { CustomDatePicker } from '../../components/CustomDatePicker';
import { useTranslation } from '../../i18n/context.ts';

interface TripsViewProps {
  trips: TripEvent[];
  myJoinRequests?: MyJoinRequestDto[];
  unreadByRoom?: Record<string, number>;
  activeTripId: string;
  currentUser: string;
  currentUserId?: string;
  currentUserEmail?: string;
  currentUserFullName?: string;
  onSelectTrip: (tripId: string, targetTab?: 'room' | 'memories' | 'checklist') => void;
  onOpenTripRequests?: (tripId: string) => void;
  onCreateTrip: (input: {
    title: string;
    destination: string;
    startDate: string;
    endDate: string;
    duration: string;
    invitePolicy?: InvitePolicy;
  }) => void;
  onJoinByCode: (code: string, asRoleIntent?: 'member' | 'request') => Promise<boolean> | void;
}

export const TripsView: React.FC<TripsViewProps> = ({
  trips,
  myJoinRequests = [],
  unreadByRoom = {},
  activeTripId,
  currentUser,
  currentUserId,
  currentUserEmail,
  currentUserFullName,
  onSelectTrip,
  onOpenTripRequests,
  onCreateTrip,
  onJoinByCode,
}) => {
  const { t, locale } = useTranslation();
  const isEn = locale === 'en';
  const roleBadge: Record<MemberRole, string> = {
    host: t('trips.badgeHost'),
    member: t('trips.badgeMember'),
  };
  const [searchQuery, setSearchQuery] = useState('');
  const [locationFilter, setLocationFilter] = useState('ALL');
  const [roleFilter, setRoleFilter] = useState<'ALL' | 'HOST' | 'MEMBER'>('ALL');
  const [dateFilter, setDateFilter] = useState('');
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [showJoinForm, setShowJoinForm] = useState(false);

  const [joinCode, setJoinCode] = useState('');
  const [joiningByCode, setJoiningByCode] = useState(false);

  const [newTitle, setNewTitle] = useState('');
  const [newDest, setNewDest] = useState('');
  const [newStart, setNewStart] = useState('');
  const [newEnd, setNewEnd] = useState('');
  const [newDuration, setNewDuration] = useState('');
  const [newInvitePolicy, setNewInvitePolicy] = useState<InvitePolicy>('APPROVAL_REQUIRED');

  const computeDuration = (start: string, end: string): string => {
    if (!start || !end) return '';
    const s = new Date(`${start}T00:00:00`);
    const e = new Date(`${end}T00:00:00`);
    if (Number.isNaN(s.getTime()) || Number.isNaN(e.getTime()) || e < s) return '';
    const days = Math.round((e.getTime() - s.getTime()) / 86400000) + 1;
    if (days <= 1) return isEn ? '1 day' : '1 ngày';
    return isEn ? `${days} days ${days - 1} nights` : `${days} ngày ${days - 1} đêm`;
  };

  const locations = useMemo(
    () => Array.from(new Set(trips.map((t) => t.destination).filter(Boolean))),
    [trips]
  );

  const getUserRoleInTrip = useCallback(
    (trip: TripEvent): MemberRole => {
      const normalizedUser = currentUser.trim().toLowerCase();
      const normalizedFullName = (currentUserFullName || '').trim().toLowerCase();
      const normalizedEmail = (currentUserEmail || '').trim().toLowerCase();
      const hasRealMembers =
        trip.members.length > 0 &&
        !(trip.members.length === 1 && trip.members[0].joinedAt === 'Thành viên phòng');
      if (hasRealMembers) {
        const found = trip.members.find((m) => {
          if (currentUserId && m.userId && m.userId === currentUserId) return true;
          if (normalizedEmail && m.note && m.note.trim().toLowerCase() === normalizedEmail) return true;
          const memberName = m.name.trim().toLowerCase();
          if (normalizedFullName && memberName === normalizedFullName) return true;
          if (normalizedUser && (memberName.includes(normalizedUser) || normalizedUser.includes(memberName))) return true;
          return false;
        });
        if (found) return found.role;
      }
      if (trip.myRole) return trip.myRole;
      if (trip.createdBy && currentUserId) {
        return trip.createdBy === currentUserId ? 'host' : 'member';
      }
      return 'member';
    },
    [currentUser, currentUserId, currentUserEmail, currentUserFullName]
  );

  const filteredTrips = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return trips.filter((trip) => {
      const myRole = getUserRoleInTrip(trip);
      const matchesRole =
        roleFilter === 'ALL' ||
        (roleFilter === 'HOST' && myRole === 'host') ||
        (roleFilter === 'MEMBER' && myRole === 'member');
      const matchesQuery =
        !q ||
        trip.title.toLowerCase().includes(q) ||
        trip.destination.toLowerCase().includes(q);
      const matchesLocation =
        locationFilter === 'ALL' || trip.destination === locationFilter;
      const matchesDate =
        !dateFilter ||
        trip.startDate.includes(dateFilter) ||
        trip.endDate.includes(dateFilter) ||
        (dateFilter >= trip.startDate && dateFilter <= trip.endDate);
      return matchesRole && matchesQuery && matchesLocation && matchesDate;
    });
  }, [trips, searchQuery, locationFilter, roleFilter, dateFilter, getUserRoleInTrip]);

  const handleCreateSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim() && !newDest.trim()) return;
    const resolvedDuration = newDuration.trim() || (isEn ? 'Flexible' : 'Linh hoạt');
    onCreateTrip({
      title: newTitle.trim() || `${newDest.trim()} · ${resolvedDuration}`,
      destination: newDest.trim() || (isEn ? 'Undecided' : 'Chưa chốt điểm đến'),
      startDate: newStart,
      endDate: newEnd,
      duration: resolvedDuration,
      invitePolicy: newInvitePolicy,
    });
    setNewTitle('');
    setNewDest('');
    setNewStart('');
    setNewEnd('');
    setNewDuration('');
    setShowCreateForm(false);
  };

  const handleJoinSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = joinCode.trim();
    if (!cleaned || joiningByCode) return;
    setJoiningByCode(true);
    try {
      const ok = await onJoinByCode(cleaned, 'request');
      if (ok !== false) {
        setJoinCode('');
        setShowJoinForm(false);
      }
    } finally {
      setJoiningByCode(false);
    }
  };

  return (
    <div className="max-w-[1280px] w-full mx-auto px-5 sm:px-8 lg:px-20 py-10 space-y-7">
      {/* Editorial Dashboard Header */}
      <div className="flex flex-wrap items-end justify-between gap-4 pb-6 border-b border-[#dfd7c9]">
        <div>
          <h2 className="text-[28px] lg:text-[34px] font-semibold text-ink tracking-[-0.025em] leading-tight">
            {locale === 'en' ? `${currentUser}'s Trips (${trips.length})` : `${t('trips.headingOf')} ${currentUser} (${trips.length})`}
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => {
              setShowJoinForm((v) => !v);
              setShowCreateForm(false);
            }}
            className="h-11 px-4 rounded-[8px] border border-[#182230]/20 bg-transparent hover:bg-surface text-ink text-[14px] font-medium inline-flex items-center gap-2 transition-colors"
          >
            <KeyRound className="w-4 h-4 text-navy" />
            <span>{t('trips.joinByCode')}</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setShowCreateForm((v) => !v);
              setShowJoinForm(false);
            }}
            className="h-11 px-5 rounded-[8px] bg-navy hover:bg-navy/90 text-canvas text-[14px] font-medium inline-flex items-center gap-2 transition-colors"
          >
            <Plus className="w-4 h-4" />
            <span>{t('trips.createHost')}</span>
          </button>
        </div>
      </div>

      {myJoinRequests.length > 0 && (
        <section aria-label={isEn ? 'Pending room requests' : 'Nhóm đang chờ duyệt'} className="space-y-2">
          <div className="flex items-center gap-2 text-[13px] font-medium text-muted">
            <Clock className="w-3.5 h-3.5 text-navy shrink-0" />
            <span>
              {isEn
                ? `Awaiting approval · ${myJoinRequests.length}`
                : `Đang chờ xét duyệt · ${myJoinRequests.length}`}
            </span>
          </div>

          <div className="divide-y divide-[#e6dfd3]">
            {myJoinRequests.map((req) => (
              <div
                key={req.id}
                className="py-2.5 px-2 -mx-2 rounded-[8px] hover:bg-pureWhite/80 transition-colors flex items-center justify-between gap-4"
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <span
                    className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                      req.status === 'rejected' ? 'bg-terracotta' : 'bg-navy'
                    }`}
                  />
                  <span className="text-[14px] font-semibold text-ink truncate">
                    {req.event_name}
                  </span>
                  <span className="text-[12.5px] text-muted truncate">
                    {req.destination}
                    {req.invite_code ? ` · ${req.invite_code}` : ''}
                  </span>
                </div>

                <span
                  className={`text-[12px] font-medium shrink-0 ${
                    req.status === 'rejected' ? 'text-terracotta' : 'text-navy'
                  }`}
                >
                  {req.status === 'rejected'
                    ? isEn
                      ? 'Declined'
                      : 'Từ chối'
                    : isEn
                    ? 'Pending'
                    : 'Chờ duyệt'}
                </span>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Join by Invite Code Form — open inline band */}
      {showJoinForm && (
        <form
          onSubmit={handleJoinSubmit}
          className="pb-6 border-b border-[#dfd7c9] flex flex-col sm:flex-row items-end gap-3"
        >
          <div className="flex-1 w-full">
            <label className="text-[13px] font-medium text-ink block mb-1.5">
              {isEn ? 'Room code or invite link' : 'Mã phòng / Link mời'}
            </label>
            <input
              type="text"
              value={joinCode}
              onChange={(e) => setJoinCode(e.target.value)}
              placeholder={isEn ? 'Enter room code or invite link...' : 'Nhập mã mời hoặc link tham gia...'}
              className="w-full h-11 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
            />
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => setShowJoinForm(false)}
              className="h-11 px-3.5 rounded-[8px] border border-[#dfd7c9] text-[13px] font-medium text-muted hover:text-ink"
            >
              {t('trips.cancel')}
            </button>
            <button
              type="submit"
              disabled={joiningByCode}
              className="h-11 px-5 rounded-[8px] bg-navy text-canvas text-[14px] font-medium disabled:opacity-60"
            >
              {t('trips.sendJoin')}
            </button>
          </div>
        </form>
      )}

      {/* Create New Trip Form — clean structured flat card */}
      {showCreateForm && (
        <form
          onSubmit={handleCreateSubmit}
          className="p-5 sm:p-6 rounded-[14px] bg-pureWhite border border-[#dfd7c9] space-y-4"
        >
          <div className="flex items-start justify-between gap-3">
            <div>
              <h3 className="text-[16px] font-semibold text-ink">
                {isEn ? 'Create a new Trip Room' : 'Tạo phòng chuyến đi mới'}
              </h3>
              <p className="text-[12.5px] text-muted mt-0.5">
                {isEn
                  ? 'Leave dates or duration blank if your group has not decided yet.'
                  : 'Có thể bỏ trống ngày đi hoặc thời lượng nếu cả nhóm chưa chốt.'}
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="text-[12.5px] font-medium text-ink block mb-1.5">
                {isEn ? 'Trip Title' : 'Tên chuyến đi'}
              </label>
              <input
                type="text"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder={isEn ? 'e.g., Kyoto Autumn Escape' : 'VD: Sa Pa Săn Mây'}
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy"
              />
            </div>

            <div>
              <label className="text-[12.5px] font-medium text-ink block mb-1.5">
                {isEn ? 'Destination' : 'Điểm đến'}
              </label>
              <input
                type="text"
                value={newDest}
                onChange={(e) => setNewDest(e.target.value)}
                placeholder={isEn ? 'Flexible or e.g., Kyoto, Hoi An' : 'Chưa chốt hoặc VD: Sa Pa, Hội An'}
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div>
              <label className="text-[12.5px] font-medium text-ink block mb-1.5">
                {isEn ? 'Start Date' : 'Ngày đi'}
              </label>
              <CustomDatePicker
                mode="date"
                size="sm"
                surface="canvas"
                value={newStart}
                onChange={(val) => {
                  setNewStart(val);
                  if (val && newEnd && newEnd < val) {
                    setNewEnd('');
                  } else if (val && newEnd) {
                    const calc = computeDuration(val, newEnd);
                    if (calc) setNewDuration(calc);
                  }
                }}
                placeholder={isEn ? 'Flexible' : 'Chưa chốt ngày'}
                ariaLabel={isEn ? 'Start date' : 'Ngày đi'}
              />
            </div>

            <div>
              <label className="text-[12.5px] font-medium text-ink block mb-1.5">
                {isEn ? 'End Date' : 'Ngày về'}
              </label>
              <CustomDatePicker
                mode="date"
                size="sm"
                surface="canvas"
                minDate={newStart || undefined}
                value={newEnd}
                onChange={(val) => {
                  setNewEnd(val);
                  if (newStart && val) {
                    const calc = computeDuration(newStart, val);
                    if (calc) setNewDuration(calc);
                  }
                }}
                placeholder={isEn ? 'Flexible' : 'Chưa chốt ngày'}
                ariaLabel={isEn ? 'End date' : 'Ngày về'}
              />
            </div>

            <div>
              <label className="text-[12.5px] font-medium text-ink block mb-1.5">
                {isEn ? 'Duration' : 'Thời lượng'}
              </label>
              <input
                type="text"
                value={newDuration}
                onChange={(e) => setNewDuration(e.target.value)}
                placeholder={isEn ? 'Flexible · e.g., 3 days 2 nights' : 'Chưa chốt · VD: 3 ngày 2 đêm'}
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 items-end">
            <div>
              <label className="text-[12.5px] font-medium text-ink block mb-1.5">
                {isEn ? 'Room Join Policy' : 'Chế độ vào phòng'}
              </label>
              <CustomSelect
                value={newInvitePolicy === 'OPEN_FRIENDS' ? 'OPEN_FRIENDS' : 'CLOSED'}
                onChange={(val) =>
                  setNewInvitePolicy(
                    val === 'OPEN_FRIENDS'
                      ? 'OPEN_FRIENDS'
                      : newInvitePolicy === 'FRIENDS_AUTO'
                        ? 'FRIENDS_AUTO'
                        : 'APPROVAL_REQUIRED'
                  )
                }
                options={[
                  {
                    value: 'CLOSED',
                    label: isEn ? 'Closed Room · Approval required' : 'Phòng kín · Cần duyệt khi vào',
                  },
                  {
                    value: 'OPEN_FRIENDS',
                    label: isEn ? 'Open Room · Public code/link' : 'Phòng mở · Vào ngay bằng mã / link',
                  },
                ]}
                ariaLabel={isEn ? 'Room Join Policy' : 'Chế độ vào phòng'}
              />
            </div>

            {newInvitePolicy !== 'OPEN_FRIENDS' && (
              <div className="flex items-center justify-between gap-3 h-10">
                <span className="text-[13px] text-ink">
                  {isEn ? 'Allow friends in group to join freely' : 'Bạn bè trong nhóm tự vào'}
                </span>
                <button
                  type="button"
                  role="switch"
                  aria-checked={newInvitePolicy === 'FRIENDS_AUTO'}
                  aria-label={isEn ? 'Allow friends in group to join freely' : 'Bạn bè trong nhóm tự vào'}
                  onClick={() =>
                    setNewInvitePolicy(
                      newInvitePolicy === 'FRIENDS_AUTO' ? 'APPROVAL_REQUIRED' : 'FRIENDS_AUTO'
                    )
                  }
                  className={`w-11 h-6 rounded-full p-0.5 transition-colors shrink-0 ${
                    newInvitePolicy === 'FRIENDS_AUTO' ? 'bg-navy' : 'bg-[#d6cfc2]'
                  }`}
                >
                  <span
                    className={`block w-5 h-5 rounded-full bg-pureWhite transition-transform ${
                      newInvitePolicy === 'FRIENDS_AUTO' ? 'translate-x-5' : 'translate-x-0'
                    }`}
                  />
                </button>
              </div>
            )}

          </div>

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setShowCreateForm(false)}
              className="h-10 px-4 rounded-[8px] border border-[#dfd7c9] text-[13px] font-medium text-muted hover:text-ink hover:bg-canvas transition-colors"
            >
              {t('trips.cancel')}
            </button>
            <button
              type="submit"
              className="h-10 px-5 rounded-[8px] bg-navy hover:bg-navy/90 text-canvas text-[13px] font-semibold transition-colors"
            >
              {t('trips.createSubmit')}
            </button>
          </div>
        </form>
      )}

      {/* Search + Role Filter + Location/Date Filter */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          {[
            { id: 'ALL', label: t('trips.filterAll') },
            { id: 'HOST', label: t('trips.filterHost') },
            { id: 'MEMBER', label: t('trips.filterMember') },
          ].map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setRoleFilter(item.id as 'ALL' | 'HOST' | 'MEMBER')}
              className={`h-9 px-4 rounded-[8px] text-[13px] font-medium border transition-colors ${
                roleFilter === item.id
                  ? 'bg-ink text-canvas border-ink'
                  : 'bg-transparent border-[#182230]/15 text-muted hover:text-ink'
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-3">
          <div className="md:col-span-5 relative">
            <Search className="w-4 h-4 text-muted absolute left-3.5 top-3.5" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={t('trips.searchPlaceholder')}
              aria-label="Tìm kiếm theo tên chuyến đi"
              className="w-full h-11 pl-10 pr-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
            />
          </div>

          <div className="md:col-span-4">
            <CustomSelect
              value={locationFilter}
              onChange={setLocationFilter}
              ariaLabel="Lọc theo địa điểm"
              options={[
                { value: 'ALL', label: t('trips.allLocations') },
                ...locations.map((loc) => ({ value: loc, label: loc })),
              ]}
              className="[&>button]:h-11"
            />
          </div>

          <div className="md:col-span-3 flex items-center gap-2">
            <CustomDatePicker
              mode="month"
              value={dateFilter}
              onChange={setDateFilter}
              placeholder={t('trips.byMonth')}
              ariaLabel="Lọc theo tháng"
              className="flex-1"
            />
            {(searchQuery || locationFilter !== 'ALL' || roleFilter !== 'ALL' || dateFilter) && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('');
                  setLocationFilter('ALL');
                  setRoleFilter('ALL');
                  setDateFilter('');
                }}
                className="h-11 px-3 rounded-[8px] border border-[#dfd7c9] text-[13px] font-medium text-ink hover:bg-surface shrink-0"
              >
                {t('trips.reset')}
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Minimal Editorial Tiles Grid */}
      {filteredTrips.length === 0 ? (
        <div className="py-12 text-center border-t border-[#dfd7c9] space-y-1">
          <p className="text-[16px] font-medium text-ink">{t('trips.emptyTitle')}</p>
          <p className="text-[14px] text-muted">{t('trips.emptyDesc')}</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {filteredTrips.map((trip) => {
            const isActive = trip.id === activeTripId;
            const myRole = getUserRoleInTrip(trip);
            const hasRealMembers =
              trip.members.length > 0 &&
              !(trip.members.length === 1 && trip.members[0].joinedAt === 'Thành viên phòng');
            const displayMemberCount = hasRealMembers
              ? trip.members.length
              : (trip.memberCount ?? trip.members.length);
            const pendingCount = trip.joinRequests.filter((r) => r.status === 'pending').length;
            const unreadCount = unreadByRoom[trip.id] || 0;
            const totalStops =
              trip.day1Stops.length + trip.day2Stops.length + trip.day3Stops.length;

            return (
              <article key={trip.id} className="group flex flex-col gap-3">
                <div
                  onClick={() => onSelectTrip(trip.id, 'room')}
                  className={`relative aspect-[16/10] rounded-[12px] overflow-hidden bg-surface cursor-pointer ${
                    isActive ? 'ring-2 ring-navy' : ''
                  }`}
                >
                  <img
                    src={trip.coverImage}
                    alt={trip.title}
                    className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-[1.02]"
                  />

                  <div className="absolute top-3 left-3 flex items-center gap-1.5">
                    <span className="px-2.5 py-0.5 rounded-[6px] bg-pureWhite/95 text-[12px] font-medium text-ink">
                      {roleBadge[myRole]}
                    </span>
                    {unreadCount > 0 && (
                      <span className="px-2 py-0.5 rounded-[6px] bg-navy text-canvas text-[11.5px] font-semibold tabular-nums">
                        {unreadCount} {isEn ? 'unread' : 'tin chưa đọc'}
                      </span>
                    )}
                    {myRole === 'host' && pendingCount > 0 && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (onOpenTripRequests) onOpenTripRequests(trip.id);
                          else onSelectTrip(trip.id, 'room');
                        }}
                        className="px-2.5 py-0.5 rounded-[6px] bg-terracotta hover:bg-terracotta/90 text-pureWhite text-[12px] font-medium transition-colors"
                      >
                        {pendingCount} {t('trips.joinRequests')}
                      </button>
                    )}
                  </div>

                  <div className="absolute inset-x-0 bottom-0 p-3.5 bg-gradient-to-t from-[#182230]/85 via-[#182230]/45 to-transparent text-canvas opacity-0 group-hover:opacity-100 transition-opacity duration-200 pointer-events-none">
                    <p className="text-[12px]">
                      {trip.messages.length} {t('trips.messages')} · {totalStops} {t('trips.stops')} · {trip.memories.length} {t('trips.posts')}
                    </p>
                  </div>
                </div>

                <div className="space-y-1">
                  <div className="flex items-center justify-between text-[13px] text-muted">
                    <span>{trip.destination}</span>
                    <span>
                      {trip.startDate} · {displayMemberCount} {t('trips.people')}
                    </span>
                  </div>
                  <h3 className="text-[18px] font-medium text-ink tracking-[-0.015em] leading-snug">
                    {trip.title}
                  </h3>
                </div>

                <div className="flex items-center gap-2 pt-0.5">
                  <button
                    type="button"
                    onClick={() => onSelectTrip(trip.id, 'room')}
                    className={`flex-1 h-10 px-3.5 rounded-[8px] text-[14px] font-medium inline-flex items-center justify-center gap-1.5 transition-colors ${
                      isActive
                        ? 'bg-navy text-canvas'
                        : 'border border-[#182230]/15 bg-transparent text-ink hover:border-[#182230]/35 hover:bg-surface'
                    }`}
                  >
                    <span>{isActive ? t('trips.openRoom') : t('trips.enterRoom')}</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => onSelectTrip(trip.id, 'memories')}
                    className="h-10 px-3.5 rounded-[8px] border border-[#182230]/15 text-[14px] font-medium text-ink hover:border-[#182230]/35 hover:bg-surface inline-flex items-center gap-1.5"
                    title={t('trips.memoriesBtn')}
                  >
                    <BookOpen className="w-4 h-4 text-navy" />
                    <span>{t('trips.memoriesBtn')}</span>
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
