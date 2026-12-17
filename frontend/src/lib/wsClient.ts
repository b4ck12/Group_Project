import { getAuthToken } from './apiClient';

export interface RoomWsEvent {
  type: 'chat:message' | 'plan:updated' | 'vote:updated' | 'member:joined' | 'agent:trace' | string;
  payload?: Record<string, unknown>;
}

type EventHandler = (event: RoomWsEvent) => void;

export class RoomWebSocketClient {
  private ws: WebSocket | null = null;
  private roomId: string | null = null;
  private reconnectTimer: number | null = null;
  private manuallyClosed = false;
  private listeners = new Set<EventHandler>();

  connect(roomId: string) {
    if (!roomId || roomId === 'empty-room') return;
    if (this.roomId === roomId && this.ws && this.ws.readyState <= WebSocket.OPEN) {
      return;
    }

    this.disconnect();
    this.roomId = roomId;
    this.manuallyClosed = false;

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsBase = import.meta.env.VITE_WS_BASE_URL || `${protocol}//${window.location.host}/ws`;
    const token = getAuthToken();
    const qs = token ? `?token=${encodeURIComponent(token)}` : '';
    const url = `${wsBase}/rooms/${encodeURIComponent(roomId)}${qs}`;

    try {
      const socket = new WebSocket(url);
      this.ws = socket;

      socket.onmessage = (evt) => {
        try {
          const parsed = JSON.parse(evt.data) as RoomWsEvent;
          this.listeners.forEach((cb) => cb(parsed));
        } catch {
          // Ignore malformed frame
        }
      };

      socket.onclose = () => {
        if (!this.manuallyClosed && this.roomId) {
          this.reconnectTimer = window.setTimeout(() => {
            if (this.roomId && !this.manuallyClosed) {
              this.connect(this.roomId);
            }
          }, 5000);
        }
      };

      socket.onerror = () => {
        socket.close();
      };
    } catch {
      // Backend WS server not running; stay silent
    }
  }

  send(event: RoomWsEvent) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(event));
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
    if (this.ws) {
      this.ws.onclose = null;
      this.ws.close();
      this.ws = null;
    }
    this.roomId = null;
  }
}

export const roomWsClient = new RoomWebSocketClient();
