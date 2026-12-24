import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Copy, Link2, Search, UserMinus, UserPlus, Users } from 'lucide-react';
import { FriendContact, TripEvent } from '../../types';
import { tripApi } from '../../lib/apiClient';
import { useTranslation } from '../../i18n/context.ts';
import { UserProfileModal } from './UserProfileModal';

interface FriendsViewProps {
  currentUserId?: string;
  friends: FriendContact[];
  trips: TripEvent[];
  onAcceptFriend: (friendId: string) => void;
  onRejectFriend?: (friendId: string) => void;
  onRemoveFriend: (friendId: string) => void;
  onAddFriend: (nameOrLink: string, note?: string) => void;
  onInviteFriendToRoom: (friendId: string, targetTripId: string) => void;
}

export const FriendsView: React.FC<FriendsViewProps> = ({
  currentUserId = '',
  friends,
  trips,
  onAcceptFriend,
  onRejectFriend,
  onRemoveFriend,
  onAddFriend,
  onInviteFriendToRoom,
}) => {
  const { t, locale } = useTranslation();
  const isEn = locale === 'en';
  const [subTab, setSubTab] = useState<'all' | 'requests'>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [newFriendName, setNewFriendName] = useState('');
  const [directoryResults, setDirectoryResults] = useState<
    {
      id: string;
      friend_code: string;
      full_name: string;
      email: string;
      avatar_url?: string | null;
      bio?: string | null;
      quote?: string | null;
      interests?: string[];
      friendship_status: 'none' | 'accepted' | 'pending_in' | 'pending_out';
    }[]
  >([]);
  const [viewingUserId, setViewingUserId] = useState<string | null>(null);
  const [isSearchingDirectory, setIsSearchingDirectory] = useState(false);
  const [submittedSearchQuery, setSubmittedSearchQuery] = useState<string | null>(null);
  const [submittedSearchResults, setSubmittedSearchResults] = useState<
    {
      id: string;
      friend_code: string;
      full_name: string;
      email: string;
      avatar_url?: string | null;
      bio?: string | null;
      quote?: string | null;
      interests?: string[];
      friendship_status: 'none' | 'accepted' | 'pending_in' | 'pending_out';
    }[]
  >([]);
  const [copiedCode, setCopiedCode] = useState(false);
  const [copiedLink, setCopiedLink] = useState(false);
  const [showMyCodePopover, setShowMyCodePopover] = useState(false);
  const [openInviteForFriendId, setOpenInviteForFriendId] = useState<string | null>(null);
  const [recentInviteFeedback, setRecentInviteFeedback] = useState<string | null>(null);
  const [sentRequestBanner, setSentRequestBanner] = useState<string | null>(null);
  const popoverRootRef = useRef<HTMLDivElement>(null);

  const myFriendCode = currentUserId ? `TMU-${currentUserId.replace(/-/g, '').slice(0, 6).toUpperCase()}` : '';
  const myFriendLink =
    typeof window !== 'undefined' && myFriendCode
      ? `${window.location.origin}/add-friend/${myFriendCode}`
      : '';

  useEffect(() => {
    const q = newFriendName.trim();
    if (q.length < 2) {
      setDirectoryResults([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setIsSearchingDirectory(true);
      tripApi
        .searchFriends(q)
        .then((res) => {
          if (!cancelled) setDirectoryResults(res);
        })
        .catch(() => {
          if (!cancelled) setDirectoryResults([]);
        })
        .finally(() => {
          if (!cancelled) setIsSearchingDirectory(false);
        });
    }, 220);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [newFriendName]);

  const acceptedFriends = useMemo(
    () => friends.filter((f) => f.status === 'accepted'),
    [friends]
  );
  const incomingFriends = useMemo(
    () => friends.filter((f) => f.status === 'pending_incoming'),
    [friends]
  );
  const outgoingFriends = useMemo(
    () => friends.filter((f) => f.status === 'pending_outgoing'),
    [friends]
  );

  const filteredAccepted = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return acceptedFriends;
    return acceptedFriends.filter(
      (f) =>
        f.name.toLowerCase().includes(q) ||
        (f.note && f.note.toLowerCase().includes(q))
    );
  }, [acceptedFriends, searchQuery]);

  const filteredIncoming = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return incomingFriends;
    return incomingFriends.filter(
      (f) =>
        f.name.toLowerCase().includes(q) ||
        (f.note && f.note.toLowerCase().includes(q))
    );
  }, [incomingFriends, searchQuery]);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (popoverRootRef.current && !popoverRootRef.current.contains(e.target as Node)) {
        setOpenInviteForFriendId(null);
        setShowMyCodePopover(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, []);

  const handleInviteToTrip = (friend: FriendContact, trip: TripEvent) => {
    onInviteFriendToRoom(friend.id, trip.id);
    setRecentInviteFeedback(`Đã mời ${friend.name} vào phòng "${trip.title.split('·')[0].trim()}".`);
    setTimeout(() => setRecentInviteFeedback(null), 3000);
  };

  return (
    <div ref={popoverRootRef} className="max-w-[1160px] w-full mx-auto px-5 sm:px-8 lg:px-16 py-10 space-y-6">
      {/* Header + Add Friend */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-[28px] lg:text-[34px] font-semibold text-ink tracking-[-0.025em] leading-tight">
            {t('friends.title')}
          </h2>
        </div>

        <div className="relative flex items-center gap-2">
          {myFriendCode && (
            <div className="relative">
              <button
                type="button"
                onClick={() => setShowMyCodePopover((v) => !v)}
                className="h-10 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] hover:bg-canvas text-ink text-[13px] font-medium inline-flex items-center gap-1.5 shrink-0 transition-colors"
              >
                <Link2 className="w-3.5 h-3.5 text-navy" />
                <span>{isEn ? 'My Link' : 'Mã của tôi'}</span>
              </button>

              {showMyCodePopover && (
                <div className="absolute right-0 mt-1.5 w-72 rounded-[12px] bg-pureWhite border border-[#dfd7c9] shadow-lg p-3 z-40 space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12px] text-muted">{isEn ? 'Friend ID' : 'Mã kết bạn'}</span>
                    <span className="font-mono text-[13px] font-semibold text-navy">{myFriendCode}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard?.writeText(myFriendCode).catch(() => {});
                        setCopiedCode(true);
                        setTimeout(() => setCopiedCode(false), 1800);
                      }}
                      className="flex-1 h-8 px-2.5 rounded-[7px] bg-canvas hover:bg-surface text-ink text-[12px] font-medium inline-flex items-center justify-center gap-1 transition-colors"
                    >
                      {copiedCode ? <Check className="w-3.5 h-3.5 text-moss" /> : <Copy className="w-3.5 h-3.5 text-muted" />}
                      <span>{copiedCode ? (isEn ? 'Copied' : 'Đã chép') : isEn ? 'Copy ID' : 'Chép mã'}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard?.writeText(myFriendLink).catch(() => {});
                        setCopiedLink(true);
                        setTimeout(() => setCopiedLink(false), 1800);
                      }}
                      className="flex-1 h-8 px-2.5 rounded-[7px] bg-navy text-canvas hover:bg-navy/90 text-[12px] font-medium inline-flex items-center justify-center gap-1 transition-colors"
                    >
                      {copiedLink ? <Check className="w-3.5 h-3.5" /> : <Link2 className="w-3.5 h-3.5" />}
                      <span>{copiedLink ? (isEn ? 'Copied' : 'Đã chép') : isEn ? 'Copy link' : 'Chép link'}</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          <form
            onSubmit={async (e) => {
              e.preventDefault();
              const q = newFriendName.trim();
              if (!q) return;
              if (/\/add-friend\/|^tmu-/i.test(q)) {
                onAddFriend(q);
                setNewFriendName('');
                setDirectoryResults([]);
                return;
              }
              setDirectoryResults([]);
              setSubmittedSearchQuery(q);
              setIsSearchingDirectory(true);
              try {
                const res = await tripApi.searchFriends(q);
                setSubmittedSearchResults(res);
              } catch {
                setSubmittedSearchResults([]);
              } finally {
                setIsSearchingDirectory(false);
              }
            }}
            className="flex items-center gap-2"
          >
            <input
              type="text"
              value={newFriendName}
              onChange={(e) => setNewFriendName(e.target.value)}
              placeholder={
                isEn
                  ? 'Search people or paste link...'
                  : 'Tìm mọi người hoặc dán link...'
              }
              className="h-10 w-52 sm:w-64 px-3.5 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy"
            />
            <button
              type="submit"
              aria-label={isEn ? 'Search' : 'Tìm kiếm'}
              className="h-10 px-4 rounded-[8px] bg-navy hover:bg-navyLight text-canvas text-[13.5px] font-medium inline-flex items-center gap-1.5 shrink-0 transition-colors"
            >
              <Search className="w-4 h-4" />
              <span>{isEn ? 'Search' : 'Tìm'}</span>
            </button>
          </form>

          {(isSearchingDirectory || directoryResults.length > 0) &&
            newFriendName.trim().length >= 2 &&
            submittedSearchQuery !== newFriendName.trim() && (
              <div className="absolute right-0 top-full mt-1.5 w-72 sm:w-80 rounded-[12px] bg-pureWhite border border-[#dfd7c9] shadow-lg p-1.5 z-40 max-h-64 overflow-y-auto tm-scroll">
                {isSearchingDirectory ? (
                  <p className="px-3 py-2 text-[12.5px] text-muted">
                    {isEn ? 'Searching...' : 'Đang tìm...'}
                  </p>
                ) : (
                  directoryResults.slice(0, 6).map((u) => (
                    <div
                      key={u.id}
                      className="px-2.5 py-2 rounded-[8px] hover:bg-canvas flex items-center justify-between gap-2"
                    >
                      <button
                        type="button"
                        onClick={() => setViewingUserId(u.id)}
                        className="flex items-center gap-2.5 min-w-0 flex-1 text-left"
                      >
                        <span className="w-8 h-8 rounded-full bg-surface text-navy text-[11px] font-semibold flex items-center justify-center shrink-0 overflow-hidden">
                          {u.avatar_url ? (
                            <img src={u.avatar_url} alt={u.full_name} className="w-full h-full object-cover" />
                          ) : (
                            u.full_name.slice(0, 2).toUpperCase()
                          )}
                        </span>
                        <span className="text-[13.5px] font-medium text-ink truncate">
                          {u.full_name}
                        </span>
                      </button>
                      {u.friendship_status === 'accepted' ? (
                        <span className="text-[11.5px] font-medium text-moss shrink-0">
                          {isEn ? 'Friends' : 'Bạn bè'}
                        </span>
                      ) : u.friendship_status === 'pending_out' ? (
                        <span className="text-[11.5px] font-medium text-muted shrink-0">
                          {isEn ? 'Sent' : 'Đã gửi'}
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            onAddFriend(u.email || u.friend_code);
                            setSentRequestBanner(
                              isEn
                                ? `Friend request sent to ${u.full_name}.`
                                : `Đã gửi lời mời kết bạn tới ${u.full_name}.`
                            );
                            setDirectoryResults((prev) =>
                              prev.map((item) =>
                                item.id === u.id ? { ...item, friendship_status: 'pending_out' } : item
                              )
                            );
                          }}
                          className="h-7 px-3 rounded-[7px] bg-navy text-canvas text-[12px] font-medium hover:bg-navy/90 shrink-0"
                        >
                          {isEn ? 'Add' : 'Kết bạn'}
                        </button>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}
        </div>
      </div>

      {/* Single Outer Card Frame holding clean Navigation Tabs + Flat List */}
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-6 space-y-6">
        {submittedSearchQuery !== null && (
          <div className="space-y-4">
            <div className="flex items-center justify-between gap-3 pb-3 border-b border-ash">
              <div>
                <h2 className="text-[16px] font-semibold text-ink">
                  {isEn
                    ? `Search results for "${submittedSearchQuery}"`
                    : `Kết quả tìm kiếm cho "${submittedSearchQuery}"`}
                </h2>
                <p className="text-[12.5px] text-muted">
                  {isEn
                    ? `${submittedSearchResults.length} people found · Click a person to view their profile`
                    : `Tìm thấy ${submittedSearchResults.length} người · Bấm vào tên để xem hồ sơ chi tiết`}
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setSubmittedSearchQuery(null);
                  setSubmittedSearchResults([]);
                }}
                className="h-8 px-3 rounded-[7px] border border-[#dfd7c9] hover:bg-canvas text-[12.5px] font-medium text-ink"
              >
                {isEn ? 'Back' : 'Quay lại'}
              </button>
            </div>

            {submittedSearchResults.length === 0 ? (
              <p className="text-[14px] text-muted py-8 text-center">
                {isEn ? 'No matching users found.' : 'Không tìm thấy người dùng phù hợp.'}
              </p>
            ) : (
              <div className="divide-y divide-ash">
                {submittedSearchResults.map((u) => {
                  const detailLine = u.quote ? `“${u.quote}”` : u.bio || '';
                  return (
                    <div
                      key={u.id}
                      className="py-3.5 flex items-center justify-between gap-4 hover:bg-canvas/50 px-2 -mx-2 rounded-[10px] transition-colors"
                    >
                      <button
                        type="button"
                        onClick={() => setViewingUserId(u.id)}
                        className="flex items-start gap-3.5 min-w-0 flex-1 text-left"
                      >
                        <div className="w-12 h-12 rounded-full bg-surface text-navy text-[14px] font-semibold flex items-center justify-center shrink-0 overflow-hidden">
                          {u.avatar_url ? (
                            <img
                              src={u.avatar_url}
                              alt={u.full_name}
                              className="w-full h-full object-cover"
                            />
                          ) : (
                            u.full_name.slice(0, 2).toUpperCase()
                          )}
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="text-[15px] font-semibold text-ink hover:text-navy truncate">
                            {u.full_name}
                          </p>
                          {detailLine && (
                            <p className="text-[13px] text-muted line-clamp-2 mt-0.5">
                              {detailLine}
                            </p>
                          )}
                          {u.interests && u.interests.length > 0 && (
                            <div className="flex flex-wrap gap-1.5 mt-1.5">
                              {u.interests.slice(0, 4).map((tag) => (
                                <span
                                  key={tag}
                                  className="px-2 py-0.5 rounded-[6px] bg-surface text-[11.5px] text-graphite"
                                >
                                  {tag}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      </button>

                      <div className="shrink-0">
                        {u.friendship_status === 'accepted' ? (
                          <span className="h-9 px-3.5 rounded-[8px] bg-surface text-moss text-[12.5px] font-medium inline-flex items-center">
                            {isEn ? 'Friends' : 'Bạn bè'}
                          </span>
                        ) : u.friendship_status === 'pending_out' ? (
                          <span className="h-9 px-3.5 rounded-[8px] bg-surface text-muted text-[12.5px] font-medium inline-flex items-center">
                            {isEn ? 'Sent' : 'Đã gửi'}
                          </span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => {
                              onAddFriend(u.email || u.friend_code);
                              setSentRequestBanner(
                                isEn
                                  ? `Friend request sent to ${u.full_name}.`
                                  : `Đã gửi lời mời kết bạn tới ${u.full_name}.`
                              );
                              setSubmittedSearchResults((prev) =>
                                prev.map((item) =>
                                  item.id === u.id
                                    ? { ...item, friendship_status: 'pending_out' }
                                    : item
                                )
                              );
                            }}
                            className="h-9 px-4 rounded-[8px] bg-navy text-canvas text-[13px] font-medium hover:bg-navy/90 inline-flex items-center gap-1.5"
                          >
                            <UserPlus className="w-3.5 h-3.5" />
                            <span>{isEn ? 'Add Friend' : 'Kết bạn'}</span>
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {sentRequestBanner && (
          <div
            role="status"
            className="flex items-center justify-between gap-3 px-3.5 py-2.5 rounded-[8px] bg-olive/10 border border-olive/25 text-[13px] font-medium text-ink"
          >
            <span className="inline-flex items-center gap-2">
              <Check className="w-4 h-4 text-olive shrink-0" />
              <span>{sentRequestBanner}</span>
            </span>
            <button
              type="button"
              onClick={() => setSentRequestBanner(null)}
              className="text-[12px] text-muted hover:text-ink"
            >
              {isEn ? 'Dismiss' : 'Đóng'}
            </button>
          </div>
        )}
        {/* Top Bar: Separated Sub-Tabs + Search */}
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-ash pb-0">
          <div role="tablist" aria-label="Quản lý bạn bè" className="flex items-center gap-6">
            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'all'}
              onClick={() => setSubTab('all')}
              className={`pb-3.5 text-[14px] border-b-2 transition-colors inline-flex items-center gap-2 ${
                subTab === 'all'
                  ? 'border-navy text-ink font-semibold'
                  : 'border-transparent text-muted hover:text-ink font-medium'
              }`}
            >
              <Users className="w-4 h-4" />
              <span>{t('friends.listTab')} ({acceptedFriends.length})</span>
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={subTab === 'requests'}
              onClick={() => setSubTab('requests')}
              className={`pb-3.5 text-[14px] border-b-2 transition-colors inline-flex items-center gap-2 ${
                subTab === 'requests'
                  ? 'border-navy text-ink font-semibold'
                  : 'border-transparent text-muted hover:text-ink font-medium'
              }`}
            >
              <span>{t('friends.requestsTab')}</span>
              {incomingFriends.length > 0 && (
                <span className="px-2 py-0.5 rounded-full bg-terracotta text-pureWhite text-[11px] font-semibold">
                  {incomingFriends.length}
                </span>
              )}
            </button>
          </div>

          <div className="relative pb-2.5 w-full sm:w-64">
            <Search className="w-3.5 h-3.5 text-muted absolute left-3 top-2.5" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Tìm bạn theo tên..."
              className="w-full h-9 pl-8 pr-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
            />
          </div>
        </div>

        {recentInviteFeedback && (
          <div className="px-3.5 py-2 rounded-[8px] bg-moss/10 text-moss text-[13px] font-medium flex items-center gap-2">
            <Check className="w-4 h-4 shrink-0" />
            <span>{recentInviteFeedback}</span>
          </div>
        )}

        {/* TAB 1: Confirmed Friends List + Multi-Room Invite Picker */}
        {subTab === 'all' && (
          <div>
            {filteredAccepted.length === 0 ? (
              <p className="text-[14px] text-muted py-8 text-center">
                Không tìm thấy bạn bè phù hợp.
              </p>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-2">
                {filteredAccepted.map((fr) => {
                  const isPopoverOpen = openInviteForFriendId === fr.id;
                  const joinedRoomsCount = trips.filter((t) =>
                    t.members.some((m) => m.name.startsWith(fr.name))
                  ).length;

                  return (
                    <div
                      key={fr.id}
                      className="relative px-3 py-3 -mx-3 rounded-[10px] hover:bg-canvas/80 transition-colors flex items-center justify-between gap-3"
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <div className="relative shrink-0">
                          <div className="w-11 h-11 rounded-full bg-navy/10 text-navy text-[13px] font-semibold flex items-center justify-center">
                            {fr.name.slice(0, 2).toUpperCase()}
                          </div>
                          {fr.online && (
                            <span
                              title="Đang trực tuyến"
                              className="absolute bottom-0 right-0 w-3 h-3 rounded-full bg-moss ring-2 ring-pureWhite"
                            />
                          )}
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <strong className="text-[14.5px] font-semibold text-ink truncate">
                              {fr.name}
                            </strong>
                            {joinedRoomsCount > 0 && (
                              <span className="text-[11.5px] text-muted shrink-0">
                                · Chung {joinedRoomsCount} phòng
                              </span>
                            )}
                          </div>
                          <p className="text-[12.5px] text-muted truncate">
                            {fr.note || (fr.mutualCount ? `${fr.mutualCount} bạn chung` : 'Bạn bè TripMate')}
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center gap-1.5 shrink-0">
                        <div className="relative">
                          <button
                            type="button"
                            onClick={() =>
                              setOpenInviteForFriendId(isPopoverOpen ? null : fr.id)
                            }
                            aria-expanded={isPopoverOpen}
                            className="h-9 px-3 rounded-[8px] bg-navy/10 hover:bg-navy text-navy hover:text-pureWhite text-[12.5px] font-medium inline-flex items-center gap-1 transition-colors"
                          >
                            <span>Mời vào phòng</span>
                            <ChevronDown className="w-3.5 h-3.5" />
                          </button>

                          {isPopoverOpen && (
                            <div
                              role="menu"
                              aria-label={`Chọn phòng để mời ${fr.name}`}
                              className="absolute right-0 mt-1.5 w-72 rounded-[10px] bg-pureWhite border border-[#dfd7c9] shadow-lg z-40 p-1.5 space-y-0.5"
                            >
                              <p className="px-2.5 py-1.5 text-[11.5px] font-medium text-muted">
                                Chọn chuyến đi để mời {fr.name}
                              </p>
                              {trips.map((trip) => {
                                const alreadyInRoom = trip.members.some((m) =>
                                  m.name.startsWith(fr.name)
                                );
                                return (
                                  <button
                                    key={trip.id}
                                    type="button"
                                    disabled={alreadyInRoom}
                                    onClick={() => {
                                      handleInviteToTrip(fr, trip);
                                      setOpenInviteForFriendId(null);
                                    }}
                                    className={`w-full px-2.5 py-2 rounded-[7px] text-left flex items-center justify-between gap-2 text-[12.5px] transition-colors ${
                                      alreadyInRoom
                                        ? 'text-muted cursor-default'
                                        : 'text-ink hover:bg-surface'
                                    }`}
                                  >
                                    <span className="truncate font-medium">
                                      {trip.title.split('·')[0].trim()}
                                    </span>
                                    {alreadyInRoom ? (
                                      <span className="text-[11.5px] text-moss font-medium shrink-0">
                                        Đã vào
                                      </span>
                                    ) : (
                                      <span className="text-[11.5px] text-navy font-semibold shrink-0">
                                        Mời
                                      </span>
                                    )}
                                  </button>
                                );
                              })}
                            </div>
                          )}
                        </div>

                        <button
                          type="button"
                          onClick={() => onRemoveFriend(fr.id)}
                          title={`Hủy kết bạn với ${fr.name}`}
                          aria-label={`Hủy kết bạn với ${fr.name}`}
                          className="h-9 w-9 rounded-[8px] text-muted hover:text-terracotta hover:bg-terracotta/10 flex items-center justify-center transition-colors"
                        >
                          <UserMinus className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {outgoingFriends.length > 0 && (
              <div className="pt-4 border-t border-ash space-y-3">
                <h3 className="text-[13.5px] font-semibold text-ink">
                  {isEn
                    ? `Sent Requests (${outgoingFriends.length})`
                    : `Lời mời đã gửi (${outgoingFriends.length})`}
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-4">
                  {outgoingFriends.map((fr) => (
                    <div key={fr.id} className="flex items-center justify-between gap-3 py-1">
                      <div className="flex items-center gap-3 min-w-0">
                        <div className="w-10 h-10 rounded-full bg-surface text-ink text-[12px] font-semibold flex items-center justify-center shrink-0">
                          {fr.name.slice(0, 2).toUpperCase()}
                        </div>
                        <div className="min-w-0">
                          <p className="text-[14px] font-semibold text-ink truncate">{fr.name}</p>
                          <p className="text-[12px] text-muted">
                            {isEn ? 'Pending approval' : 'Đã gửi · Đang chờ xác nhận'}
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => onRemoveFriend(fr.id)}
                        className="h-8 px-3 rounded-[7px] bg-surface hover:bg-ash/60 text-ink text-[12px] font-medium shrink-0 transition-colors"
                      >
                        {isEn ? 'Cancel' : 'Hủy lời mời'}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* TAB 2: Separated Facebook-style Friend Requests */}
        {subTab === 'requests' && (
          <div className="space-y-4">
            {filteredIncoming.length === 0 ? (
              <p className="text-[14px] text-muted py-8 text-center">
                Hiện không có lời mời kết bạn nào đang chờ.
              </p>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-5">
                {filteredIncoming.map((fr) => (
                  <div key={fr.id} className="flex items-start gap-3.5 py-1">
                    <div className="w-12 h-12 rounded-full bg-surface text-ink text-[13px] font-semibold flex items-center justify-center shrink-0">
                      {fr.name.slice(0, 2).toUpperCase()}
                    </div>
                    <div className="flex-1 min-w-0 space-y-2.5">
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <strong className="text-[15px] font-semibold text-ink truncate">
                            {fr.name}
                          </strong>
                          {fr.requestedAt && (
                            <span className="text-[12px] text-muted shrink-0">
                              {fr.requestedAt}
                            </span>
                          )}
                        </div>
                        <p className="text-[12.5px] text-muted truncate mt-0.5">
                          {fr.mutualCount ? `${fr.mutualCount} bạn chung · ` : ''}
                          {fr.note || 'Gửi lời mời kết bạn'}
                        </p>
                      </div>

                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => onAcceptFriend(fr.id)}
                          className="flex-1 h-9 px-3 rounded-[8px] bg-navy hover:bg-navyLight text-pureWhite text-[13px] font-medium transition-colors"
                        >
                          Xác nhận
                        </button>
                        <button
                          type="button"
                          onClick={() => (onRejectFriend ? onRejectFriend(fr.id) : onRemoveFriend(fr.id))}
                          className="flex-1 h-9 px-3 rounded-[8px] bg-surface hover:bg-ash/60 text-ink text-[13px] font-medium transition-colors"
                        >
                          Xóa
                        </button>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {outgoingFriends.length > 0 && (
              <div className="pt-4 border-t border-ash space-y-3">
                <h3 className="text-[13.5px] font-semibold text-ink">
                  {isEn
                    ? `Sent Requests (${outgoingFriends.length})`
                    : `Lời mời đã gửi (${outgoingFriends.length})`}
                </h3>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-4">
                  {outgoingFriends.map((fr) => (
                    <div key={fr.id} className="flex items-center justify-between gap-3 py-1">
                      <div className="flex items-center gap-3 min-w-0">
                        <div className="w-10 h-10 rounded-full bg-surface text-ink text-[12px] font-semibold flex items-center justify-center shrink-0">
                          {fr.name.slice(0, 2).toUpperCase()}
                        </div>
                        <div className="min-w-0">
                          <p className="text-[14px] font-semibold text-ink truncate">{fr.name}</p>
                          <p className="text-[12px] text-muted">
                            {isEn ? 'Pending approval' : 'Đã gửi · Đang chờ xác nhận'}
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => onRemoveFriend(fr.id)}
                        className="h-8 px-3 rounded-[7px] bg-surface hover:bg-ash/60 text-ink text-[12px] font-medium shrink-0 transition-colors"
                      >
                        {isEn ? 'Cancel' : 'Hủy lời mời'}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {viewingUserId && (
        <UserProfileModal
          targetUserId={viewingUserId}
          currentUserId={currentUserId}
          onAddFriend={onAddFriend}
          onClose={() => setViewingUserId(null)}
        />
      )}
    </div>
  );
};
