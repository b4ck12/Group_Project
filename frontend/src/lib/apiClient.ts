import type { TripEvent } from '../types';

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

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getAuthToken();
  const headers = new Headers(options.headers);
  if (!headers.has('Content-Type') && options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const url = path.startsWith('http') ? path : `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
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
  async listEvents(): Promise<TripEvent[]> {
    const data = await apiRequest<TripEvent[] | { items: TripEvent[] }>('/events');
    if (Array.isArray(data)) return data;
    if (data && Array.isArray(data.items)) return data.items;
    return [];
  },

  async createEvent(payload: {
    title: string;
    destination: string;
    start_date: string;
    end_date: string;
    scope: 'DAY_HANGOUT' | 'VACATION';
  }) {
    return apiRequest<Record<string, unknown>>('/events', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async sendChatMessage(eventId: string, content: string, messageType: 'TEXT' | 'SYSTEM' = 'TEXT') {
    return apiRequest<Record<string, unknown>>(`/events/${eventId}/chat`, {
      method: 'POST',
      body: JSON.stringify({ content, message_type: messageType }),
    });
  },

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

  async updateProfile(payload: Record<string, unknown>) {
    return apiRequest<Record<string, unknown>>('/users/me', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },
};
