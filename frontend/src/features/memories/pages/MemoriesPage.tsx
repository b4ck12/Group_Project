import { useMemo, useState } from 'react';
import { Button, Card } from '../../../components/ui/index.ts';
import { useTranslation } from '../../../i18n/context.ts';

export interface MemoryPostItem {
  id: string;
  tripId: string;
  tripTitle: string;
  locationArea: string;
  author: string;
  title: string;
  caption: string;
  image?: string;
  rating?: number;
  likesCount: number;
  hasLiked?: boolean;
  createdAt: string;
}

export interface MemoriesPageProps {
  posts: MemoryPostItem[];
  onToggleLike: (postId: string) => void;
  onAddComment: (postId: string, text: string) => void;
}

/**
 * Trip Memories Feed with Facebook-style collapsible search (TASK-416).
 * Search bar & filters are hidden by default until the user clicks the search icon.
 */
export function MemoriesPage({ posts, onToggleLike, onAddComment }: MemoriesPageProps) {
  const { t } = useTranslation();
  const [searchOpen, setSearchOpen] = useState(false);
  const [filterOpen, setFilterOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [locationFilter, setLocationFilter] = useState('ALL');
  const [commentDrafts, setCommentDrafts] = useState<Record<string, string>>({});

  const locations = useMemo(
    () => Array.from(new Set(posts.map((p) => p.locationArea).filter(Boolean))),
    [posts]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return posts.filter((p) => {
      const matchLoc = locationFilter === 'ALL' || p.locationArea === locationFilter;
      const matchQ =
        !q ||
        p.title.toLowerCase().includes(q) ||
        p.caption.toLowerCase().includes(q) ||
        p.locationArea.toLowerCase().includes(q) ||
        p.author.toLowerCase().includes(q);
      return matchLoc && matchQ;
    });
  }, [posts, query, locationFilter]);

  return (
    <div className="max-w-[780px] w-full mx-auto px-4 sm:px-6 py-8 space-y-5">
      <div className="flex items-center justify-between gap-4">
        <h2 className="text-[26px] font-semibold text-[#182230]">{t('memories.title')}</h2>
        <button
          type="button"
          onClick={() => {
            if (searchOpen) {
              setSearchOpen(false);
              setFilterOpen(false);
              setQuery('');
              setLocationFilter('ALL');
            } else {
              setSearchOpen(true);
            }
          }}
          aria-label="Tìm kiếm bài viết"
          className={`w-10 h-10 rounded-full border flex items-center justify-center transition-colors ${
            searchOpen
              ? 'bg-[#12305c] text-[#ffffff] border-[#12305c]'
              : 'bg-[#ffffff] border-[#dfd7c9] text-[#182230] hover:bg-[#f4efe6]'
          }`}
        >
          {searchOpen ? '✕' : '🔍'}
        </button>
      </div>

      {searchOpen && (
        <Card tone="pure" className="p-3 space-y-2.5">
          <div className="flex items-center gap-2">
            <input
              type="text"
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('memories.searchPlaceholder')}
              className="flex-1 h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13.5px] text-[#182230] focus:outline-none focus:border-[#12305c]"
            />
            <Button
              size="md"
              variant="secondary"
              onClick={() => setFilterOpen((v) => !v)}
            >
              {t('memories.filterToggle')}
            </Button>
          </div>
          {filterOpen && (
            <div className="pt-2 border-t border-[#e6dfd3]">
              <select
                value={locationFilter}
                onChange={(e) => setLocationFilter(e.target.value)}
                aria-label="Lọc theo địa điểm"
                className="w-full h-9 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
              >
                <option value="ALL">Tất cả địa điểm</option>
                {locations.map((loc) => (
                  <option key={loc} value={loc}>
                    {loc}
                  </option>
                ))}
              </select>
            </div>
          )}
        </Card>
      )}

      {filtered.length === 0 ? (
        <div className="py-12 text-center text-[14px] text-[#52606d]">{t('memories.empty')}</div>
      ) : (
        <div className="space-y-4">
          {filtered.map((post) => (
            <Card key={post.id} tone="pure" className="p-4 space-y-3">
              <div className="flex items-center justify-between text-[12.5px] text-[#52606d]">
                <span className="font-semibold text-[#182230]">
                  {post.author} · {post.locationArea}
                </span>
                <span>{post.createdAt}</span>
              </div>
              <h3 className="text-[16px] font-semibold text-[#182230]">{post.title}</h3>
              <p className="text-[13.5px] text-[#3e4c59] leading-relaxed">{post.caption}</p>
              {post.image && (
                <div className="w-full rounded-[10px] overflow-hidden bg-[#f4efe6]">
                  <img
                    src={post.image}
                    alt={post.title}
                    className="w-full h-auto max-h-[420px] object-contain block"
                  />
                </div>
              )}
              <div className="flex items-center gap-2 pt-1">
                <Button
                  size="sm"
                  variant={post.hasLiked ? 'primary' : 'secondary'}
                  onClick={() => onToggleLike(post.id)}
                >
                  Thích ({post.likesCount})
                </Button>
                <input
                  type="text"
                  value={commentDrafts[post.id] ?? ''}
                  onChange={(e) =>
                    setCommentDrafts((prev) => ({ ...prev, [post.id]: e.target.value }))
                  }
                  placeholder="Viết bình luận..."
                  className="flex-1 h-8 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[12.5px]"
                />
                <Button
                  size="sm"
                  onClick={() => {
                    const text = (commentDrafts[post.id] ?? '').trim();
                    if (!text) return;
                    onAddComment(post.id, text);
                    setCommentDrafts((prev) => ({ ...prev, [post.id]: '' }));
                  }}
                >
                  Gửi
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
