import { http, HttpResponse, delay } from 'msw';

/**
 * MSW Mock Handlers for Realtime AI Token Streaming & `plan:updated` WebSocket Events (TASK-005).
 * Simulates TTFT < 800ms SSE token chunks, `agent_trace` steps, and `plan:updated` broadcasts
 * for chat & timeline UI testing without a live backend.
 */

export interface PlanUpdatedEventPayload {
  event_id: string;
  plan_id: string;
  stage: 'proposals' | 'detailed' | 'finalized' | 'ongoing';
  source: 'prep_form' | 'macro_suggest' | 'day_theme_suggest' | 'stop_suggest' | 'rain_adapt';
  summary: string;
  updated_at: string;
}

const STREAM_TOKENS = [
  '@TripMate ',
  'đã đọc ',
  'yêu cầu nhóm ',
  'và đối chiếu ',
  'bán kính gom cụm ',
  '≤ 2.5km. ',
  'Mình đã cập nhật ',
  'phương án mới ',
  'lên bảng giữa ',
  'để cả nhóm ',
  'cùng Thích & góp ý nhé!',
];

const DEFAULT_AGENT_TRACE = [
  'Đọc ngữ cảnh chat & ràng buộc nhóm (ăn chay, không cay)',
  'Kiểm tra khoảng cách Haversine ≤ 2.5km',
  'Cập nhật phương án vào bảng giữa & phát sự kiện plan:updated',
];

/**
 * Broadcast a `plan:updated` event across `window` and `BroadcastChannel`
 * so Chat, Timeline, and Map listeners react identically to WebSocket pushes.
 */
export function broadcastPlanUpdated(payload: PlanUpdatedEventPayload): void {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent<PlanUpdatedEventPayload>('plan:updated', { detail: payload }));
  }
  if (typeof BroadcastChannel !== 'undefined') {
    const channel = new BroadcastChannel('tripmate:ws');
    channel.postMessage({ type: 'plan:updated', payload });
    channel.close();
  }
}

