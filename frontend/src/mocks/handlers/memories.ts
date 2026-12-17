import { http, HttpResponse } from 'msw';

export interface MemoryPostMock {
  id: string;
  trip_id: string;
  trip_title: string;
  location_area: string;
  author: string;
  title: string;
  caption: string;
  rating: number;
  likes: string[];
  comments: { id: string; author: string; text: string; created_at: string }[];
  created_at: string;
}

const mockMemories: MemoryPostMock[] = [
  {
    id: 'mem_01',
    trip_id: 'evt_001',
    trip_title: 'Phố Cổ Hội An · 3 ngày 2 đêm',
    location_area: 'Hội An',
    author: 'Hà Đăng Huy',
    title: 'Buổi chiều đèn lồng bên sông Hoài',
    caption: 'Cả nhóm đi bộ dọc phố cổ rồi ghé quán có sẵn món chay cho Minh, nhịp đi rất vừa sức.',
    rating: 5,
    likes: ['An', 'Minh'],
    comments: [{ id: 'c_1', author: 'Minh', text: 'Quán ăn ngon và không bị cay!', created_at: '10 phút trước' }],
    created_at: 'Hôm qua',
  },
];

export const memoryHandlers = [
  http.get('/api/v1/memories', ({ request }) => {
    const url = new URL(request.url);
    const q = (url.searchParams.get('q') ?? '').trim().toLowerCase();
    const loc = url.searchParams.get('location') ?? 'ALL';

    const filtered = mockMemories.filter((m) => {
      const matchLoc = loc === 'ALL' || m.location_area === loc;
      const matchQ =
        !q ||
        m.title.toLowerCase().includes(q) ||
        m.caption.toLowerCase().includes(q) ||
        m.location_area.toLowerCase().includes(q) ||
        m.author.toLowerCase().includes(q);
      return matchLoc && matchQ;
    });

    return HttpResponse.json({ success: true, data: { memories: filtered } }, { status: 200 });
  }),

  http.post('/api/v1/events/:eventId/memories', async ({ params, request }) => {
    const body = (await request.json()) as Partial<MemoryPostMock>;
    const created: MemoryPostMock = {
      id: `mem_${Date.now()}`,
      trip_id: params.eventId as string,
      trip_title: body.trip_title ?? 'Chuyến đi nhóm',
      location_area: body.location_area ?? 'Hội An',
      author: body.author ?? 'Hà Đăng Huy',
      title: body.title ?? 'Khoảnh khắc đáng nhớ',
      caption: body.caption ?? '',
      rating: body.rating ?? 5,
      likes: [],
      comments: [],
      created_at: 'Vừa xong',
    };
    mockMemories.unshift(created);
    return HttpResponse.json({ success: true, data: created }, { status: 201 });
  }),

  http.post('/api/v1/memories/:postId/like', ({ params }) => {
    const post = mockMemories.find((m) => m.id === params.postId);
    if (post) {
      const hasLiked = post.likes.includes('Hà Đăng Huy');
      post.likes = hasLiked ? post.likes.filter((u) => u !== 'Hà Đăng Huy') : [...post.likes, 'Hà Đăng Huy'];
    }
    return HttpResponse.json({ success: true, data: post ?? null }, { status: 200 });
  }),

  http.post('/api/v1/memories/:postId/comments', async ({ params, request }) => {
    const body = (await request.json()) as { content?: string; author?: string };
    const post = mockMemories.find((m) => m.id === params.postId);
    if (post && body.content?.trim()) {
      post.comments.push({
        id: `c_${Date.now()}`,
        author: body.author ?? 'Hà Đăng Huy',
        text: body.content.trim(),
        created_at: 'Vừa xong',
      });
    }
    return HttpResponse.json({ success: true, data: post ?? null }, { status: 200 });
  }),
];
