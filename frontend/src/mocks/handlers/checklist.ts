import { http, HttpResponse } from 'msw';

export interface ChecklistItemMock {
  id: string;
  event_id: string;
  label: string;
  category: string;
  is_checked: boolean;
}

const mockChecklist: ChecklistItemMock[] = [
  { id: 'chk_1', event_id: 'evt_001', label: 'CCCD / Hộ chiếu & vé máy bay', category: 'Giấy tờ', is_checked: true },
  { id: 'chk_2', event_id: 'evt_001', label: 'Áo mưa mỏng / Ô gấp gọn', category: 'Cá nhân', is_checked: false },
  { id: 'chk_3', event_id: 'evt_001', label: 'Pin sạc dự phòng 10.000mAh', category: 'Cá nhân', is_checked: false },
];

export const checklistHandlers = [
  http.get('/api/v1/events/:eventId/checklist', ({ params }) => {
    const items = mockChecklist.filter((i) => i.event_id === params.eventId);
    return HttpResponse.json({ success: true, data: { items } }, { status: 200 });
  }),

  http.post('/api/v1/events/:eventId/checklist', async ({ params, request }) => {
    const body = (await request.json()) as { label?: string; category?: string };
    const item: ChecklistItemMock = {
      id: `chk_${Date.now()}`,
      event_id: params.eventId as string,
      label: body.label?.trim() || 'Đồ dùng mới',
      category: body.category || 'Cá nhân',
      is_checked: false,
    };
    mockChecklist.push(item);
    return HttpResponse.json({ success: true, data: item }, { status: 201 });
  }),

  http.patch('/api/v1/events/:eventId/checklist/:itemId', async ({ params, request }) => {
    const body = (await request.json()) as { is_checked?: boolean; label?: string };
    const target = mockChecklist.find((i) => i.id === params.itemId);
    if (target) {
      if (typeof body.is_checked === 'boolean') target.is_checked = body.is_checked;
      if (typeof body.label === 'string') target.label = body.label;
    }
    return HttpResponse.json({ success: true, data: target ?? null }, { status: 200 });
  }),

  http.delete('/api/v1/events/:eventId/checklist/:itemId', ({ params }) => {
    const idx = mockChecklist.findIndex((i) => i.id === params.itemId);
    if (idx >= 0) mockChecklist.splice(idx, 1);
    return HttpResponse.json({ success: true, data: { deleted: true } }, { status: 200 });
  }),
];
