import { http, HttpResponse } from 'msw';

export interface FriendContactMock {
  id: string;
  name: string;
  email: string;
  home_city: string;
  status: 'accepted' | 'pending_incoming' | 'pending_outgoing';
}

const mockFriends: FriendContactMock[] = [
  { id: 'fr_01', name: 'Minh', email: 'minh.le@gmail.com', home_city: 'Hà Nội', status: 'accepted' },
  { id: 'fr_02', name: 'Huyền', email: 'huyen.pham@gmail.com', home_city: 'Đà Nẵng', status: 'accepted' },
  { id: 'fr_03', name: 'Bảo', email: 'bao.tran@gmail.com', home_city: 'TP.HCM', status: 'pending_incoming' },
];

export const friendHandlers = [
  http.get('/api/v1/friends', () => {
    return HttpResponse.json({ success: true, data: { friends: mockFriends } }, { status: 200 });
  }),

  http.post('/api/v1/friends/requests', async ({ request }) => {
    const body = (await request.json()) as { name?: string; email?: string };
    const created: FriendContactMock = {
      id: `fr_${Date.now()}`,
      name: body.name?.trim() || 'Bạn mới',
      email: body.email?.trim() || 'friend@example.com',
      home_city: 'Hà Nội',
      status: 'pending_outgoing',
    };
    mockFriends.push(created);
    return HttpResponse.json({ success: true, data: created }, { status: 201 });
  }),

  http.post('/api/v1/friends/requests/:reqId/accept', ({ params }) => {
    const target = mockFriends.find((f) => f.id === params.reqId);
    if (target) target.status = 'accepted';
    return HttpResponse.json({ success: true, data: target ?? null }, { status: 200 });
  }),

  http.post('/api/v1/friends/requests/:reqId/reject', ({ params }) => {
    const idx = mockFriends.findIndex((f) => f.id === params.reqId);
    if (idx >= 0) mockFriends.splice(idx, 1);
    return HttpResponse.json({ success: true, data: { removed: true } }, { status: 200 });
  }),

  http.delete('/api/v1/friends/:friendId', ({ params }) => {
    const idx = mockFriends.findIndex((f) => f.id === params.friendId);
    if (idx >= 0) mockFriends.splice(idx, 1);
    return HttpResponse.json({ success: true, data: { deleted: true } }, { status: 200 });
  }),
];
