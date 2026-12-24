import React, { Suspense, lazy, useCallback, useMemo, useRef, useState, useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { MessageSquare, CalendarDays, MapPin } from 'lucide-react';
import { Navbar } from './components/Navbar';
import { LandingPage } from './features/landing/LandingPage';
import { Footer } from './components/Footer';
import { WorkspaceDock } from './components/WorkspaceDock';
import {
  createDefaultWorkspaceLayout,
  type PaneId,
  type PaneHeaderContext,
} from './components/workspaceDockUtils';
import { AuthModal } from './features/auth/AuthModal';
import { FoodModal } from './features/plan/FoodModal';
import { PlanHistoryModal } from './features/plan/PlanHistoryModal';
import { AlternativeOptionsModal } from './features/plan/AlternativeOptionsModal';
import { InviteModal } from './features/friends/InviteModal';
import { useAppStore } from './store/useAppStore';
import { ApiError, getAuthToken, tripApi } from './lib/apiClient';
import {
  mapChatDtoToMessage,
  mapEventRoleToMemberRole,
  mapStopDtoToStop,
  mapUserDtoToProfile,
} from './lib/mappers';
import { roomWsClient, userWsClient, type WsConnectionStatus } from './lib/wsClient';
import { useTranslation } from './i18n/context.ts';
import { exportItineraryIcs, exportItineraryPdf } from './features/plan/exportHelpers';

const ChatPanel = lazy(() =>
  import('./features/chat/ChatPanel').then((m) => ({ default: m.ChatPanel }))
);
const TimelinePanel = lazy(() =>
  import('./features/plan/TimelinePanel').then((m) => ({ default: m.TimelinePanel }))
);
const MapPanel = lazy(() =>
  import('./features/plan/MapPanel').then((m) => ({ default: m.MapPanel }))
);
const ChecklistView = lazy(() =>
  import('./features/checklist/ChecklistView').then((m) => ({ default: m.ChecklistView }))
);
const FriendsView = lazy(() =>
  import('./features/friends/FriendsView').then((m) => ({ default: m.FriendsView }))
);
const AdminView = lazy(() =>
  import('./features/admin/AdminView').then((m) => ({ default: m.AdminView }))
);
const SystemAdminView = lazy(() =>
  import('./features/admin/SystemAdminView').then((m) => ({ default: m.SystemAdminView }))
);
const ResetPasswordView = lazy(() =>
  import('./features/auth/ResetPasswordView').then((m) => ({ default: m.ResetPasswordView }))
);
const TripsView = lazy(() =>
  import('./features/event/TripsView').then((m) => ({ default: m.TripsView }))
);
const CreateRoomLobby = lazy(() =>
  import('./features/event/CreateRoomLobby').then((m) => ({ default: m.CreateRoomLobby }))
);
const MemoriesView = lazy(() =>
  import('./features/memories/MemoriesView').then((m) => ({ default: m.MemoriesView }))
);
const ProfileSettingsView = lazy(() =>
  import('./features/auth/ProfileSettingsView').then((m) => ({ default: m.ProfileSettingsView }))
);
import {
  INITIAL_REVEALED_STOPS,
  ALL_DAY_1_STOPS,
  ALL_DAY_2_STOPS,
  ALL_DAY_3_STOPS,
  PROPOSALS,
  INITIAL_CHAT_MESSAGES,
  INITIAL_VERSION_HISTORY,
  INITIAL_CHECKLIST,
  INITIAL_TRIP_EVENTS,
  CURATED_DESTINATIONS,
  DEFAULT_USER_PROFILE,
  DEFAULT_APP_SETTINGS,
  SAMPLE_FLIGHT_OPTIONS,
  SAMPLE_HOTEL_OPTIONS,
  DEFAULT_HOIAN_HOTEL,
  INITIAL_FRIENDS,
  getDestinationSamplePreset,
} from './data/mockData';
import {
  Stop,
  ChatMessage,
  ProposalOption,
  MacroDayThemeOption,
  BackupOption,
  PlanVersionSnapshot,
  PlanningLaunchPayload,
  TripScope,
  FlightSelection,
  HotelSelection,
  UserProfile,
  AppSettings,
  Destination,
  MemberRole,
  InvitePolicy,
  FriendContact,
  TripEvent,
  ChecklistItem,
  TripMemoryPost,
  TripSatisfactionVote,
} from './types';
import type { BudgetTier, PlanResponse, PlanStopResponse } from './types/index';

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function selectActivePlan(plans: PlanResponse[]): PlanResponse | undefined {
  if (!plans.length) return undefined;
  const activePlans = plans.filter((p) => p.is_active);
  return activePlans[activePlans.length - 1] ?? plans[plans.length - 1];
}

function partitionStopsByDay(stops: PlanStopResponse[]): {
  day1: Stop[];
  day2: Stop[];
  day3: Stop[];
} {
  const day1: Stop[] = [];
  const day2: Stop[] = [];
  const day3: Stop[] = [];
  for (const dto of stops) {
    const mapped = mapStopDtoToStop(dto);
    if (dto.day_number === 2) {
      day2.push(mapped);
    } else if (dto.day_number >= 3) {
      day3.push(mapped);
    } else {
      day1.push(mapped);
    }
  }
  return { day1, day2, day3 };
}

function buildMacroProposalFromRoadmap(
  plan: PlanResponse,
  destination: string,
  budgetLabel: string
): ProposalOption | null {
  const roadmap = Array.isArray(plan.macro_roadmap) ? plan.macro_roadmap : [];
  if (roadmap.length === 0) return null;
  const highlights = roadmap.map((item) => {
    const raw = item as unknown as Record<string, unknown>;
    const dayNum = typeof raw.day === 'number' ? raw.day : typeof raw.day_number === 'number' ? raw.day_number : 1;
    const themeText = String(raw.theme || raw.title || '').trim();
    const descText = typeof raw.description === 'string' && raw.description.trim() ? ` — ${raw.description.trim()}` : '';
    return `Ngày ${dayNum}: ${themeText}${descText}`;
  });
  const totalBudget = plan.total_budget ? `${Number(plan.total_budget).toLocaleString('vi-VN')}đ` : budgetLabel;
  return {
    key: 'A',
    title: plan.title || `${destination} · Lộ trình đề xuất bởi @TripMate AI`,
    tag: 'TripMate AI · Macro Plan',
    estCost: totalBudget || '~4.5 triệu / người',
    vibe: `${roadmap.length} ngày · Đã kiểm duyệt ngân sách & nhịp độ`,
    stopsCount: Math.max(roadmap.length * 3, 3),
    highlights,
    votes: [],
    dislikes: [],
  };
}

function formatIsoDate(d: Date): string {
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd}`;
}

function resolveGeneratePlanDates(
  startDate?: string,
  endDate?: string,
  durationText?: string
): { start_date: string; end_date: string } {
  const cleanStart = (startDate || '').trim().slice(0, 10);
  const cleanEnd = (endDate || '').trim().slice(0, 10);
  if (ISO_DATE_RE.test(cleanStart) && ISO_DATE_RE.test(cleanEnd) && cleanEnd >= cleanStart) {
    return { start_date: cleanStart, end_date: cleanEnd };
  }

  const daysMatch = (durationText || '').match(/(\d+)\s*(?:ngày|ngay|n|days?)/i);
  const totalDays = Math.max(1, Math.min(14, daysMatch ? Number(daysMatch[1]) : 3));

  const base = ISO_DATE_RE.test(cleanStart)
    ? new Date(`${cleanStart}T00:00:00`)
    : (() => {
        const tomorrow = new Date();
        tomorrow.setDate(tomorrow.getDate() + 1);
        return tomorrow;
      })();
  const finish = new Date(base);
  finish.setDate(finish.getDate() + (totalDays - 1));
  return {
    start_date: formatIsoDate(base),
    end_date: formatIsoDate(finish),
  };
}

function inferBudgetTier(budgetText?: string): BudgetTier {
  const lower = (budgetText || '').toLowerCase();
  if (lower.includes('tiết kiệm') || lower.includes('budget') || lower.includes('rẻ')) {
    return 'BUDGET';
  }
  if (lower.includes('cao cấp') || lower.includes('luxury') || lower.includes('sang')) {
    return 'LUXURY';
  }
  const numMatch = lower.match(/(\d+(?:[.,]\d+)?)\s*(?:tr|triệu)/i);
  if (numMatch) {
    const millions = Number(numMatch[1].replace(',', '.'));
    if (!Number.isNaN(millions)) {
      if (millions < 2.5) return 'BUDGET';
      if (millions >= 8) return 'LUXURY';
    }
  }
  return 'MODERATE';
}

export function App() {
  const { t } = useTranslation();
  const {
    currentTab,
    setCurrentTab,
    activeTripId,
    setActiveTripId,
    pendingJoinCode,
    pendingInviteToken,
    resetPasswordToken,
    clearPendingJoin,
    mobileRoomPane,
    setMobileRoomPane,
    workspaceLayout,
    setWorkspaceLayout,
    isLoggedIn,
    userId,
    userEmail,
    systemRole,
    setAuthSession,
    logoutSession,
    syncFromLocation,
  } = useAppStore();

  const setUserEmail = (email: string) => setAuthSession(useAppStore.getState().isLoggedIn, email);
  const [wsStatus, setWsStatus] = useState<WsConnectionStatus>('disconnected');
  const [onlineUserIds, setOnlineUserIds] = useState<string[]>([]);
  const [typingUsers, setTypingUsers] = useState<string[]>([]);
  const typingTimersRef = useRef<Record<string, number>>({});
  const lastTypingSentRef = useRef<number>(0);
  const prepSyncTimerRef = useRef<number | null>(null);
  const joinInFlightRef = useRef<string | null>(null);
  const [activePlanId, setActivePlanId] = useState<string>('');
  const [apiNotice, setApiNotice] = useState<{ type: 'error' | 'info'; text: string } | null>(null);
  const showNotice = useCallback((text: string, type: 'error' | 'info' = 'info') => {
    setApiNotice({ type, text });
    window.setTimeout(() => setApiNotice((cur) => (cur?.text === text ? null : cur)), 4000);
  }, []);

  const [activeScope, setActiveScope] = useState<TripScope>('VACATION');
  const [trips, setTrips] = useState<TripEvent[]>(INITIAL_TRIP_EVENTS);
  const [, setHasSelectedRoom] = useState<boolean>(false);
  const [isCreatingNewRoom, setIsCreatingNewRoom] = useState<boolean>(false);
  const [blogTripFilter, setBlogTripFilter] = useState<string>('ALL');
  const [tripTitle, setTripTitle] = useState('Chuyến đi mới');
  const [checklistItems, setChecklistItems] = useState<ChecklistItem[]>(INITIAL_CHECKLIST);

  // Modals
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<'login' | 'signup'>('login');
  const [pendingRoomLaunch, setPendingRoomLaunch] = useState<PlanningLaunchPayload | 'open_trips' | null>(null);
  const [selectedFoodStop, setSelectedFoodStop] = useState<Stop | null>(null);
  const [isHistoryModalOpen, setIsHistoryModalOpen] = useState(false);
  const [isInviteModalOpen, setIsInviteModalOpen] = useState(false);
  const [inviteModalInitialTab, setInviteModalInitialTab] = useState<'room' | 'requests' | 'friends'>('room');
  const [backupModalStop, setBackupModalStop] = useState<Stop | null>(null);

  // Room Planning State
  const [planStage, setPlanStage] = useState<'empty' | 'proposals' | 'detailed' | 'finalized'>(
    Object.values(PROPOSALS).length > 0 ? 'proposals' : 'empty'
  );
  const [proposals, setProposals] = useState<ProposalOption[]>(Object.values(PROPOSALS));
  const [selectedProposalKey, setSelectedProposalKey] = useState<string>('A');
  const [activeDayTab, setActiveDayTab] = useState<'overview' | 'day1' | 'day2' | 'day3'>('overview');

  const [day1Stops, setDay1Stops] = useState<Stop[]>(INITIAL_REVEALED_STOPS);
  const [day2Stops, setDay2Stops] = useState<Stop[]>(ALL_DAY_2_STOPS.slice(0, 1));
  const [day3Stops, setDay3Stops] = useState<Stop[]>(ALL_DAY_3_STOPS.slice(0, 1));
  const [activeStopId, setActiveStopId] = useState<string>('stop-1');

  const [planVersionLabel, setPlanVersionLabel] = useState<string>('Bản 1 · Đang bình chọn');
  const [isFinalLocked, setIsFinalLocked] = useState<boolean>(false);
  const [weatherAlert, setWeatherAlert] = useState<string | null>(null);
  const [versionHistory, setVersionHistory] = useState<PlanVersionSnapshot[]>(INITIAL_VERSION_HISTORY);

  // Chat & Scenario state
  const [messages, setMessages] = useState<ChatMessage[]>(INITIAL_CHAT_MESSAGES);
  const [inputMsg, setInputMsg] = useState('');
  const [isConciergeTyping, setIsConciergeTyping] = useState(false);
  const [agentLiveStatus, setAgentLiveStatus] = useState('Đang đọc nhu cầu nhóm & kiểm tra phương án...');

  // Profile & Workspace Settings state
  const [userProfile, setUserProfile] = useState<UserProfile>(DEFAULT_USER_PROFILE);
  const [appSettings, setAppSettings] = useState<AppSettings>(DEFAULT_APP_SETTINGS);
  const [friends, setFriends] = useState<FriendContact[]>(INITIAL_FRIENDS);

  const consumeAgentTokens = (_used: number) => {};

  // Flight, Hotel & "Not sure where to go" state
  const [flightInfo, setFlightInfo] = useState<FlightSelection>({
    fromCity: 'Hà Nội (HAN)',
    toAirport: 'Đà Nẵng (DAD)',
    departDate: '2026-12-12',
    returnDate: '2026-12-14',
    departFlight: 'VN163 · 06:30 - 07:50',
    returnFlight: 'VN174 · 16:15 - 17:40',
    estPrice: '1.850.000đ khứ hồi / ng',
  });
  const [hotelInfo, setHotelInfo] = useState<HotelSelection>(DEFAULT_HOIAN_HOTEL);
  const [suggestedDestinations, setSuggestedDestinations] = useState<Destination[]>([]);
  const [prepState, setPrepState] = useState({
    dest: '',
    days: '',
    availableWindow: '',
    budget: '',
    theme: '',
  });
  const [readyMembers, setReadyMembers] = useState<Record<string, boolean>>({});

  const handleToggleReadyMember = async (_memberKey?: string) => {
    if (activeRole === 'guest') return;
    const selfKey = userId || currentUser;
    const nextReady = !readyMembers[selfKey];

    if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-') && activeTripId !== 'empty-room') {
      try {
        const updatedState = await tripApi.toggleMyReady(activeTripId, nextReady);
        setReadyMembers(updatedState.ready_members || { ...readyMembers, [selfKey]: nextReady });
        return;
      } catch (err) {
        showNotice(
          err instanceof ApiError ? err.message : 'Không thể cập nhật trạng thái sẵn sàng.',
          'error'
        );
        return;
      }
    }

    setReadyMembers((prev) => ({ ...prev, [selfKey]: nextReady }));
  };

  const currentUser = userProfile.shortName || userProfile.fullName || 'Thành viên';

  const EMPTY_TRIP_FALLBACK: TripEvent = {
    id: 'empty-room',
    title: tripTitle || 'Chuyến đi mới',
    destination: '',
    startDate: '',
    endDate: '',
    duration: '',
    scope: activeScope,
    coverImage: '/assets/img/trip-default-cover.jpg',
    status: 'PLANNING',
    invitePolicy: 'APPROVAL_REQUIRED',
    allowGuestPreview: true,
    members: isLoggedIn
      ? [{ id: userId || 'm-self', name: currentUser, role: 'host', note: 'Trưởng nhóm', joinedAt: 'Vừa xong' }]
      : [],
    joinRequests: [],
    planStage: 'empty',
    selectedProposalKey: 'A',
    planVersionLabel: 'Bản 1',
    isFinalLocked: false,
    day1Stops: [],
    day2Stops: [],
    day3Stops: [],
    messages: [],
    checklist: [],
    memories: [],
    ratings: [],
  };

  // Sync browser Back/Forward navigation with Zustand URL route store
  useEffect(() => {
    const onPopState = () => syncFromLocation();
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, [syncFromLocation]);

  // Hydrate authenticated user profile, systemRole & persisted app_settings on boot (F5 reload)
  useEffect(() => {
    if (!isLoggedIn || !getAuthToken()) return;
    let cancelled = false;
    tripApi
      .getMe()
      .then((me) => {
        if (cancelled) return;
        setAuthSession(true, me.email, me.role, me.id);
        setUserProfile((prev) => mapUserDtoToProfile(me, prev));
        if (me.app_settings && typeof me.app_settings === 'object') {
          setAppSettings((prev) => ({ ...prev, ...(me.app_settings as Partial<AppSettings>) }));
        }
      })
      .catch((err) => {
        if (!cancelled && err instanceof ApiError && err.status === 401) {
          logoutSession();
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isLoggedIn, setAuthSession, logoutSession]);

  // Auth route guard: protect private routes when unauthenticated
  useEffect(() => {
    const publicTabs = new Set(['landing', 'reset-password']);
    if (!isLoggedIn && !publicTabs.has(currentTab)) {
      setAuthModalMode('login');
      setIsAuthModalOpen(true);
    }
  }, [isLoggedIn, currentTab]);

  // Hydrate trips from real backend API via TanStack Query (updated instantly via User WebSocket)
  const { data: remoteEvents, refetch: refetchEvents } = useQuery({
    queryKey: ['events', isLoggedIn, userId],
    queryFn: () => tripApi.listEvents(),
    enabled: isLoggedIn,
    refetchOnWindowFocus: true,
  });

  // Track user's own pending/rejected join requests (updated instantly via User WebSocket)
  const { data: remoteMyJoinRequests, refetch: refetchMyJoinRequests } = useQuery({
    queryKey: ['myJoinRequests', isLoggedIn, userId],
    queryFn: () => tripApi.listMyJoinRequests(),
    enabled: isLoggedIn,
    refetchOnWindowFocus: true,
  });

  useEffect(() => {
    if (!isLoggedIn || !remoteEvents) return;
    setTrips((prev) => {
      if (remoteEvents.length === 0) return prev;
      const byId = new Map(prev.map((t) => [t.id, t]));
      const mergedRemote = remoteEvents.map((ev) => {
        const existing = byId.get(ev.id);
        const fallbackMembers =
          ev.members.length > 0
            ? ev.members
            : [
                {
                  id: userId || 'm-self',
                  userId: userId || undefined,
                  name: userProfile.fullName || currentUser,
                  role: 'host' as const,
                  note: userEmail || 'Trưởng nhóm',
                  joinedAt: 'Thành viên phòng',
                },
              ];
        if (!existing) return { ...ev, members: fallbackMembers };
        return {
          ...ev,
          inviteCode: existing.inviteCode || ev.inviteCode,
          invitePolicy: existing.invitePolicy || ev.invitePolicy,
          allowGuestPreview: existing.allowGuestPreview,
          members: existing.members.length > 0 ? existing.members : fallbackMembers,
          joinRequests: existing.joinRequests.length > 0 ? existing.joinRequests : ev.joinRequests,
          day1Stops: existing.day1Stops.length > 0 ? existing.day1Stops : ev.day1Stops,
          day2Stops: existing.day2Stops.length > 0 ? existing.day2Stops : ev.day2Stops,
          day3Stops: existing.day3Stops.length > 0 ? existing.day3Stops : ev.day3Stops,
          messages: existing.messages.length > 0 ? existing.messages : ev.messages,
          checklist: existing.checklist.length > 0 ? existing.checklist : ev.checklist,
          memories: existing.memories.length > 0 ? existing.memories : ev.memories,
        };
      });
      const remoteIds = new Set(mergedRemote.map((t) => t.id));
      const pendingLocal = prev.filter((t) => !remoteIds.has(t.id) && t.id !== 'empty-room');
      return [...pendingLocal, ...mergedRemote];
    });
    if (!useAppStore.getState().activeTripId && remoteEvents.length > 0) {
      setActiveTripId(remoteEvents[0].id);
    }
  }, [isLoggedIn, remoteEvents, userId, userProfile.fullName, currentUser, userEmail, setActiveTripId]);

  // Dedicated TanStack Query for Memories (updated instantly via User WebSocket)
  const { data: remoteMemories, refetch: refetchMemories } = useQuery({
    queryKey: ['memories', isLoggedIn, userId],
    queryFn: () => tripApi.listMemories(),
    enabled: isLoggedIn,
    refetchOnWindowFocus: true,
  });

  // Hydrate friends from backend when signed in
  useEffect(() => {
    if (!isLoggedIn) return;
    let cancelled = false;
    tripApi
      .listFriends()
      .then((list) => {
        if (cancelled) return;
        setFriends(
          list.map((f) => ({
            id: f.id,
            name: f.name,
            note: f.email || 'Bạn bè trên TripMate',
            mutualCount: 1,
            status:
              f.status === 'accepted'
                ? 'accepted'
                : f.status === 'pending_in'
                ? 'pending_incoming'
                : 'pending_outgoing',
            online: f.status === 'accepted',
          }))
        );
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [isLoggedIn]);

  // Auto-process /join/:code or /invite/:token URL after login
  useEffect(() => {
    if (!isLoggedIn) return;
    if (pendingInviteToken) {
      const tok = pendingInviteToken;
      clearPendingJoin();
      tripApi
        .acceptInvitation(tok)
        .then(async (res) => {
          await refetchEvents();
          setActiveTripId(res.event_id);
          setHasSelectedRoom(true);
          setCurrentTab('room');
          showNotice('Đã tham gia phòng chuyến đi qua lời mời.', 'info');
        })
        .catch((err) => {
          showNotice(err instanceof ApiError ? err.message : 'Không thể chấp nhận lời mời.', 'error');
        });
    } else if (pendingJoinCode) {
      const code = pendingJoinCode;
      if (joinInFlightRef.current === code) return;
      joinInFlightRef.current = code;
      clearPendingJoin();
      const params = new URLSearchParams(window.location.search);
      const rawMode = params.get('mode');
      const mode: 'instant' | 'approval' | undefined =
        rawMode === 'approval' ? 'approval' : rawMode === 'open' || rawMode === 'instant' ? 'instant' : undefined;
      tripApi
        .joinByCode(code, mode)
        .then(async (res) => {
          if (res.status === 'pending_approval') {
            await refetchMyJoinRequests();
            setCurrentTab('trips');
            showNotice(`Đã gửi yêu cầu tham gia "${res.event_name}". Chờ Trưởng nhóm duyệt.`, 'info');
          } else {
            await Promise.all([refetchEvents(), refetchMyJoinRequests()]);
            setActiveTripId(res.event_id);
            setHasSelectedRoom(true);
            setCurrentTab('room');
            showNotice(`Đã tham gia phòng "${res.event_name}".`, 'info');
          }
        })
        .catch((err) => {
          showNotice(err instanceof ApiError ? err.message : 'Mã phòng không hợp lệ.', 'error');
        })
        .finally(() => {
          if (joinInFlightRef.current === code) joinInFlightRef.current = null;
        });
    }
  }, [isLoggedIn, pendingInviteToken, pendingJoinCode, clearPendingJoin, refetchEvents, refetchMyJoinRequests, setActiveTripId, setCurrentTab, showNotice]);

  // Reusable room hydration helper (used on room switch, F5 reload, and live WS updates)
  const hydrateActiveRoom = useCallback(async (roomId: string) => {
    if (!roomId || roomId === 'empty-room' || roomId.startsWith('trip-')) return;
    try {
      const [membersDto, chatDtos, checklistDtos, planDtos, roomStateDto] = await Promise.all([
        tripApi.listMembers(roomId).catch(() => []),
        tripApi.getChatMessages(roomId).catch(() => []),
        tripApi.listChecklist(roomId).catch(() => []),
        tripApi.listPlans(roomId).catch(() => []),
        tripApi.getRoomState(roomId).catch(() => null),
      ]);

      const mappedMembers = membersDto.map((m) => ({
        id: m.id,
        userId: m.user_id,
        name: m.full_name || m.email || 'Thành viên',
        role: mapEventRoleToMemberRole(m.role),
        note: m.email || '',
        joinedAt: 'Thành viên phòng',
      }));

      const mappedMessages = chatDtos.map(mapChatDtoToMessage);
      const mappedChecklist: ChecklistItem[] = checklistDtos.map((item, idx) => ({
        id: idx + 1,
        remoteId: item.id,
        text: item.title,
        category: item.category || 'Chung',
        assignedTo: 'Cả nhóm',
        done: Boolean(item.is_checked),
      }));

      const latestPlan = selectActivePlan(planDtos);
      const partitioned = partitionStopsByDay(latestPlan?.stops || []);
      const stops = partitioned.day1;
      if (latestPlan?.id) setActivePlanId(latestPlan.id);

      const isHostUser = mappedMembers.some(
        (m) => (userId && m.userId === userId && m.role === 'host') || (m.name.includes(currentUser) && m.role === 'host')
      );
      const joinReqDtos = isHostUser
        ? await tripApi.listJoinRequests(roomId).catch(() => [])
        : [];

      const mappedRequests = joinReqDtos.map((r) => ({
        id: r.id,
        name: r.user_name,
        note: r.message || r.user_email || '',
        requestedAt: new Date(r.created_at).toLocaleTimeString().slice(0, 5),
        status: r.status,
      }));

      setTrips((prev) =>
        prev.map((tr) => {
          if (tr.id !== roomId) return tr;
          setTripTitle(tr.title);
          return {
            ...tr,
            inviteCode: roomStateDto?.invite_code || tr.inviteCode,
            invitePolicy: roomStateDto?.invite_policy || tr.invitePolicy,
            allowGuestPreview:
              roomStateDto !== null ? roomStateDto.allow_guest_preview : tr.allowGuestPreview,
            members: mappedMembers.length > 0 ? mappedMembers : tr.members,
            joinRequests: mappedRequests,
            messages: mappedMessages.length > 0 ? mappedMessages : tr.messages,
            checklist: mappedChecklist,
            day1Stops: stops.length > 0 ? stops : tr.day1Stops,
          };
        })
      );

      setMessages(mappedMessages);
      setChecklistItems(mappedChecklist);
      if (partitioned.day1.length > 0) setDay1Stops(partitioned.day1);
      if (partitioned.day2.length > 0) setDay2Stops(partitioned.day2);
      if (partitioned.day3.length > 0) setDay3Stops(partitioned.day3);
      if (latestPlan) {
        const aiProposal = buildMacroProposalFromRoadmap(
          latestPlan,
          roomStateDto?.prep_state?.dest || '',
          roomStateDto?.prep_state?.budget || ''
        );
        if (aiProposal && (!roomStateDto?.proposals || roomStateDto.proposals.length === 0)) {
          setProposals([aiProposal]);
        }
      }
      if (roomStateDto) {
        setReadyMembers(roomStateDto.ready_members || {});
        if (roomStateDto.online_users) setOnlineUserIds(roomStateDto.online_users);
        if (roomStateDto.prep_state && Object.keys(roomStateDto.prep_state).length > 0) {
          setPrepState((prev) => ({
            ...prev,
            dest: roomStateDto.prep_state.dest ?? prev.dest,
            days: roomStateDto.prep_state.days ?? prev.days,
            availableWindow: roomStateDto.prep_state.availableWindow ?? prev.availableWindow,
            budget: roomStateDto.prep_state.budget ?? prev.budget,
            theme: roomStateDto.prep_state.theme ?? prev.theme,
          }));
        }
        if (Array.isArray(roomStateDto.proposals) && roomStateDto.proposals.length > 0) {
          setProposals(roomStateDto.proposals as unknown as ProposalOption[]);
        }
        if (
          roomStateDto.plan_stage === 'empty' ||
          roomStateDto.plan_stage === 'proposals' ||
          roomStateDto.plan_stage === 'detailed' ||
          roomStateDto.plan_stage === 'finalized'
        ) {
          setPlanStage(roomStateDto.plan_stage);
        }
      }
    } catch {
      // Keep current room state if offline
    }
  }, [userId, currentUser]);

  // Global persistent User WebSocket (Facebook/Messenger-style < 50ms live push across ALL tabs!)
  useEffect(() => {
    if (!isLoggedIn) {
      userWsClient.disconnect();
      return;
    }
    userWsClient.connect();
    const unsub = userWsClient.subscribe((evt) => {
      if (evt.type === 'user:trips_updated') {
        void refetchEvents();
        void refetchMyJoinRequests();
        const curRoomId = useAppStore.getState().activeTripId;
        if (curRoomId && curRoomId !== 'empty-room') {
          void hydrateActiveRoom(curRoomId);
        }
        return;
      }
      if (evt.type === 'user:my_requests_updated') {
        void refetchMyJoinRequests();
        void refetchEvents();
        return;
      }
      if (evt.type === 'user:join_requests_updated') {
        void refetchEvents();
        const curRoomId = useAppStore.getState().activeTripId;
        if (curRoomId && curRoomId !== 'empty-room') {
          void hydrateActiveRoom(curRoomId);
        }
        return;
      }
      if (evt.type === 'user:memories_updated') {
        void refetchMemories();
        return;
      }
      if (evt.type === 'user:friends_updated') {
        tripApi
          .listFriends()
          .then((list) => {
            setFriends(
              list.map((f) => ({
                id: f.id,
                name: f.name,
                note: f.email || 'Bạn bè trên TripMate',
                mutualCount: 1,
                status:
                  f.status === 'accepted'
                    ? 'accepted'
                    : f.status === 'pending_in'
                    ? 'pending_incoming'
                    : 'pending_outgoing',
                online: f.status === 'accepted',
              }))
            );
          })
          .catch(() => {});
      }
    });
    return () => {
      unsub();
    };
  }, [isLoggedIn, refetchEvents, refetchMyJoinRequests, refetchMemories, hydrateActiveRoom]);

  // Hydrate active room details on room switch, F5 reload, or returning from non-room tabs (e.g. trips/profile)
  useEffect(() => {
    const roomTabs = new Set(['room', 'checklist', 'memories', 'room-admin']);
    if (
      !isLoggedIn ||
      !roomTabs.has(currentTab) ||
      !activeTripId ||
      activeTripId === 'empty-room' ||
      activeTripId.startsWith('trip-')
    ) {
      return;
    }
    void hydrateActiveRoom(activeTripId);
  }, [isLoggedIn, currentTab, activeTripId, hydrateActiveRoom]);

  // Live Messenger-style WebSocket subscription across all room tabs (room, checklist, memories, room-admin)
  useEffect(() => {
    const unsubStatus = roomWsClient.subscribeStatus(setWsStatus);
    const roomTabs = new Set(['room', 'checklist', 'memories', 'room-admin']);
    if (!isLoggedIn || !roomTabs.has(currentTab) || !activeTripId || activeTripId === 'empty-room' || activeTripId.startsWith('trip-')) {
      roomWsClient.disconnect();
      return () => unsubStatus();
    }
    roomWsClient.connect(activeTripId);
    const unsub = roomWsClient.subscribe((evt) => {
      if (evt.type === 'presence' && Array.isArray(evt.online_users)) {
        setOnlineUserIds(evt.online_users);
        return;
      }

      if (evt.type === 'typing') {
        const p = evt.payload || {};
        const typerName = String(p.name || 'Thành viên');
        if (evt.user_id && evt.user_id === userId) return;
        setTypingUsers((prev) => (prev.includes(typerName) ? prev : [...prev, typerName]));
        if (typingTimersRef.current[typerName]) {
          window.clearTimeout(typingTimersRef.current[typerName]);
        }
        typingTimersRef.current[typerName] = window.setTimeout(() => {
          setTypingUsers((prev) => prev.filter((n) => n !== typerName));
        }, 2600);
        return;
      }

      if (evt.type === 'chat:message') {
        const payload = evt.payload || {};
        const agentResult =
          payload.agent_result && typeof payload.agent_result === 'object'
            ? (payload.agent_result as Record<string, unknown>)
            : null;
        const resolvedText =
          typeof payload.text === 'string' && payload.text.trim()
            ? payload.text
            : typeof agentResult?.answer === 'string' && agentResult.answer.trim()
            ? agentResult.answer
            : '';
        if (!resolvedText) return;
        const remoteId =
          typeof payload.id === 'string'
            ? payload.id
            : typeof agentResult?.message_id === 'string'
            ? agentResult.message_id
            : undefined;
        const clientMsgId = typeof payload.client_msg_id === 'string' ? payload.client_msg_id : undefined;
        const typerName = String(payload.name || '');
        if (typerName) {
          setTypingUsers((prev) => prev.filter((n) => n !== typerName));
        }
        const isAiReply = payload.sender === 'concierge' || Boolean(agentResult);
        if (isAiReply) {
          setIsConciergeTyping(false);
          setAgentLiveStatus('');
        }

        setMessages((prev) => {
          if (
            (remoteId && prev.some((m) => m.remoteId === remoteId)) ||
            (clientMsgId && prev.some((m) => m.clientMsgId === clientMsgId))
          ) {
            return prev;
          }
          return [
            ...prev,
            {
              id: Date.now() + Math.floor(Math.random() * 10000),
              remoteId,
              clientMsgId,
              sender: isAiReply ? 'concierge' : 'user',
              name: String(payload.name || (agentResult ? '@TripMate' : 'Thành viên')),
              time: String(payload.time || 'Vừa xong'),
              text: resolvedText,
              isSystemEvent: Boolean(payload.isSystemEvent),
            },
          ];
        });
        return;
      }

      if (evt.type === 'room:ready_updated') {
        const payload = evt.payload || {};
        if (payload.ready_members && typeof payload.ready_members === 'object') {
          setReadyMembers(payload.ready_members as Record<string, boolean>);
        }
        return;
      }

      if (evt.type === 'room:state_updated') {
        const p = evt.payload || {};
        if (p.prep_state && typeof p.prep_state === 'object' && evt.user_id !== userId) {
          const ps = p.prep_state as Record<string, string>;
          setPrepState((prev) => ({
            ...prev,
            dest: ps.dest ?? prev.dest,
            days: ps.days ?? prev.days,
            availableWindow: ps.availableWindow ?? prev.availableWindow,
            budget: ps.budget ?? prev.budget,
            theme: ps.theme ?? prev.theme,
          }));
        }
        if (Array.isArray(p.proposals) && p.proposals.length > 0) {
          setProposals(p.proposals as unknown as ProposalOption[]);
        }
        if (
          p.plan_stage === 'empty' ||
          p.plan_stage === 'proposals' ||
          p.plan_stage === 'detailed' ||
          p.plan_stage === 'finalized'
        ) {
          setPlanStage(p.plan_stage);
        }
        if (typeof p.invite_policy === 'string' || typeof p.allow_guest_preview === 'boolean') {
          setTrips((prev) =>
            prev.map((tr) =>
              tr.id === activeTripId
                ? {
                    ...tr,
                    invitePolicy: (p.invite_policy as InvitePolicy) || tr.invitePolicy,
                    allowGuestPreview:
                      typeof p.allow_guest_preview === 'boolean'
                        ? p.allow_guest_preview
                        : tr.allowGuestPreview,
                  }
                : tr
            )
          );
        }
        return;
      }

      if (evt.type === 'room:members_updated') {
        void hydrateActiveRoom(activeTripId);
        void refetchEvents();
        return;
      }

      if (evt.type === 'checklist:updated') {
        tripApi
          .listChecklist(activeTripId)
          .then((dtos) => {
            setChecklistItems(
              dtos.map((item, idx) => ({
                id: idx + 1,
                remoteId: item.id,
                text: item.title,
                category: item.category || 'Chung',
                assignedTo: 'Cả nhóm',
                done: Boolean(item.is_checked),
              }))
            );
          })
          .catch(() => {});
        return;
      }

      if (evt.type === 'memories:updated') {
        void refetchMemories();
        return;
      }

      if (evt.type === 'plan:updated') {
        setIsConciergeTyping(false);
        setAgentLiveStatus('');
        const payload = evt.payload || {};
        const agentResult =
          payload.agent_result && typeof payload.agent_result === 'object'
            ? (payload.agent_result as Record<string, unknown>)
            : null;
        if (typeof agentResult?.summary === 'string' && agentResult.summary.trim()) {
          const summaryText = agentResult.summary.trim();
          const entryId = typeof payload.entry_id === 'string' ? `plan-upd-${payload.entry_id}` : undefined;
          setMessages((prev) => {
            if (entryId && prev.some((m) => m.remoteId === entryId)) return prev;
            return [
              ...prev,
              {
                id: Date.now() + Math.floor(Math.random() * 10000),
                remoteId: entryId,
                sender: 'concierge',
                name: '@TripMate',
                time: 'Vừa xong',
                text: summaryText,
              },
            ];
          });
        }
        tripApi
          .listPlans(activeTripId)
          .then((plans) => {
            const latest = selectActivePlan(plans);
            if (!latest) return;
            if (latest.id) setActivePlanId(latest.id);
            const aiProposal = buildMacroProposalFromRoadmap(latest, latest.title, '');
            if (aiProposal) {
              setProposals((prev) => [aiProposal, ...prev.filter((p) => p.key !== 'A')]);
              if (!latest.stops?.length) {
                setPlanStage((prev) => (prev === 'empty' ? 'proposals' : prev));
              }
            }
            if (latest.stops?.length) {
              const partitioned = partitionStopsByDay(latest.stops);
              if (partitioned.day1.length > 0) setDay1Stops(partitioned.day1);
              if (partitioned.day2.length > 0) setDay2Stops(partitioned.day2);
              if (partitioned.day3.length > 0) setDay3Stops(partitioned.day3);
              if (latest.status === 'FINALIZED' || latest.status === 'ONGOING') {
                setPlanStage('finalized');
              } else {
                setPlanStage('detailed');
              }
            }
          })
          .catch(() => {});
      }
    });
    return () => {
      unsub();
      unsubStatus();
      roomWsClient.disconnect();
    };
  }, [isLoggedIn, currentTab, activeTripId, userId, hydrateActiveRoom, refetchEvents, refetchMemories]);

  // Merge persisted backend memories cleanly into trips (zero race condition on F5 reload!)
  const tripsWithMemories = useMemo(() => {
    if (!remoteMemories || remoteMemories.length === 0) return trips;
    return trips.map((tr) => {
      const matched = remoteMemories.filter((m) => m.event_id === tr.id);
      if (matched.length === 0) return tr;
      const mappedFromServer: TripMemoryPost[] = matched.map((m) => ({
        id: m.id,
        title: m.title,
        locationArea: m.location_tag || tr.destination,
        rating: m.rating || 5,
        author: m.author_name,
        stopName: m.location_tag || tr.destination,
        dayLabel: 'Trong chuyến đi',
        caption: m.content,
        image: m.image_url || '/assets/img/photo-f196906146.webp',
        createdAt: new Date(m.created_at).toLocaleDateString(),
        likes: m.likes || [],
        comments: (m.comments || []).map((c) => ({
          id: c.id,
          author: c.author_name,
          text: c.content,
          time: new Date(c.created_at).toLocaleTimeString().slice(0, 5),
        })),
      }));
      const serverIds = new Set(mappedFromServer.map((p) => p.id));
      const unsavedLocal = tr.memories.filter((p) => p.id.startsWith('mem-') && !serverIds.has(p.id));
      return {
        ...tr,
        memories: [...unsavedLocal, ...mappedFromServer],
      };
    });
  }, [trips, remoteMemories]);

  const activeTrip =
    tripsWithMemories.find((t) => t.id === activeTripId) ||
    tripsWithMemories[0] ||
    EMPTY_TRIP_FALLBACK;
  const activeRole: MemberRole =
    activeTrip.members.find(
      (m) =>
        (userId && m.userId === userId) ||
        m.name.includes(currentUser) ||
        (userEmail && m.note === userEmail)
    )?.role || (isLoggedIn && activeTrip.members.length === 0 ? 'host' : 'guest');
  const pendingRequestCount = activeTrip.joinRequests.filter((r) => r.status === 'pending').length;

  const parseJoinInput = (
    raw: string
  ): { kind: 'invite_token' | 'code'; value: string; mode?: 'instant' | 'approval' } => {
    const cleaned = raw.trim().replace(/^["'<]+|["'>]+$/g, '');
    if (!cleaned) return { kind: 'code', value: '' };

    const looksLikeUrl =
      /^[a-z]+:\/\//i.test(cleaned) ||
      cleaned.startsWith('/') ||
      /(?:^|\/)(?:join|invite|rooms|events|trips)\//i.test(cleaned);

    if (looksLikeUrl) {
      try {
        const url = new URL(
          /^[a-z]+:\/\//i.test(cleaned)
            ? cleaned
            : `https://local/${cleaned.replace(/^\/+/, '')}`
        );
        const rawMode = (url.searchParams.get('mode') || '').toLowerCase();
        const mode: 'instant' | 'approval' | undefined =
          rawMode === 'approval'
            ? 'approval'
            : rawMode === 'open' || rawMode === 'instant'
            ? 'instant'
            : undefined;
        const pathname = decodeURIComponent(url.pathname).replace(/\/+$/, '');

        const inviteMatch = pathname.match(/(?:^|\/)invite\/([^/]+)$/i);
        if (inviteMatch?.[1]) {
          return { kind: 'invite_token', value: inviteMatch[1].trim(), mode };
        }

        const joinMatch = pathname.match(/(?:^|\/)(?:join|rooms|events|trips)\/([^/]+)$/i);
        if (joinMatch?.[1]) {
          return { kind: 'code', value: joinMatch[1].trim(), mode };
        }
      } catch {
        // Fall through to raw code handling
      }
    }

    return { kind: 'code', value: cleaned };
  };

  const handleJoinByCode = async (code: string, message?: string): Promise<boolean> => {
    if (!isLoggedIn) {
      setAuthModalMode('login');
      setIsAuthModalOpen(true);
      return false;
    }
    const parsed = parseJoinInput(code);
    const cleanCode = parsed.value;
    if (!cleanCode) return false;
    if (joinInFlightRef.current === cleanCode) return false;
    joinInFlightRef.current = cleanCode;
    try {
      if (parsed.kind === 'invite_token') {
        const res = await tripApi.acceptInvitation(cleanCode);
        await Promise.all([refetchEvents(), refetchMyJoinRequests()]);
        setActiveTripId(res.event_id);
        setHasSelectedRoom(true);
        setCurrentTab('room');
        showNotice('Đã tham gia phòng chuyến đi qua link mời.', 'info');
        return true;
      }
      const res = await tripApi.joinByCode(cleanCode, parsed.mode, message);
      if (res.status === 'pending_approval') {
        await refetchMyJoinRequests();
        setCurrentTab('trips');
        showNotice(`Đã gửi yêu cầu tham gia "${res.event_name}". Chờ Trưởng nhóm duyệt.`, 'info');
        return true;
      }
      await Promise.all([refetchEvents(), refetchMyJoinRequests()]);
      setActiveTripId(res.event_id);
      setHasSelectedRoom(true);
      setCurrentTab('room');
      showNotice(`Đã tham gia phòng "${res.event_name}".`, 'info');
      return true;
    } catch (err) {
      showNotice(
        err instanceof ApiError ? err.message : 'Không tìm thấy phòng với mã mời này.',
        'error'
      );
      return false;
    } finally {
      if (joinInFlightRef.current === cleanCode) joinInFlightRef.current = null;
    }
  };

  const updateActiveTrip = (updater: (trip: TripEvent) => TripEvent) => {
    setTrips((prev) => prev.map((t) => (t.id === activeTripId ? updater(t) : t)));
  };

  const updateTripById = (tripId: string, updater: (trip: TripEvent) => TripEvent) => {
    setTrips((prev) => prev.map((t) => (t.id === tripId ? updater(t) : t)));
  };

  const handleSelectTrip = (
    targetTripId: string,
    targetTab: 'room' | 'memories' | 'checklist' | 'admin' | 'room-admin' = 'room'
  ) => {
    if (targetTripId !== activeTripId) {
      // Snapshot current active trip state before switching so histories never leak across trips
      const snapshotSavedTrips = trips.map((t) =>
        t.id === activeTripId
          ? {
              ...t,
              title: tripTitle,
              scope: activeScope,
              planStage,
              selectedProposalKey,
              planVersionLabel,
              isFinalLocked,
              flightInfo,
              hotelInfo,
              day1Stops,
              day2Stops,
              day3Stops,
              messages,
              checklist: checklistItems,
            }
          : t
      );
      const nextTrip = snapshotSavedTrips.find((t) => t.id === targetTripId);
      setTrips(snapshotSavedTrips);
      if (nextTrip) {
        setActiveTripId(nextTrip.id);
        setTripTitle(nextTrip.title);
        setActiveScope(nextTrip.scope);
        setPlanStage(nextTrip.planStage);
        setSelectedProposalKey(nextTrip.selectedProposalKey);
        setPlanVersionLabel(nextTrip.planVersionLabel);
        setIsFinalLocked(nextTrip.isFinalLocked);
        if (nextTrip.hotelInfo) setHotelInfo(nextTrip.hotelInfo);
        if (nextTrip.flightInfo) setFlightInfo(nextTrip.flightInfo);
        setDay1Stops(nextTrip.day1Stops);
        setDay2Stops(nextTrip.day2Stops);
        setDay3Stops(nextTrip.day3Stops);
        setActiveStopId(nextTrip.day1Stops[0]?.id || 'stop-1');
        setActiveDayTab('overview');
        setMessages(nextTrip.messages);
        setChecklistItems(nextTrip.checklist);
        setWeatherAlert(null);
      }
    }
    if (targetTab === 'room') {
      setHasSelectedRoom(true);
    }
    if (targetTab === 'memories') {
      setBlogTripFilter(targetTripId);
    }
    setCurrentTab(targetTab);
    window.scrollTo(0, 0);
  };

  const handleCreateTrip = async (input: {
    title: string;
    destination: string;
    startDate: string;
    endDate: string;
    duration: string;
    scope?: TripScope;
    vibe?: string;
    invitePolicy?: InvitePolicy;
    allowGuestPreview?: boolean;
  }) => {
    if (!isLoggedIn) {
      setAuthModalMode('login');
      setIsAuthModalOpen(true);
      return;
    }
    let newId = `trip-${Date.now()}`;
    let inviteCode: string | undefined;
    const chosenScope: TripScope = input.scope || 'VACATION';
    const chosenPolicy: InvitePolicy = input.invitePolicy || appSettings.defaultInvitePolicy;
    const chosenAllowPreview: boolean =
      input.allowGuestPreview !== undefined ? input.allowGuestPreview : appSettings.defaultAllowGuestPreview;

    const startIso = input.startDate
      ? `${input.startDate.slice(0, 10)}T09:00:00Z`
      : new Date().toISOString();
    const endIso = input.endDate
      ? `${input.endDate.slice(0, 10)}T18:00:00Z`
      : new Date(Date.now() + 2 * 86400_000).toISOString();

    if (isLoggedIn) {
      try {
        const created = await tripApi.createEvent({
          name: input.title,
          destination: input.destination,
          start_date: startIso,
          end_date: endIso,
          scope: chosenScope,
          invite_policy: chosenPolicy === 'OPEN_FRIENDS' ? 'INSTANT' : 'APPROVAL_REQUIRED',
          allow_guest_preview: chosenAllowPreview,
        });
        if (created?.id) {
          newId = created.id;
          const liveState = await tripApi
            .updateRoomState(newId, {
              invite_policy: chosenPolicy,
              allow_guest_preview: chosenAllowPreview,
              prep_state: {
                dest: input.destination === 'Chưa chốt điểm đến' ? '' : input.destination,
                days: input.duration,
                availableWindow:
                  input.startDate && input.endDate ? `${input.startDate} → ${input.endDate}` : '',
                theme: input.vibe || '',
              },
            })
            .catch(() => null);
          inviteCode = liveState?.invite_code || created.invite_code || undefined;
        }
      } catch (err) {
        showNotice(
          err instanceof ApiError
            ? `Không thể lưu phòng lên máy chủ: ${err.message}`
            : 'Backend chưa phản hồi, tạm mở phòng cục bộ.',
          'error'
        );
      }
    }
    const newTrip: TripEvent = {
      id: newId,
      inviteCode,
      title: input.title,
      destination: input.destination,
      startDate: input.startDate,
      endDate: input.endDate,
      duration: input.duration,
      scope: chosenScope,
      coverImage: '/assets/img/trip-default-cover.jpg',
      status: 'PLANNING',
      invitePolicy: chosenPolicy,
      allowGuestPreview: chosenAllowPreview,
      members: [
        {
          id: userId || `host-${Date.now()}`,
          userId: userId || undefined,
          name: userProfile.fullName || currentUser,
          role: 'host',
          note: userEmail || 'Trưởng nhóm tạo phòng',
          joinedAt: 'Vừa xong',
        },
      ],
      joinRequests: [],
      planStage: 'empty',
      selectedProposalKey: 'A',
      planVersionLabel: 'Đang chuẩn bị',
      isFinalLocked: false,
      day1Stops: [],
      day2Stops: [],
      day3Stops: [],
      messages: [
        {
          id: Date.now(),
          sender: 'concierge',
          name: '@TripMate',
          time: 'Vừa xong',
          text: `Đã tạo phòng "${input.title}" thành công. Mọi người điền mong muốn ở bảng giữa hoặc gọi @TripMate để bắt đầu nhé!`,
        },
      ],
      checklist: [],
      memories: [],
      ratings: [],
    };
    setTrips((prev) => [newTrip, ...prev.filter((t) => t.id !== newId)]);
    setActiveTripId(newId);
    setActivePlanId('');
    setActiveScope(chosenScope);
    setTripTitle(newTrip.title);
    setPlanStage('empty');
    setPlanVersionLabel(newTrip.planVersionLabel);
    setIsFinalLocked(false);
    setDay1Stops([]);
    setDay2Stops([]);
    setDay3Stops([]);
    setMessages(newTrip.messages);
    setChecklistItems([]);
    setReadyMembers({ [userId || currentUser]: false });
    setPrepState({
      dest: input.destination === 'Chưa chốt điểm đến' ? '' : input.destination,
      days: input.duration,
      availableWindow: `${input.startDate} → ${input.endDate}`,
      budget: '',
      theme: input.vibe || '',
    });
    setHasSelectedRoom(true);
    setCurrentTab('room');
    if (isLoggedIn) {
      void refetchEvents();
    }
    window.scrollTo(0, 0);
  };

  // Member Permission & Join Request handlers
  const handleSimulateJoinRequest = (name?: string, note?: string) => {
    const reqName = name || 'Ngọc Hà';
    const reqNote = note || 'Xin tham gia phòng qua link mời để cùng xem & góp ý lịch trình!';
    const newReq = {
      id: `req-${Date.now()}`,
      name: reqName,
      note: reqNote,
      requestedAt: 'Vừa xong',
      status: 'pending' as const,
    };
    updateActiveTrip((t) => ({ ...t, joinRequests: [newReq, ...t.joinRequests] }));
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        isSystemEvent: true,
        text: `${reqName} vừa gửi yêu cầu tham gia phòng. Trưởng nhóm mở mục "Mời bạn" để Phê duyệt hoặc Từ chối.`,
      },
    ]);
  };

  const handleApproveRequest = (reqId: string) => {
    if (activeRole !== 'host') return;
    if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-')) {
      tripApi.approveJoinRequest(activeTripId, reqId).catch((err) => {
        showNotice(err instanceof ApiError ? err.message : 'Lỗi duyệt yêu cầu.', 'error');
      });
    }
    const req = activeTrip.joinRequests.find((r) => r.id === reqId);
    if (!req) return;
    updateActiveTrip((t) => {
      const existingGuest = t.members.find((m) => m.name.startsWith(req.name));
      return {
        ...t,
        joinRequests: t.joinRequests.map((r) => (r.id === reqId ? { ...r, status: 'approved' } : r)),
        members: existingGuest
          ? t.members.map((m) => (m.id === existingGuest.id ? { ...m, role: 'member', note: req.note, joinedAt: 'Vừa duyệt' } : m))
          : [
              ...t.members,
              {
                id: `mem-${Date.now()}`,
                name: req.name,
                role: 'member',
                note: req.note,
                joinedAt: 'Vừa duyệt',
              },
            ],
      };
    });
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        isSystemEvent: true,
        text: `Trưởng nhóm đã xác nhận ${req.name} vào phòng với quyền Thành viên.`,
      },
    ]);
  };

  const handleRejectRequest = (reqId: string) => {
    if (activeRole !== 'host') return;
    if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-')) {
      tripApi.rejectJoinRequest(activeTripId, reqId).catch((err) => {
        showNotice(err instanceof ApiError ? err.message : 'Lỗi từ chối yêu cầu.', 'error');
      });
    }
    const req = activeTrip.joinRequests.find((r) => r.id === reqId);
    updateActiveTrip((t) => ({
      ...t,
      joinRequests: t.joinRequests.map((r) => (r.id === reqId ? { ...r, status: 'rejected' } : r)),
      members: req ? t.members.filter((m) => !(m.name.startsWith(req.name) && m.role === 'guest')) : t.members,
    }));
  };

  const handleAcceptFriend = (friendId: string) => {
    if (isLoggedIn) {
      tripApi.acceptFriend(friendId).catch((err) => {
        showNotice(err instanceof ApiError ? err.message : 'Lỗi xác nhận kết bạn.', 'error');
      });
    }
    setFriends((prev) =>
      prev.map((f) => (f.id === friendId ? { ...f, status: 'accepted', online: true } : f))
    );
  };

  const handleRemoveFriend = (friendId: string) => {
    if (isLoggedIn && !friendId.startsWith('fr-')) {
      tripApi.removeFriend(friendId).catch((err) => {
        showNotice(err instanceof ApiError ? err.message : 'Lỗi hủy kết bạn.', 'error');
      });
    }
    setFriends((prev) => prev.filter((f) => f.id !== friendId));
  };

  const handleAddFriend = async (name: string, note?: string) => {
    const clean = name.trim();
    if (!clean) return;
    const exists = friends.some((f) => f.name.toLowerCase() === clean.toLowerCase());
    if (exists) return;

    if (isLoggedIn) {
      try {
        const created = await tripApi.addFriend(clean);
        setFriends((prev) => [
          {
            id: created.id,
            name: created.name,
            note: note?.trim() || created.email || 'Bạn mới kết nối trên TripMate',
            mutualCount: 1,
            status: created.status === 'accepted' ? 'accepted' : 'pending_outgoing',
            online: created.status === 'accepted',
          },
          ...prev,
        ]);
        showNotice(`Đã gửi kết bạn tới ${created.name}.`, 'info');
        return;
      } catch (err) {
        showNotice(err instanceof ApiError ? err.message : 'Không thể gửi lời mời kết bạn.', 'error');
        return;
      }
    }
    setFriends((prev) => [
      {
        id: `fr-${Date.now()}`,
        name: clean,
        note: note?.trim() || 'Bạn mới kết nối trên TripMate',
        mutualCount: 1,
        status: 'accepted',
        online: true,
      },
      ...prev,
    ]);
  };

  const handleInviteFriendToRoom = (friendId: string, targetTripId?: string) => {
    const friend = friends.find((f) => f.id === friendId && f.status === 'accepted');
    const tripId = targetTripId || activeTripId;
    const targetTrip = trips.find((t) => t.id === tripId);
    if (!friend || !targetTrip) return;
    const already = targetTrip.members.find((m) => m.name.startsWith(friend.name));
    if (already && already.role !== 'guest') return;
    const inviteMsg: ChatMessage = {
      id: Date.now(),
      sender: 'concierge',
      name: '@TripMate',
      time: 'Vừa xong',
      isSystemEvent: true,
      text: `${currentUser} đã mời ${friend.name} (Bạn bè) vào phòng · đã tham gia Thành viên.`,
    };
    updateTripById(tripId, (t) => ({
      ...t,
      members: already
        ? t.members.map((m) => (m.id === already.id ? { ...m, role: 'member', joinedAt: 'Vừa mời' } : m))
        : [
            ...t.members,
            {
              id: `mem-${Date.now()}`,
              name: friend.name,
              role: 'member',
              note: friend.note || 'Được mời từ danh sách bạn bè',
              joinedAt: 'Vừa mời',
            },
          ],
      messages: [...t.messages, inviteMsg],
    }));
    if (tripId === activeTripId) {
      setMessages((prev) => [...prev, inviteMsg]);
    }
  };

  const handleChangeMemberRole = (memberId: string, role: MemberRole) => {
    if (activeRole !== 'host') return;
    if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-')) {
      const apiRole = role === 'host' ? 'HOST' : role === 'member' ? 'MEMBER' : 'VIEWER';
      tripApi.updateMemberRole(activeTripId, memberId, apiRole).catch((err) => {
        showNotice(err instanceof ApiError ? err.message : 'Lỗi cập nhật quyền thành viên.', 'error');
      });
    }
    updateActiveTrip((t) => ({
      ...t,
      members: t.members.map((m) => (m.id === memberId ? { ...m, role } : m)),
    }));
  };

  const handleKickMember = (memberId: string) => {
    if (activeRole !== 'host') return;
    if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-')) {
      tripApi.removeMember(activeTripId, memberId).catch((err) => {
        showNotice(err instanceof ApiError ? err.message : 'Lỗi gỡ thành viên.', 'error');
      });
    }
    const target = activeTrip.members.find((m) => m.id === memberId);
    updateActiveTrip((t) => ({
      ...t,
      members: t.members.filter((m) => m.id !== memberId),
    }));
    if (target) {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'concierge',
          name: '@TripMate',
          time: 'Vừa xong',
          isSystemEvent: true,
          text: `Trưởng nhóm đã gỡ ${target.name} khỏi danh sách thành viên phòng.`,
        },
      ]);
    }
  };

  const handleLeaveRoom = async () => {
    const targetId = activeTripId;
    if (!targetId || targetId === 'empty-room') return;
    if (isLoggedIn && !targetId.startsWith('trip-')) {
      try {
        const res = await tripApi.leaveEvent(targetId);
        roomWsClient.disconnect();
        setTrips((prev) => prev.filter((t) => t.id !== targetId));
        setActiveTripId('');
        setIsCreatingNewRoom(false);
        setCurrentTab('trips');
        void refetchEvents();
        if (res.room_deleted) {
          showNotice('Bạn đã rời nhóm và giải tán phòng trống.', 'info');
        } else if (res.new_host_id) {
          showNotice('Bạn đã rời nhóm. Quyền Trưởng nhóm đã tự động chuyển cho thành viên khác.', 'info');
        } else {
          showNotice('Bạn đã rời khỏi phòng chuyến đi.', 'info');
        }
        return;
      } catch (err) {
        showNotice(err instanceof ApiError ? err.message : 'Không thể rời khỏi phòng.', 'error');
        return;
      }
    }
    setTrips((prev) => prev.filter((t) => t.id !== targetId));
    setActiveTripId('');
    setCurrentTab('trips');
  };

  // Post-Trip Memories & Ratings handlers (scoped explicitly per tripId)
  const handleAddMemory = async (
    tripId: string,
    post: Omit<TripMemoryPost, 'id' | 'createdAt' | 'likes' | 'comments'>
  ) => {
    let memId = `mem-${Date.now()}`;
    if (isLoggedIn && tripId && !tripId.startsWith('trip-') && tripId !== 'empty-room') {
      try {
        const saved = await tripApi.createMemoryPost(tripId, {
          title: post.title || `Nhật ký ${post.locationArea || 'chuyến đi'}`,
          content: post.caption,
          image_url: post.image,
          location_tag: post.locationArea || post.stopName,
          rating: post.rating,
        });
        if (saved?.id) {
          memId = saved.id;
          void refetchMemories();
        }
      } catch (err) {
        showNotice(err instanceof ApiError ? err.message : 'Không thể lưu nhật ký lên máy chủ.', 'error');
      }
    }
    const newPost: TripMemoryPost = {
      ...post,
      id: memId,
      createdAt: 'Vừa xong',
      likes: [],
      comments: [],
    };
    updateTripById(tripId, (t) => ({ ...t, memories: [newPost, ...t.memories] }));
  };

  const handleToggleLikeMemory = (tripId: string, postId: string) => {
    if (isLoggedIn && !postId.startsWith('mem-')) {
      tripApi
        .toggleMemoryLike(postId)
        .then(() => {
          void refetchMemories();
        })
        .catch(() => {});
    }
    updateTripById(tripId, (t) => ({
      ...t,
      memories: t.memories.map((m) => {
        if (m.id !== postId) return m;
        const liked = m.likes.includes(currentUser);
        return {
          ...m,
          likes: liked ? m.likes.filter((u) => u !== currentUser) : [...m.likes, currentUser],
        };
      }),
    }));
  };

  const handleAddMemoryComment = (tripId: string, postId: string, text: string) => {
    if (isLoggedIn && !postId.startsWith('mem-')) {
      tripApi
        .addMemoryComment(postId, text)
        .then(() => {
          void refetchMemories();
        })
        .catch(() => {});
    }
    updateTripById(tripId, (t) => ({
      ...t,
      memories: t.memories.map((m) =>
        m.id === postId
          ? {
              ...m,
              comments: [
                ...m.comments,
                { id: `c-${Date.now()}`, author: currentUser, text, time: 'Vừa xong' },
              ],
            }
          : m
      ),
    }));
  };

  const handleSubmitRating = (
    tripId: string,
    rating: Omit<TripSatisfactionVote, 'id' | 'time'>
  ) => {
    const nextRating: TripSatisfactionVote = {
      ...rating,
      id: `rat-${Date.now()}`,
      time: 'Vừa xong',
    };
    updateTripById(tripId, (t) => ({ ...t, ratings: [nextRating, ...t.ratings] }));
  };

  // Scenario step autoplay (unused in production mode when DEMO_SCENARIO_STEPS is empty)

  // Re-initialize kit behaviors when Landing Page mounts or switches back
  useEffect(() => {
    if (currentTab !== 'landing') {
      document.body.classList.remove('nav-locked');
      return;
    }
    let cancelled = false;
    const base = document.baseURI;
    const hydrate = async () => {
      try {
        const sysUrl = new URL('./assets/system.js', base).href;
        const motUrl = new URL('./assets/motion/motion.js', base).href;
        const layUrl = new URL('./assets/layout/layout.js', base).href;
        const momUrl = new URL('./assets/moments/moments.js', base).href;
        const sys = await import(/* @vite-ignore */ sysUrl);
        if (!cancelled) sys.default?.init?.();
        const mot = await import(/* @vite-ignore */ motUrl);
        if (!cancelled) mot.refresh?.();
        const lay = await import(/* @vite-ignore */ layUrl);
        if (!cancelled) lay.default?.init?.();
        const mom = await import(/* @vite-ignore */ momUrl);
        const mainEl = document.querySelector('main');
        if (!cancelled && mainEl && mom.mountAll) await mom.mountAll(mainEl);
      } catch {
        // Fallback already guarded by pre-paint scripts
      }
    };
    const id = requestAnimationFrame(() => hydrate());
    return () => {
      cancelled = true;
      cancelAnimationFrame(id);
    };
  }, [currentTab]);

  const currentStops =
    activeDayTab === 'day1'
      ? day1Stops
      : activeDayTab === 'day2'
      ? day2Stops
      : activeDayTab === 'day3'
      ? day3Stops
      : day1Stops;

  const setCurrentStopsForActiveDay = (updater: (prev: Stop[]) => Stop[]) => {
    if (activeDayTab === 'day1' || activeDayTab === 'overview') {
      setDay1Stops(updater);
    } else if (activeDayTab === 'day2') {
      setDay2Stops(updater);
    } else if (activeDayTab === 'day3') {
      setDay3Stops(updater);
    }
  };

  const launchRoomAuthenticated = (payload: PlanningLaunchPayload) => {
    const start = payload.startDate || new Date(Date.now() + 7 * 86400_000).toISOString().slice(0, 10);
    const end = payload.endDate || new Date(Date.now() + 9 * 86400_000).toISOString().slice(0, 10);
    const title = payload.title?.trim() || `${payload.destination} · ${payload.duration}`;
    void handleCreateTrip({
      title,
      destination: payload.destination,
      startDate: start,
      endDate: end,
      duration: payload.duration,
      scope: payload.scope,
      vibe: payload.vibe,
      invitePolicy: payload.invitePolicy,
      allowGuestPreview: payload.allowGuestPreview,
    });
  };

  const handleLaunchRoom = (payload: PlanningLaunchPayload) => {
    if (!isLoggedIn) {
      setPendingRoomLaunch(payload);
      setAuthModalMode('login');
      setIsAuthModalOpen(true);
      return;
    }
    launchRoomAuthenticated(payload);
  };

  const handleOpenRoomOrAuth = () => {
    if (!isLoggedIn) {
      setPendingRoomLaunch('open_trips');
      setAuthModalMode('login');
      setIsAuthModalOpen(true);
      return;
    }
    // Always open the Create Room lobby so "Create Trip Room" actually creates a new room
    setIsCreatingNewRoom(true);
    setCurrentTab('room');
    window.scrollTo(0, 0);
  };

  const handleTestMissingFilter = () => {
    setHasSelectedRoom(true);
    setCurrentTab('room');
    setMobileRoomPane('chat');
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'user',
        name: 'An (Trưởng nhóm)',
        time: '09:01',
        text: '@TripMate Cuối tuần này tụi mình muốn đi đâu đó chill nhẹ cùng nhau.',
      },
    ]);
    setIsConciergeTyping(true);
    setTimeout(() => {
      setIsConciergeTyping(false);
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now() + 1,
          sender: 'concierge',
          name: '@TripMate',
          time: '09:01',
          text: 'Nghe hấp dẫn đó! Nhóm mình dự định đi đâu (ví dụ Phố Cổ Hội An, Đà Nẵng hay Kyoto), đi mấy ngày, tầm bao nhiêu tiền mỗi người và có ai kiêng món gì không để mình gợi ý vài hướng đi hợp lý nhé?',
        },
      ]);
    }, 550);
  };

  const computeSuggestedSchedule = (duration: string, availableWindow?: string) => {
    const cleanWin = availableWindow?.trim();
    const cleanDur = duration?.trim() || '3 ngày 2 đêm';
    if (cleanWin) {
      return `Khung tối ưu theo lịch rảnh (${cleanWin}): đi sáng sớm (~07:30) và về cuối ngày (~18:00) cho lịch ${cleanDur} để tối ưu thời gian tham quan.`;
    }
    return `Khung đề xuất phù hợp cho ${cleanDur}: Thứ Sáu 12/12 (xuất phát 07:30) – Chủ Nhật 14/12 (trở về 18:00) để tránh giờ cao điểm.`;
  };

  const handleCreateMacroProposals = (input: {
    destination: string;
    duration: string;
    availableWindow?: string;
    budget: string;
    theme: string;
    note?: string;
  }) => {
    const destName = input.destination?.trim() || activeTrip.destination || 'Điểm đến mới';
    const durName = input.duration?.trim() || activeTrip.duration || '3 ngày 2 đêm';
    const budgetName = input.budget?.trim() || '~4.5 triệu / người';
    const themeName = input.theme?.trim() || 'Linh hoạt';
    const scheduleCalc = computeSuggestedSchedule(durName, input.availableWindow);

    const existingProps = Object.values(PROPOSALS);
    const dynamicProposals: ProposalOption[] =
      existingProps.length > 0
        ? existingProps.map((p, idx) =>
            idx === 0 && input.theme ? { ...p, tag: `${p.tag} · ${themeName}` } : p
          )
        : [
            {
              key: 'A',
              title: `${destName} · Cân bằng di sản & ẩm thực`,
              tag: `Đề xuất · ${themeName}`,
              estCost: budgetName,
              vibe: 'Nhịp vừa · Dễ đi cả nhóm',
              stopsCount: 6,
              highlights: [
                `Ngày 1: Trung tâm & đặc sản ${destName}`,
                `Ngày 2: Trải nghiệm văn hóa & không gian mở`,
                `Ngày 3: Quán cà phê đẹp & mua quà địa phương`,
              ],
              votes: [currentUser],
              dislikes: [],
            },
            {
              key: 'B',
              title: `${destName} · Nghỉ dưỡng chậm & cà phê`,
              tag: 'Thư giãn',
              estCost: budgetName,
              vibe: 'Chậm rãi · Ít di chuyển',
              stopsCount: 5,
              highlights: [
                `Ngày 1: Check-in thư thái & dạo chiều`,
                `Ngày 2: Quán cà phê đặc sản & biển/thiên nhiên`,
                `Ngày 3: Brunch muộn & tự do`,
              ],
              votes: [],
              dislikes: [],
            },
            {
              key: 'C',
              title: `${destName} · Khám phá trọn vẹn & ẩm thực đêm`,
              tag: 'Trải nghiệm sâu',
              estCost: budgetName,
              vibe: 'Năng động · Đầy đủ điểm chính',
              stopsCount: 7,
              highlights: [
                `Ngày 1: City tour & chợ đêm ${destName}`,
                `Ngày 2: Điểm thiên nhiên & đặc sản địa phương`,
                `Ngày 3: Làng nghề & tổng kết chuyến đi`,
              ],
              votes: [],
              dislikes: [],
            },
          ];

    if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-') && activeTripId !== 'empty-room') {
      const { start_date, end_date } = resolveGeneratePlanDates(
        activeTrip.startDate,
        activeTrip.endDate,
        durName
      );
      const budgetTier = inferBudgetTier(budgetName);
      setIsConciergeTyping(true);
      setAgentLiveStatus('@TripMate AI đang soạn khung lịch trình...');
      tripApi
        .updateRoomState(activeTripId, {
          plan_stage: 'proposals',
          proposals: dynamicProposals as unknown as Record<string, unknown>[],
          prep_state: {
            dest: destName,
            days: durName,
            availableWindow: input.availableWindow || '',
            budget: budgetName,
            theme: themeName,
          },
        })
        .catch(() => {});
      tripApi
        .generatePlan(activeTripId, {
          destination: destName,
          start_date,
          end_date,
          prompt: `Lập lịch ${destName} (${durName}, ngân sách ${budgetName}, phong cách ${themeName})`,
          budget_tier: budgetTier,
        })
        .then((plan) => {
          if (plan?.id) setActivePlanId(plan.id);
        })
        .catch((err) => {
          setIsConciergeTyping(false);
          setAgentLiveStatus('');
          showNotice(
            err instanceof ApiError
              ? `Không thể kích hoạt AI lập lịch: ${err.message}`
              : 'Không thể gửi yêu cầu lập lịch tới máy chủ AI.',
            'error'
          );
        });
    }

    const cleanTitle = `${destName} · ${durName}`;
    setTripTitle(cleanTitle);
    setPlanStage('proposals');
    setProposals(dynamicProposals);
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'user',
        name: currentUser,
        time: 'Vừa xong',
        text: `@TripMate Cả nhóm đã chốt ý kiến ban đầu: đi ${destName} (${durName}${input.availableWindow ? `, rảnh ${input.availableWindow}` : ''}, ngân sách ${budgetName}, phong cách ${themeName}). Nhờ @TripMate tính ngày giờ phù hợp và gợi ý 3 hướng đi nhé!`,
      },
      {
        id: Date.now() + 1,
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        text: `${scheduleCalc} Mình đã tổng hợp 3 hướng đi phù hợp cho nhóm ở ${destName}. Mọi người xem bên phải rồi chọn hướng ưng ý nhé:`,
        filterValidation: {
          location: destName,
          duration: durName,
          budget: budgetName,
          constraints: [input.availableWindow || 'Linh hoạt giờ đi', themeName],
        },
        options: dynamicProposals,
      },
    ]);
  };

  const handleAddCustomCandidate = (
    stopId: string,
    candInput: { name: string; desc: string; cost: string }
  ) => {
    const rawFeedback = candInput.name.trim();
    if (!rawFeedback) return;
    const isPreferenceOnly =
      rawFeedback.toLowerCase().includes('muốn') ||
      rawFeedback.toLowerCase().includes('gần') ||
      rawFeedback.toLowerCase().includes('thích') ||
      rawFeedback.toLowerCase().includes('không');

    const reviewedName = isPreferenceOnly
      ? `Gợi ý theo ý ${currentUser}: Quán Phố Cổ Gần Sông`
      : rawFeedback;
    const reviewedDesc = isPreferenceOnly
      ? `@TripMate đã xem xét nhận xét ("${rawFeedback}") — chọn điểm phù hợp bán kính gần (< 600m) để cả nhóm bỏ phiếu tiếp.`
      : `@TripMate đã kiểm tra vị trí của "${rawFeedback}" (cách chặng trước ~550m, hợp lộ trình) và thêm vào danh sách để cả nhóm chọn tiếp.`;

    setCurrentStopsForActiveDay((prev) =>
      prev.map((stop) => {
        if (stop.id !== stopId) return stop;
        const newCand = {
          id: `cand-ai-${Date.now()}`,
          name: reviewedName,
          categoryTag: '@TripMate bổ sung',
          categoryColor: 'bg-navy text-white',
          address: stop.address,
          cost: candInput.cost.trim() || '~65.000đ',
          image: stop.image,
          desc: reviewedDesc,
          lat: stop.lat,
          lng: stop.lng,
          votes: [currentUser],
          hearts: 1,
        };
        const nextCands = [...(stop.candidates || []), newCand];
        return {
          ...stop,
          candidates: nextCands,
          agentUpdateNote: `Đã xem xét góp ý của ${currentUser} ("${rawFeedback}") và bổ sung "${reviewedName}" vào danh sách để mọi người chọn tiếp.`,
        };
      })
    );

    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'user',
        name: currentUser,
        time: 'Vừa xong',
        text: `@TripMate ${rawFeedback}`,
      },
      {
        id: Date.now() + 1,
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        text: `${reviewedDesc} Mình đã thêm "${reviewedName}" lên bảng ở giữa để cả nhóm tiếp tục chọn nhé!`,
      },
    ]);
  };

  const syncLiveRoomState = (patch: {
    plan_stage?: string;
    proposals?: ProposalOption[];
  }) => {
    if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-') && activeTripId !== 'empty-room') {
      tripApi
        .updateRoomState(activeTripId, {
          plan_stage: patch.plan_stage,
          proposals: patch.proposals as unknown as Record<string, unknown>[] | undefined,
        })
        .catch(() => {});
    }
  };

  const handleVoteProposal = (key: string) => {
    if (activeRole === 'guest') return;
    setProposals((prev) => {
      const next = prev.map((p) => {
        if (p.key !== key) return p;
        const votes = p.votes || [];
        const exists = votes.includes(currentUser);
        const nextVotes = exists ? votes.filter((v) => v !== currentUser) : [...votes, currentUser];
        return {
          ...p,
          votes: nextVotes,
          dislikes: exists ? p.dislikes : (p.dislikes || []).filter((v) => v !== currentUser),
        };
      });
      syncLiveRoomState({ proposals: next });
      return next;
    });
  };

  const handleDislikeProposal = (key: string) => {
    if (activeRole === 'guest') return;
    setProposals((prev) => {
      const next = prev.map((p) => {
        if (p.key !== key) return p;
        const dislikes = p.dislikes || [];
        const exists = dislikes.includes(currentUser);
        return {
          ...p,
          dislikes: exists ? dislikes.filter((v) => v !== currentUser) : [...dislikes, currentUser],
          votes: exists ? p.votes : (p.votes || []).filter((v) => v !== currentUser),
        };
      });
      syncLiveRoomState({ proposals: next });
      return next;
    });
  };

  const handleReactDayTheme = (
    proposalKey: string,
    dayNum: number,
    themeId: string,
    reaction: 'like' | 'dislike'
  ) => {
    if (activeRole === 'guest') return;
    setProposals((prev) =>
      prev.map((p) => {
        if (p.key !== proposalKey || !p.daysOverview) return p;
        return {
          ...p,
          daysOverview: p.daysOverview.map((d) => {
            if (d.day !== dayNum || !d.themeOptions) return d;
            const updatedOpts = d.themeOptions.map((opt) => {
              if (opt.id !== themeId) {
                return reaction === 'like'
                  ? { ...opt, votes: opt.votes.filter((v) => v !== currentUser) }
                  : opt;
              }
              if (reaction === 'like') {
                const nextVotes = opt.votes.includes(currentUser)
                  ? opt.votes
                  : [...opt.votes, currentUser];
                return {
                  ...opt,
                  votes: nextVotes,
                  dislikes: (opt.dislikes || []).filter((v) => v !== currentUser),
                };
              }
              return {
                ...opt,
                votes: opt.votes.filter((v) => v !== currentUser),
                dislikes: [...new Set([...(opt.dislikes || []), currentUser])],
              };
            });
            const winner = updatedOpts.find((o) => o.id === themeId);
            return {
              ...d,
              themeOptions: updatedOpts,
              selectedThemeId: reaction === 'like' ? themeId : d.selectedThemeId,
              title:
                reaction === 'like' && winner
                  ? `Ngày ${d.day} · ${winner.themeTitle}`
                  : d.title,
              desc:
                reaction === 'like' && winner ? winner.mainMission : d.desc,
            };
          }),
        };
      })
    );
  };

  const handleSuggestMacroOption = (feedback: string) => {
    const raw = feedback.trim();
    if (!raw || activeRole === 'guest') return;
    const base =
      proposals.find((p) => p.key === selectedProposalKey) || proposals[0];
    const nextKey = `C${proposals.length + 1}`;
    const isModification =
      /sửa|đổi|thêm|giảm|nhẹ|rẻ|biển|chay|nghỉ|muốn|thích|không|ưu tiên/i.test(raw);
    const title = isModification
      ? `Hướng ${nextKey}: Điều chỉnh theo ý ${currentUser}`
      : `Hướng ${nextKey}: ${raw}`;
    const vibe = `@TripMate đã xem xét góp ý của ${currentUser} ("${raw}") — tạo thêm phương án cân bằng nhịp đi, chi phí và điểm dừng để cả nhóm bình chọn.`;

    const newProposal: ProposalOption = {
      key: nextKey,
      title,
      tag: '@TripMate bổ sung',
      image: base?.image,
      stopsCount: base?.stopsCount || 6,
      highlights: [
        `Điều chỉnh theo góp ý: "${raw}"`,
        ...(base?.highlights?.slice(0, 2) || ['Giữ nhịp di chuyển hợp lý cho cả nhóm']),
      ],
      daysOverview: base?.daysOverview?.map((d) => ({
        ...d,
        themeOptions: d.themeOptions ? [...d.themeOptions] : undefined,
      })),
      estCost: base?.estCost || '~1.1tr/ngày',
      totalTripEst: base?.totalTripEst || '~3.1tr / ng',
      vibe,
      votes: [currentUser],
      dislikes: [],
    };

    setProposals((prev) => [...prev, newProposal]);
    setSelectedProposalKey(nextKey);
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'user',
        name: currentUser,
        time: 'Vừa xong',
        text: `@TripMate Góp ý hướng đi: ${raw}`,
      },
      {
        id: Date.now() + 1,
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        text: `${vibe} Mình đã thêm "${title}" vào danh sách hướng đi tổng thể để cả nhóm vote nhé!`,
      },
    ]);
  };

  const handleSuggestDayTheme = (
    proposalKey: string,
    dayNum: number,
    feedback: string
  ) => {
    const raw = feedback.trim();
    if (!raw || activeRole === 'guest') return;
    const isModification =
      /sửa|đổi|thêm|giảm|nhẹ|rẻ|biển|chay|nghỉ|muốn|thích|không|ưu tiên/i.test(raw);
    const themeTitle = isModification
      ? `Chủ đề theo ý ${currentUser}`
      : raw;
    const mainMission = `@TripMate đã xem xét góp ý của ${currentUser} ("${raw}") — điều chỉnh chủ đề & nhịp tham quan Ngày ${dayNum} phù hợp hơn để cả nhóm bình chọn.`;

    const newTheme: MacroDayThemeOption = {
      id: `theme-ai-${dayNum}-${Date.now()}`,
      themeTitle,
      mainMission,
      votes: [currentUser],
      dislikes: [],
    };

    setProposals((prev) =>
      prev.map((p) => {
        if (p.key !== proposalKey || !p.daysOverview) return p;
        return {
          ...p,
          daysOverview: p.daysOverview.map((d) => {
            if (d.day !== dayNum) return d;
            return {
              ...d,
              themeOptions: [...(d.themeOptions || []), newTheme],
              selectedThemeId: newTheme.id,
              title: `Ngày ${dayNum} · ${themeTitle}`,
              desc: mainMission,
            };
          }),
        };
      })
    );

    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'user',
        name: currentUser,
        time: 'Vừa xong',
        text: `@TripMate Góp ý Ngày ${dayNum}: ${raw}`,
      },
      {
        id: Date.now() + 1,
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        text: `${mainMission} Mình đã thêm lựa chọn này vào Ngày ${dayNum} để cả nhóm vote tiếp nhé!`,
      },
    ]);
  };

  const handleConfirmProposal = (opt: ProposalOption) => {
    if (activeRole !== 'host') return;
    if (isLoggedIn && activeTripId && activePlanId && !activeTripId.startsWith('trip-')) {
      tripApi.lockMacroPlan(activeTripId, activePlanId, { macro_locked: true }).catch((err) => {
        showNotice(err instanceof ApiError ? err.message : 'Không thể khóa hướng đi trên máy chủ.', 'error');
      });
    }
    setSelectedProposalKey(opt.key);
    setPlanStage('detailed');
    syncLiveRoomState({ plan_stage: 'detailed' });
    setActiveDayTab('overview');
    if (day1Stops.length === 0) {
      const preset = getDestinationSamplePreset(
        activeTrip.destination || tripTitle.split('·')[0].trim()
      );
      const fallbackStops =
        INITIAL_REVEALED_STOPS.length > 0
          ? INITIAL_REVEALED_STOPS
          : preset?.day1Stops || [];
      setDay1Stops(fallbackStops);
      if (fallbackStops[0]) setActiveStopId(fallbackStops[0].id);
    }
    setPlanVersionLabel('v1 VOTING');

    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        isSystemEvent: true,
        text: `Đã chốt hướng đi chính (${opt.title}) · Mở danh sách điểm dừng chi tiết để cả nhóm chọn quán.`,
      },
    ]);
  };

  const handleVote = (stopId: string, type: 'up' | 'down' | 'heart') => {
    if (type === 'heart') {
      setCurrentStopsForActiveDay((prev) =>
        prev.map((s) => (s.id === stopId ? { ...s, hearts: s.hearts + 1 } : s))
      );
      return;
    }

    setCurrentStopsForActiveDay((prev) =>
      prev.map((stop) => {
        if (stop.id !== stopId) return stop;
        if (type === 'up') {
          const alreadyVoted = stop.voters.includes(currentUser);
          if (alreadyVoted) return stop;
          return {
            ...stop,
            votesUp: stop.votesUp + 1,
            voters: [...stop.voters, currentUser],
          };
        } else {
          const nextDown = stop.votesDown + 1;
          return { ...stop, votesDown: nextDown };
        }
      })
    );
  };

  const handleSuggestDestinations = (prefs: {
    vibe: string;
    duration: string;
    availableWindow: string;
    budget: string;
  }) => {
    const top3 = CURATED_DESTINATIONS.slice(0, 3);
    const durText = prefs.duration?.trim() || '3 ngày 2 đêm';
    const budgetText = prefs.budget?.trim() || '~4.5 triệu / người';
    const vibeText = prefs.vibe?.trim() || 'Linh hoạt theo nhóm';
    const scheduleCalc = computeSuggestedSchedule(durText, prefs.availableWindow);
    setSuggestedDestinations(top3);
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'user',
        name: 'An (Trưởng nhóm)',
        time: '09:01',
        text: `@TripMate Cả nhóm đã chốt ý kiến ban đầu nhưng hiện chưa có điểm đến cụ thể (thời gian ${durText}${prefs.availableWindow ? `, có thể đi ${prefs.availableWindow}` : ''}, ngân sách ${budgetText}, phong cách ${vibeText}). @TripMate tính ngày giờ và gợi ý điểm đến giúp nhé!`,
      },
      {
        id: Date.now() + 1,
        sender: 'concierge',
        name: '@TripMate',
        time: '09:01',
        text: `Mình nhận thấy nhóm chưa chốt điểm đến. ${scheduleCalc} Đồng thời mình đã đưa 3 địa điểm gợi ý (${top3.map((d) => d.name).join(', ')}) lên bảng bên phải để cả nhóm chọn!`,
      },
    ]);
  };

  const handleSelectSuggestedDestination = (dest: Destination) => {
    setSuggestedDestinations([]);
    handleCreateMacroProposals({
      destination: dest.name,
      duration: dest.suggestedDuration || '3 ngày 2 đêm',
      availableWindow: '',
      budget: '~4.5 triệu / người',
      theme: dest.tag,
    });
  };

  const handleReactCandidate = (stopId: string, candidateId: string, reaction: 'like' | 'dislike') => {
    if (activeRole === 'guest') return;
    if (reaction === 'like') {
      setCurrentStopsForActiveDay((prev) =>
        prev.map((stop) => {
          if (stop.id !== stopId || !stop.candidates) return stop;
          const updatedCands = stop.candidates.map((cand) => {
            if (cand.id === candidateId) {
              const nextVotes = cand.votes.includes(currentUser) ? cand.votes : [...cand.votes, currentUser];
              return { ...cand, votes: nextVotes, dislikes: (cand.dislikes || []).filter((v) => v !== currentUser) };
            }
            return { ...cand, votes: cand.votes.filter((v) => v !== currentUser) };
          });
          const winner = updatedCands.find((c) => c.id === candidateId);
          return {
            ...stop,
            candidates: updatedCands,
            selectedCandidateId: candidateId,
            name: winner ? winner.name : stop.name,
            address: winner ? winner.address : stop.address,
            cost: winner ? winner.cost : stop.cost,
            image: winner?.image || stop.image,
            desc: winner ? winner.desc : stop.desc,
            lat: winner ? winner.lat : stop.lat,
            lng: winner ? winner.lng : stop.lng,
            dishes: winner?.dishes || stop.dishes,
            votesUp: Math.max(stop.votesUp, winner?.votes.length || 1),
          };
        })
      );
      return;
    }

    // Dislike -> @TripMate updates BOTH middle panel AND chat!
    let dislikedName = '';
    let replacementName = '';
    setCurrentStopsForActiveDay((prev) =>
      prev.map((stop) => {
        if (stop.id !== stopId || !stop.candidates) return stop;
        const targetCand = stop.candidates.find((c) => c.id === candidateId);
        dislikedName = targetCand?.name || 'phương án này';
        const otherCand = stop.candidates.find((c) => c.id !== candidateId);
        let updatedCands = stop.candidates.map((cand) =>
          cand.id === candidateId
            ? {
                ...cand,
                votes: cand.votes.filter((v) => v !== currentUser),
                dislikes: [...new Set([...(cand.dislikes || []), currentUser])],
              }
            : cand
        );
        let nextWinner = otherCand;
        if (!nextWinner && stop.backupPool && stop.backupPool.length > 0) {
          const bk = stop.backupPool[0];
          const extraCand = {
            id: `cand-agent-${Date.now()}`,
            name: bk.name,
            categoryTag: '@TripMate gợi ý thay',
            categoryColor: 'bg-moss text-white',
            address: bk.address,
            cost: bk.cost || '90.000đ',
            image: bk.image || stop.image,
            desc: bk.reason,
            lat: bk.lat,
            lng: bk.lng,
            votes: [],
            hearts: 0,
          };
          updatedCands = [...updatedCands, extraCand];
          nextWinner = extraCand;
        }
        replacementName = nextWinner?.name || 'phương án khác gần đó';
        return {
          ...stop,
          candidates: updatedCands,
          selectedCandidateId: nextWinner?.id || stop.selectedCandidateId,
          name: nextWinner?.name || stop.name,
          desc: nextWinner?.desc || stop.desc,
          cost: nextWinner?.cost || stop.cost,
          image: nextWinner?.image || stop.image,
          agentUpdateNote: `@TripMate đã ghi nhận ${currentUser} không thích "${dislikedName}" và chuyển ưu tiên sang "${replacementName}" trên bảng để cả nhóm xem.`,
        };
      })
    );

    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        text: `Mình thấy ${currentUser} chọn Không thích "${dislikedName}". Mình đã cập nhật lại bảng giữa sang "${replacementName}" để cả nhóm nắm tình hình và điều chỉnh nếu cần nhé!`,
      },
    ]);
  };

  const voteCandidateInList = (stopId: string, candidateId: string) => {
    handleReactCandidate(stopId, candidateId, 'like');
  };

  const confirmStopInList = (stopId: string) => {
    setCurrentStopsForActiveDay((prev) => {
      const updated = prev.map((s) =>
        s.id === stopId
          ? {
              ...s,
              isSlotConfirmed: true,
              status: 'SELECTED_AFTER_VOTE' as const,
              votesUp: Math.max(s.votesUp, 2),
            }
          : s
      );

      if (activeDayTab === 'day1') {
        const currentLen = updated.length;
        if (currentLen < ALL_DAY_1_STOPS.length) {
          const nextStop = ALL_DAY_1_STOPS[currentLen];
          setActiveStopId(nextStop.id);
          return [...updated, nextStop];
        }
      } else if (activeDayTab === 'day2' && updated.length < ALL_DAY_2_STOPS.length) {
        const nextStop = ALL_DAY_2_STOPS[updated.length];
        setActiveStopId(nextStop.id);
        return [...updated, nextStop];
      } else if (activeDayTab === 'day3' && updated.length < ALL_DAY_3_STOPS.length) {
        const nextStop = ALL_DAY_3_STOPS[updated.length];
        setActiveStopId(nextStop.id);
        return [...updated, nextStop];
      }
      return updated;
    });
  };

  const handleFinalLock = () => {
    if (activeRole !== 'host' || isFinalLocked) return;
    if (isLoggedIn && activeTripId && activePlanId && !activeTripId.startsWith('trip-')) {
      tripApi.finalLockPlan(activeTripId, activePlanId, { final_locked: true }).catch((err) => {
        showNotice(err instanceof ApiError ? err.message : 'Không thể khóa lịch cuối trên máy chủ.', 'error');
      });
    }

    const finalizeList = (list: Stop[]): Stop[] =>
      list.map((s) => ({
        ...s,
        isSlotConfirmed: true,
        status: s.status === 'SKIPPED_ON_TRIP' ? 'SKIPPED_ON_TRIP' : 'FINALIZED_LOCKED',
      }));

    const fullD1 = finalizeList(day1Stops.length > 0 ? day1Stops : ALL_DAY_1_STOPS);
    const fullD2 = finalizeList(day2Stops.length > 0 ? day2Stops : ALL_DAY_2_STOPS);
    const fullD3 = finalizeList(day3Stops.length > 0 ? day3Stops : ALL_DAY_3_STOPS);

    setDay1Stops(fullD1);
    setDay2Stops(fullD2);
    setDay3Stops(fullD3);
    setPlanStage('finalized');
    setIsFinalLocked(true);
    setPlanVersionLabel('Bản 2 · Đã chốt');

    setVersionHistory((prev) => {
      if (prev.some((v) => v.version === 'v2')) return prev;
      const resolvedV1 = prev.map((v) =>
        v.version === 'v1'
          ? {
              ...v,
              day1Summary: fullD1.map((s) => ({
                name: s.name,
                time: s.time,
                status: 'SELECTED_AFTER_VOTE' as const,
              })),
              rejectedCandidates: [
                'Madam Khánh (ít phiếu hơn Bánh Mì Phượng)',
                'Cao Lầu Bà Bé (Bếp Cuốn được chọn nhờ có thực đơn chay)',
                'Bãi biển An Bàng chiều N1 (ngoài cụm 2.5km, chuyển sang chiều N2)',
              ],
            }
          : v
      );
      return [
        ...resolvedV1,
        {
          version: 'v2',
          stageLabel: 'Khóa lịch trình cuối trước chuyến đi',
          status: 'FINALIZED',
          createdAt: 'Trước giờ đi · Trưởng nhóm An xác nhận',
          note: 'Đóng băng Bản 1 thành Bản 2 cố định (12 điểm dừng trong 3 ngày), mở khóa xuất tài liệu PDF và tệp lịch .ics.',
          day1Summary: fullD1.map((s) => ({
            name: s.name,
            time: s.time,
            status: 'FINALIZED_LOCKED',
          })),
        },
      ];
    });

    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'concierge',
        name: 'TripMate',
        time: '12:00',
        isSystemEvent: true,
        text: 'Đã chốt Lịch Trình Cuối (Bản 2). Dữ liệu được lưu cố định và mở khóa xuất PDF / tệp lịch .ics.',
      },
    ]);
  };

  const triggerRainAdaptation = () => {
    setWeatherAlert('24°C · Mưa dông 15:30');
    setActiveDayTab('day1');
    setPlanStage('finalized');
    setIsFinalLocked(true);
    setPlanVersionLabel('Bản 3 · Đổi lúc mưa');

    setDay1Stops((prev) => {
      const base = prev.length >= 5 ? prev : ALL_DAY_1_STOPS;
      if (base.some((s) => s.id === 'stop-4-adapted')) return base;
      const result: Stop[] = [];
      for (const s of base) {
        if (s.id === 'stop-4') {
          result.push({
            ...s,
            status: 'SKIPPED_ON_TRIP',
            categoryTag: 'BỎ QUA · MƯA 15:30',
            isSwapped: true,
          });
          result.push({
            id: 'stop-4-adapted',
            name: 'Nhà Cổ Tấn Ký & Thưởng Trà Trong Nhà',
            time: '14:45 - 16:45',
            category: 'indoor',
            categoryTag: 'THAY THẾ TRONG NHÀ · Bản 3',
            categoryColor: 'bg-moss text-white',
            address: '101 Nguyễn Thái Học, Minh An, Hội An',
            cost: '95.000đ',
            image: '/assets/img-stops/photo-f196906153.webp',
            desc: 'Không gian gỗ 200 năm kín gió, thưởng trà nóng trong nhà tránh trọn cơn mưa dông lúc 15:30 (cách cụm cũ 300m).',
            lat: 15.8768,
            lng: 108.3279,
            transitFromPrev: { distance: '0.3 km', duration: '4 phút', mode: 'Đi bộ dưới hiên nhà cổ', haversineOk: true },
            votesUp: 3,
            votesDown: 0,
            hearts: 3,
            voters: ['An', 'Minh', 'Huyền'],
            isSwapped: true,
            isSlotConfirmed: true,
            status: 'ADAPTED_ON_TRIP',
            replacedFromName: s.name,
            adaptationReason: 'Mưa dông lúc 15:30 trùng khung giờ sân thượng ngoài trời → Giữ nguyên Bản 2 và tạo Bản 3 chèn Nhà Cổ Tấn Ký (cách 300m).',
            backupPool: s.backupPool?.filter((b) => !b.name.includes('Tấn Ký')),
          });
        } else {
          result.push({
            ...s,
            status: s.status === 'SKIPPED_ON_TRIP' ? 'SKIPPED_ON_TRIP' : 'ONGOING_ACTIVE',
          });
        }
      }
      return result;
    });

    setActiveStopId('stop-4-adapted');

    setVersionHistory((prev) => {
      if (prev.some((v) => v.version === 'v3')) return prev;
      return [
        ...prev,
        {
          version: 'v3',
          stageLabel: 'Thích ứng thời tiết · Đổi điểm 15:30',
          status: 'ONGOING',
          createdAt: '15:25 · Trong chuyến đi',
          note: 'Nhân bản từ Bản 2: không xóa lịch sử cũ, đánh dấu chặng sân thượng là Bỏ qua và thêm Nhà Cổ Tấn Ký (Đã thay thế).',
          day1Summary: [
            { name: 'Ga Đà Nẵng → Hội An', time: '08:00 - 09:15', status: 'FINALIZED_LOCKED' },
            { name: 'Bánh Mì Phượng (Không cay)', time: '09:30 - 10:30', status: 'FINALIZED_LOCKED' },
            { name: 'Hội Quán Quảng Đông', time: '10:45 - 12:00', status: 'FINALIZED_LOCKED' },
            { name: 'Bếp Cuốn Hội An (Mặn & Chay)', time: '12:15 - 14:15', status: 'FINALIZED_LOCKED' },
            { name: 'Faifo Coffee Sân Thượng (Ngoài trời)', time: '14:45 - 16:45', status: 'SKIPPED_ON_TRIP' },
            { name: 'Nhà Cổ Tấn Ký & Trà Đạo (Trong nhà · Bản 3)', time: '14:45 - 16:45', status: 'ADAPTED_ON_TRIP' },
            { name: 'Đêm Hoa Đăng Sông Hoài', time: '18:15 - 20:30', status: 'ONGOING_ACTIVE' },
          ],
          skippedNames: ['Faifo Coffee Sân Thượng (14:45–16:45 · Ngoài trời)'],
          adaptedNames: ['Nhà Cổ Tấn Ký & Thưởng Trà Trong Nhà (cách 300m)'],
        },
      ];
    });
  };

  const handleSelectBackupReplacement = (stopId: string, opt: BackupOption) => {
    setCurrentStopsForActiveDay((prev) =>
      prev.map((s) =>
        s.id === stopId
          ? {
              ...s,
              name: opt.name,
              address: opt.address,
              desc: opt.reason,
              lat: opt.lat,
              lng: opt.lng,
              image: opt.image || s.image,
              cost: opt.cost || s.cost,
              isSwapped: true,
              isSlotConfirmed: true,
              status: isFinalLocked ? 'ADAPTED_ON_TRIP' : 'SELECTED_AFTER_VOTE',
            }
          : s
      )
    );
    if (isFinalLocked) setPlanVersionLabel('v3 ONGOING');
    setBackupModalStop(null);
  };

  const handleFetchMoreOptions = (stopId: string, preferenceNote: string) => {
    const newOption: BackupOption = {
      name: `Trà Thư Quán Yên Tĩnh (${preferenceNote.slice(0, 28)})`,
      address: '62 Phan Châu Trinh, Minh An, Hội An',
      reason: `Gợi ý bổ sung theo yêu cầu mới: "${preferenceNote}", nằm cách trung tâm phố cổ 400m có điều hòa và mái che.`,
      lat: 15.8788,
      lng: 108.3320,
      image: '/assets/img-stops/photo-f196847144.webp',
      cost: '85.000đ',
      isIndoorBackup: true,
    };
    setCurrentStopsForActiveDay((prev) =>
      prev.map((s) =>
        s.id === stopId
          ? {
              ...s,
              backupPool: [...(s.backupPool || []), newOption],
            }
          : s
      )
    );
    setBackupModalStop((prev) =>
      prev && prev.id === stopId
        ? { ...prev, backupPool: [...(prev.backupPool || []), newOption] }
        : prev
    );
  };

  const handleExportIcs = () => {
    void exportItineraryIcs(
      [...day1Stops, ...day2Stops, ...day3Stops],
      tripTitle,
      activeTripId,
      activeTrip.startDate
    );
  };

  const handleExportPdf = () => {
    void exportItineraryPdf(activeTripId, tripTitle);
  };

  const handleSendChat = (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputMsg.trim()) return;
    handleSendPrompt(inputMsg);
    setInputMsg('');
  };

  const handleEmitTyping = useCallback(() => {
    const now = Date.now();
    if (now - lastTypingSentRef.current < 1500) return;
    lastTypingSentRef.current = now;
    roomWsClient.send({
      type: 'typing',
      payload: { name: userProfile.fullName || currentUser },
    });
  }, [userProfile.fullName, currentUser]);

  const handleSendPrompt = (text: string) => {
    lastTypingSentRef.current = 0;
    const clientMsgId = `cmsg-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const displaySender = userProfile.fullName || currentUser;
    const lower = text.toLowerCase();
    const mentionsAgent = lower.includes('@tripmate') || lower.includes('@agent');
    const isLiveRoom = Boolean(
      isLoggedIn && activeTripId && !activeTripId.startsWith('trip-') && activeTripId !== 'empty-room'
    );

    if (isLiveRoom) {
      setMessages((prev) => [
        ...prev,
        { id: Date.now(), clientMsgId, sender: 'user', name: displaySender, time: 'Vừa xong', text },
      ]);
      if (mentionsAgent) {
        setIsConciergeTyping(true);
        setAgentLiveStatus('Đang kết nối @TripMate AI...');
      }

      tripApi
        .sendChatMessage(activeTripId, {
          content: text,
          role: 'USER',
          message_type: 'CHAT',
          metadata: { author_name: displaySender, client_msg_id: clientMsgId },
        })
        .then((savedMsg) => {
          if (!mentionsAgent) return;
          const inputFilter = (savedMsg.metadata?.input_filter ?? null) as Record<string, unknown> | null;
          const decision = typeof inputFilter?.decision === 'string' ? inputFilter.decision : '';
          const aiEnqueued = Boolean(inputFilter?.ai_enqueued);
          const taskType = typeof inputFilter?.task_type === 'string' ? inputFilter.task_type : '';

          if (decision === 'NEEDS_CLARIFICATION') {
            setIsConciergeTyping(false);
            setAgentLiveStatus('');
            return;
          }

          if (aiEnqueued) {
            setAgentLiveStatus(
              taskType === 'GENERATE_PLAN'
                ? '@TripMate AI đang lập lịch trình cho nhóm...'
                : '@TripMate AI đang soạn câu trả lời...'
            );
            return;
          }

          // Fallback to real SSE streaming when GatewayInputFilter did not enqueue a worker task
          const cleanPrompt = text.replace(/@tripmate|@agent/gi, '').trim() || text.trim();
          const streamMsgId = Date.now() + 1;
          let accumulated = '';
          setAgentLiveStatus('@TripMate AI đang phản hồi trực tiếp...');
          tripApi
            .streamAiChat(
              {
                prompt: cleanPrompt,
                eventId: activeTripId,
                destination: prepState.dest.trim() || activeTrip.destination || undefined,
              },
              {
                onToken: (token) => {
                  accumulated += token;
                  setIsConciergeTyping(false);
                  setMessages((prev) => {
                    const exists = prev.some((m) => m.id === streamMsgId);
                    if (exists) {
                      return prev.map((m) => (m.id === streamMsgId ? { ...m, text: accumulated } : m));
                    }
                    return [
                      ...prev,
                      {
                        id: streamMsgId,
                        sender: 'concierge',
                        name: '@TripMate',
                        time: 'Vừa xong',
                        text: accumulated,
                      },
                    ];
                  });
                },
                onDone: () => {
                  setIsConciergeTyping(false);
                  setAgentLiveStatus('');
                },
                onError: (detail) => {
                  setIsConciergeTyping(false);
                  setAgentLiveStatus('');
                  showNotice(`@TripMate AI gặp lỗi: ${detail}`, 'error');
                },
              }
            )
            .catch((err) => {
              setIsConciergeTyping(false);
              setAgentLiveStatus('');
              showNotice(
                err instanceof ApiError
                  ? `@TripMate AI gặp lỗi: ${err.message}`
                  : 'Không thể kết nối luồng phản hồi @TripMate AI.',
                'error'
              );
            });
        })
        .catch((err) => {
          if (mentionsAgent) {
            setIsConciergeTyping(false);
            setAgentLiveStatus('');
          }
          showNotice(
            err instanceof ApiError ? `Gửi tin nhắn thất bại: ${err.message}` : 'Không thể đồng bộ tin nhắn.',
            'error'
          );
        });
      return;
    }

    if (mentionsAgent && lower.includes('mưa') && lower.includes('15:30')) {
      setMessages((prev) => [
        ...prev,
        { id: Date.now(), clientMsgId, sender: 'user', name: displaySender, time: '15:24', text },
        {
          id: Date.now() + 1,
          sender: 'concierge',
          name: '@TripMate',
          time: '15:25',
          text: 'Phát hiện chặng Faifo Coffee Sân Thượng (14:45–16:45) là không gian mở. Hệ thống gợi ý đổi sang Nhà Cổ Tấn Ký & Trà Đạo (Indoor, cách 300m) theo luồng nhân bản v2 → v3.',
          actionType: 'rain-swap',
        },
      ]);
      return;
    }

    setMessages((prev) => [
      ...prev,
      { id: Date.now(), clientMsgId, sender: 'user', name: displaySender, time: 'Vừa xong', text },
    ]);

    if (mentionsAgent) {
      consumeAgentTokens(900);
      const readyCount = Object.values(readyMembers).filter(Boolean).length;
      const totalReady = Object.keys(readyMembers).length;
      const allReady = readyCount === totalReady;
      const forceReadyFromChat =
        lower.includes('chốt luôn') || lower.includes('ready luôn') || lower.includes('bắt đầu luôn');

      // Read recent chat messages + middle panel state together
      const recentUserText = messages
        .filter((m) => m.sender === 'user')
        .slice(-6)
        .map((m) => m.text)
        .join(' ')
        .toLowerCase();

      const knownPlaces = [
        { key: 'hội an', label: 'Phố Cổ Hội An' },
        { key: 'đà lạt', label: 'Đà Lạt' },
        { key: 'nha trang', label: 'Nha Trang' },
        { key: 'phú quốc', label: 'Phú Quốc' },
        { key: 'đà nẵng', label: 'Đà Nẵng' },
        { key: 'vịnh hạ long', label: 'Vịnh Hạ Long' },
        { key: 'tràng an', label: 'Tràng An Ninh Bình' },
        { key: 'kyoto', label: 'Kyoto' },
        { key: 'singapore', label: 'Singapore' },
      ];
      const detectedChatPlace = !lower.includes('chưa biết đi đâu')
        ? knownPlaces.find((p) => lower.includes(p.key) || recentUserText.includes(p.key))?.label || ''
        : '';
      const effectiveDest = prepState.dest.trim() || detectedChatPlace;
      const effectiveDays =
        prepState.days.trim() ||
        (recentUserText.includes('2n1đ') || recentUserText.includes('2 ngày')
          ? '2 ngày 1 đêm'
          : recentUserText.includes('3n2đ') || recentUserText.includes('3 ngày')
          ? '3 ngày 2 đêm'
          : '');
      const effectiveBudget =
        prepState.budget.trim() ||
        (recentUserText.match(/(\d+(?:[.,]\d+)?\s*(?:tr|triệu))/i)?.[1]
          ? `~${recentUserText.match(/(\d+(?:[.,]\d+)?\s*(?:tr|triệu))/i)?.[1]} / người`
          : '');

      if (detectedChatPlace && !prepState.dest.trim()) {
        setPrepState((p) => ({
          ...p,
          dest: detectedChatPlace,
          days: p.days || effectiveDays,
          budget: p.budget || effectiveBudget,
        }));
      }

      const isGeneralIntentAsk =
        lower.includes('bắt đầu') ||
        lower.includes('tiếp theo') ||
        lower.includes('làm gì') ||
        lower.includes('bước nào') ||
        lower.includes('trạm nào') ||
        lower.includes('đến đâu') ||
        lower.includes('xem giúp') ||
        lower.includes('tìm lịch') ||
        lower.includes('lên lịch') ||
        lower.includes('gợi ý') ||
        forceReadyFromChat;

      // Stage 1: Preparation ('empty')
      if (planStage === 'empty' && (isGeneralIntentAsk || lower.includes('đi đâu'))) {
        if (!allReady && !forceReadyFromChat && !lower.includes('đi đâu')) {
          setIsConciergeTyping(true);
          setTimeout(() => {
            setIsConciergeTyping(false);
            setMessages((prev) => [
              ...prev,
              {
                id: Date.now() + 1,
                sender: 'concierge',
                name: '@TripMate',
                time: 'Vừa xong',
                text: `Đang ở Bước Chuẩn bị (${readyCount}/${totalReady} đã sẵn sàng${effectiveDest ? ` · Điểm đến: ${effectiveDest}` : ' · Chưa chốt điểm đến'}). Hãy bấm "Xác nhận sẵn sàng" ở bảng giữa hoặc nhắn "@TripMate chốt luôn và bắt đầu tìm" để mình chạy bước tạo hướng đi / gợi ý nơi đến nhé!`,
              },
            ]);
          }, 400);
          return;
        }

        if (forceReadyFromChat) {
          setReadyMembers({ An: true, Minh: true, 'Huyền': true });
        }

        setIsConciergeTyping(true);
        setTimeout(() => {
          setIsConciergeTyping(false);
          if (!effectiveDest) {
            const top3 = CURATED_DESTINATIONS.slice(0, 3);
            const scheduleCalc = computeSuggestedSchedule(effectiveDays, prepState.availableWindow);
            setSuggestedDestinations(top3);
            setMessages((prev) => [
              ...prev,
              {
                id: Date.now() + 1,
                sender: 'concierge',
                name: '@TripMate',
                time: 'Vừa xong',
                text: `Đang ở Bước Chuẩn bị: mình đọc cả bảng giữa và đoạn chat thấy nhóm chưa chốt điểm đến. ${scheduleCalc} Mình đã đưa 3 điểm gợi ý (${top3.map((d) => d.name).join(', ')}) lên bảng ở giữa để cả nhóm chọn!`,
              },
            ]);
          } else {
            handleCreateMacroProposals({
              destination: effectiveDest,
              duration: effectiveDays || '3 ngày 2 đêm',
              availableWindow: prepState.availableWindow.trim(),
              budget: effectiveBudget || '~4.5 triệu / người',
              theme: prepState.theme.trim() || 'Linh hoạt',
            });
          }
        }, 450);
        return;
      }

      // Stage 2: Macro Plan ('proposals')
      if (planStage === 'proposals' && (isGeneralIntentAsk || lower.includes('chốt'))) {
        const leading = proposals.reduce(
          (best, cur) => ((cur.votes?.length || 0) > (best.votes?.length || 0) ? cur : best),
          proposals[0]
        );
        if (leading && (lower.includes('chốt') || lower.includes('xác nhận')) && activeRole === 'host') {
          handleConfirmProposal(leading);
          return;
        }
        setIsConciergeTyping(true);
        setTimeout(() => {
          setIsConciergeTyping(false);
          setMessages((prev) => [
            ...prev,
            {
              id: Date.now() + 1,
              sender: 'concierge',
              name: '@TripMate',
              time: 'Vừa xong',
              text: `Đang ở Bước Chọn hướng đi lớn (Macro Plan). Hướng đang dẫn đầu là "${leading?.title}" (${leading?.votes?.length || 0}/3 phiếu). Nhấn "Chọn hướng đi này" trên bảng giữa hoặc nhắn "@TripMate chốt hướng này" để mở lịch chi tiết từng trạm.`,
            },
          ]);
        }, 400);
        return;
      }

      // Stage 3: Detailed Stops ('detailed') — modify active stop or report exact stop/day context
      if (
        planStage === 'detailed' &&
        (lower.includes('đổi quán') ||
          lower.includes('thêm quán') ||
          lower.includes('thay điểm') ||
          lower.includes('thoáng hơn') ||
          lower.includes('gần sông'))
      ) {
        const cleanReq = text.replace(/@tripmate|@agent/gi, '').trim();
        handleAddCustomCandidate(activeStopId, { name: cleanReq, desc: '', cost: '' });
        return;
      }

      if (planStage === 'detailed' && isGeneralIntentAsk) {
        const activeList =
          activeDayTab === 'day2' ? day2Stops : activeDayTab === 'day3' ? day3Stops : day1Stops;
        const currentStop = activeList.find((s) => s.id === activeStopId) || activeList[0];
        const confirmedCount = activeList.filter((s) => s.isSlotConfirmed).length;
        const dayLabel =
          activeDayTab === 'day1'
            ? 'Ngày 1'
            : activeDayTab === 'day2'
            ? 'Ngày 2'
            : activeDayTab === 'day3'
            ? 'Ngày 3'
            : 'Tổng Quan';
        setIsConciergeTyping(true);
        setTimeout(() => {
          setIsConciergeTyping(false);
          setMessages((prev) => [
            ...prev,
            {
              id: Date.now() + 1,
              sender: 'concierge',
              name: '@TripMate',
              time: 'Vừa xong',
              text: `Đang ở Bước Chọn từng trạm (${dayLabel} · ${confirmedCount}/${activeList.length} trạm đã chốt). Trạm đang xem: ${currentStop?.time || ''} · "${currentStop?.name || ''}". Bạn có thể bấm Thích/Không thích hoặc góp ý ở bảng giữa, hoặc nhắn "@TripMate đổi quán..." ngay tại đây.`,
            },
          ]);
        }, 400);
        return;
      }

      if (planStage === 'finalized' && isGeneralIntentAsk) {
        setIsConciergeTyping(true);
        setTimeout(() => {
          setIsConciergeTyping(false);
          setMessages((prev) => [
            ...prev,
            {
              id: Date.now() + 1,
              sender: 'concierge',
              name: '@TripMate',
              time: 'Vừa xong',
              text: `Đang ở Bước Đã khóa lịch trình (${planVersionLabel}). Cả nhóm có thể tải PDF hoặc tệp .ics ở tab Tổng Quan, hoặc nhắn "@TripMate mưa lúc 15:30 đổi quán" khi thời tiết thay đổi.`,
            },
          ]);
        }, 400);
        return;
      }

      setAgentLiveStatus('Đang tra chuyến bay, khách sạn & ngữ cảnh nhóm...');
      setIsConciergeTyping(true);
      setTimeout(() => {
        setIsConciergeTyping(false);

        if (lower.includes('vé') || lower.includes('bay') || lower.includes('chuyến bay')) {
          setMessages((prev) => [
            ...prev,
            {
              id: Date.now() + 1,
              sender: 'concierge',
              name: '@TripMate',
              time: 'Vừa xong',
              text: `Mình đã lọc 3 cặp vé khứ hồi (${flightInfo.fromCity} → ${flightInfo.toAirport}, ${flightInfo.departDate} – ${flightInfo.returnDate}) khớp giờ xe đón cả nhóm:`,
              agentTrace: [
                `Quét lịch bay xuất phát từ ${userProfile.homeCity} khớp khung giờ đến Đà Nẵng`,
                'Kiểm tra giá vé khứ hồi và điều kiện hành lý ký gửi cho 3 người',
              ],
              flightOptions: SAMPLE_FLIGHT_OPTIONS,
            },
          ]);
          return;
        }

        if (lower.includes('khách sạn') || lower.includes('phòng') || lower.includes('lưu trú') || lower.includes('nhà nghỉ')) {
          setMessages((prev) => [
            ...prev,
            {
              id: Date.now() + 1,
              sender: 'concierge',
              name: '@TripMate',
              time: 'Vừa xong',
              text: 'Mình đã tìm 3 khách sạn và nơi nghỉ cách trục đi bộ Phố Cổ dưới 600m, cho gửi đồ sớm và có bữa sáng món chay riêng:',
              agentTrace: [
                'Lọc chỗ ở bán kính ≤ 600m quanh Phố Cổ Hội An',
                'Kiểm tra đánh giá sạch sẽ và thực đơn ăn sáng chay không cay',
              ],
              hotelOptions: SAMPLE_HOTEL_OPTIONS,
            },
          ]);
          return;
        }

        const reply =
          lower.includes('ngày') || lower.includes('lịch rảnh') || lower.includes('sắp xếp')
            ? 'Dựa theo thời gian rảnh của cả nhóm, khung ngày giờ tối ưu nhất là Thứ Sáu 12/12 (bay sáng 06:30) – Chủ Nhật 14/12 (về 16:15), vừa đủ 3 ngày 2 đêm và tránh kẹt giờ cao điểm.'
            : lower.includes('lưu ý') || lower.includes('chay') || lower.includes('ớt') || lower.includes('cay') || lower.includes('dị ứng')
            ? 'Đã ghi nhận lưu ý ăn uống & sức khỏe của nhóm vào hồ sơ chuyến đi! Khi gợi ý quán ăn, @TripMate sẽ ưu tiên địa điểm phục vụ được cho mọi thành viên (ví dụ tách riêng gia vị cay hoặc có thực đơn riêng).'
            : lower.includes('2.5km') || lower.includes('bán kính') || lower.includes('đi bộ') || lower.includes('xa') || lower.includes('khoảng cách')
            ? 'Toàn bộ các điểm ăn sáng, tham quan, ăn trưa và thưởng trà trong trung tâm Phố Cổ đều nằm trong bán kính ≤ 0.8km (di chuyển 5–10 phút, tối ưu quãng đường).'
            : lower.includes('ngân sách') || lower.includes('giá') || lower.includes('tiền')
            ? 'Chi phí ăn uống & vé tham quan dự kiến ~3.200.000đ/người (tách riêng khỏi vé máy bay và phòng nghỉ).'
            : lower.includes('giờ') || lower.includes('dự phòng') || lower.includes('nắng')
            ? 'Mỗi chặng ngoài trời buổi chiều đều gắn sẵn rổ 3 điểm thay thế có mái che (Nhà Cổ Tấn Ký, Xưởng Gốm Trà Lụa, Bảo tàng Trần Phú) cách chỉ 300–350m.'
            : 'Đã ghi nhận yêu cầu của nhóm! Bạn có thể hỏi @TripMate về tìm vé máy bay, tìm khách sạn gần trung tâm, tính ngày giờ phù hợp hoặc ghi chú ăn uống.';

        setMessages((prev) => [
          ...prev,
          {
            id: Date.now() + 1,
            sender: 'concierge',
            name: '@TripMate',
            time: 'Vừa xong',
            text: reply,
            agentTrace: [
              'Đọc ngữ cảnh 6 tin nhắn gần nhất & hồ sơ sở thích thành viên',
              'Đối chiếu dữ liệu điểm dừng, quãng đường và ràng buộc đã lưu',
            ],
          },
        ]);
      }, 500);
    }
  };

  const handleTogglePaneVisibility = (paneId: PaneId) => {
    setWorkspaceLayout((prev) => {
      const isHidden = prev.hiddenIds.includes(paneId);
      if (isHidden) {
        const nextHidden = prev.hiddenIds.filter((id) => id !== paneId);
        const alreadyDocked = prev.columns.some((c) => c.rows.some((r) => r.panes.includes(paneId)));
        const cols = alreadyDocked
          ? prev.columns
          : [
              ...prev.columns,
              {
                id: `col-${paneId}-${Date.now()}`,
                width: 30,
                rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }],
              },
            ];
        const totalW = cols.reduce((acc, c) => acc + c.width, 0) || 100;
        return {
          ...prev,
          columns: cols.map((c) => ({ ...c, width: (c.width / totalW) * 100 })),
          hiddenIds: nextHidden,
        };
      }

      const nextFloating = { ...prev.floating };
      delete nextFloating[paneId];
      const cleaned = prev.columns
        .map((c) => ({
          ...c,
          rows: c.rows
            .map((r) => {
              const p = r.panes.filter((x) => x !== paneId);
              return { ...r, panes: p, activeTab: p.includes(r.activeTab) ? r.activeTab : p[0] || r.activeTab };
            })
            .filter((r) => r.panes.length > 0),
        }))
        .filter((c) => c.rows.length > 0);
      const totalW = cleaned.reduce((acc, c) => acc + c.width, 0) || 100;
      return {
        ...prev,
        columns: cleaned.map((c) => ({ ...c, width: (c.width / totalW) * 100 })),
        hiddenIds: [...prev.hiddenIds, paneId],
        floating: nextFloating,
      };
    });
  };

  const handleTogglePaneFloat = (paneId: PaneId) => {
    setWorkspaceLayout((prev) => {
      if (prev.floating[paneId]) {
        const nextFloating = { ...prev.floating };
        delete nextFloating[paneId];
        const cols = [
          ...prev.columns,
          {
            id: `col-${paneId}-${Date.now()}`,
            width: 30,
            rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }],
          },
        ];
        const totalW = cols.reduce((acc, c) => acc + c.width, 0) || 100;
        return {
          ...prev,
          columns: cols.map((c) => ({ ...c, width: (c.width / totalW) * 100 })),
          floating: nextFloating,
        };
      }
      const cleaned = prev.columns
        .map((c) => ({
          ...c,
          rows: c.rows
            .map((r) => {
              const p = r.panes.filter((x) => x !== paneId);
              return { ...r, panes: p, activeTab: p.includes(r.activeTab) ? r.activeTab : p[0] || r.activeTab };
            })
            .filter((r) => r.panes.length > 0),
        }))
        .filter((c) => c.rows.length > 0);
      const totalW = cleaned.reduce((acc, c) => acc + c.width, 0) || 100;
      const nextZ = prev.topZ + 1;
      const offset = Object.keys(prev.floating).length * 28;
      return {
        ...prev,
        columns: cleaned.map((c) => ({ ...c, width: (c.width / totalW) * 100 })),
        floating: { ...prev.floating, [paneId]: { x: 260 + offset, y: 40 + offset, w: 460, h: 520, z: nextZ } },
        topZ: nextZ,
      };
    });
  };

  const handleApplyLayoutPreset = (preset: 'default' | 'stacked' | 'focus') => {
    if (preset === 'default') {
      setWorkspaceLayout(createDefaultWorkspaceLayout());
      return;
    }
    if (preset === 'focus') {
      setWorkspaceLayout({
        columns: [
          { id: 'col-chat', width: 34, rows: [{ id: 'row-chat', height: 100, panes: ['chat'], activeTab: 'chat' }] },
          { id: 'col-timeline', width: 66, rows: [{ id: 'row-timeline', height: 100, panes: ['timeline'], activeTab: 'timeline' }] },
        ],
        hiddenIds: ['map'],
        floating: {},
        topZ: 30,
      });
      return;
    }
    setWorkspaceLayout({
      columns: [
        { id: 'col-left', width: 38, rows: [{ id: 'row-stack', height: 100, panes: ['chat', 'map'], activeTab: 'chat' }] },
        { id: 'col-timeline', width: 62, rows: [{ id: 'row-timeline', height: 100, panes: ['timeline'], activeTab: 'timeline' }] },
      ],
      hiddenIds: [],
      floating: {},
      topZ: 30,
    });
  };

  const renderWorkspacePane = (paneId: PaneId, dockHeader?: PaneHeaderContext) => {
    if (paneId === 'chat') {
      return (
        <ChatPanel
          messages={messages}
          inputMsg={inputMsg}
          setInputMsg={setInputMsg}
          isConciergeTyping={isConciergeTyping}
          agentLiveStatus={agentLiveStatus}
          showAgentTrace={appSettings.showAgentTrace}
          onSendChat={handleSendChat}
          activeRole={activeRole}
          currentUser={currentUser}
          userAvatar={userProfile.avatar}
          members={activeTrip.members}
          onlineUserIds={onlineUserIds}
          typingUsers={typingUsers}
          onTyping={handleEmitTyping}
          onRequestJoin={() => {
            handleSimulateJoinRequest(currentUser, 'Xin tham gia thành viên để cùng bình chọn và thảo luận.');
            setIsInviteModalOpen(true);
          }}
          onTriggerRainAdaptation={triggerRainAdaptation}
          prepState={prepState}
          onSubmitTripPrep={(input) => {
            setPrepState((prev) => ({
              ...prev,
              dest: input.destination,
              days: input.duration,
              availableWindow: input.availableWindow || '',
              budget: input.budget,
              theme: input.theme,
            }));
            handleCreateMacroProposals(input);
          }}
          dockHeader={dockHeader}
        />
      );
    }

    if (paneId === 'timeline') {
      return (
        <TimelinePanel
          planStage={planStage}
          proposals={proposals}
          selectedProposalKey={selectedProposalKey}
          onSelectProposal={setSelectedProposalKey}
          onVoteProposal={handleVoteProposal}
          onDislikeProposal={handleDislikeProposal}
          onReactDayTheme={handleReactDayTheme}
          onConfirmProposal={handleConfirmProposal}
          onCreateMacroProposals={handleCreateMacroProposals}
          onAddCustomCandidate={handleAddCustomCandidate}
          onReactCandidate={handleReactCandidate}
          onSuggestMacroOption={handleSuggestMacroOption}
          onSuggestDayTheme={handleSuggestDayTheme}
          showAllPlanDetails={appSettings.showAllPlanDetails}
          onToggleShowAllDetails={() =>
            setAppSettings((prev) => ({
              ...prev,
              showAllPlanDetails: !prev.showAllPlanDetails,
            }))
          }
          prepState={prepState}
          onUpdatePrepState={(updater) => {
            setPrepState((prev) => {
              const resolved = typeof updater === 'function' ? updater(prev) : updater;
              if (
                isLoggedIn &&
                activeTripId &&
                !activeTripId.startsWith('trip-') &&
                activeTripId !== 'empty-room'
              ) {
                if (prepSyncTimerRef.current) window.clearTimeout(prepSyncTimerRef.current);
                prepSyncTimerRef.current = window.setTimeout(() => {
                  tripApi.updateRoomState(activeTripId, { prep_state: resolved }).catch(() => {});
                }, 350);
              }
              return resolved;
            });
          }}
          readyMembers={readyMembers}
          onToggleReadyMember={handleToggleReadyMember}
          flightInfo={flightInfo}
          onUpdateFlightInfo={(next) => {
            setFlightInfo(next);
            setMessages((prev) => [
              ...prev,
              {
                id: Date.now(),
                sender: 'concierge',
                name: '@TripMate',
                time: 'Vừa xong',
                text: `Đã cập nhật vé máy bay ${next.fromCity} → ${next.toAirport} (${next.departFlight} · ngày ${next.departDate} – ${next.returnDate}) vào bảng lịch trình nhóm.`,
              },
            ]);
          }}
          hotelInfo={hotelInfo}
          onUpdateHotelInfo={setHotelInfo}
          suggestedDestinations={suggestedDestinations}
          onSuggestDestinations={handleSuggestDestinations}
          onSelectSuggestedDestination={handleSelectSuggestedDestination}
          stops={currentStops}
          activeStopId={activeStopId}
          setActiveStopId={setActiveStopId}
          onVote={handleVote}
          onVoteCandidate={voteCandidateInList}
          onConfirmStop={confirmStopInList}
          onOpenFoodModal={setSelectedFoodStop}
          onOpenBackupModal={setBackupModalStop}
          onOpenHistory={() => setIsHistoryModalOpen(true)}
          onFinalLock={handleFinalLock}
          onExportIcs={handleExportIcs}
          onExportPdf={handleExportPdf}
          activeDayTab={activeDayTab}
          setActiveDayTab={setActiveDayTab}
          day1Count={day1Stops.length}
          day2Count={day2Stops.length}
          day3Count={day3Stops.length}
          totalDay1={ALL_DAY_1_STOPS.length}
          totalDay2={ALL_DAY_2_STOPS.length}
          totalDay3={ALL_DAY_3_STOPS.length}
          activeRole={activeRole}
          onRequestJoin={() => {
            handleSimulateJoinRequest(currentUser, 'Xin tham gia thành viên để cùng bình chọn và chốt lịch.');
            setIsInviteModalOpen(true);
          }}
          currentUser={currentUser}
          currentUserId={userId}
          roomMembers={activeTrip.members}
          activeScope={activeScope}
          planVersionLabel={planVersionLabel}
          isFinalLocked={isFinalLocked}
          tripTitle={tripTitle}
          dockHeader={dockHeader}
        />
      );
    }

    return (
      <MapPanel
        stops={currentStops}
        activeStopId={activeStopId}
        setActiveStopId={setActiveStopId}
        weatherAlert={weatherAlert}
        tripTitle={tripTitle}
        dockHeader={dockHeader}
      />
    );
  };

  const hasRealRoom = Boolean(
    !isCreatingNewRoom &&
      activeTripId &&
      activeTripId !== 'empty-room' &&
      tripsWithMemories.some((t) => t.id === activeTripId)
  );

  const isPrivateTab = currentTab !== 'landing' && currentTab !== 'reset-password';
  const isBlockedByAuth = !isLoggedIn && isPrivateTab;

  return (
    <>
      <Navbar
        currentTab={currentTab}
        setCurrentTab={(tab) => {
          if (tab === 'memories') setBlogTripFilter('ALL');
          if (tab === 'room') setIsCreatingNewRoom(false);
          setCurrentTab(tab);
        }}
        isLoggedIn={isLoggedIn}
        userEmail={userEmail}
        userName={userProfile.shortName}
        userAvatar={userProfile.avatar}
        systemRole={systemRole}
        wsStatus={wsStatus}
        activeTripTitle={hasRealRoom ? tripTitle : undefined}
        trips={tripsWithMemories}
        activeTripId={hasRealRoom ? activeTripId : undefined}
        onSwitchRoom={(id) =>
          handleSelectTrip(
            id,
            currentTab === 'memories' || currentTab === 'checklist' ? currentTab : 'room'
          )
        }
        onOpenAuth={(mode = 'login') => {
          setAuthModalMode(mode);
          setIsAuthModalOpen(true);
        }}
        onLogout={() => {
          tripApi.logout().catch(() => {});
          roomWsClient.disconnect();
          userWsClient.disconnect();
          logoutSession();
          setTrips([]);
          setMessages([]);
          setChecklistItems([]);
          setFriends([]);
          setDay1Stops([]);
          setDay2Stops([]);
          setDay3Stops([]);
          setActivePlanId('');
          setUserProfile(DEFAULT_USER_PROFILE);
          setAppSettings(DEFAULT_APP_SETTINGS);
          setHasSelectedRoom(false);
        }}
        onEnterDemo={handleOpenRoomOrAuth}
        onQuickSelectDestination={(dest) =>
          handleLaunchRoom({
            destination: dest.name,
            duration: dest.suggestedDuration || '3 ngày 2 đêm',
            scope: dest.suggestedScope || 'VACATION',
            vibe: dest.tag,
          })
        }
        activeRole={activeRole}
        hasSelectedRoom={hasRealRoom}
        activeScope={activeScope}
        planVersionLabel={planVersionLabel}
        tripsCount={tripsWithMemories.length}
        pendingRequestCount={pendingRequestCount}
        friendsCount={friends.filter((f) => f.status === 'accepted').length}
        pendingFriendRequestsCount={friends.filter((f) => f.status === 'pending_incoming').length}
        checklistCount={checklistItems.length}
        memoriesCount={tripsWithMemories.reduce((sum, t) => sum + t.memories.length, 0)}
        onOpenHistory={() => setIsHistoryModalOpen(true)}
        onOpenInvite={() => {
          setInviteModalInitialTab('room');
          setIsInviteModalOpen(true);
        }}
        workspaceLayout={workspaceLayout}
        onTogglePaneVisibility={handleTogglePaneVisibility}
        onTogglePaneFloat={handleTogglePaneFloat}
        onApplyLayoutPreset={handleApplyLayoutPreset}
      />

      {currentTab === 'landing' && (
        <>
          <LandingPage
            onLaunchRoom={handleLaunchRoom}
            onOpenCreateRoom={handleOpenRoomOrAuth}
            onRunFilterGuardDemo={handleTestMissingFilter}
          />
          <Footer
            variant="landing"
            onEnterDemo={handleOpenRoomOrAuth}
          />
        </>
      )}

      <Suspense
        fallback={
          <div className="min-h-[50vh] flex items-center justify-center bg-canvas text-[13px] text-muted">
            TripMate...
          </div>
        }
      >
      {isBlockedByAuth && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col items-center justify-center px-4 py-12 text-center">
          <div className="max-w-sm w-full bg-pureWhite border border-[#dfd7c9] rounded-[16px] p-6 space-y-4">
            <h2 className="text-[18px] font-semibold text-ink">
              {t('auth.loginTitle')}
            </h2>
            <p className="text-[13px] text-muted">
              Vui lòng đăng nhập để truy cập chuyến đi, phòng nhóm và nhật ký của bạn.
            </p>
            <div className="flex items-center justify-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => setCurrentTab('landing')}
                className="h-10 px-4 rounded-[8px] border border-[#dfd7c9] text-[13px] font-medium text-muted hover:text-ink"
              >
                Trang chủ
              </button>
              <button
                type="button"
                onClick={() => {
                  setAuthModalMode('login');
                  setIsAuthModalOpen(true);
                }}
                className="h-10 px-5 rounded-[8px] bg-navy text-canvas text-[13px] font-semibold hover:bg-navy/90"
              >
                {t('nav.login')}
              </button>
            </div>
          </div>
        </div>
      )}

      {!isBlockedByAuth && currentTab === 'trips' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <TripsView
            trips={tripsWithMemories}
            myJoinRequests={remoteMyJoinRequests || []}
            activeTripId={activeTripId}
            currentUser={currentUser}
            onSelectTrip={handleSelectTrip}
            onOpenTripRequests={(tripId) => {
              handleSelectTrip(tripId, 'room');
              setInviteModalInitialTab('requests');
              setIsInviteModalOpen(true);
            }}
            onCreateTrip={handleCreateTrip}
            onJoinByCode={(code) => handleJoinByCode(code)}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {!isBlockedByAuth && currentTab === 'room' && !hasRealRoom && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <CreateRoomLobby
            existingTripsCount={tripsWithMemories.length}
            onBackToTrips={() => {
              setIsCreatingNewRoom(false);
              setCurrentTab('trips');
            }}
            onCreateTrip={async (input) => {
              await handleCreateTrip(input);
              setIsCreatingNewRoom(false);
            }}
            onJoinByCode={async (code, note) => {
              const ok = await handleJoinByCode(code, note);
              if (ok) setIsCreatingNewRoom(false);
            }}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {!isBlockedByAuth && currentTab === 'room' && hasRealRoom && (
        <div className="tm-workspace-shell bg-canvas text-ink h-[calc(100dvh-60px)] overflow-hidden flex flex-col">
          {/* Desktop Interactive Dock / Split / Merge-Tabs / Float Workspace */}
          <div className="hidden lg:flex flex-1 min-h-0">
            <WorkspaceDock
              layout={workspaceLayout}
              onChangeLayout={setWorkspaceLayout}
              renderPane={(paneId, headerCtx) => renderWorkspacePane(paneId, headerCtx)}
            />
          </div>

          {/* Mobile Single-Pane View (< 1024px) */}
          <div className="lg:hidden flex-1 min-h-0 flex flex-col bg-pureWhite overflow-hidden">
            {renderWorkspacePane(mobileRoomPane)}
          </div>

          {/* Persistent Mobile Bottom 3-Tab Switcher (< 1024px) */}
          <nav
            aria-label="Chuyển bảng làm việc"
            className="lg:hidden shrink-0 border-t border-ash bg-pureWhite px-2 py-1.5 pb-[max(0.375rem,env(safe-area-inset-bottom))] flex items-center gap-1.5 z-30 shadow-[0_-2px_10px_rgba(24,34,48,0.06)]"
          >
            {[
              { id: 'chat', label: t('room.tabChat'), icon: MessageSquare },
              { id: 'timeline', label: t('room.tabPlan'), icon: CalendarDays },
              { id: 'map', label: t('room.tabMap'), icon: MapPin },
            ].map((pane) => {
              const Icon = pane.icon;
              const isActive = mobileRoomPane === pane.id;
              return (
                <button
                  key={pane.id}
                  type="button"
                  onClick={() => setMobileRoomPane(pane.id as 'chat' | 'timeline' | 'map')}
                  className={`flex-1 py-2 px-2 rounded-[10px] text-[12px] font-semibold inline-flex items-center justify-center gap-1.5 transition-colors ${
                    isActive
                      ? 'bg-navy text-pureWhite'
                      : 'bg-surface/80 text-graphite hover:text-ink'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5 shrink-0" />
                  <span>{pane.label}</span>
                </button>
              );
            })}
          </nav>
        </div>
      )}

      {!isBlockedByAuth && currentTab === 'memories' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <MemoriesView
            trips={tripsWithMemories}
            activeTripId={activeTripId}
            initialFilterTripId={blogTripFilter}
            currentUser={currentUser}
            activeRole={activeRole}
            onAddMemory={handleAddMemory}
            onToggleLikeMemory={handleToggleLikeMemory}
            onAddMemoryComment={handleAddMemoryComment}
            onSubmitRating={handleSubmitRating}
            onRequestJoin={() => {
              handleSimulateJoinRequest(currentUser, 'Xin quyền Thành viên để viết bài nhật ký.');
              setIsInviteModalOpen(true);
            }}
            onBackToRoom={() => setCurrentTab('room')}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {!isBlockedByAuth && currentTab === 'checklist' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <ChecklistView
            tripTitle={tripTitle}
            items={checklistItems}
            onChangeItems={(nextItems) => {
              const prevMap = new Map(checklistItems.map((i) => [i.id, i]));
              setChecklistItems(nextItems);
              if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-') && activeTripId !== 'empty-room') {
                nextItems.forEach((item) => {
                  const prevItem = prevMap.get(item.id);
                  if (!prevItem) {
                    tripApi
                      .addChecklistItem(activeTripId, item.text, item.category)
                      .then((saved) => {
                        setChecklistItems((cur) =>
                          cur.map((c) => (c.id === item.id ? { ...c, remoteId: saved.id } : c))
                        );
                      })
                      .catch(() => {});
                  } else if (prevItem.done !== item.done && item.remoteId) {
                    tripApi
                      .updateChecklistItem(activeTripId, item.remoteId, { is_checked: item.done })
                      .catch(() => {});
                  }
                });
                // Persist deleted items
                const nextIds = new Set(nextItems.map((i) => i.id));
                checklistItems.forEach((old) => {
                  if (!nextIds.has(old.id) && old.remoteId) {
                    tripApi.deleteChecklistItem(activeTripId, old.remoteId).catch(() => {});
                  }
                });
              }
            }}
            onGoToRoom={() => setCurrentTab('room')}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {!isBlockedByAuth && currentTab === 'friends' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <FriendsView
            friends={friends}
            trips={trips}
            friendRequestPolicy={appSettings.friendRequestPolicy}
            onChangeFriendRequestPolicy={(next) =>
              setAppSettings((s) => ({ ...s, friendRequestPolicy: next }))
            }
            onAcceptFriend={handleAcceptFriend}
            onRemoveFriend={handleRemoveFriend}
            onAddFriend={handleAddFriend}
            onInviteFriendToRoom={handleInviteFriendToRoom}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {!isBlockedByAuth && currentTab === 'room-admin' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <AdminView
            trips={tripsWithMemories}
            activeTrip={activeTrip}
            activeRole={activeRole}
            friends={friends}
            onSelectTrip={(id) => handleSelectTrip(id, 'room-admin')}
            onChangeInvitePolicy={(next: InvitePolicy) => {
              updateActiveTrip((t) => ({ ...t, invitePolicy: next }));
              if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-')) {
                tripApi.updateRoomState(activeTripId, { invite_policy: next }).catch(() => {});
              }
            }}
            onToggleGuestPreview={(next: boolean) => {
              updateActiveTrip((t) => ({ ...t, allowGuestPreview: next }));
              if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-')) {
                tripApi.updateRoomState(activeTripId, { allow_guest_preview: next }).catch(() => {});
              }
            }}
            onApproveRequest={handleApproveRequest}
            onRejectRequest={handleRejectRequest}
            onChangeMemberRole={handleChangeMemberRole}
            onKickMember={handleKickMember}
            onInviteFriendToRoom={handleInviteFriendToRoom}
            onGoToRoom={() => handleSelectTrip(activeTrip.id, 'room')}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {!isBlockedByAuth && currentTab === 'admin' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <SystemAdminView
            currentUserId={userId}
            systemRole={systemRole}
            onBackToTrips={() => setCurrentTab('trips')}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('trips')} />
        </div>
      )}

      {currentTab === 'reset-password' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <ResetPasswordView
            initialToken={resetPasswordToken}
            onBackToLogin={() => {
              setCurrentTab('landing');
              setAuthModalMode('login');
              setIsAuthModalOpen(true);
            }}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('landing')} />
        </div>
      )}

      {!isBlockedByAuth && (currentTab === 'profile' || currentTab === 'settings') && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <ProfileSettingsView
            initialSection={currentTab === 'settings' ? 'settings' : 'profile'}
            profile={userProfile}
            settings={appSettings}
            tripsCount={trips.length}
            memoriesCount={trips.reduce((sum, t) => sum + t.memories.length, 0)}
            onSaveProfile={(next) => {
              setUserProfile(next);
              setUserEmail(next.email);
              if (isLoggedIn) {
                tripApi
                  .updateProfile({
                    full_name: next.fullName || next.shortName,
                    avatar_url: next.avatar,
                    dietary_preferences: { tags: next.dietaryTags },
                  })
                  .catch((err) => {
                    showNotice(
                      err instanceof ApiError ? err.message : 'Không thể lưu hồ sơ lên máy chủ.',
                      'error'
                    );
                  });
              }
            }}
            onSaveSettings={(nextSettings) => {
              setAppSettings(nextSettings);
              if (isLoggedIn) {
                tripApi
                  .updateProfile({
                    app_settings: nextSettings as unknown as Record<string, unknown>,
                  })
                  .catch((err) => {
                    showNotice(
                      err instanceof ApiError ? err.message : 'Không thể lưu cài đặt lên máy chủ.',
                      'error'
                    );
                  });
              }
            }}
            onBackToRoom={() => setCurrentTab('room')}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}
      </Suspense>

      {isAuthModalOpen && (
        <AuthModal
          initialMode={authModalMode}
          onClose={() => {
            setIsAuthModalOpen(false);
            setPendingRoomLaunch(null);
            if (!isLoggedIn && isPrivateTab) {
              setCurrentTab('landing');
            }
          }}
          onSuccess={(account) => {
            const me = account.user;
            setAuthSession(true, me?.email || account.email, me?.role || 'USER', me?.id || '');
            if (me) {
              setUserProfile((prev) => mapUserDtoToProfile(me, prev));
              if (me.app_settings && typeof me.app_settings === 'object') {
                setAppSettings((prev) => ({
                  ...prev,
                  ...(me.app_settings as Partial<AppSettings>),
                }));
              }
            } else {
              setUserProfile((prev) => ({
                ...prev,
                shortName: account.name,
                email: account.email,
                fullName: account.name,
              }));
            }
            setIsAuthModalOpen(false);
            const queued = pendingRoomLaunch;
            setPendingRoomLaunch(null);
            if (queued && queued !== 'open_trips') {
              launchRoomAuthenticated(queued);
              return;
            }
            if (queued === 'open_trips') {
              setIsCreatingNewRoom(true);
              setCurrentTab('room');
              window.scrollTo(0, 0);
            }
          }}
        />
      )}

      {selectedFoodStop && (
        <FoodModal stop={selectedFoodStop} onClose={() => setSelectedFoodStop(null)} />
      )}

      {isHistoryModalOpen && (
        <PlanHistoryModal
          versions={versionHistory}
          onClose={() => setIsHistoryModalOpen(false)}
        />
      )}

      {isInviteModalOpen && (
        <InviteModal
          roomTitle={tripTitle}
          activeTripId={activeTrip.id}
          inviteCode={activeTrip.inviteCode}
          initialTab={inviteModalInitialTab}
          trips={tripsWithMemories}
          members={activeTrip.members}
          joinRequests={activeTrip.joinRequests}
          invitePolicy={activeTrip.invitePolicy}
          allowGuestPreview={activeTrip.allowGuestPreview}
          activeRole={activeRole}
          friends={friends}
          onChangeInvitePolicy={(next: InvitePolicy) => {
            updateActiveTrip((t) => ({ ...t, invitePolicy: next }));
            if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-')) {
              tripApi.updateRoomState(activeTripId, { invite_policy: next }).catch(() => {});
            }
          }}
          onToggleGuestPreview={(next: boolean) => {
            updateActiveTrip((t) => ({ ...t, allowGuestPreview: next }));
            if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-')) {
              tripApi.updateRoomState(activeTripId, { allow_guest_preview: next }).catch(() => {});
            }
          }}
          onSimulateJoinRequest={handleSimulateJoinRequest}
          onApproveRequest={handleApproveRequest}
          onRejectRequest={handleRejectRequest}
          onChangeMemberRole={handleChangeMemberRole}
          onKickMember={handleKickMember}
          onLeaveRoom={handleLeaveRoom}
          onAcceptFriend={handleAcceptFriend}
          onRemoveFriend={handleRemoveFriend}
          onAddFriend={handleAddFriend}
          onInviteFriendToRoom={handleInviteFriendToRoom}
          onClose={() => setIsInviteModalOpen(false)}
        />
      )}

      {backupModalStop && (
        <AlternativeOptionsModal
          stopName={backupModalStop.name}
          options={
            backupModalStop.backupPool ||
            (backupModalStop.backupOption ? [backupModalStop.backupOption] : [])
          }
          isLocked={isFinalLocked}
          onSelectReplacement={(opt) => handleSelectBackupReplacement(backupModalStop.id, opt)}
          onFetchMore={(note) => handleFetchMoreOptions(backupModalStop.id, note)}
          onClose={() => setBackupModalStop(null)}
        />
      )}
      {apiNotice && (
        <div
          role="status"
          className={`fixed bottom-4 right-4 z-[60] max-w-sm px-4 py-2.5 rounded-lg border shadow-md text-[12.5px] font-medium ${
            apiNotice.type === 'error'
              ? 'bg-[#fff5f2] border-[#c45a3c]/40 text-[#9c3a21]'
              : 'bg-[#ffffff] border-[#dfd7c9] text-[#182230]'
          }`}
        >
          {apiNotice.text}
        </div>
      )}
    </>
  );
}
export default App;
