import { create } from 'zustand';
import type { AppTab } from '../components/Navbar';
import {
  createDefaultWorkspaceLayout,
  type WorkspaceLayoutState,
} from '../components/workspaceDockUtils';
import { getAuthToken, setAuthToken } from '../lib/apiClient';
import type { SystemRole } from '../types/index';

export interface ParsedRoute {
  tab: AppTab;
  roomId?: string;
  joinCode?: string;
  inviteToken?: string;
  addFriendCode?: string;
  resetToken?: string;
}

export function parseRouteFromLocation(): ParsedRoute {
  const path = window.location.pathname.replace(/\/+$/, '') || '/';
  const params = new URLSearchParams(window.location.search);

  if (path === '/' || path === '/index.html') return { tab: 'landing' };
  if (path === '/trips') return { tab: 'trips' };
  if (path === '/memories') return { tab: 'memories' };
  if (path === '/checklist') return { tab: 'checklist' };
  if (path === '/friends') return { tab: 'friends' };
  if (path === '/admin') return { tab: 'admin' };
  if (path === '/room-admin') return { tab: 'room-admin' };
  if (path === '/profile') return { tab: 'profile' };
  if (path === '/settings') return { tab: 'settings' };
  if (path === '/reset-password') {
    return { tab: 'reset-password', resetToken: params.get('token') || '' };
  }

  const roomMatch = path.match(/^\/(?:rooms|trips|events)\/([^/]+)$/);
  if (roomMatch) {
    const rawId = decodeURIComponent(roomMatch[1]);
    return { tab: 'room', roomId: rawId === 'new' ? '' : rawId };
  }

  const joinMatch = path.match(/^\/join\/([^/]+)$/);
  if (joinMatch) {
    return { tab: 'trips', joinCode: decodeURIComponent(joinMatch[1]) };
  }

  const inviteMatch = path.match(/^\/invite\/([^/]+)$/);
  if (inviteMatch) {
    return { tab: 'trips', inviteToken: decodeURIComponent(inviteMatch[1]) };
  }

  const addFriendMatch = path.match(/^\/add-friend\/([^/]+)$/);
  if (addFriendMatch) {
    return { tab: 'friends', addFriendCode: decodeURIComponent(addFriendMatch[1]) };
  }

  return { tab: 'landing' };
}

export function buildPathForTab(tab: AppTab, activeTripId?: string): string {
  switch (tab) {
    case 'landing':
      return '/';
    case 'room':
      return activeTripId ? `/rooms/${encodeURIComponent(activeTripId)}` : '/rooms/new';
    case 'room-admin':
      return '/room-admin';
    case 'reset-password':
      return '/reset-password';
    default:
      return `/${tab}`;
  }
}

interface AppStoreState {
  currentTab: AppTab;
  activeTripId: string;
  pendingJoinCode: string;
  pendingInviteToken: string;
  pendingAddFriendCode: string;
  resetPasswordToken: string;
  mobileRoomPane: 'chat' | 'timeline' | 'map';
  workspaceLayout: WorkspaceLayoutState;
  isLoggedIn: boolean;
  userId: string;
  userEmail: string;
  systemRole: SystemRole;

  setCurrentTab: (tab: AppTab, pushHistory?: boolean) => void;
  setActiveTripId: (tripId: string) => void;
  clearPendingJoin: () => void;
  setMobileRoomPane: (pane: 'chat' | 'timeline' | 'map') => void;
  setWorkspaceLayout: (
    updater: WorkspaceLayoutState | ((prev: WorkspaceLayoutState) => WorkspaceLayoutState)
  ) => void;
  setAuthSession: (
    loggedIn: boolean,
    email?: string,
    role?: SystemRole,
    userId?: string
  ) => void;
  logoutSession: () => void;
  syncFromLocation: () => void;
}

const initialRoute = parseRouteFromLocation();

export const useAppStore = create<AppStoreState>((set, get) => ({
  currentTab: initialRoute.tab,
  activeTripId: initialRoute.roomId || '',
  pendingJoinCode: initialRoute.joinCode || '',
  pendingInviteToken: initialRoute.inviteToken || '',
  pendingAddFriendCode: initialRoute.addFriendCode || '',
  resetPasswordToken: initialRoute.resetToken || '',
  mobileRoomPane: 'timeline',
  workspaceLayout: createDefaultWorkspaceLayout(),
  isLoggedIn: Boolean(getAuthToken()),
  userId: '',
  userEmail: '',
  systemRole: 'USER',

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

  clearPendingJoin: () => set({ pendingJoinCode: '', pendingInviteToken: '', pendingAddFriendCode: '' }),

  setMobileRoomPane: (pane) => set({ mobileRoomPane: pane }),

  setWorkspaceLayout: (updater) =>
    set((state) => ({
      workspaceLayout: typeof updater === 'function' ? updater(state.workspaceLayout) : updater,
    })),

  setAuthSession: (loggedIn, email, role, userId) =>
    set((state) => ({
      isLoggedIn: loggedIn,
      userEmail: email !== undefined ? email : state.userEmail,
      systemRole: role !== undefined ? role : state.systemRole,
      userId: userId !== undefined ? userId : state.userId,
    })),

  logoutSession: () => {
    setAuthToken(null);
    set({
      isLoggedIn: false,
      userId: '',
      userEmail: '',
      systemRole: 'USER',
      activeTripId: '',
      currentTab: 'landing',
    });
    if (typeof window !== 'undefined' && window.location.pathname !== '/') {
      window.history.pushState({ tab: 'landing' }, '', '/');
    }
  },

  syncFromLocation: () => {
    const parsed = parseRouteFromLocation();
    set((state) => ({
      currentTab: parsed.tab,
      activeTripId: parsed.roomId || state.activeTripId,
      pendingJoinCode: parsed.joinCode || state.pendingJoinCode,
      pendingInviteToken: parsed.inviteToken || state.pendingInviteToken,
      pendingAddFriendCode: parsed.addFriendCode || state.pendingAddFriendCode,
      resetPasswordToken: parsed.resetToken ?? state.resetPasswordToken,
    }));
  },
}));
