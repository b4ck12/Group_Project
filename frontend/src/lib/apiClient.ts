import type { TripEvent } from '../types';
import type {
  ChatMessageCreateRequest,
  ChatMessageResponse,
  EventCreateRequest,
  EventResponse,
  EventUpdateRequest,
  FacebookLoginRequest,
  ForgotPasswordRequest,
  GoogleLoginRequest,
  LoginRequest,
  PlanGenerateRequest,
  PlanResponse,
  PublicUserProfileDto,
  RegisterRequest,
  ResendEmailOtpRequest,
  ResetPasswordRequest,
  SystemRole,
  TokenResponse,
  UserPostDto,
  UserResponse,
  UserUpdateRequest,
  VerifyEmailOtpRequest,
  VerifyResetOtpRequest,
  VerifyResetOtpResponse,
} from '../types/index';
import { mapEventDtoToTripEvent } from './mappers';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api/v1';
const TOKEN_KEY = 'tripmate_access_token';

export function getAuthToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY) || sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string | null, persist = true): void {
  try {
    if (!token) {
      localStorage.removeItem(TOKEN_KEY);
      sessionStorage.removeItem(TOKEN_KEY);
      return;
    }
    if (persist) {
      localStorage.setItem(TOKEN_KEY, token);
      sessionStorage.removeItem(TOKEN_KEY);
    } else {
      sessionStorage.setItem(TOKEN_KEY, token);
      localStorage.removeItem(TOKEN_KEY);
    }
  } catch {
    // Ignore storage errors
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const HTTP_STATUS_FALLBACK_MESSAGES: Record<number, string> = {
  400: 'Yêu cầu không hợp lệ (HTTP 400). Vui lòng kiểm tra lại thông tin.',
  401: 'Phiên đăng nhập đã hết hạn hoặc chưa đăng nhập (HTTP 401).',
  403: 'Bạn không có quyền thực hiện thao tác này (HTTP 403).',
  404: 'Không tìm thấy dữ liệu hoặc đường dẫn yêu cầu (HTTP 404).',
  408: 'Yêu cầu quá thời gian chờ (HTTP 408). Vui lòng thử lại.',
  409: 'Dữ liệu bị trùng lặp hoặc xung đột trạng thái (HTTP 409).',
  413: 'Tệp hoặc nội dung tải lên vượt quá giới hạn cho phép (HTTP 413).',
  422: 'Dữ liệu đầu vào chưa đúng định dạng (HTTP 422).',
  429: 'Bạn thao tác quá nhanh. Vui lòng đợi ít giây rồi thử lại (HTTP 429).',
  500: 'Máy chủ gặp lỗi trong quá trình xử lý (HTTP 500). Vui lòng thử lại sau.',
  502: 'Không thể kết nối tới máy chủ xử lý phía sau (HTTP 502).',
  503: 'Dịch vụ tạm thời gián đoạn hoặc đang quá tải (HTTP 503).',
  504: 'Máy chủ phản hồi quá chậm (HTTP 504). Vui lòng thử lại.',
};

function formatErrorMessage(body: unknown, status: number, rawText = ''): string {
  const fallback = HTTP_STATUS_FALLBACK_MESSAGES[status] || `Lỗi kết nối máy chủ (HTTP ${status}).`;
  if (body && typeof body === 'object') {
    const rec = body as Record<string, unknown>;
    if (typeof rec.detail === 'string' && rec.detail.trim()) {
      return rec.detail.trim();
    }
    if (Array.isArray(rec.detail)) {
      const msgs = rec.detail
        .map((item) => {
          if (typeof item === 'string') return item;
          if (item && typeof item === 'object') {
            const obj = item as Record<string, unknown>;
            const loc = Array.isArray(obj.loc) ? obj.loc.slice(-1)[0] : '';
            const msg = typeof obj.msg === 'string' ? obj.msg : JSON.stringify(obj);
            return loc ? `${String(loc)}: ${msg}` : msg;
          }
          return '';
        })
        .filter(Boolean);
      if (msgs.length > 0) return msgs.join('; ');
    }
    if (rec.error && typeof rec.error === 'object') {
      const errObj = rec.error as Record<string, unknown>;
      if (typeof errObj.message === 'string' && errObj.message.trim()) {
        return errObj.message.trim();
      }
    }
    if (typeof rec.message === 'string' && rec.message.trim()) {
      return rec.message.trim();
    }
  }
  const plainText = rawText.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
  if (plainText && plainText.toLowerCase() !== 'internal server error') {
    return `${plainText.slice(0, 180)} (HTTP ${status})`;
  }
  return fallback;
}

function unwrapResponse<T>(json: unknown): T {
  if (
    json &&
    typeof json === 'object' &&
    !Array.isArray(json) &&
    'success' in json &&
    'data' in json &&
    (json as Record<string, unknown>).success === true
  ) {
    return (json as { data: T }).data;
  }
  return json as T;
}

let refreshInFlight: Promise<string | null> | null = null;

async function tryRefreshAccessToken(): Promise<string | null> {
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = (async () => {
    try {
      const res = await fetch(`${API_BASE}/auth/refresh-token`, {
        method: 'POST',
        credentials: 'include',
      });
      if (!res.ok) return null;
      const parsed = unwrapResponse<TokenResponse>(await res.json());
      if (parsed?.access_token) {
        const persistedInLocal = Boolean(localStorage.getItem(TOKEN_KEY));
        setAuthToken(parsed.access_token, persistedInLocal || !sessionStorage.getItem(TOKEN_KEY));
        return parsed.access_token;
      }
      return null;
    } catch {
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();
  return refreshInFlight;
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  allowRetry = true
): Promise<T> {
  const token = getAuthToken();
  const headers = new Headers(options.headers);
  if (!headers.has('Content-Type') && options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const url = path.startsWith('http')
    ? path
    : `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;

  let res: Response;
  try {
    res = await fetch(url, {
      credentials: 'include',
      ...options,
      headers,
    });
  } catch {
    throw new ApiError(
      0,
      'Không thể kết nối tới máy chủ. Vui lòng kiểm tra kết nối mạng hoặc trạng thái backend.'
    );
  }

  if (
    res.status === 401 &&
    allowRetry &&
    !path.startsWith('/auth/login') &&
    !path.startsWith('/auth/register') &&
    !path.startsWith('/auth/refresh-token')
  ) {
    const newToken = await tryRefreshAccessToken();
    if (newToken) {
      const retryHeaders = new Headers(options.headers);
      if (!retryHeaders.has('Content-Type') && options.body && !(options.body instanceof FormData)) {
        retryHeaders.set('Content-Type', 'application/json');
      }
      retryHeaders.set('Authorization', `Bearer ${newToken}`);
      return apiRequest<T>(path, { ...options, headers: retryHeaders }, false);
    }
  }

  if (!res.ok) {
    const rawText = await res.text().catch(() => '');
    let parsedBody: unknown = null;
    try {
      parsedBody = rawText ? JSON.parse(rawText) : null;
    } catch {
      parsedBody = null;
    }
    throw new ApiError(res.status, formatErrorMessage(parsedBody, res.status, rawText));
  }

  if (res.status === 204) {
    return undefined as T;
  }

  const json = await res.json();
  return unwrapResponse<T>(json);
}

// --- Admin & Social DTOs ---

export interface AdminDashboardStatsDto {
  total_users: number;
  admin_users: number;
  total_events: number;
  active_ws_rooms: number;
  online_users: number;
  total_plans: number;
  total_messages: number;
  total_memories: number;
  total_ai_calls: number;
  total_input_tokens: number;
  total_output_tokens: number;
  avg_latency_ms: number;
  environment: string;
}

export interface AdminUserDto {
  id: string;
  email: string;
  full_name: string;
  role: SystemRole;
  provider: string;
  avatar_url?: string | null;
  event_count: number;
  created_at: string;
}

export interface AdminEventDto {
  id: string;
  name: string;
  destination?: string | null;
  scope: string;
  member_count: number;
  macro_locked: boolean;
  final_locked: boolean;
  creator_email?: string | null;
  created_at: string;
}

export interface AdminTokenUsageDto {
  total_calls: number;
  total_input_tokens: number;
  total_output_tokens: number;
  by_agent: {
    agent_name: string;
    call_count: number;
    input_tokens: number;
    output_tokens: number;
    avg_duration_ms: number;
  }[];
  recent_logs: {
    id: string;
    agent_name: string;
    event_id?: string | null;
    input_tokens: number;
    output_tokens: number;
    duration_ms: number;
    status: string;
    created_at: string;
  }[];
}

export interface BackendFriendDto {
  id: string;
  name: string;
  email: string;
  avatar?: string | null;
  status: 'accepted' | 'pending_in' | 'pending_out';
  created_at: string;
}

export interface BackendMemoryDto {
  id: string;
  event_id: string;
  author_id?: string | null;
  author_name: string;
  title: string;
  content: string;
  image_url?: string | null;
  location_tag?: string | null;
  rating?: number | null;
  likes: string[];
  comments: {
    id: string;
    author_id?: string;
    author_name: string;
    content: string;
    created_at: string;
  }[];
  created_at: string;
}

export interface BackendJoinRequestDto {
  id: string;
  event_id: string;
  user_id?: string | null;
  user_name: string;
  user_email?: string | null;
  message?: string | null;
  status: 'pending' | 'approved' | 'rejected';
  created_at: string;
}

export interface MyJoinRequestDto {
  id: string;
  event_id: string;
  event_name: string;
  destination: string;
  invite_code?: string | null;
  message?: string | null;
  status: 'pending' | 'approved' | 'rejected';
  created_at: string;
}

export interface BackendChecklistItemDto {
  id: string;
  event_id: string;
  title: string;
  category?: string | null;
  is_checked: boolean;
  assigned_to_user_id?: string | null;
}

export interface BackendEventMemberDetailDto {
  id: string;
  event_id: string;
  user_id: string;
  role: 'HOST' | 'MEMBER' | 'VIEWER';
  full_name?: string;
  email?: string;
  avatar_url?: string | null;
}

export interface RoomLiveStateDto {
  event_id: string;
  invite_code: string;
  invite_link: string;
  invite_policy: 'FRIENDS_AUTO' | 'OPEN_FRIENDS' | 'APPROVAL_REQUIRED';
  ready_members: Record<string, boolean>;
  prep_state: Record<string, unknown>;
  proposals: Record<string, unknown>[];
  plan_stage: string;
  online_users: string[];
}

export const tripApi = {
  // --- Auth & Profile ---
  async login(payload: LoginRequest): Promise<TokenResponse & { user?: UserResponse }> {
    return apiRequest<TokenResponse & { user?: UserResponse }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async register(payload: RegisterRequest): Promise<UserResponse & { access_token?: string; user?: UserResponse }> {
    return apiRequest<UserResponse & { access_token?: string; user?: UserResponse }>('/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async loginWithGoogle(payload: GoogleLoginRequest): Promise<TokenResponse & { user?: UserResponse }> {
    return apiRequest<TokenResponse & { user?: UserResponse }>('/auth/login/google', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async loginWithFacebook(payload: FacebookLoginRequest): Promise<TokenResponse & { user?: UserResponse }> {
    return apiRequest<TokenResponse & { user?: UserResponse }>('/auth/login/facebook', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async refreshToken(): Promise<TokenResponse> {
    return apiRequest<TokenResponse>('/auth/refresh-token', {
      method: 'POST',
    }, false);
  },

  async logout(): Promise<{ message: string }> {
    return apiRequest<{ message: string }>('/auth/logout', {
      method: 'POST',
    }, false);
  },

  async verifyEmailOtp(payload: VerifyEmailOtpRequest): Promise<TokenResponse> {
    return apiRequest<TokenResponse>('/auth/verify-email', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async resendVerificationOtp(payload: ResendEmailOtpRequest): Promise<{ message: string }> {
    return apiRequest<{ message: string }>('/auth/resend-verification', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async forgotPassword(payload: ForgotPasswordRequest) {
    return apiRequest<{ message?: string }>('/auth/forgot-password', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async verifyResetOtp(payload: VerifyResetOtpRequest): Promise<VerifyResetOtpResponse> {
    return apiRequest<VerifyResetOtpResponse>('/auth/verify-reset-otp', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async resetPassword(payload: ResetPasswordRequest) {
    return apiRequest<{ message?: string }>('/auth/reset-password', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async changePassword(payload: { current_password: string; new_password: string }) {
    return apiRequest<{ message?: string }>('/auth/change-password', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async getMe(): Promise<UserResponse> {
    return apiRequest<UserResponse>('/users/me');
  },

  async updateProfile(payload: UserUpdateRequest): Promise<UserResponse> {
    return apiRequest<UserResponse>('/users/me', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  async getPublicUserProfile(targetUserId: string): Promise<PublicUserProfileDto> {
    return apiRequest<PublicUserProfileDto>(`/users/${encodeURIComponent(targetUserId)}/profile`);
  },

  async createUserPost(payload: {
    content: string;
    image_url?: string | null;
    location?: string | null;
  }): Promise<UserPostDto> {
    return apiRequest<UserPostDto>('/users/me/posts', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async deleteUserPost(postId: string): Promise<void> {
    await apiRequest(`/users/me/posts/${encodeURIComponent(postId)}`, {
      method: 'DELETE',
    });
  },

  async toggleLikeUserPost(postId: string): Promise<UserPostDto> {
    return apiRequest<UserPostDto>(`/users/posts/${encodeURIComponent(postId)}/like`, {
      method: 'POST',
    });
  },

  // --- Events & Rooms ---
  async listEvents(): Promise<TripEvent[]> {
    const data = await apiRequest<
      (EventResponse | TripEvent)[] | { items: (EventResponse | TripEvent)[] }
    >('/events');
    const list = Array.isArray(data) ? data : data && Array.isArray(data.items) ? data.items : [];
    return list.map(mapEventDtoToTripEvent);
  },

  async getEvent(eventId: string): Promise<EventResponse & { members?: BackendEventMemberDetailDto[] }> {
    return apiRequest<EventResponse & { members?: BackendEventMemberDetailDto[] }>(`/events/${eventId}`);
  },

  async createEvent(payload: EventCreateRequest): Promise<EventResponse> {
    return apiRequest<EventResponse>('/events', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async updateEvent(eventId: string, payload: EventUpdateRequest): Promise<EventResponse> {
    return apiRequest<EventResponse>(`/events/${eventId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  async deleteEvent(eventId: string): Promise<void> {
    await apiRequest(`/events/${eventId}`, { method: 'DELETE' });
  },

  // --- Room Members, Invitations & Join Requests ---
  async listMembers(eventId: string): Promise<BackendEventMemberDetailDto[]> {
    return apiRequest<BackendEventMemberDetailDto[]>(`/events/${eventId}/members`);
  },

  async updateMemberRole(eventId: string, memberId: string, role: 'HOST' | 'MEMBER' | 'VIEWER') {
    return apiRequest<BackendEventMemberDetailDto>(`/events/${eventId}/members/${memberId}/role`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    });
  },

  async removeMember(eventId: string, memberId: string): Promise<void> {
    await apiRequest(`/events/${eventId}/members/${memberId}`, { method: 'DELETE' });
  },

  async leaveEvent(eventId: string): Promise<{
    status: string;
    event_id: string;
    room_deleted: boolean;
    new_host_id?: string | null;
  }> {
    return apiRequest(`/events/${eventId}/leave`, { method: 'POST' });
  },

  async createInvitation(eventId: string, payload: { email?: string; role?: 'MEMBER' | 'VIEWER' } = {}) {
    return apiRequest<{ id: string; token?: string; invite_link?: string }>(`/events/${eventId}/invitations`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async acceptInvitation(token: string) {
    return apiRequest<{ event_id: string; role: string }>('/invitations/accept', {
      method: 'POST',
      body: JSON.stringify({ token }),
    });
  },

  async joinByCode(code: string, mode?: 'instant' | 'approval', message?: string) {
    return apiRequest<{ status: string; event_id: string; event_name: string; role?: string; request_id?: string }>(
      '/events/join-by-code',
      {
        method: 'POST',
        body: JSON.stringify({ code, ...(mode ? { mode } : {}), ...(message ? { message } : {}) }),
      }
    );
  },

  async getRoomState(eventId: string): Promise<RoomLiveStateDto> {
    return apiRequest<RoomLiveStateDto>(`/events/${eventId}/room-state`);
  },

  async updateRoomState(
    eventId: string,
    payload: {
      invite_policy?: 'FRIENDS_AUTO' | 'OPEN_FRIENDS' | 'APPROVAL_REQUIRED';
      prep_state?: Record<string, unknown>;
      proposals?: Record<string, unknown>[];
      plan_stage?: string;
    }
  ): Promise<RoomLiveStateDto> {
    return apiRequest<RoomLiveStateDto>(`/events/${eventId}/room-state`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  async toggleMyReady(eventId: string, ready?: boolean): Promise<RoomLiveStateDto> {
    return apiRequest<RoomLiveStateDto>(`/events/${eventId}/ready`, {
      method: 'POST',
      body: JSON.stringify(ready === undefined ? {} : { ready }),
    });
  },

  async uploadImage(file: File): Promise<{ url: string; filename: string; size: number }> {
    const form = new FormData();
    form.append('file', file);
    return apiRequest<{ url: string; filename: string; size: number }>('/uploads/image', {
      method: 'POST',
      body: form,
    });
  },

  async listJoinRequests(eventId: string): Promise<BackendJoinRequestDto[]> {
    return apiRequest<BackendJoinRequestDto[]>(`/events/${eventId}/join-requests`);
  },

  async listMyJoinRequests(): Promise<MyJoinRequestDto[]> {
    return apiRequest<MyJoinRequestDto[]>('/events/my-join-requests');
  },

  async approveJoinRequest(eventId: string, reqId: string): Promise<BackendJoinRequestDto> {
    return apiRequest<BackendJoinRequestDto>(`/events/${eventId}/join-requests/${reqId}/approve`, {
      method: 'POST',
    });
  },

  async rejectJoinRequest(eventId: string, reqId: string): Promise<BackendJoinRequestDto> {
    return apiRequest<BackendJoinRequestDto>(`/events/${eventId}/join-requests/${reqId}/reject`, {
      method: 'POST',
    });
  },

  // --- Chat ---
  async getChatMessages(eventId: string): Promise<ChatMessageResponse[]> {
    const res = await apiRequest<
      ChatMessageResponse[] | { messages?: ChatMessageResponse[]; items?: ChatMessageResponse[] }
    >(`/events/${eventId}/chat`);
    if (Array.isArray(res)) return res;
    if (Array.isArray(res?.messages)) return res.messages;
    if (Array.isArray(res?.items)) return res.items;
    return [];
  },

  async sendChatMessage(eventId: string, payload: ChatMessageCreateRequest) {
    return apiRequest<ChatMessageResponse>(`/events/${eventId}/chat`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  // --- Consensus & Plans ---
  async listPlans(eventId: string): Promise<PlanResponse[]> {
    return apiRequest<PlanResponse[]>(`/events/${eventId}/plans`);
  },

  async generatePlan(eventId: string, payload: PlanGenerateRequest) {
    return apiRequest<PlanResponse>(`/events/${eventId}/plans/generate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async streamAiChat(
    params: { prompt: string; eventId?: string; destination?: string },
    callbacks: {
      onToken: (token: string) => void;
      onDone?: (meta: Record<string, unknown>) => void;
      onError?: (detail: string) => void;
      signal?: AbortSignal;
    }
  ): Promise<void> {
    const query = new URLSearchParams({ prompt: params.prompt });
    if (params.eventId) query.set('event_id', params.eventId);
    if (params.destination) query.set('destination', params.destination);

    const headers: Record<string, string> = { Accept: 'text/event-stream' };
    const token = getAuthToken();
    if (token) headers.Authorization = `Bearer ${token}`;

    const res = await fetch(`${API_BASE}/ai/chat/stream?${query.toString()}`, {
      method: 'GET',
      headers,
      credentials: 'include',
      signal: callbacks.signal,
    });
    if (!res.ok) {
      let body: unknown = null;
      try {
        body = await res.json();
      } catch {
        // Non-JSON error body
      }
      throw new ApiError(res.status, formatErrorMessage(body, res.status));
    }
    if (!res.body) {
      throw new ApiError(500, 'Streaming response body unavailable');
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    const handleFrame = (frame: string) => {
      let eventName = 'message';
      const dataLines: string[] = [];
      for (const rawLine of frame.split(/\r?\n/)) {
        if (rawLine.startsWith('event:')) {
          eventName = rawLine.slice(6).trim();
        } else if (rawLine.startsWith('data:')) {
          dataLines.push(rawLine.slice(5).trim());
        }
      }
      if (dataLines.length === 0) return;
      const rawData = dataLines.join('\n');
      let parsed: Record<string, unknown> = {};
      try {
        parsed = JSON.parse(rawData) as Record<string, unknown>;
      } catch {
        parsed = { token: rawData };
      }
      if (eventName === 'token' && typeof parsed.token === 'string') {
        callbacks.onToken(parsed.token);
      } else if (eventName === 'done') {
        callbacks.onDone?.(parsed);
      } else if (eventName === 'error') {
        callbacks.onError?.(
          typeof parsed.detail === 'string' ? parsed.detail : 'AI stream error'
        );
      }
    };

    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop() ?? '';
        for (const frame of frames) {
          if (frame.trim()) handleFrame(frame);
        }
      }
      if (buffer.trim()) handleFrame(buffer);
    } finally {
      reader.releaseLock();
    }
  },

  async voteStop(eventId: string, planId: string, stopId: string, candidateId: string, comment?: string) {
    return apiRequest<{
      stop_id: string;
      selected_candidate_id: string | null;
      quorum_reached: boolean;
      stop_status: string;
      next_unlocked_stop_id: string | null;
      candidates: { candidate_id: string; place_name: string; votes_count: number; voters: string[] }[];
    }>(
      `/events/${eventId}/plans/${planId}/stops/${stopId}/vote`,
      {
        method: 'POST',
        body: JSON.stringify({ candidate_id: candidateId, ...(comment ? { comment } : {}) }),
      }
    );
  },

  async lockStop(eventId: string, planId: string, stopId: string, candidateId?: string) {
    return apiRequest<{
      stop_id: string;
      selected_candidate_id: string | null;
      quorum_reached: boolean;
      stop_status: string;
      next_unlocked_stop_id: string | null;
      candidates: { candidate_id: string; place_name: string; votes_count: number; voters: string[] }[];
    }>(`/events/${eventId}/plans/${planId}/stops/${stopId}/lock`, {
      method: 'POST',
      body: JSON.stringify(candidateId ? { candidate_id: candidateId } : {}),
    });
  },

  async reopenStop(eventId: string, planId: string, stopId: string) {
    return apiRequest<{
      stop_id: string;
      selected_candidate_id: string | null;
      quorum_reached: boolean;
      stop_status: string;
      next_unlocked_stop_id: string | null;
      candidates: { candidate_id: string; place_name: string; votes_count: number; voters: string[] }[];
    }>(`/events/${eventId}/plans/${planId}/stops/${stopId}/reopen`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
  },

  async deleteStop(eventId: string, planId: string, stopId: string) {
    return apiRequest<{
      status: string;
      plan_id: string;
      removed_stop_id: string;
      removed_place_name: string;
      day_number: number;
      remaining_day_stops_count: number;
    }>(`/events/${eventId}/plans/${planId}/stops/${stopId}`, {
      method: 'DELETE',
    });
  },

  async autoLockAllStops(eventId: string, planId: string) {
    return apiRequest<{ plan_id: string; locked_stops_count: number; locked_stop_ids: string[] }>(
      `/events/${eventId}/plans/${planId}/stops/auto-lock`,
      { method: 'POST', body: JSON.stringify({}) }
    );
  },

  async suggestMacroOption(
    eventId: string,
    planId: string,
    payload: { feedback: string; preferred_theme?: string }
  ) {
    return apiRequest<{
      event_id: string;
      plan_id: string;
      target_type: string;
      status: string;
      message: string;
      created_at: string;
    }>(`/events/${eventId}/plans/${planId}/macro-options/suggest`, {
      method: 'POST',
      body: JSON.stringify({ ...payload, vote: 'UP' }),
    });
  },

  async suggestDayTheme(
    eventId: string,
    planId: string,
    payload: { day_number: number; suggested_theme: string; note?: string }
  ) {
    return apiRequest<{
      event_id: string;
      plan_id: string;
      target_type: string;
      status: string;
      message: string;
      created_at: string;
    }>(`/events/${eventId}/plans/${planId}/day-themes/suggest`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async fetchMoreBackups(
    eventId: string,
    planId: string,
    stopId: string,
    payload: { clarification_notes?: string; dietary_filter?: string; exclude_place_ref_ids?: string[] }
  ) {
    return apiRequest<{
      stop_id: string;
      backup_options: {
        option_index: number;
        place_name: string;
        place_ref_id: string;
        category: string;
        estimated_cost: number;
        distance_km: number;
        address?: string | null;
        lat?: number | null;
        lng?: number | null;
      }[];
      needs_clarification: boolean;
      clarification_question?: string | null;
    }>(`/events/${eventId}/plans/${planId}/stops/${stopId}/backup-options/fetch-more`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async getPlanStageHistory(eventId: string, planId: string) {
    return apiRequest<{
      plan_id: string;
      event_id: string;
      version_number: number;
      current_status: string;
      version_chain: {
        id: string;
        version_number: number;
        parent_plan_id?: string | null;
        status: string;
        is_active: boolean;
        total_budget?: number | string | null;
        change_summary?: string | null;
        locked_at?: string | null;
        created_at: string;
      }[];
      initial_stops: {
        id?: string;
        plan_id?: string;
        day_number?: number | null;
        place_name: string;
        start_time?: string | null;
        end_time?: string | null;
        stop_status: string;
        up_votes?: number;
        selected_candidate_id?: string | null;
        candidate_options?: {
          candidate_id: string;
          place_name: string;
          address?: string | null;
          estimated_cost?: number;
          votes?: string[];
        }[] | null;
      }[];
      finalized_stops: {
        id?: string;
        plan_id?: string;
        day_number?: number | null;
        place_name: string;
        start_time?: string | null;
        end_time?: string | null;
        stop_status: string;
        up_votes?: number;
        selected_candidate_id?: string | null;
        candidate_options?: {
          candidate_id: string;
          place_name: string;
          address?: string | null;
          estimated_cost?: number;
          votes?: string[];
        }[] | null;
      }[];
      ongoing_stops: {
        id?: string;
        plan_id?: string;
        day_number?: number | null;
        place_name: string;
        start_time?: string | null;
        end_time?: string | null;
        stop_status: string;
        up_votes?: number;
        selected_candidate_id?: string | null;
        candidate_options?: {
          candidate_id: string;
          place_name: string;
          address?: string | null;
          estimated_cost?: number;
          votes?: string[];
        }[] | null;
      }[];
      rejected_or_skipped_stops: {
        id?: string;
        plan_id?: string;
        day_number?: number | null;
        place_name: string;
        change_reason?: string | null;
        stop_status: string;
      }[];
    }>(`/events/${eventId}/plans/${planId}/history`);
  },

  async lockMacroPlan(eventId: string, planId: string, payload: Record<string, unknown> = {}) {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/plans/${planId}/macro-lock`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async curateNextStop(
    eventId: string,
    planId: string,
    payload: { target_day?: number; note?: string } = {}
  ) {
    return apiRequest<{
      event_id: string;
      plan_id: string;
      status: string;
      message: string;
      created_at: string;
    }>(`/events/${eventId}/plans/${planId}/curate-next-stop`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async finalLockPlan(eventId: string, planId: string, payload: Record<string, unknown> = {}) {
    return apiRequest<PlanResponse>(`/events/${eventId}/plans/${planId}/final-lock`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async swapStop(eventId: string, planId: string, stopId: string, payload: Record<string, unknown>) {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/plans/${planId}/stops/${stopId}/swap`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async adaptStop(eventId: string, planId: string, stopId: string, payload: Record<string, unknown>) {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/plans/${planId}/stops/${stopId}/adapt`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async suggestStopCandidate(
    eventId: string,
    planId: string,
    stopId: string,
    payload: {
      place_name: string;
      place_ref_id?: string;
      category?: string;
      address?: string;
      reason?: string;
    }
  ) {
    return apiRequest<{
      event_id: string;
      plan_id: string;
      target_type: string;
      status: string;
      message: string;
      added_candidate_id?: string | null;
      created_at: string;
    }>(`/events/${eventId}/plans/${planId}/stops/${stopId}/candidates/suggest`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async inviteFriendToEvent(
    eventId: string,
    payload: { friend_id?: string; email?: string; name?: string }
  ) {
    return apiRequest<{
      status: 'added' | 'pending_approval';
      event_id: string;
      request_id?: string;
      user_id?: string;
      user_name?: string;
      message: string;
    }>(`/events/${eventId}/invite-friend`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  // --- Checklist ---
  async listChecklist(eventId: string): Promise<BackendChecklistItemDto[]> {
    return apiRequest<BackendChecklistItemDto[]>(`/events/${eventId}/checklist`);
  },

  async addChecklistItem(eventId: string, text: string, category = 'Chung'): Promise<BackendChecklistItemDto> {
    return apiRequest<BackendChecklistItemDto>(`/events/${eventId}/checklist`, {
      method: 'POST',
      body: JSON.stringify({ title: text, category }),
    });
  },

  async updateChecklistItem(
    eventId: string,
    itemId: string,
    payload: { title?: string; is_checked?: boolean; category?: string }
  ): Promise<BackendChecklistItemDto> {
    return apiRequest<BackendChecklistItemDto>(`/events/${eventId}/checklist/${itemId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  async deleteChecklistItem(eventId: string, itemId: string): Promise<void> {
    await apiRequest(`/events/${eventId}/checklist/${itemId}`, { method: 'DELETE' });
  },

  // --- Memories ---
  async listMemories(): Promise<BackendMemoryDto[]> {
    return apiRequest<BackendMemoryDto[]>('/memories');
  },

  async listEventMemories(eventId: string): Promise<BackendMemoryDto[]> {
    return apiRequest<BackendMemoryDto[]>(`/events/${eventId}/memories`);
  },

  async createMemoryPost(
    eventId: string,
    payload: { title: string; content: string; image_url?: string; location_tag?: string; rating?: number }
  ): Promise<BackendMemoryDto> {
    return apiRequest<BackendMemoryDto>(`/events/${eventId}/memories`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async toggleMemoryLike(memoryId: string): Promise<BackendMemoryDto> {
    return apiRequest<BackendMemoryDto>(`/memories/${memoryId}/like`, { method: 'POST' });
  },

  async addMemoryComment(memoryId: string, content: string): Promise<BackendMemoryDto> {
    return apiRequest<BackendMemoryDto>(`/memories/${memoryId}/comments`, {
      method: 'POST',
      body: JSON.stringify({ content }),
    });
  },

  // --- Friends ---
  async searchFriends(q: string): Promise<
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
  > {
    return apiRequest(`/friends/search?q=${encodeURIComponent(q)}`);
  },

  async listFriends(): Promise<BackendFriendDto[]> {
    return apiRequest<BackendFriendDto[]>('/friends');
  },

  async addFriend(nameOrEmail: string): Promise<BackendFriendDto> {
    return apiRequest<BackendFriendDto>('/friends/requests', {
      method: 'POST',
      body: JSON.stringify({ target: nameOrEmail }),
    });
  },

  async acceptFriend(friendId: string): Promise<BackendFriendDto> {
    return apiRequest<BackendFriendDto>(`/friends/requests/${friendId}/accept`, {
      method: 'POST',
    });
  },

  async rejectFriend(friendId: string): Promise<BackendFriendDto> {
    return apiRequest<BackendFriendDto>(`/friends/requests/${friendId}/reject`, {
      method: 'POST',
    });
  },

  async removeFriend(friendId: string): Promise<void> {
    await apiRequest(`/friends/${friendId}`, { method: 'DELETE' });
  },

  // --- Export ---
  async fetchExportCalendar(eventId: string, planId?: string): Promise<string> {
    const token = getAuthToken();
    const params = new URLSearchParams();
    if (planId) params.set('plan_id', planId);
    const qs = params.toString() ? `?${params.toString()}` : '';
    const res = await fetch(`${API_BASE}/events/${eventId}/export/calendar${qs}`, {
      credentials: 'include',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) throw new ApiError(res.status, `Export calendar failed (${res.status})`);
    return res.text();
  },

  async fetchExportPdf(
    eventId: string,
    options: { planId?: string; requireStops?: boolean } = {}
  ): Promise<Blob> {
    const token = getAuthToken();
    const params = new URLSearchParams();
    if (options.planId) params.set('plan_id', options.planId);
    if (options.requireStops) params.set('require_stops', 'true');
    const qs = params.toString() ? `?${params.toString()}` : '';
    const res = await fetch(`${API_BASE}/events/${eventId}/export/pdf${qs}`, {
      credentials: 'include',
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) throw new ApiError(res.status, `Export PDF failed (${res.status})`);
    return res.blob();
  },

  async fetchExportPdfFromSnapshot(
    eventId: string,
    payload: {
      title?: string;
      description?: string;
      destination?: string;
      scope?: string;
      start_date?: string;
      end_date?: string;
      duration?: string;
      version_label?: string;
      status_label?: string;
      target_budget?: string;
      member_names?: string[];
      day_themes?: { day: number; theme: string }[];
      stops: {
        day_number: number;
        order_index: number;
        time_range?: string;
        place_name: string;
        address?: string;
        category?: string;
        cost_text?: string;
        transit_mode?: string;
        transit_distance_km?: number;
        transit_duration_minutes?: number;
        lat?: number;
        lng?: number;
        note?: string;
        change_reason?: string;
        status?: string;
        dishes?: string[];
      }[];
    }
  ): Promise<Blob> {
    const token = getAuthToken();
    const res = await fetch(`${API_BASE}/events/${eventId}/export/pdf`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new ApiError(res.status, `Export PDF snapshot failed (${res.status})`);
    return res.blob();
  },

  // --- System Admin (Platform / Web Admin — SystemRole.ADMIN) ---
  async getAdminDashboardStats(): Promise<AdminDashboardStatsDto> {
    return apiRequest<AdminDashboardStatsDto>('/admin/dashboard/stats');
  },

  async listAdminUsers(): Promise<AdminUserDto[]> {
    return apiRequest<AdminUserDto[]>('/admin/users');
  },

  async updateAdminUserRole(userId: string, role: SystemRole): Promise<AdminUserDto> {
    return apiRequest<AdminUserDto>(`/admin/users/${userId}/role`, {
      method: 'PATCH',
      body: JSON.stringify({ role }),
    });
  },

  async deleteAdminUser(userId: string): Promise<void> {
    await apiRequest(`/admin/users/${userId}`, { method: 'DELETE' });
  },

  async listAdminEvents(): Promise<AdminEventDto[]> {
    return apiRequest<AdminEventDto[]>('/admin/events');
  },

  async deleteAdminEvent(eventId: string): Promise<void> {
    await apiRequest(`/admin/events/${eventId}`, { method: 'DELETE' });
  },

  async getAdminTokenUsage(): Promise<AdminTokenUsageDto> {
    return apiRequest<AdminTokenUsageDto>('/admin/usage/tokens');
  },
};