export const aiHandlers = [
  // GET /api/v1/ai/chat/stream — SSE token streaming (TTFT ~180ms < 800ms)
  http.get('/api/v1/ai/chat/stream', async ({ request }) => {
    const url = new URL(request.url);
    const eventId = url.searchParams.get('event_id') ?? 'evt_001';
    const planId = url.searchParams.get('plan_id') ?? 'plan_001';
    const encoder = new TextEncoder();

    const stream = new ReadableStream<Uint8Array>({
      async start(controller) {
        // Simulated TTFT ~180ms (well under 800ms target)
        await delay(180);

        controller.enqueue(
          encoder.encode(
            `event: trace\ndata: ${JSON.stringify({ steps: DEFAULT_AGENT_TRACE })}\n\n`
          )
        );

        for (const chunk of STREAM_TOKENS) {
          controller.enqueue(
            encoder.encode(`event: token\ndata: ${JSON.stringify({ delta: chunk })}\n\n`)
          );
          await delay(40);
        }

        const planUpdated: PlanUpdatedEventPayload = {
          event_id: eventId,
          plan_id: planId,
          stage: 'proposals',
          source: 'prep_form',
          summary: 'Cập nhật hướng đi & chủ đề từng ngày từ @TripMate',
          updated_at: new Date().toISOString(),
        };

        broadcastPlanUpdated(planUpdated);

        controller.enqueue(
          encoder.encode(`event: plan:updated\ndata: ${JSON.stringify(planUpdated)}\n\n`)
        );
        controller.enqueue(
          encoder.encode(`event: done\ndata: ${JSON.stringify({ ttft_ms: 180 })}\n\n`)
        );
        controller.close();
      },
    });

    return new HttpResponse(stream, {
      status: 200,
      headers: {
        'Content-Type': 'text/event-stream; charset=utf-8',
        'Cache-Control': 'no-cache',
        Connection: 'keep-alive',
      },
    });
  }),

  // POST /api/v1/events/:eventId/plans/:planId/macro-options/suggest
  http.post(
    '/api/v1/events/:eventId/plans/:planId/macro-options/suggest',
    async ({ params, request }) => {
      const body = (await request.json()) as { feedback?: string };
      const feedback = body.feedback?.trim() || 'Điều chỉnh theo góp ý nhóm';
      await delay(150);

      const payload: PlanUpdatedEventPayload = {
        event_id: params.eventId as string,
        plan_id: params.planId as string,
        stage: 'proposals',
        source: 'macro_suggest',
        summary: `@TripMate đã bổ sung hướng đi mới từ góp ý: "${feedback}"`,
        updated_at: new Date().toISOString(),
      };
      broadcastPlanUpdated(payload);

      return HttpResponse.json(
        {
          success: true,
          data: {
            option: {
              key: `OPT_${Date.now()}`,
              title: `Đề xuất theo ý nhóm: ${feedback}`,
              tag: '@TripMate bổ sung',
              vibe: `@TripMate đã xem xét góp ý ("${feedback}") và cân đối lộ trình để cả nhóm Thích & bình chọn.`,
              votes: [],
            },
            agent_trace: DEFAULT_AGENT_TRACE,
          },
        },
        { status: 201 }
      );
    }
  ),

  // POST /api/v1/events/:eventId/plans/:planId/day-themes/suggest
  http.post(
    '/api/v1/events/:eventId/plans/:planId/day-themes/suggest',
    async ({ params, request }) => {
      const body = (await request.json()) as { day?: number; feedback?: string };
      const day = body.day ?? 1;
      const feedback = body.feedback?.trim() || 'Điều chỉnh chủ đề ngày';
      await delay(150);

      const payload: PlanUpdatedEventPayload = {
        event_id: params.eventId as string,
        plan_id: params.planId as string,
        stage: 'proposals',
        source: 'day_theme_suggest',
        summary: `@TripMate đã thêm chủ đề Ngày ${day}: "${feedback}"`,
        updated_at: new Date().toISOString(),
      };
      broadcastPlanUpdated(payload);

      return HttpResponse.json(
        {
          success: true,
          data: {
            theme_option: {
              id: `theme_ai_${day}_${Date.now()}`,
              theme_title: feedback,
              main_mission: `@TripMate đã xem xét góp ý ("${feedback}") cho Ngày ${day}.`,
              votes: [],
            },
            agent_trace: DEFAULT_AGENT_TRACE,
          },
        },
        { status: 201 }
      );
    }
  ),

  // POST /api/v1/events/:eventId/plans/:planId/stops/:stopId/candidates/suggest
  http.post(
    '/api/v1/events/:eventId/plans/:planId/stops/:stopId/candidates/suggest',
    async ({ params, request }) => {
      const body = (await request.json()) as { feedback?: string };
      const feedback = body.feedback?.trim() || 'Quán gợi ý gần trung tâm';
      await delay(150);

      const payload: PlanUpdatedEventPayload = {
        event_id: params.eventId as string,
        plan_id: params.planId as string,
        stage: 'detailed',
        source: 'stop_suggest',
        summary: `@TripMate đã bổ sung quán mới cho trạm ${params.stopId as string}`,
        updated_at: new Date().toISOString(),
      };
      broadcastPlanUpdated(payload);

      return HttpResponse.json(
        {
          success: true,
          data: {
            candidate: {
              candidate_id: `cand_ai_${Date.now()}`,
              place_name: feedback,
              category: 'FOOD',
              address: 'Phố Cổ Hội An',
              estimated_cost: 65000,
              description: `@TripMate đã kiểm tra vị trí của "${feedback}" (bán kính ≤ 600m) và thêm vào danh sách.`,
              votes: [],
            },
            agent_trace: DEFAULT_AGENT_TRACE,
          },
        },
        { status: 201 }
      );
    }
  ),
];
