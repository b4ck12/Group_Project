import { getAuthToken } from './apiClient';

export type WsConnectionStatus = 'disconnected' | 'connecting' | 'connected';

export interface RoomWsEvent {
  type: 'chat:message' | 'plan:updated' | 'vote:updated' | 'presence' | 'ack' | 'agent:trace' | string;
  room_id?: string;
  user_id?: string;
  action?: 'joined' | 'left';
  online_users?: string[];
  client_msg_id?: string;
  payload?: Record<string, unknown>;
}

type EventHandler = (event: RoomWsEvent) => void;
type StatusHandler = (status: WsConnectionStatus) => void;

const MAX_RETRIES = 6;

export class RoomWebSocketClient {
  private ws: WebSocket | null = null;
  private roomId: string | null = null;
  private reconnectTimer: number | null = null;
  private manuallyClosed = false;
  private retryCount = 0;
  private status: WsConnectionStatus = 'disconnected';
  private listeners = new Set<EventHandler>();
  private statusListeners = new Set<StatusHandler>();

  private setStatus(next: WsConnectionStatus) {
    if (this.status === next) return;
    this.status = next;
    this.statusListeners.forEach((cb) => cb(next));
  }

  getStatus(): WsConnectionStatus {
    return this.status;
  }

  connect(roomId: string) {
    if (!roomId || roomId === 'empty-room') return;
    if (this.roomId === roomId && this.ws && this.ws.readyState <= WebSocket.OPEN) {
      return;
    }

    this.disconnect();
    this.roomId = roomId;
    this.manuallyClosed = false;
    this.retryCount = 0;
    this.openSocket(roomId);
  }

  private openSocket(roomId: string) {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsBase =
      import.meta.env.VITE_WS_BASE_URL || `${protocol}//${window.location.host}/api/v1/ws`;
    const token = getAuthToken();
    const qs = token ? `?token=${encodeURIComponent(token)}` : '';
    const url = `${wsBase.replace(/\/+$/, '')}/rooms/${encodeURIComponent(roomId)}${qs}`;

    this.setStatus('connecting');
    try {
      const socket = new WebSocket(url);
      this.ws = socket;

      socket.onopen = () => {
        this.retryCount = 0;
        this.setStatus('connected');
      };

      socket.onmessage = (evt) => {
        try {
          const parsed = JSON.parse(evt.data) as RoomWsEvent;
          this.listeners.forEach((cb) => cb(parsed));
        } catch {
          // Ignore malformed frame
        }
      };

      socket.onclose = (evt) => {
        this.setStatus('disconnected');
        // Do not retry on auth rejection (4401) or manual close
        if (this.manuallyClosed || !this.roomId || evt.code === 4401) {
          return;
        }
        if (this.retryCount < MAX_RETRIES) {
          const delayMs = Math.min(2000 * 2 ** this.retryCount, 30000);
          this.retryCount += 1;
          this.reconnectTimer = window.setTimeout(() => {
            if (this.roomId && !this.manuallyClosed) {
              this.openSocket(this.roomId);
            }
          }, delayMs);
        }
      };

      socket.onerror = () => {
        socket.close();
      };
    } catch {
      this.setStatus('disconnected');
    }
  }

  send(event: RoomWsEvent): boolean {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(event));
      return true;
    }
    return false;
  }

  subscribe(handler: EventHandler): () => void {
    this.listeners.add(handler);
    return () => {
      this.listeners.delete(handler);
    };
  }

  subscribeStatus(handler: StatusHandler): () => void {
    this.statusListeners.add(handler);
    handler(this.status);
    return () => {
      this.statusListeners.delete(handler);
    };
  }

  disconnect() {
    this.manuallyClosed = true;
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      this.ws.onclose = null;
      this.ws.close();
      this.ws = null;
    }
    this.roomId = null;
    this.setStatus('disconnected');
  }
}

export const roomWsClient = new RoomWebSocketClient();

class UserWebSocketClient {
  private ws: WebSocket | null = null;
  private listeners = new Set<EventHandler>();
  private reconnectTimer: number | null = null;
  private pingTimer: number | null = null;
  private retryCount = 0;
  private manuallyClosed = false;

  connect() {
    const token = getAuthToken();
    if (!token) return;
    if (
      this.ws &&
      (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }
    this.manuallyClosed = false;
    this.retryCount = 0;
    this.openSocket();
  }

  private openSocket() {
    const token = getAuthToken();
    if (!token || this.manuallyClosed) return;

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsBase =
      import.meta.env.VITE_WS_BASE_URL || `${protocol}//${window.location.host}/api/v1/ws`;
    const url = `${wsBase.replace(/\/+$/, '')}/user?token=${encodeURIComponent(token)}`;
    try {
      const socket = new WebSocket(url);
      this.ws = socket;

      socket.onopen = () => {
        this.retryCount = 0;
        if (this.pingTimer !== null) window.clearInterval(this.pingTimer);
        this.pingTimer = window.setInterval(() => {
          if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify({ type: 'ping' }));
          }
        }, 25000);
      };

      socket.onmessage = (evt) => {
        try {
          const parsed = JSON.parse(evt.data) as RoomWsEvent;
          this.listeners.forEach((fn) => fn(parsed));
        } catch {
          // Ignore malformed frame
        }
      };

      socket.onclose = (evt) => {
        if (this.pingTimer !== null) {
          window.clearInterval(this.pingTimer);
          this.pingTimer = null;
        }
        if (this.manuallyClosed || evt.code === 4401) return;
        if (this.retryCount < MAX_RETRIES) {
          const delayMs = Math.min(1500 * 2 ** this.retryCount, 20000);
          this.retryCount += 1;
          this.reconnectTimer = window.setTimeout(() => {
            if (!this.manuallyClosed) this.openSocket();
          }, delayMs);
        }
      };

      socket.onerror = () => {
        socket.close();
      };
    } catch {
      // Ignore transient connect error
    }
  }

  subscribe(handler: EventHandler): () => void {
    this.listeners.add(handler);
    return () => {
      this.listeners.delete(handler);
    };
  }

  disconnect() {
    this.manuallyClosed = true;
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.pingTimer !== null) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
    if (this.ws) {
      this.ws.onclose = null;
      this.ws.close();
      this.ws = null;
    }
  }
}

export const userWsClient = new UserWebSocketClient();
