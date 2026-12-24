import React, { useState, useMemo, useEffect } from 'react';
import {
  Star,
  Heart,
  MessageCircle,
  MapPin,
  Send,
  Upload,
  Search,
  SlidersHorizontal,
  X,
  Image as ImageIcon,
} from 'lucide-react';
import { TripEvent, TripMemoryPost, TripSatisfactionVote, MemberRole } from '../../types';
import { CustomSelect } from '../../components/CustomSelect';
import { useTranslation } from '../../i18n/context.ts';
import { ApiError, tripApi } from '../../lib/apiClient';

interface MemoriesViewProps {
  trips: TripEvent[];
  activeTripId: string;
  initialFilterTripId?: string;
  currentUser: string;
  currentUserId?: string;
  activeRole: MemberRole;
  onAddMemory: (
    tripId: string,
    post: Omit<TripMemoryPost, 'id' | 'createdAt' | 'likes' | 'comments'>
  ) => void;
  onToggleLikeMemory: (tripId: string, postId: string) => void;
  onAddMemoryComment: (tripId: string, postId: string, text: string) => void;
  onSubmitRating: (
    tripId: string,
    rating: Omit<TripSatisfactionVote, 'id' | 'time'>
  ) => void;
  onRequestJoin?: () => void;
  onBackToRoom?: () => void;
}

const SAMPLE_PHOTOS = [
  { label: 'Phố cổ bên sông', src: '/assets/img/photo-f196906146.webp' },
  { label: 'Đèn lồng buổi tối', src: '/assets/img-stops/photo-f67525416.webp' },
  { label: 'Đồi chè sáng sớm', src: '/assets/img/photo-f105606766-960.webp' },
  { label: 'Hoàng hôn biển', src: '/assets/img/photo-f108162444.webp' },
];

