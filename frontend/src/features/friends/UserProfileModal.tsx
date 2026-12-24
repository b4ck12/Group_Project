import React, { useEffect, useState } from 'react';
import { Heart, MapPin, Quote, Sparkles, UserCheck, UserPlus, X } from 'lucide-react';
import { tripApi } from '../../lib/apiClient';
import type { PublicUserProfileDto } from '../../types/index';

interface UserProfileModalProps {
  targetUserId: string;
  currentUserId?: string;
  onAddFriend?: (emailOrCode: string) => void;
  onClose: () => void;
}

export const UserProfileModal: React.FC<UserProfileModalProps> = ({
  targetUserId,
  currentUserId = '',
  onAddFriend,
  onClose,
}) => {
  const [data, setData] = useState<PublicUserProfileDto | null>(null);
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState('');
  const [tab, setTab] = useState<'posts' | 'photos'>('posts');

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setErrorMsg('');
    tripApi
      .getPublicUserProfile(targetUserId)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((err) => {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : 'Không thể tải hồ sơ người dùng.');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [targetUserId]);

  const handleLikePost = async (postId: string) => {
    try {
      const updated = await tripApi.toggleLikeUserPost(postId);
      setData((prev) =>
        prev
          ? {
              ...prev,
              posts: prev.posts.map((p) => (p.id === postId ? updated : p)),
            }
          : prev
      );
    } catch {
      // ignore
    }
  };

  return (
    <div
      className="tm-modal-scope fixed inset-0 z-50 bg-ink/45 flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-[680px] max-h-[88dvh] bg-pureWhite rounded-[14px] border border-[#dfd7c9] shadow-xl overflow-y-auto tm-scroll"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 z-20 px-5 py-3 bg-pureWhite/95 backdrop-blur-xs border-b border-ash flex items-center justify-between">
          <span className="text-[14px] font-semibold text-ink">
            {data ? data.full_name : 'Hồ sơ cá nhân'}
          </span>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng"
            className="w-8 h-8 rounded-full hover:bg-surface text-muted hover:text-ink flex items-center justify-center"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {loading ? (
          <div className="py-16 text-center text-[13.5px] text-muted">Đang tải hồ sơ...</div>
        ) : errorMsg || !data ? (
          <div className="py-14 px-6 text-center text-[13.5px] text-terracotta">
            {errorMsg || 'Không tìm thấy thông tin người dùng.'}
          </div>
        ) : (
          <div>
            {/* Cover Photo */}
            <div className="h-36 sm:h-44 w-full bg-gradient-to-r from-[#12305c] via-[#1f487e] to-[#2e6295] relative overflow-hidden">
              {data.cover_url && (
                <img
                  src={data.cover_url}
                  alt="Ảnh bìa"
                  className="w-full h-full object-cover"
                />
              )}
            </div>

            {/* Avatar & Header Info */}
            <div className="px-6 pb-5">
              <div className="-mt-10 flex flex-wrap items-end justify-between gap-4 relative z-10">
                <div className="w-20 h-20 rounded-full bg-navy text-canvas text-xl font-semibold flex items-center justify-center overflow-hidden border-[3px] border-pureWhite shadow-sm">
                  {data.avatar_url ? (
                    <img
                      src={data.avatar_url}
                      alt={data.full_name}
                      referrerPolicy="no-referrer"
                      className="w-full h-full object-cover"
                    />
                  ) : (
                    data.full_name.slice(0, 2).toUpperCase()
                  )}
                </div>

                {data.friendship_status !== 'self' && (
                  <div className="flex items-center gap-2">
                    {data.friendship_status === 'accepted' ? (
                      <span className="h-9 px-3.5 rounded-[8px] bg-surface text-moss text-[13px] font-medium inline-flex items-center gap-1.5">
                        <UserCheck className="w-4 h-4" />
                        <span>Bạn bè</span>
                      </span>
                    ) : data.friendship_status === 'pending_out' ? (
                      <span className="h-9 px-3.5 rounded-[8px] bg-surface text-muted text-[13px] font-medium inline-flex items-center">
                        Đã gửi lời mời
                      </span>
                    ) : onAddFriend ? (
                      <button
                        type="button"
                        onClick={() => {
                          onAddFriend(data.email || data.friend_code);
                          setData((prev) =>
                            prev ? { ...prev, friendship_status: 'pending_out' } : prev
                          );
                        }}
                        className="h-9 px-4 rounded-[8px] bg-navy hover:bg-navy/90 text-canvas text-[13px] font-medium inline-flex items-center gap-1.5"
                      >
                        <UserPlus className="w-4 h-4" />
                        <span>Kết bạn</span>
                      </button>
                    ) : null}
                  </div>
                )}
              </div>

              <div className="mt-3 space-y-2">
                <div className="flex flex-wrap items-baseline gap-2.5">
                  <h2 className="text-[20px] font-semibold text-ink">{data.full_name}</h2>
                  <span className="text-[12px] text-muted">
                    {data.friend_count} bạn bè · {data.trips_count} chuyến đi
                  </span>
                </div>

                {data.quote && (
                  <p className="text-[13.5px] italic text-navy/90 inline-flex items-start gap-1.5">
                    <Quote className="w-3.5 h-3.5 mt-0.5 shrink-0 opacity-70" />
                    <span>“{data.quote}”</span>
                  </p>
                )}

                {data.bio && <p className="text-[13.5px] text-ink leading-relaxed">{data.bio}</p>}

                {(data.interests.length > 0 || data.dietary_tags.length > 0) && (
                  <div className="pt-2 flex flex-wrap gap-1.5">
                    {data.interests.map((tag) => (
                      <span
                        key={`int-${tag}`}
                        className="px-2.5 py-1 rounded-[7px] bg-canvas border border-[#dfd7c9] text-[12px] text-ink inline-flex items-center gap-1"
                      >
                        <Sparkles className="w-3 h-3 text-navy" />
                        <span>{tag}</span>
                      </span>
                    ))}
                    {data.dietary_tags
                      .filter((t) => t !== 'Không giới hạn')
                      .map((tag) => (
                        <span
                          key={`diet-${tag}`}
                          className="px-2.5 py-1 rounded-[7px] bg-surface text-[12px] text-graphite"
                        >
                          {tag}
                        </span>
                      ))}
                  </div>
                )}
              </div>

              {/* Sub tabs */}
              <div className="mt-5 border-b border-ash flex items-center gap-6">
                <button
                  type="button"
                  onClick={() => setTab('posts')}
                  className={`pb-2.5 text-[13.5px] border-b-2 transition-colors ${
                    tab === 'posts'
                      ? 'border-navy text-ink font-semibold'
                      : 'border-transparent text-muted hover:text-ink'
                  }`}
                >
                  Bài viết ({data.posts.length})
                </button>
                <button
                  type="button"
                  onClick={() => setTab('photos')}
                  className={`pb-2.5 text-[13.5px] border-b-2 transition-colors ${
                    tab === 'photos'
                      ? 'border-navy text-ink font-semibold'
                      : 'border-transparent text-muted hover:text-ink'
                  }`}
                >
                  Ảnh cá nhân ({data.photos.length})
                </button>
              </div>

              {tab === 'posts' && (
                <div className="pt-4 space-y-4">
                  {data.posts.length === 0 ? (
                    <p className="text-[13px] text-muted py-6 text-center">
                      Chưa có bài viết cá nhân nào.
                    </p>
                  ) : (
                    data.posts.map((post) => {
                      const liked = Boolean(currentUserId && post.likes.includes(currentUserId));
                      return (
                        <article
                          key={post.id}
                          className="rounded-[10px] border border-[#dfd7c9] bg-canvas/40 p-4 space-y-2.5"
                        >
                          <div className="flex items-center justify-between text-[12px] text-muted">
                            <span className="font-semibold text-ink text-[13.5px]">
                              {post.author_name}
                            </span>
                            <span>
                              {post.created_at ? post.created_at.slice(0, 10) : ''}
                              {post.location ? ` · ${post.location}` : ''}
                            </span>
                          </div>
                          <p className="text-[13.5px] text-ink whitespace-pre-line">{post.content}</p>
                          {post.image_url && (
                            <img
                              src={post.image_url}
                              alt="Ảnh bài viết"
                              className="w-full max-h-72 object-cover rounded-[8px] border border-[#dfd7c9]"
                            />
                          )}
                          <div className="pt-1 flex items-center justify-between">
                            <button
                              type="button"
                              onClick={() => handleLikePost(post.id)}
                              className={`inline-flex items-center gap-1.5 text-[12.5px] font-medium ${
                                liked ? 'text-[#e04838]' : 'text-muted hover:text-ink'
                              }`}
                            >
                              <Heart className={`w-4 h-4 ${liked ? 'fill-[#e04838]' : ''}`} />
                              <span>{post.likes.length > 0 ? post.likes.length : 'Thích'}</span>
                            </button>
                            {post.location && (
                              <span className="inline-flex items-center gap-1 text-[11.5px] text-muted">
                                <MapPin className="w-3 h-3" />
                                <span>{post.location}</span>
                              </span>
                            )}
                          </div>
                        </article>
                      );
                    })
                  )}
                </div>
              )}

              {tab === 'photos' && (
                <div className="pt-4">
                  {data.photos.length === 0 ? (
                    <p className="text-[13px] text-muted py-6 text-center">
                      Chưa có ảnh cá nhân nào.
                    </p>
                  ) : (
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                      {data.photos.map((src, idx) => (
                        <img
                          key={`${src.slice(0, 24)}-${idx}`}
                          src={src}
                          alt={`Ảnh ${idx + 1}`}
                          className="w-full h-36 object-cover rounded-[8px] border border-[#dfd7c9]"
                        />
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
