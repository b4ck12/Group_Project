import React, { useState, useMemo, useEffect } from 'react';
import {
  Star,
  Heart,
  MessageCircle,
  MapPin,
  Send,
  Upload,
  Search,
  LayoutList,
  LayoutGrid,
  Image as ImageIcon,
} from 'lucide-react';
import { TripEvent, TripMemoryPost, TripSatisfactionVote, MemberRole } from '../types';

interface MemoriesViewProps {
  trips: TripEvent[];
  activeTripId: string;
  initialFilterTripId?: string;
  currentUser: string;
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
  onBackToRoom: () => void;
}

const SAMPLE_PHOTOS = [
  { label: 'Phố cổ bên sông', src: 'assets/img/photo-f196906146.webp' },
  { label: 'Đèn lồng buổi tối', src: 'assets/img-stops/photo-f67525416.webp' },
  { label: 'Đồi chè sáng sớm', src: 'assets/img/photo-f105606766-960.webp' },
  { label: 'Hoàng hôn biển', src: 'assets/img/photo-f108162444.webp' },
];

export const MemoriesView: React.FC<MemoriesViewProps> = ({
  trips,
  activeTripId,
  initialFilterTripId = 'ALL',
  currentUser,
  activeRole,
  onAddMemory,
  onToggleLikeMemory,
  onAddMemoryComment,
  onSubmitRating,
  onRequestJoin,
  onBackToRoom,
}) => {
  const [tripFilter, setTripFilter] = useState<string>(initialFilterTripId);
  const [locationFilter, setLocationFilter] = useState<string>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [viewMode, setViewMode] = useState<'feed' | 'grid'>('feed');
  const [composerOpen, setComposerOpen] = useState(false);

  // Composer fields
  const [targetTripId, setTargetTripId] = useState<string>(activeTripId);
  const [postTitle, setPostTitle] = useState('');
  const [selectedStopName, setSelectedStopName] = useState('');
  const [stars, setStars] = useState(5);
  const [caption, setCaption] = useState('');
  const [selectedImage, setSelectedImage] = useState(SAMPLE_PHOTOS[0].src);

  // Facebook-style comment & like UI state
  const [commentDrafts, setCommentDrafts] = useState<Record<string, string>>({});
  const [likedComments, setLikedComments] = useState<Record<string, boolean>>({});

  useEffect(() => {
    setTripFilter(initialFilterTripId);
  }, [initialFilterTripId]);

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

  const isViewer = activeRole === 'viewer';

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') setSelectedImage(reader.result);
    };
    reader.readAsDataURL(file);
  };

  const handlePublishPost = (e: React.FormEvent) => {
    e.preventDefault();
    if (!caption.trim() || isViewer || !targetTrip) return;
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
      {/* Simple Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-[28px] lg:text-[34px] font-semibold text-ink tracking-[-0.025em] leading-tight">
            Nhật ký chuyến đi
          </h2>
          <p className="text-[15px] text-muted mt-1">
            Xem tất cả bài viết hoặc chọn riêng một chuyến đi để theo dõi câu chuyện của nhóm.
          </p>
        </div>

        <button
          type="button"
          onClick={onBackToRoom}
          className="h-10 px-4 rounded-[8px] border border-[#182230]/15 text-[14px] font-medium text-ink hover:bg-surface"
        >
          Về phòng nhóm
        </button>
      </div>

      {/* Single Clean Filter + Layout Switch Strip */}
      <div className="flex flex-wrap items-center gap-2.5">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-4 h-4 text-muted absolute left-3 top-3" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Tìm bài viết, địa điểm..."
            className="w-full h-10 pl-9 pr-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
          />
        </div>

        <select
          value={tripFilter}
          onChange={(e) => setTripFilter(e.target.value)}
          aria-label="Lọc theo chuyến đi"
          className="h-10 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink"
        >
          <option value="ALL">Tất cả chuyến đi ({allPosts.length})</option>
          {trips.map((t) => (
            <option key={t.id} value={t.id}>
              {t.title} ({t.memories.length})
            </option>
          ))}
        </select>

        <select
          value={locationFilter}
          onChange={(e) => setLocationFilter(e.target.value)}
          aria-label="Lọc theo địa điểm"
          className="h-10 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink"
        >
          <option value="ALL">Tất cả địa điểm</option>
          {uniqueLocations.map((loc) => (
            <option key={loc} value={loc}>
              {loc}
            </option>
          ))}
        </select>

        <div className="flex items-center bg-pureWhite border border-[#dfd7c9] rounded-[8px] p-0.5">
          <button
            type="button"
            onClick={() => setViewMode('feed')}
            className={`h-8 px-2.5 rounded-[6px] text-[13px] font-medium inline-flex items-center gap-1.5 transition-colors ${
              viewMode === 'feed' ? 'bg-navy text-canvas' : 'text-muted hover:text-ink'
            }`}
            title="Xem dạng dòng thời gian (Blog)"
          >
            <LayoutList className="w-4 h-4" />
            <span>Hàng dọc</span>
          </button>
          <button
            type="button"
            onClick={() => setViewMode('grid')}
            className={`h-8 px-2.5 rounded-[6px] text-[13px] font-medium inline-flex items-center gap-1.5 transition-colors ${
              viewMode === 'grid' ? 'bg-navy text-canvas' : 'text-muted hover:text-ink'
            }`}
            title="Xem dạng lưới ảnh"
          >
            <LayoutGrid className="w-4 h-4" />
            <span>Dạng lưới</span>
          </button>
        </div>
      </div>

      {/* Facebook-style Post Box */}
      {isViewer ? (
        <div className="max-w-[780px] mx-auto p-4 rounded-[12px] bg-surface border border-[#dfd7c9] flex flex-wrap items-center justify-between gap-3">
          <p className="text-[14px] text-ink">
            Bạn đang ở chế độ <strong>Chỉ xem</strong>.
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
                <select
                  value={targetTripId}
                  onChange={(e) => setTargetTripId(e.target.value)}
                  aria-label="Chọn chuyến đi"
                  className="h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink"
                >
                  {trips.map((t) => (
                    <option key={t.id} value={t.id}>{t.title}</option>
                  ))}
                </select>
                <select
                  value={selectedStopName}
                  onChange={(e) => setSelectedStopName(e.target.value)}
                  aria-label="Chọn địa điểm"
                  className="h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink"
                >
                  {targetTripStops.map((s) => (
                    <option key={s.id} value={s.name}>{s.name}</option>
                  ))}
                  <option value={targetTrip?.destination || 'Địa điểm'}>
                    {targetTrip?.destination}
                  </option>
                </select>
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
                    <span>Tải ảnh</span>
                    <input type="file" accept="image/*" onChange={handleFileUpload} className="hidden" />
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
                    className="h-9 px-4 rounded-[8px] bg-navy text-canvas text-[13px] font-medium"
                  >
                    Đăng bài
                  </button>
                </div>
              </div>
            </form>
          )}
        </div>
      )}

      {/* BLOG POSTS: VERTICAL FEED OR CLEAN GRID */}
      {filteredPosts.length === 0 ? (
        <div className="max-w-[780px] mx-auto py-14 text-center space-y-1">
          <p className="text-[16px] font-medium text-ink">Chưa có bài viết nào khớp bộ lọc</p>
          <p className="text-[14px] text-muted">Thử chọn "Tất cả chuyến đi" hoặc viết bài đầu tiên ở trên.</p>
        </div>
      ) : viewMode === 'grid' ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {filteredPosts.map((post) => (
            <article
              key={post.id}
              onClick={() => {
                setTripFilter(post.tripId);
                setViewMode('feed');
              }}
              className="bg-pureWhite rounded-[12px] border border-[#dfd7c9] overflow-hidden cursor-pointer hover:border-navy/40 transition-colors flex flex-col"
            >
              {post.image && (
                <div className="aspect-[16/10] bg-surface overflow-hidden">
                  <img src={post.image} alt={post.title || post.stopName} className="w-full h-full object-cover" />
                </div>
              )}
              <div className="p-4 flex-1 flex flex-col justify-between space-y-2.5">
                <div className="space-y-1">
                  <div className="flex items-center justify-between text-[12px] text-muted">
                    <span className="text-navy font-medium truncate">{post.resolvedLocation}</span>
                    {post.rating && (
                      <span className="inline-flex items-center gap-0.5 text-ink font-medium shrink-0">
                        <Star className="w-3 h-3 fill-[#d99726] text-[#d99726]" />
                        {post.rating}/5
                      </span>
                    )}
                  </div>
                  <h4 className="text-[16px] font-semibold text-ink leading-snug line-clamp-2">
                    {post.title || post.stopName}
                  </h4>
                  <p className="text-[13px] text-graphite line-clamp-2">{post.caption}</p>
                </div>
                <div className="flex items-center justify-between text-[12px] text-muted pt-1">
                  <span>{post.author} · {post.createdAt}</span>
                  <span>{post.likes.length} thích · {post.comments.length} bình luận</span>
                </div>
              </div>
            </article>
          ))}
        </div>
      ) : (
        <div className="max-w-[780px] mx-auto space-y-5">
          {filteredPosts.map((post) => {
            const hasLiked = post.likes.includes(currentUser);
            const draft = commentDrafts[post.id] || '';

            return (
              <article
                key={post.id}
                className="bg-pureWhite rounded-[12px] border border-[#dfd7c9] overflow-hidden"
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
                        <button
                          type="button"
                          onClick={() => setTripFilter(post.tripId)}
                          className="font-medium text-navy hover:underline truncate"
                          title="Bấm để lọc chỉ xem blog của chuyến đi này"
                        >
                          {post.stopName}
                        </button>
                      </div>
                      <div className="flex items-center gap-2 text-[12px] text-muted">
                        <span>{post.createdAt}</span>
                        <span>·</span>
                        <button
                          type="button"
                          onClick={() => setTripFilter(post.tripId)}
                          className="hover:text-navy inline-flex items-center gap-1"
                        >
                          <MapPin className="w-3 h-3" />
                          <span>{post.tripTitle}</span>
                        </button>
                      </div>
                    </div>
                  </div>

                  {post.rating && (
                    <span className="px-2.5 py-1 rounded-full bg-canvas text-[12px] font-medium text-ink inline-flex items-center gap-1 shrink-0">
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
                  <span>{post.likes.length > 0 ? `${post.likes.length} người yêu thích` : 'Hãy là người đầu tiên thích bài viết'}</span>
                  <span>{post.comments.length} bình luận</span>
                </div>

                <div className="mx-5 py-1.5 border-y border-ash grid grid-cols-2 gap-1">
                  <button
                    type="button"
                    onClick={() => onToggleLikeMemory(post.tripId, post.id)}
                    className={`h-9 rounded-[8px] text-[14px] font-medium inline-flex items-center justify-center gap-2 transition-colors ${
                      hasLiked ? 'text-terracotta bg-terracotta/10' : 'text-graphite hover:bg-canvas'
                    }`}
                  >
                    <Heart className={`w-4 h-4 ${hasLiked ? 'fill-terracotta' : ''}`} />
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
                          <div className="inline-block max-w-full rounded-[16px] bg-canvas px-3.5 py-2">
                            <span className="text-[13px] font-semibold text-ink block leading-tight">
                              {c.author}
                            </span>
                            <p className="text-[14px] text-ink leading-snug mt-0.5 break-words">
                              {c.text}
                            </p>
                          </div>
                          <div className="flex items-center gap-3 px-2 mt-1 text-[12px] text-muted">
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

                  {!isViewer && (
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
    </div>
  );
};
