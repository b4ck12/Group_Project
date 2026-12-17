import { create } from 'zustand';
import type { AppTab } from '../components/Navbar';
import {
  createDefaultWorkspaceLayout,
  type WorkspaceLayoutState,
} from '../components/workspaceDockUtils';
import { getAuthToken, setAuthToken } from '../lib/apiClient';

export function parseRouteFromLocation(): { tab: AppTab; roomId?: string } {
  const path = window.location.pathname.replace(/\/+$/, '') || '/';
  if (path === '/' || path === '/index.html') return { tab: 'landing' };
  if (path === '/trips') return { tab: 'trips' };
  if (path === '/memories') return { tab: 'memories' };
  if (path === '/checklist') return { tab: 'checklist' };
  if (path === '/friends') return { tab: 'friends' };
  if (path === '/admin') return { tab: 'admin' };
  if (path === '/profile') return { tab: 'profile' };
  if (path === '/settings') return { tab: 'settings' };
  const roomMatch = path.match(/^\/rooms\/([^/]+)$/);
  if (roomMatch) {
    return { tab: 'room', roomId: decodeURIComponent(roomMatch[1]) };
  }
  return { tab: 'landing' };
}

export function buildPathForTab(tab: AppTab, activeTripId?: string): string {
  switch (tab) {
    case 'landing':
      return '/';
    case 'room':
      return activeTripId ? `/rooms/${encodeURIComponent(activeTripId)}` : '/rooms/new';
    default:
      return `/${tab}`;
  }
}

interface AppStoreState {
  currentTab: AppTab;
  activeTripId: string;
  mobileRoomPane: 'chat' | 'timeline' | 'map';
  workspaceLayout: WorkspaceLayoutState;
  isLoggedIn: boolean;
  userEmail: string;

  setCurrentTab: (tab: AppTab, pushHistory?: boolean) => void;
  setActiveTripId: (tripId: string) => void;
  setMobileRoomPane: (pane: 'chat' | 'timeline' | 'map') => void;
  setWorkspaceLayout: (
    updater: WorkspaceLayoutState | ((prev: WorkspaceLayoutState) => WorkspaceLayoutState)
  ) => void;
  setAuthSession: (loggedIn: boolean, email?: string) => void;
  logoutSession: () => void;
  syncFromLocation: () => void;
}

const initialRoute = parseRouteFromLocation();

export const useAppStore = create<AppStoreState>((set, get) => ({
  currentTab: initialRoute.tab,
  activeTripId: initialRoute.roomId || '',
  mobileRoomPane: 'timeline',
  workspaceLayout: createDefaultWorkspaceLayout(),
  isLoggedIn: Boolean(getAuthToken()),
  userEmail: '',

  setCurrentTab: (tab, pushHistory = true) => {
    const activeTripId = get().activeTripId;
    set({ currentTab: tab });
    if (pushHistory && typeof window !== 'undefined') {
      const nextPath = buildPathForTab(tab, activeTripId);
      if (window.location.pathname !== nextPath) {
        window.history.pushState({ tab, activeTripId }, '', nextPath);
      }
    }
  },

  setActiveTripId: (tripId) => {
    set({ activeTripId: tripId });
    if (get().currentTab === 'room' && typeof window !== 'undefined' && tripId) {
      const nextPath = buildPathForTab('room', tripId);
      if (window.location.pathname !== nextPath) {
        window.history.replaceState({ tab: 'room', activeTripId: tripId }, '', nextPath);
      }
    }
  },

  setMobileRoomPane: (pane) => set({ mobileRoomPane: pane }),

  setWorkspaceLayout: (updater) =>
    set((state) => ({
      workspaceLayout: typeof updater === 'function' ? updater(state.workspaceLayout) : updater,
    })),

  setAuthSession: (loggedIn, email) =>
    set((state) => ({
      isLoggedIn: loggedIn,
      userEmail: email !== undefined ? email : state.userEmail,
    })),

  logoutSession: () => {
    setAuthToken(null);
    set({ isLoggedIn: false, userEmail: '', currentTab: 'landing' });
    if (typeof window !== 'undefined' && window.location.pathname !== '/') {
      window.history.pushState({ tab: 'landing' }, '', '/');
    }
  },

  syncFromLocation: () => {
    const parsed = parseRouteFromLocation();
    set((state) => ({
      currentTab: parsed.tab,
      activeTripId: parsed.roomId || state.activeTripId,
    }));
  },
}));
