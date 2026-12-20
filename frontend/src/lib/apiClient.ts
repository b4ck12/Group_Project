import type { TripEvent } from '../types';
import type {
  ChatMessageCreateRequest,
  EventCreateRequest,
  EventResponse,
  ForgotPasswordRequest,
  GoogleLoginRequest,
  LoginRequest,
  RegisterRequest,
  TokenResponse,
  UserResponse,
  UserUpdateRequest,
} from '../types/index';
import { mapEventDtoToTripEvent } from './mappers';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api/v1';
const TOKEN_KEY = 'tripmate_access_token';

export function getAuthToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string | null): void {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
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

export async function apiRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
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
  const res = await fetch(url, { ...options, headers });

  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, body?.detail || body?.message || `HTTP ${res.status}`);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return res.json() as Promise<T>;
}

export const tripApi = {
  // --- Auth & Profile ---
  async login(payload: LoginRequest): Promise<TokenResponse & { user?: UserResponse }> {
    return apiRequest<TokenResponse & { user?: UserResponse }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async register(payload: RegisterRequest): Promise<TokenResponse & { user?: UserResponse }> {
    return apiRequest<TokenResponse & { user?: UserResponse }>('/auth/register', {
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

  async forgotPassword(payload: ForgotPasswordRequest) {
    return apiRequest<{ message?: string }>('/auth/forgot-password', {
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

  // --- Events & Rooms ---
  async listEvents(): Promise<TripEvent[]> {
    const data = await apiRequest<
      (EventResponse | TripEvent)[] | { items: (EventResponse | TripEvent)[] }
    >('/events');
    const list = Array.isArray(data) ? data : data && Array.isArray(data.items) ? data.items : [];
    return list.map(mapEventDtoToTripEvent);
  },

  async createEvent(payload: EventCreateRequest): Promise<EventResponse> {
    return apiRequest<EventResponse>('/events', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  // --- Chat ---
  async sendChatMessage(eventId: string, payload: ChatMessageCreateRequest) {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/chat`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  // --- Consensus & Plans ---
  async voteStop(eventId: string, planId: string, stopId: string, voteType: 'UPVOTE' | 'VETO' = 'UPVOTE') {
    return apiRequest<Record<string, unknown>>(
      `/events/${eventId}/plans/${planId}/stops/${stopId}/vote`,
      {
        method: 'POST',
        body: JSON.stringify({ vote_type: voteType }),
      }
    );
  },

  async lockMacroPlan(eventId: string, planId: string) {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/plans/${planId}/macro-lock`, {
      method: 'POST',
    });
  },

  async finalLockPlan(eventId: string, planId: string) {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/plans/${planId}/final-lock`, {
      method: 'POST',
    });
  },

  // --- Checklist, Memories, Friends & Join Requests ---
  async addChecklistItem(eventId: string, text: string, category = 'Chung') {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/checklist`, {
      method: 'POST',
      body: JSON.stringify({ title: text, category }),
    });
  },

  async createMemoryPost(eventId: string, payload: Record<string, unknown>) {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/memories`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async addFriend(nameOrEmail: string) {
    return apiRequest<Record<string, unknown>>('/friends/requests', {
      method: 'POST',
      body: JSON.stringify({ target: nameOrEmail }),
    });
  },

  async acceptFriend(friendId: string) {
    return apiRequest<Record<string, unknown>>(`/friends/requests/${friendId}/accept`, {
      method: 'POST',
    });
  },

  async approveJoinRequest(eventId: string, reqId: string) {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/join-requests/${reqId}/approve`, {
      method: 'POST',
    });
  },
};