export const MemoriesView: React.FC<MemoriesViewProps> = ({
  trips,
  activeTripId,
  initialFilterTripId,
  currentUser,
  currentUserId = '',
  activeRole,
  onAddMemory,
  onToggleLikeMemory,
  onAddMemoryComment,
  onSubmitRating,
  onRequestJoin,
}) => {
  const { t } = useTranslation();
  const [searchOpen, setSearchOpen] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [tripFilter, setTripFilter] = useState<string>(initialFilterTripId || 'ALL');
  const [locationFilter, setLocationFilter] = useState<string>('ALL');
  const [composerOpen, setComposerOpen] = useState(false);

  // Composer fields
  const [targetTripId, setTargetTripId] = useState<string>(activeTripId);
  const [postTitle, setPostTitle] = useState('');
  const [selectedStopName, setSelectedStopName] = useState('');
  const [stars, setStars] = useState(5);
  const [caption, setCaption] = useState('');
  const [selectedImage, setSelectedImage] = useState(SAMPLE_PHOTOS[0].src);
  const [isUploadingImage, setIsUploadingImage] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);

  // Facebook-style comment & like UI state
  const [commentDrafts, setCommentDrafts] = useState<Record<string, string>>({});
  const [likedComments, setLikedComments] = useState<Record<string, boolean>>({});
  const [openLikesForPostId, setOpenLikesForPostId] = useState<string | null>(null);

  useEffect(() => {
    setTargetTripId(activeTripId);
  }, [activeTripId]);

  const targetTrip = useMemo(
    () => trips.find((t) => t.id === targetTripId) || trips[0],
    [trips, targetTripId]
  );

  const targetTripStops = useMemo(
    () => [
      ...(targetTrip?.day1Stops || []),
      ...(targetTrip?.day2Stops || []),
      ...(targetTrip?.day3Stops || []),
    ],
    [targetTrip]
  );

  useEffect(() => {
    setSelectedStopName(targetTripStops[0]?.name || targetTrip?.destination || 'Điểm dừng');
  }, [targetTripId, targetTripStops, targetTrip]);

  const allPosts = useMemo(
    () =>
      trips.flatMap((t) =>
        t.memories.map((m) => ({
          ...m,
          tripId: t.id,
          tripTitle: t.title,
          resolvedLocation: m.locationArea || t.destination,
        }))
      ),
    [trips]
  );

  const uniqueLocations = useMemo(
    () => Array.from(new Set(trips.map((t) => t.destination).filter(Boolean))),
    [trips]
  );

  const filteredPosts = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return allPosts.filter((post) => {
      const matchTrip = tripFilter === 'ALL' || post.tripId === tripFilter;
      const matchLoc = locationFilter === 'ALL' || post.resolvedLocation === locationFilter;
      const matchQ =
        !q ||
        (post.title || '').toLowerCase().includes(q) ||
        post.caption.toLowerCase().includes(q) ||
        post.stopName.toLowerCase().includes(q) ||
        post.resolvedLocation.toLowerCase().includes(q) ||
        post.author.toLowerCase().includes(q);
      return matchTrip && matchLoc && matchQ;
    });
  }, [allPosts, tripFilter, locationFilter, searchQuery]);

  const isGuest = activeRole === 'guest';

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadError(null);
    if (!['image/jpeg', 'image/png', 'image/webp', 'image/gif'].includes(file.type)) {
      setUploadError('Chỉ hỗ trợ ảnh JPG, PNG, WebP hoặc GIF.');
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setUploadError('Ảnh vượt quá giới hạn tối đa 10MB.');
      return;
    }

    setIsUploadingImage(true);
    try {
      const uploaded = await tripApi.uploadImage(file);
      if (uploaded?.url) {
        setSelectedImage(uploaded.url);
        return;
      }
    } catch (err) {
      if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
        setUploadError(err.message);
        return;
      }
      // Fallback to local data URL only when backend is unreachable
      const reader = new FileReader();
      reader.onload = () => {
        if (typeof reader.result === 'string') setSelectedImage(reader.result);
      };
      reader.readAsDataURL(file);
    } finally {
      setIsUploadingImage(false);
      e.target.value = '';
    }
  };

  const handlePublishPost = (e: React.FormEvent) => {
    e.preventDefault();
    if (!caption.trim() || isGuest || !targetTrip) return;
    onAddMemory(targetTrip.id, {
      title: postTitle.trim() || `Chuyến đi ${targetTrip.destination}`,
      locationArea: targetTrip.destination,
      rating: stars,
      author: currentUser,
      stopName: selectedStopName,
      dayLabel: 'Trong chuyến đi',
      caption: caption.trim(),
      image: selectedImage,
    });
    onSubmitRating(targetTrip.id, {
      member: currentUser,
      rating: stars,
      favoriteStop: selectedStopName,
      review: caption.trim().slice(0, 120),
    });
    setPostTitle('');
    setCaption('');
    setComposerOpen(false);
  };

  const handleReplyClick = (postId: string, authorName: string) => {
    setCommentDrafts((prev) => ({
      ...prev,
      [postId]: `@${authorName} `,
    }));
  };

  return (
    <div className="max-w-[1100px] w-full mx-auto px-5 sm:px-8 py-9 space-y-6">
      {/* Simple Header + Facebook-style Collapsible Search */}
      <div className="max-w-[780px] mx-auto space-y-3">
        <div className="flex items-center justify-between gap-4">
          <h2 className="text-[28px] lg:text-[34px] font-semibold text-ink tracking-[-0.025em] leading-tight">
            {t('memories.title')}
          </h2>

          <button
            type="button"
            onClick={() => {
              if (searchOpen) {
                setSearchOpen(false);
                setFilterOpen(false);
                setSearchQuery('');
                setTripFilter('ALL');
                setLocationFilter('ALL');
              } else {
                setSearchOpen(true);
              }
            }}
            aria-label="Tìm kiếm bài viết"
            title={searchOpen ? 'Đóng tìm kiếm' : 'Tìm kiếm bài viết'}
            className={`w-10 h-10 rounded-full border flex items-center justify-center transition-colors shrink-0 ${
              searchOpen
                ? 'bg-navy text-canvas border-navy'
                : 'bg-pureWhite border-[#dfd7c9] text-ink hover:bg-surface'
            }`}
          >
            {searchOpen ? <X className="w-4 h-4" /> : <Search className="w-4 h-4" />}
          </button>
        </div>

        {searchOpen && (
          <div className="bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-3 space-y-2.5">
            <div className="flex items-center gap-2">
              <div className="relative flex-1">
                <Search className="w-4 h-4 text-muted absolute left-3 top-3" />
                <input
                  type="text"
                  autoFocus
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder={t('memories.searchPlaceholder')}
                  className="w-full h-10 pl-9 pr-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <button
                type="button"
                onClick={() => setFilterOpen((v) => !v)}
                title="Bộ lọc nâng cao"
                className={`h-10 px-3 rounded-[8px] border text-[13px] font-medium inline-flex items-center gap-1.5 shrink-0 transition-colors ${
                  filterOpen || tripFilter !== 'ALL' || locationFilter !== 'ALL'
                    ? 'bg-navy/10 border-navy text-navy'
                    : 'bg-canvas border-[#dfd7c9] text-graphite hover:text-ink'
                }`}
              >
                <SlidersHorizontal className="w-4 h-4" />
                <span className="hidden sm:inline">Lọc</span>
              </button>
            </div>

            {filterOpen && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1 border-t border-ash">
                <CustomSelect
                  value={tripFilter}
                  onChange={setTripFilter}
                  ariaLabel="Lọc theo chuyến đi"
                  options={[
                    { value: 'ALL', label: `Tất cả chuyến đi (${allPosts.length})` },
                    ...trips.map((t) => ({ value: t.id, label: `${t.title} (${t.memories.length})` })),
                  ]}
                />
                <CustomSelect
                  value={locationFilter}
                  onChange={setLocationFilter}
                  ariaLabel="Lọc theo địa điểm"
                  options={[
                    { value: 'ALL', label: 'Tất cả địa điểm' },
                    ...uniqueLocations.map((loc) => ({ value: loc, label: loc })),
                  ]}
                />
              </div>
            )}
          </div>
        )}
      </div>

      {/* Facebook-style Post Box */}
      {isGuest ? (
        <div className="max-w-[780px] mx-auto p-4 rounded-[12px] bg-surface border border-[#dfd7c9] flex flex-wrap items-center justify-between gap-3">
          <p className="text-[14px] text-ink">
            Bạn đang <strong>xem qua</strong> hành trình.
          </p>
          {onRequestJoin && (
            <button
              type="button"
              onClick={onRequestJoin}
              className="h-9 px-4 rounded-[8px] bg-navy text-canvas text-[13px] font-medium"
            >
              Xin tham gia để viết bài
            </button>
          )}
        </div>
      ) : (
        <div className="max-w-[780px] mx-auto bg-pureWhite rounded-[12px] border border-[#dfd7c9] p-4 space-y-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-full bg-navy text-canvas text-[13px] font-semibold flex items-center justify-center shrink-0">
              {currentUser.slice(0, 2).toUpperCase()}
            </div>
            <button
              type="button"
              onClick={() => setComposerOpen((v) => !v)}
              className="flex-1 h-10 px-4 rounded-full bg-canvas hover:bg-surface border border-[#dfd7c9] text-left text-[14px] text-muted transition-colors"
            >
              {currentUser} ơi, bạn muốn chia sẻ trải nghiệm chuyến đi nào hôm nay?
            </button>
            <button
              type="button"
              onClick={() => setComposerOpen(true)}
              className="h-10 px-3.5 rounded-[8px] bg-surface hover:bg-ash/50 text-ink text-[13px] font-medium inline-flex items-center gap-1.5 shrink-0"
            >
              <ImageIcon className="w-4 h-4 text-moss" />
              <span className="hidden sm:inline">Ảnh</span>
            </button>
          </div>

          {composerOpen && (
            <form onSubmit={handlePublishPost} className="pt-3 border-t border-ash space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <input
                  type="text"
                  value={postTitle}
                  onChange={(e) => setPostTitle(e.target.value)}
                  placeholder="Tiêu đề ngắn (VD: Đồi chè sáng sớm)"
                  className="h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                />
                <CustomSelect
                  value={targetTripId}
                  onChange={setTargetTripId}
                  ariaLabel="Chọn chuyến đi"
                  options={trips.map((t) => ({ value: t.id, label: t.title }))}
                />
                <CustomSelect
                  value={selectedStopName}
                  onChange={setSelectedStopName}
                  ariaLabel="Chọn địa điểm"
                  options={[
                    ...targetTripStops.map((s) => ({ value: s.name, label: s.name })),
                    { value: targetTrip?.destination || 'Địa điểm', label: targetTrip?.destination || 'Địa điểm' },
                  ]}
                />
              </div>

              <textarea
                rows={3}
                value={caption}
                onChange={(e) => setCaption(e.target.value)}
                placeholder="Viết cảm nhận, góc chụp đẹp hoặc kinh nghiệm đi lại..."
                className="w-full p-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
              />

              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="flex items-center gap-0.5 mr-2">
                    {[1, 2, 3, 4, 5].map((v) => (
                      <button
                        key={v}
                        type="button"
                        onClick={() => setStars(v)}
                        aria-label={`Chấm ${v} sao`}
                        className="p-0.5"
                      >
                        <Star className={`w-4 h-4 ${v <= stars ? 'fill-[#d99726] text-[#d99726]' : 'text-[#c9c0b0]'}`} />
                      </button>
                    ))}
                  </div>
                  {SAMPLE_PHOTOS.map((photo) => (
                    <button
                      key={photo.src}
                      type="button"
                      onClick={() => setSelectedImage(photo.src)}
                      className={`rounded-[6px] overflow-hidden border-2 ${
                        selectedImage === photo.src ? 'border-navy' : 'border-transparent opacity-70'
                      }`}
                    >
                      <img src={photo.src} alt={photo.label} className="w-11 h-8 object-cover" />
                    </button>
                  ))}
                  <label className="h-8 px-2.5 rounded-[6px] border border-[#dfd7c9] text-[12px] text-ink hover:bg-surface inline-flex items-center gap-1 cursor-pointer">
                    <Upload className="w-3.5 h-3.5" />
                    <span>{isUploadingImage ? 'Đang tải ảnh...' : 'Tải ảnh'}</span>
                    <input
                      type="file"
                      accept="image/jpeg,image/png,image/webp,image/gif"
                      disabled={isUploadingImage}
                      onChange={handleFileUpload}
                      className="hidden"
                    />
                  </label>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setComposerOpen(false)}
                    className="h-9 px-3 rounded-[8px] text-[13px] text-muted hover:text-ink"
                  >
                    Hủy
                  </button>
                  <button
                    type="submit"
                    disabled={isUploadingImage}
                    className="h-9 px-4 rounded-[8px] bg-navy text-canvas text-[13px] font-medium disabled:opacity-50"
                  >
                    Đăng bài
                  </button>
                </div>
              </div>

              {selectedImage && (
                <div className="flex items-center gap-3 pt-1">
                  <img
                    src={selectedImage}
                    alt="Xem trước ảnh bài viết"
                    className="w-24 h-16 rounded-[8px] object-cover border border-[#dfd7c9]"
                  />
                  <span className="text-[12px] text-muted">
                    {isUploadingImage
                      ? 'Đang tải ảnh lên máy chủ...'
                      : 'Ảnh đã sẵn sàng cho bài viết'}
                  </span>
                </div>
              )}
              {uploadError && (
                <p className="text-[12px] text-terracotta font-medium">{uploadError}</p>
              )}
            </form>
          )}
        </div>
      )}

      {/* BLOG POSTS: CLEAN VERTICAL FEED */}
      {filteredPosts.length === 0 ? (
        <div className="max-w-[780px] mx-auto py-14 text-center space-y-1">
          <p className="text-[16px] font-medium text-ink">Không tìm thấy bài viết phù hợp</p>
          <p className="text-[14px] text-muted">Thử từ khóa khác hoặc đóng bộ lọc để xem toàn bộ nhật ký.</p>
        </div>
      ) : (
        <div className="max-w-[780px] mx-auto space-y-5">
          {filteredPosts.map((post) => {
            const hasLiked = Boolean(
              (currentUserId && post.likes.includes(currentUserId)) ||
                post.likes.includes(currentUser)
            );
            const tripRef = trips.find((t) => t.id === post.tripId);
            const likerNames = post.likes.map((idOrName) => {
              if (currentUserId && idOrName === currentUserId) return currentUser;
              const matched = tripRef?.members.find(
                (m) => m.userId === idOrName || m.id === idOrName || m.name === idOrName
              );
              return matched ? matched.name : idOrName;
            });
            const draft = commentDrafts[post.id] || '';

            return (
              <article
                key={post.id}
                className="bg-pureWhite rounded-[10px] border border-[#dfd7c9] overflow-hidden"
              >
                {/* Facebook-style Post Author Header */}
                <div className="px-5 pt-4 pb-3 flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-10 h-10 rounded-full bg-navy text-canvas text-[13px] font-semibold flex items-center justify-center shrink-0">
                      {post.author.slice(0, 2).toUpperCase()}
                    </div>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-x-1.5 text-[14px]">
                        <strong className="font-semibold text-ink">{post.author}</strong>
                        <span className="text-muted">đã chia sẻ tại</span>
                        <span className="font-medium text-navy truncate">
                          {post.stopName}
                        </span>
                      </div>
                      <div className="flex items-center gap-2 text-[12px] text-muted">
                        <span>{post.createdAt}</span>
                        <span>·</span>
                        <span className="inline-flex items-center gap-1">
                          <MapPin className="w-3 h-3" />
                          <span>{post.tripTitle}</span>
                        </span>
                      </div>
                    </div>
                  </div>

                  {post.rating && (
                    <span className="text-[12px] font-medium text-ink inline-flex items-center gap-1 shrink-0">
                      <Star className="w-3.5 h-3.5 fill-[#d99726] text-[#d99726]" />
                      {post.rating}/5
                    </span>
                  )}
                </div>

                {/* Story Headline & Body */}
                <div className="px-5 pb-3.5 space-y-1.5">
                  {post.title && (
                    <h3 className="text-[19px] font-semibold text-ink leading-snug">
                      {post.title}
                    </h3>
                  )}
                  <p className="text-[15px] text-ink/90 leading-[1.6]">{post.caption}</p>
                </div>

                {/* Full Photo */}
                {post.image && (
                  <div className="bg-surface max-h-[420px] overflow-hidden">
                    <img
                      src={post.image}
                      alt={post.title || post.stopName}
                      className="w-full h-full object-cover"
                    />
                  </div>
                )}

                {/* Facebook-style Action Counts + Buttons */}
                <div className="px-5 py-2.5 flex items-center justify-between text-[13px] text-muted">
                  {post.likes.length > 0 ? (
                    <button
                      type="button"
                      onClick={() =>
                        setOpenLikesForPostId((cur) => (cur === post.id ? null : post.id))
                      }
                      className="inline-flex items-center gap-1.5 text-ink hover:underline text-left"
                    >
                      <span className="w-5 h-5 rounded-full bg-[#e04838] text-white inline-flex items-center justify-center shrink-0">
                        <Heart className="w-3 h-3 fill-current" />
                      </span>
                      <span>
                        {likerNames.length === 1
                          ? likerNames[0]
                          : `${likerNames[0]} và ${likerNames.length - 1} người khác`}
                      </span>
                    </button>
                  ) : (
                    <span>Hãy là người đầu tiên yêu thích</span>
                  )}
                  <span>{post.comments.length} bình luận</span>
                </div>

                <div className="mx-5 py-1.5 border-y border-ash grid grid-cols-2 gap-1">
                  <button
                    type="button"
                    onClick={() => onToggleLikeMemory(post.tripId, post.id)}
                    className={`h-9 rounded-[8px] text-[14px] font-medium inline-flex items-center justify-center gap-2 transition-colors ${
                      hasLiked ? 'text-[#e04838] bg-[#e04838]/10 font-semibold' : 'text-graphite hover:bg-canvas'
                    }`}
                  >
                    <Heart className={`w-4 h-4 ${hasLiked ? 'fill-[#e04838] text-[#e04838]' : ''}`} />
                    <span>{hasLiked ? 'Đã thích' : 'Thích'}</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      const el = document.getElementById(`comment-input-${post.id}`);
                      el?.focus();
                    }}
                    className="h-9 rounded-[8px] text-[14px] font-medium text-graphite hover:bg-canvas inline-flex items-center justify-center gap-2 transition-colors"
                  >
                    <MessageCircle className="w-4 h-4" />
                    <span>Bình luận</span>
                  </button>
                </div>

                {/* Facebook-style Comments Thread (Round Avatar + Rounded Bubble + Like/Reply) */}
                <div className="px-5 py-3.5 space-y-3">
                  {post.comments.map((c) => {
                    const isCommentLiked = Boolean(likedComments[c.id]);
                    return (
                      <div key={c.id} className="flex items-start gap-2.5">
                        <div className="w-8 h-8 rounded-full bg-surface border border-[#dfd7c9] text-ink text-[11px] font-semibold flex items-center justify-center shrink-0 mt-0.5">
                          {c.author.slice(0, 2).toUpperCase()}
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="text-[14px] text-ink leading-snug break-words">
                            <span className="font-semibold mr-1.5">{c.author}</span>
                            <span>{c.text}</span>
                          </div>
                          <div className="flex items-center gap-3 mt-1 text-[12px] text-muted">
                            <button
                              type="button"
                              onClick={() =>
                                setLikedComments((prev) => ({ ...prev, [c.id]: !prev[c.id] }))
                              }
                              className={`font-medium hover:underline ${
                                isCommentLiked ? 'text-navy' : 'text-muted'
                              }`}
                            >
                              {isCommentLiked ? 'Đã thích' : 'Thích'}
                            </button>
                            <button
                              type="button"
                              onClick={() => handleReplyClick(post.id, c.author)}
                              className="font-medium hover:underline"
                            >
                              Phản hồi
                            </button>
                            <span>{c.time}</span>
                          </div>
                        </div>
                      </div>
                    );
                  })}

                  {!isGuest && (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (!draft.trim()) return;
                        onAddMemoryComment(post.tripId, post.id, draft.trim());
                        setCommentDrafts((prev) => ({ ...prev, [post.id]: '' }));
                      }}
                      className="flex items-center gap-2.5 pt-1"
                    >
                      <div className="w-8 h-8 rounded-full bg-navy text-canvas text-[11px] font-semibold flex items-center justify-center shrink-0">
                        {currentUser.slice(0, 2).toUpperCase()}
                      </div>
                      <div className="flex-1 relative flex items-center">
                        <input
                          id={`comment-input-${post.id}`}
                          type="text"
                          value={draft}
                          onChange={(e) =>
                            setCommentDrafts((prev) => ({ ...prev, [post.id]: e.target.value }))
                          }
                          placeholder={`Viết bình luận dưới tên ${currentUser}...`}
                          className="w-full h-9 pl-4 pr-10 rounded-full bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                        />
                        <button
                          type="submit"
                          aria-label="Gửi bình luận"
                          className="absolute right-1.5 w-7 h-7 rounded-full text-navy hover:bg-surface flex items-center justify-center"
                        >
                          <Send className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </form>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      {openLikesForPostId &&
        (() => {
          const modalPost = filteredPosts.find((p) => p.id === openLikesForPostId);
          if (!modalPost || modalPost.likes.length === 0) return null;
          const modalTripRef = trips.find((t) => t.id === modalPost.tripId);
          const modalLikerNames = modalPost.likes.map((idOrName) => {
            if (currentUserId && idOrName === currentUserId) return currentUser;
            const matched = modalTripRef?.members.find(
              (m) => m.userId === idOrName || m.id === idOrName || m.name === idOrName
            );
            return matched ? matched.name : idOrName;
          });
          return (
            <div
              className="tm-modal-scope fixed inset-0 z-50 bg-ink/40 flex items-center justify-center p-4"
              onClick={() => setOpenLikesForPostId(null)}
            >
              <div
                className="w-full max-w-[400px] bg-pureWhite rounded-[12px] border border-[#dfd7c9] shadow-xl overflow-hidden"
                onClick={(e) => e.stopPropagation()}
              >
                <div className="px-4 py-3 border-b border-ash flex items-center justify-between">
                  <div className="inline-flex items-center gap-2 text-[14px] font-semibold text-ink">
                    <span className="w-6 h-6 rounded-full bg-[#e04838] text-white inline-flex items-center justify-center">
                      <Heart className="w-3.5 h-3.5 fill-current" />
                    </span>
                    <span>Đã bày tỏ cảm xúc ({modalLikerNames.length})</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setOpenLikesForPostId(null)}
                    aria-label="Đóng"
                    className="w-8 h-8 rounded-full hover:bg-surface text-muted hover:text-ink flex items-center justify-center transition-colors"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
                <div className="max-h-[320px] overflow-y-auto tm-scroll p-2 space-y-1">
                  {modalLikerNames.map((name, idx) => (
                    <div
                      key={`${name}-${idx}`}
                      className="flex items-center gap-3 px-2.5 py-2 rounded-[8px] hover:bg-canvas transition-colors"
                    >
                      <div className="relative w-9 h-9 rounded-full bg-surface border border-[#dfd7c9] text-navy text-[12px] font-semibold flex items-center justify-center shrink-0">
                        {name.slice(0, 2).toUpperCase()}
                        <span className="absolute -bottom-0.5 -right-0.5 w-4 h-4 rounded-full bg-[#e04838] text-white border-[1.5px] border-pureWhite inline-flex items-center justify-center">
                          <Heart className="w-2.5 h-2.5 fill-current" />
                        </span>
                      </div>
                      <span className="text-[14px] font-medium text-ink truncate">{name}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          );
        })()}
    </div>
  );
};
