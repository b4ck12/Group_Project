import React, { Suspense, lazy, useCallback, useMemo, useRef, useState, useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import { MessageSquare, CalendarDays, MapPin } from 'lucide-react';
import { Navbar, type AppNotificationItem } from './components/Navbar';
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
  formatCostVnd,
  formatIsoToLocalHHMM,
  formatTransportMode,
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
  INITIAL_TRIP_EVENTS,
  CURATED_DESTINATIONS,
  DEFAULT_USER_PROFILE,
  DEFAULT_APP_SETTINGS,
  INITIAL_FRIENDS,
  getDestinationSamplePreset,
} from './data/mockData';
import {
  Stop,
  ChatMessage,
  ChatReplyRef,
  PrepState,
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

function isLiveRoomId(id?: string | null): boolean {
  return Boolean(id && !id.startsWith('trip-') && id !== 'empty-room');
}

function selectActivePlan(plans: PlanResponse[]): PlanResponse | undefined {
  if (!plans.length) return undefined;
  const activePlans = plans.filter((p) => p.is_active);
  return activePlans[activePlans.length - 1] ?? plans[plans.length - 1];
}

function parseSortableTimeMs(iso?: string | null): number {
  if (!iso) return Number.MAX_SAFE_INTEGER;
  const trimmed = iso.trim();
  const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(trimmed);
  const normalized = trimmed.includes('T') && !hasTz ? `${trimmed}Z` : trimmed;
  const ms = Date.parse(normalized);
  return Number.isNaN(ms) ? Number.MAX_SAFE_INTEGER : ms;
}

function partitionStopsByDay(
  stops: PlanStopResponse[],
  groupSize?: number
): {
  day1: Stop[];
  day2: Stop[];
  day3: Stop[];
  byDay: Record<number, Stop[]>;
} {
  const visibleDtos = stops.filter((dto) => dto.stop_status !== 'REJECTED_IN_VOTE');
  const sortedDtos = [...visibleDtos].sort((a, b) => {
    const dayDiff = (a.day_number || 1) - (b.day_number || 1);
    if (dayDiff !== 0) return dayDiff;
    const tA = parseSortableTimeMs(a.start_time);
    const tB = parseSortableTimeMs(b.start_time);
    if (tA !== tB) return tA - tB;
    return (a.order_index ?? a.order ?? 0) - (b.order_index ?? b.order ?? 0);
  });

  const byDay: Record<number, Stop[]> = {};
  for (const dto of sortedDtos) {
    const dayNum = Math.max(1, dto.day_number || 1);
    if (!byDay[dayNum]) byDay[dayNum] = [];
    byDay[dayNum].push(mapStopDtoToStop(dto, { groupSize }));
  }
  return {
    day1: byDay[1] || [],
    day2: byDay[2] || [],
    day3: byDay[3] || [],
    byDay,
  };
}

function formatFlightStopLine(stop: Stop): string {
  const cleanName = (stop.name || '').trim();
  const cleanTime = (stop.time || '').trim();
  if (!cleanTime || cleanTime === 'Chưa ấn định') return cleanName;
  // Issue 97: Never append stop.time when stop.name already includes an HH:MM time range
  if (/\d{1,2}:\d{2}/.test(cleanName)) return cleanName;
  return `${cleanName} · ${cleanTime.replace(/\s*-\s*/, '–')}`;
}

function deriveFlightFromStops(
  stops: Stop[],
  prep?: PrepState,
  trip?: { destination?: string; startDate?: string; endDate?: string }
): FlightSelection | undefined {
  const flightStops = stops.filter(
    (s) =>
      (s.category || '').toUpperCase() === 'TRANSPORT' &&
      ((s.transportMode || '').toUpperCase() === 'FLIGHT' ||
        s.overviewRole === 'outbound_flight' ||
        s.overviewRole === 'return_flight' ||
        prep?.transitMode === 'FLIGHT')
  );
  const hasFlightTransit = prep?.transitMode === 'FLIGHT' || flightStops.length > 0;
  if (!hasFlightTransit) return undefined;

  const sorted = [...flightStops].sort((a, b) => (a.dayNumber || 1) - (b.dayNumber || 1));
  const outbound =
    sorted.find((s) => s.overviewRole === 'outbound_flight') || sorted[0];
  const returnLeg =
    sorted.find((s) => s.overviewRole === 'return_flight') ||
    (sorted.length > 1 ? sorted[sorted.length - 1] : undefined);

  const fromCity = (prep?.originCity || '').trim() || (outbound?.name.split('→')[0]?.trim() || 'Điểm đi');
  const toCity =
    (prep?.dest || trip?.destination || '').trim() ||
    (outbound?.name.split('→')[1]?.trim() || 'Điểm đến');
  const departLabel = outbound
    ? formatFlightStopLine(outbound)
    : prep?.outboundTimeWindow
    ? `Dự kiến ${prep.outboundTimeWindow}`
    : prep?.isTransitPrebooked
    ? 'Đã đặt vé trước'
    : 'Chưa chốt chuyến bay';
  const returnLabel =
    prep?.flightTripType === 'ONE_WAY'
      ? ''
      : returnLeg && returnLeg.id !== outbound?.id
      ? formatFlightStopLine(returnLeg)
      : prep?.returnTimeWindow
      ? `Dự kiến ${prep.returnTimeWindow}`
      : '';
  const priceLabel = prep?.isTransitPrebooked
    ? 'Đã đặt vé trước'
    : outbound?.cost && outbound.cost !== 'Miễn phí'
    ? outbound.cost
    : outbound?.isSlotConfirmed
    ? 'Đã chốt giờ bay'
    : 'Đang chọn chuyến';

  return {
    fromCity,
    toAirport: toCity,
    departDate: trip?.startDate || prep?.availableWindow || 'Ngày đi',
    returnDate: prep?.flightTripType === 'ONE_WAY' ? '' : trip?.endDate || 'Ngày về',
    departFlight: departLabel,
    returnFlight: returnLabel,
    estPrice: priceLabel,
  };
}

function deriveHotelFromStops(stops: Stop[], prep?: PrepState): HotelSelection | undefined {
  const hotelStop =
    stops.find(
      (s) =>
        s.overviewRole === 'hotel_booking' &&
        !s.isHotelCheckout &&
        !s.isFixedAnchor &&
        !s.isLuggageDrop
    ) ||
    stops.find(
      (s) =>
        (s.category || '').toUpperCase() === 'HOTEL' &&
        !s.isHotelCheckout &&
        !s.isFixedAnchor &&
        !s.isLuggageDrop
    );
  if (hotelStop) {
    return {
      name: hotelStop.name,
      area: hotelStop.address || '',
      distanceToCenter: '',
      checkIn: hotelStop.checkInTime
        ? `${hotelStop.checkInTime}${hotelStop.checkInOutIsDefault ? ' (tham khảo)' : ''}`
        : '14:00 (tham khảo)',
      checkOut: hotelStop.checkOutTime
        ? `${hotelStop.checkOutTime}${hotelStop.checkInOutIsDefault ? ' (tham khảo)' : ''}`
        : '12:00 (tham khảo)',
      pricePerNight: hotelStop.cost || '',
      perPersonEst: hotelStop.cost || '',
      amenities: hotelStop.amenities || [],
    };
  }
  const prefNote = (prep?.hotelPreference || '').trim();
  if (prefNote || prep?.isHotelPrebooked) {
    return {
      name: prep?.isHotelPrebooked ? 'Đã đặt chỗ ở trước' : 'Ưu tiên lưu trú đã ghi nhận',
      area: prefNote,
      distanceToCenter: '',
      checkIn: '',
      checkOut: '',
      pricePerNight: '',
      perPersonEst: prep?.isHotelPrebooked ? 'Đã đặt trước' : 'Chưa chốt',
      amenities: [],
    };
  }
  return undefined;
}

function buildMacroProposalFromRoadmap(
  plan: PlanResponse,
  destination: string,
  budgetLabel: string,
  existingProposal?: ProposalOption | null
): ProposalOption | null {
  const roadmap = Array.isArray(plan.macro_roadmap) ? plan.macro_roadmap : [];
  if (roadmap.length === 0) return null;

  const daysOverview = roadmap.map((item, idx) => {
    const raw = item as unknown as Record<string, unknown>;
    const dayNum =
      typeof raw.day === 'number'
        ? raw.day
        : typeof raw.day_number === 'number'
        ? raw.day_number
        : idx + 1;
    const themeText = String(raw.theme || raw.title || `Chủ đề Ngày ${dayNum}`).trim();
    const descText = String(
      raw.summary || raw.description || raw.main_mission || `Lịch trình trọng tâm cho Ngày ${dayNum}.`
    ).trim();

    const prevDay = existingProposal?.daysOverview?.find((d) => d.day === dayNum);
    const rawOptions = Array.isArray(raw.theme_options)
      ? (raw.theme_options as Record<string, unknown>[])
      : [];

    const themeOptions: MacroDayThemeOption[] =
      rawOptions.length > 0
        ? rawOptions.map((opt, optIdx) => {
            const optId = String(opt.id || `ai-d${dayNum}-opt${optIdx + 1}`);
            const prevOpt = prevDay?.themeOptions?.find((p) => p.id === optId);
            const serverVotes = Array.isArray(opt.votes)
              ? (opt.votes as unknown[]).map(String)
              : null;
            const serverDislikes = Array.isArray(opt.dislikes)
              ? (opt.dislikes as unknown[]).map(String)
              : null;
            return {
              id: optId,
              themeTitle: String(opt.theme_title || opt.themeTitle || opt.theme || themeText),
              mainMission: String(opt.main_mission || opt.mainMission || opt.summary || descText),
              votes: serverVotes && serverVotes.length > 0 ? serverVotes : prevOpt?.votes || [],
              dislikes:
                serverDislikes && serverDislikes.length > 0
                  ? serverDislikes
                  : prevOpt?.dislikes || [],
            };
          })
        : prevDay?.themeOptions && prevDay.themeOptions.length > 0
        ? prevDay.themeOptions
        : [
            {
              id: `ai-d${dayNum}-opt1`,
              themeTitle: themeText,
              mainMission: descText,
              votes: [],
              dislikes: [],
            },
          ];

    return {
      day: dayNum,
      title: `Ngày ${dayNum} · ${themeText}`,
      desc: descText,
      selectedThemeId: prevDay?.selectedThemeId || themeOptions[0]?.id,
      themeOptions,
    };
  });

  const highlights = daysOverview.map((d) => `${d.title}${d.desc ? ` — ${d.desc}` : ''}`);
  const numericBudget = plan.total_budget ? Number(plan.total_budget) : 0;
  const totalBudget =
    Number.isFinite(numericBudget) && numericBudget > 0
      ? `${Math.round(numericBudget).toLocaleString('vi-VN')}đ`
      : budgetLabel;

  const rawExistingTitle = (existingProposal?.title || '').replace(/\s*\(AI Draft\)\s*/gi, '').trim();
  const rawPlanTitle = (plan.title || '').replace(/\s*\(AI Draft\)\s*/gi, '').trim();
  return {
    key: 'A',
    title:
      rawExistingTitle ||
      rawPlanTitle ||
      (destination ? `${destination} · Lộ trình đề xuất` : 'Lộ trình đề xuất'),
    tag: existingProposal?.tag || 'TripMate AI · Đề xuất',
    estCost: totalBudget || 'Theo ngân sách nhóm',
    vibe: `${roadmap.length} ngày · Đã kiểm duyệt ngân sách & nhịp độ`,
    stopsCount: Math.max(roadmap.length * 3, 3),
    highlights,
    daysOverview,
    votes: existingProposal?.votes || [],
    dislikes: existingProposal?.dislikes || [],
  };
}

function formatIsoDate(d: Date): string {
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd}`;
}

function formatDateRangeForAvailableWindow(startDate?: string, endDate?: string): string {
  const s = (startDate || '').trim().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return '';
  const [sy, sm, sd] = s.split('-');
  const e = (endDate || '').trim().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(e) || e <= s) {
    return `${sd}/${sm}/${sy}`;
  }
  const [ey, em, ed] = e.split('-');
  if (sy === ey) {
    return `${sd}/${sm} – ${ed}/${em}/${ey}`;
  }
  return `${sd}/${sm}/${sy} – ${ed}/${em}/${ey}`;
}

function resolveGeneratePlanDates(
  startDate?: string,
  endDate?: string,
  durationText?: string
): { start_date?: string; end_date?: string } {
  const cleanStart = (startDate || '').trim().slice(0, 10);
  const cleanEnd = (endDate || '').trim().slice(0, 10);
  if (ISO_DATE_RE.test(cleanStart) && ISO_DATE_RE.test(cleanEnd) && cleanEnd >= cleanStart) {
    return { start_date: cleanStart, end_date: cleanEnd };
  }

  // Only compute end_date from an explicit start_date + explicit duration.
  // Never invent tomorrow -> +3 days when the user left dates blank.
  if (ISO_DATE_RE.test(cleanStart)) {
    const daysMatch = (durationText || '').match(/(\d+)\s*(?:ngày|ngay|n|days?)/i);
    if (daysMatch) {
      const totalDays = Math.max(1, Math.min(30, Number(daysMatch[1])));
      const base = new Date(`${cleanStart}T00:00:00`);
      const finish = new Date(base);
      finish.setDate(finish.getDate() + (totalDays - 1));
      return {
        start_date: cleanStart,
        end_date: formatIsoDate(finish),
      };
    }
    return { start_date: cleanStart };
  }

  return {};
}

function inferBudgetTier(budgetText?: string): BudgetTier | undefined {
  const lower = (budgetText || '').trim().toLowerCase();
  if (!lower) return undefined;
  if (lower.includes('tiết kiệm') || lower.includes('budget') || lower.includes('rẻ')) {
    return 'BUDGET';
  }
  if (lower.includes('cao cấp') || lower.includes('luxury') || lower.includes('sang')) {
    return 'LUXURY';
  }
  if (lower.includes('trung bình') || lower.includes('vừa') || lower.includes('moderate')) {
    return 'MODERATE';
  }
  const numMatch = lower.match(/(\d+(?:[.,]\d+)?)\s*(?:tr|triệu)/i);
  if (numMatch) {
    const millions = Number(numMatch[1].replace(',', '.'));
    if (!Number.isNaN(millions)) {
      if (millions < 2.5) return 'BUDGET';
      if (millions >= 8) return 'LUXURY';
      return 'MODERATE';
    }
  }
  return undefined;
}

function cleanFrontendPlaceholder(val?: string | null): string {
  const trimmed = (val || '').trim();
  const low = trimmed.toLowerCase();
  if (
    !trimmed ||
    low === 'chưa chốt điểm đến' ||
    low === 'chưa chốt' ||
    low === 'undecided' ||
    low === 'điểm đến mới' ||
    low === 'linh hoạt' ||
    low === 'flexible'
  ) {
    return '';
  }
  return trimmed;
}

function parseBudgetVnd(
  budgetText?: string,
  budgetMode?: 'per_person' | 'total',
  groupSize?: number
): number | undefined {
  const lower = (budgetText || '').trim().toLowerCase();
  if (!lower) return undefined;
  let baseVnd: number | undefined;
  const millionMatch = lower.match(/(\d+(?:[.,]\d+)?)\s*(?:tr|triệu|trieu|m)\b/i);
  if (millionMatch) {
    const value = Number(millionMatch[1].replace(',', '.'));
    if (!Number.isNaN(value) && value > 0) baseVnd = Math.round(value * 1_000_000);
  }
  if (baseVnd === undefined) {
    const rawDigits = lower.replace(/[^\d]/g, '');
    if (rawDigits.length >= 5) {
      const parsed = Number(rawDigits);
      if (!Number.isNaN(parsed) && parsed > 0) baseVnd = parsed;
    }
  }
  if (baseVnd === undefined) return undefined;
  const isPerPerson =
    budgetMode === 'per_person' ||
    /(\/\s*người|\/\s*nguoi|mỗi\s+người|per\s+person|\/\s*person)/i.test(lower);
  if (isPerPerson && budgetMode !== 'total') {
    const pax = groupSize && groupSize >= 1 ? groupSize : 1;
    return baseVnd * pax;
  }
  return baseVnd;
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
    pendingAddFriendCode,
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
  const [unreadByRoom, setUnreadByRoom] = useState<Record<string, number>>({});
  const [notifications, setNotifications] = useState<AppNotificationItem[]>([]);
  const pushNotification = useCallback(
    (item: Omit<AppNotificationItem, 'id' | 'time' | 'read'>) => {
      const nowStr = new Date().toTimeString().slice(0, 5);
      setNotifications((prev) => [
        {
          ...item,
          id: `notif-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          time: nowStr,
          read: false,
        },
        ...prev.slice(0, 29),
      ]);
    },
    []
  );
  const [apiNotice, setApiNotice] = useState<{ type: 'error' | 'info'; text: string } | null>(null);
  const showNotice = useCallback((text: string, type: 'error' | 'info' = 'info') => {
    setApiNotice({ type, text });
    window.setTimeout(() => setApiNotice((cur) => (cur?.text === text ? null : cur)), 4000);
  }, []);

  const [activeScope, setActiveScope] = useState<TripScope>('VACATION');
  const [trips, setTrips] = useState<TripEvent[]>(INITIAL_TRIP_EVENTS);
  const tripsRef = useRef<TripEvent[]>(trips);
  tripsRef.current = trips;
  const removedTripIdsRef = useRef<Set<string>>(new Set());
  const [, setHasSelectedRoom] = useState<boolean>(false);
  const [isCreatingNewRoom, setIsCreatingNewRoom] = useState<boolean>(false);
  const [blogTripFilter, setBlogTripFilter] = useState<string>('ALL');
  const [tripTitle, setTripTitle] = useState('Chuyến đi mới');
  const [checklistItems, setChecklistItems] = useState<ChecklistItem[]>([]);

  // Modals
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<'login' | 'signup'>('login');
  const [pendingRoomLaunch, setPendingRoomLaunch] = useState<PlanningLaunchPayload | 'open_trips' | null>(null);
  const [selectedFoodStop, setSelectedFoodStop] = useState<Stop | null>(null);
  const [isHistoryModalOpen, setIsHistoryModalOpen] = useState(false);
  const [isHistoryLoading, setIsHistoryLoading] = useState(false);
  const [isInviteModalOpen, setIsInviteModalOpen] = useState(false);
  const [inviteModalInitialTab, setInviteModalInitialTab] = useState<'room' | 'requests' | 'friends'>('room');
  const [backupModalStop, setBackupModalStop] = useState<Stop | null>(null);

  // Room Planning State (zero mock defaults — populated strictly from active room / backend)
  const [planStage, setPlanStage] = useState<'empty' | 'proposals' | 'detailed' | 'finalized'>('empty');
  const [proposals, setProposals] = useState<ProposalOption[]>([]);
  const [selectedProposalKey, setSelectedProposalKey] = useState<string>('A');
  const [activeDayTab, setActiveDayTab] = useState<string>('overview');

  const [day1Stops, setDay1Stops] = useState<Stop[]>([]);
  const [day2Stops, setDay2Stops] = useState<Stop[]>([]);
  const [day3Stops, setDay3Stops] = useState<Stop[]>([]);
  const [stopsByDay, setStopsByDay] = useState<Record<number, Stop[]>>({});
  const [activeStopId, setActiveStopId] = useState<string>('');
  const [activePlanBudgetVnd, setActivePlanBudgetVnd] = useState<number | null>(null);
  const [activePlanRoadmap, setActivePlanRoadmap] = useState<Record<string, unknown>[]>([]);
  const [isPhase2Curating, setIsPhase2Curating] = useState<boolean>(false);
  const [phase2Error, setPhase2Error] = useState<string | null>(null);
  const [isItineraryComplete, setIsItineraryComplete] = useState<boolean>(false);

  const [planVersionLabel, setPlanVersionLabel] = useState<string>('Đang chuẩn bị');
  const [isFinalLocked, setIsFinalLocked] = useState<boolean>(false);
  const [weatherAlert, setWeatherAlert] = useState<string | null>(null);
  const [versionHistory, setVersionHistory] = useState<PlanVersionSnapshot[]>([]);
  const [isDesktopViewport, setIsDesktopViewport] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.matchMedia('(min-width: 1024px)').matches : true
  );

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const mq = window.matchMedia('(min-width: 1024px)');
    const onChange = (e: MediaQueryListEvent) => setIsDesktopViewport(e.matches);
    setIsDesktopViewport(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  // Chat & Scenario state
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputMsg, setInputMsg] = useState('');
  const [isConciergeTyping, setIsConciergeTyping] = useState(false);
  const [agentLiveStatus, setAgentLiveStatus] = useState('Đang đọc nhu cầu nhóm & kiểm tra phương án...');

  // Profile & Workspace Settings state
  const [userProfile, setUserProfile] = useState<UserProfile>(DEFAULT_USER_PROFILE);
  const [appSettings, setAppSettings] = useState<AppSettings>(DEFAULT_APP_SETTINGS);
  const [friends, setFriends] = useState<FriendContact[]>(INITIAL_FRIENDS);

  // Flight, Hotel & "Not sure where to go" state (undefined on live rooms until backed by real plan data)
  const [flightInfo, setFlightInfo] = useState<FlightSelection | undefined>(undefined);
  const [hotelInfo, setHotelInfo] = useState<HotelSelection | undefined>(undefined);
  const [suggestedDestinations, setSuggestedDestinations] = useState<Destination[]>([]);
  const [replyingTo, setReplyingTo] = useState<ChatReplyRef | null>(null);
  const [prepState, setPrepState] = useState<PrepState>({
    dest: '',
    days: '',
    availableWindow: '',
    budget: '',
    budgetMode: 'per_person',
    originCity: '',
    transitMode: '',
    isTransitPrebooked: false,
    theme: '',
  });
  const prepStateLatestRef = useRef<PrepState>(prepState);
  prepStateLatestRef.current = prepState;
  const activeTripMembersLenRef = useRef<number>(1);
  const [readyMembers, setReadyMembers] = useState<Record<string, boolean>>({});

  const handleToggleReadyMember = async (_memberKey?: string) => {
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
    const filteredRemote = remoteEvents.filter((ev) => !removedTripIdsRef.current.has(ev.id));
    setTrips((prev) => {
      if (filteredRemote.length === 0) {
        return prev.filter((t) => t.id.startsWith('trip-') && !removedTripIdsRef.current.has(t.id));
      }
      const byId = new Map(prev.map((t) => [t.id, t]));
      const mergedRemote = filteredRemote.map((ev) => {
        const existing = byId.get(ev.id);
        const resolvedFallbackRole: MemberRole =
          ev.myRole ??
          (ev.createdBy && userId ? (ev.createdBy === userId ? 'host' : 'member') : 'member');
        const fallbackMembers =
          ev.members.length > 0
            ? ev.members
            : [
                {
                  id: userId || 'm-self',
                  userId: userId || undefined,
                  name: userProfile.fullName || currentUser,
                  role: resolvedFallbackRole,
                  note:
                    userEmail ||
                    (resolvedFallbackRole === 'host' ? 'Trưởng nhóm' : 'Thành viên'),
                  joinedAt: 'Thành viên phòng',
                },
              ];
        if (!existing) return { ...ev, members: fallbackMembers };
        const existingIsFallbackOnly =
          existing.members.length === 1 &&
          existing.members[0].joinedAt === 'Thành viên phòng';
        return {
          ...ev,
          inviteCode: existing.inviteCode || ev.inviteCode,
          invitePolicy: existing.invitePolicy || ev.invitePolicy,
          createdBy: ev.createdBy ?? existing.createdBy,
          myRole: ev.myRole ?? existing.myRole,
          memberCount: ev.memberCount ?? existing.memberCount,
          members:
            existing.members.length > 0 && !existingIsFallbackOnly
              ? existing.members
              : fallbackMembers,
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
      // Only preserve local demo rooms (trip-*); never resurrect deleted/left backend rooms
      const pendingLocal = prev.filter(
        (t) =>
          !remoteIds.has(t.id) &&
          !removedTripIdsRef.current.has(t.id) &&
          t.id.startsWith('trip-')
      );
      return [...pendingLocal, ...mergedRemote];
    });
    if (
      useAppStore.getState().currentTab === 'room' &&
      !useAppStore.getState().activeTripId &&
      filteredRemote.length > 0
    ) {
      setActiveTripId(filteredRemote[0].id);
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
          const refetched = await refetchEvents();
          if (refetched.data?.length) {
            setTrips((prev) => {
              const byId = new Map(prev.map((t) => [t.id, t]));
              return refetched.data!.map((ev) => byId.get(ev.id) ?? ev);
            });
          }
          setIsCreatingNewRoom(false);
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
            setIsCreatingNewRoom(false);
            setCurrentTab('trips');
            showNotice(`Đã gửi yêu cầu tham gia "${res.event_name}". Chờ Trưởng nhóm duyệt.`, 'info');
          } else {
            const [refetched] = await Promise.all([refetchEvents(), refetchMyJoinRequests()]);
            if (refetched.data?.length) {
              setTrips((prev) => {
                const byId = new Map(prev.map((t) => [t.id, t]));
                return refetched.data!.map((ev) => byId.get(ev.id) ?? ev);
              });
            }
            setIsCreatingNewRoom(false);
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
    } else if (pendingAddFriendCode) {
      const fCode = pendingAddFriendCode;
      clearPendingJoin();
      tripApi
        .addFriend(fCode)
        .then((created) => {
          showNotice(`Đã gửi lời mời kết bạn tới ${created.name}.`, 'info');
          setCurrentTab('friends');
        })
        .catch((err) => {
          showNotice(
            err instanceof ApiError ? err.message : 'Không thể gửi lời mời kết bạn từ link.',
            'error'
          );
          setCurrentTab('friends');
        });
    }
  }, [isLoggedIn, pendingInviteToken, pendingJoinCode, pendingAddFriendCode, clearPendingJoin, refetchEvents, refetchMyJoinRequests, setActiveTripId, setCurrentTab, showNotice]);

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
      const rawHydratedGroupSize = (
        roomStateDto?.prep_state as Record<string, unknown> | undefined
      )?.groupSize;
      const hydratedGroupSize =
        typeof rawHydratedGroupSize === 'number' &&
        rawHydratedGroupSize >= 1 &&
        rawHydratedGroupSize <= 100
          ? Math.round(rawHydratedGroupSize)
          : Math.max(1, mappedMembers.length);
      const partitioned = partitionStopsByDay(latestPlan?.stops || [], hydratedGroupSize);
      const allRealStops = Object.values(partitioned.byDay).flat();
      setActivePlanId(latestPlan?.id || '');
      setActivePlanBudgetVnd(
        latestPlan?.total_budget && Number(latestPlan.total_budget) > 0
          ? Number(latestPlan.total_budget)
          : null
      );
      setActivePlanRoadmap(
        Array.isArray(latestPlan?.macro_roadmap)
          ? (latestPlan.macro_roadmap as unknown as Record<string, unknown>[])
          : []
      );
      setFlightInfo(undefined);
      setHotelInfo(deriveHotelFromStops(allRealStops));

      const isHostUser = mappedMembers.some(
        (m) =>
          (userId && m.userId === userId && m.role === 'host') ||
          (!userId && m.name.includes(currentUser) && m.role === 'host')
      );
      const joinReqDtos = isHostUser
        ? await tripApi.listJoinRequests(roomId).catch(() => [])
        : [];

      const mappedRequests = joinReqDtos.map((r) => ({
        id: r.id,
        name: r.user_name,
        note: r.message || r.user_email || '',
        requestedAt: formatIsoToLocalHHMM(r.created_at) || 'Vừa xong',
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
            myRole: mappedMembers.length > 0 ? (isHostUser ? 'host' : 'member') : tr.myRole,
            memberCount: mappedMembers.length > 0 ? mappedMembers.length : tr.memberCount,
            members: mappedMembers.length > 0 ? mappedMembers : tr.members,
            joinRequests: mappedRequests,
            messages: mappedMessages.length > 0 ? mappedMessages : tr.messages,
            checklist: mappedChecklist,
            day1Stops: partitioned.day1,
            day2Stops: partitioned.day2,
            day3Stops: partitioned.day3,
          };
        })
      );

      setMessages(mappedMessages);
      setChecklistItems(mappedChecklist);
      setDay1Stops(partitioned.day1);
      setDay2Stops(partitioned.day2);
      setDay3Stops(partitioned.day3);
      setStopsByDay(partitioned.byDay);
      if (partitioned.day1[0]) {
        setActiveStopId((cur) =>
          allRealStops.some((s) => s.id === cur) ? cur : partitioned.day1[0].id
        );
      }

      const rawSavedProposals = Array.isArray(roomStateDto?.proposals)
        ? (roomStateDto.proposals as unknown as ProposalOption[])
        : [];
      const mockProposalTitles = new Set(Object.values(PROPOSALS).map((p) => p.title));
      const cleanSavedProposals = rawSavedProposals.filter(
        (p) => p && typeof p.title === 'string' && !mockProposalTitles.has(p.title)
      );

      if (latestPlan) {
        const existingA = cleanSavedProposals.find((p) => p.key === 'A') || null;
        const aiProposal = buildMacroProposalFromRoadmap(
          latestPlan,
          typeof roomStateDto?.prep_state?.dest === 'string' ? roomStateDto.prep_state.dest : '',
          typeof roomStateDto?.prep_state?.budget === 'string' ? roomStateDto.prep_state.budget : '',
          existingA
        );
        if (aiProposal) {
          const otherLive = cleanSavedProposals.filter((p) => p.key !== 'A');
          setProposals([aiProposal, ...otherLive]);
        } else {
          setProposals(cleanSavedProposals);
        }
      } else {
        setProposals(cleanSavedProposals);
      }

      if (roomStateDto) {
        setReadyMembers(roomStateDto.ready_members || {});
        if (roomStateDto.online_users) setOnlineUserIds(roomStateDto.online_users);
        const currentTrip = tripsRef.current.find((t) => t.id === roomId);
        const fallbackWindow = formatDateRangeForAvailableWindow(
          currentTrip?.startDate,
          currentTrip?.endDate
        );
        if (roomStateDto.prep_state && Object.keys(roomStateDto.prep_state).length > 0) {
          const ps = roomStateDto.prep_state as Record<string, unknown>;
          setPrepState((prev) => {
            const rawAvail =
              typeof ps.availableWindow === 'string' && ps.availableWindow.trim()
                ? ps.availableWindow
                : prev.availableWindow || fallbackWindow;
            return {
              ...prev,
              dest: typeof ps.dest === 'string' ? cleanFrontendPlaceholder(ps.dest) : prev.dest,
              days: typeof ps.days === 'string' ? cleanFrontendPlaceholder(ps.days) : prev.days,
              availableWindow: rawAvail,
              budget: typeof ps.budget === 'string' ? ps.budget : prev.budget,
              budgetMode:
                ps.budgetMode === 'total' || ps.budgetMode === 'per_person'
                  ? ps.budgetMode
                  : prev.budgetMode,
              groupSize:
                typeof ps.groupSize === 'number' && ps.groupSize >= 1 && ps.groupSize <= 100
                  ? Math.round(ps.groupSize)
                  : prev.groupSize,
              originCity: typeof ps.originCity === 'string' ? ps.originCity : prev.originCity,
              transitMode:
                ps.transitMode === 'FLIGHT' ||
                ps.transitMode === 'TRAIN' ||
                ps.transitMode === 'INTERCITY_BUS' ||
                ps.transitMode === 'NONE' ||
                ps.transitMode === ''
                  ? ps.transitMode
                  : prev.transitMode,
              isTransitPrebooked:
                typeof ps.isTransitPrebooked === 'boolean'
                  ? ps.isTransitPrebooked
                  : prev.isTransitPrebooked,
              outboundTimeWindow:
                typeof ps.outboundTimeWindow === 'string'
                  ? ps.outboundTimeWindow
                  : prev.outboundTimeWindow,
              returnTimeWindow:
                typeof ps.returnTimeWindow === 'string'
                  ? ps.returnTimeWindow
                  : prev.returnTimeWindow,
              flightTripType:
                ps.flightTripType === 'ROUND_TRIP' ||
                ps.flightTripType === 'ONE_WAY' ||
                ps.flightTripType === ''
                  ? ps.flightTripType
                  : prev.flightTripType,
              preferredAirline:
                typeof ps.preferredAirline === 'string'
                  ? ps.preferredAirline
                  : prev.preferredAirline,
              roomsCount:
                typeof ps.roomsCount === 'number' && ps.roomsCount >= 1
                  ? ps.roomsCount
                  : prev.roomsCount,
              hotelPreference:
                typeof ps.hotelPreference === 'string'
                  ? ps.hotelPreference
                  : prev.hotelPreference,
              isHotelPrebooked:
                typeof ps.isHotelPrebooked === 'boolean'
                  ? ps.isHotelPrebooked
                  : prev.isHotelPrebooked,
              theme: typeof ps.theme === 'string' ? ps.theme : prev.theme,
            };
          });
        } else if (fallbackWindow) {
          setPrepState((prev) =>
            prev.availableWindow ? prev : { ...prev, availableWindow: fallbackWindow }
          );
        }
        const hasStops = allRealStops.length > 0;
        const hasMacroRoadmap = Boolean(
          latestPlan?.macro_roadmap && latestPlan.macro_roadmap.length > 0
        );
        const isPlanFinalized =
          latestPlan?.status === 'FINALIZED' ||
          latestPlan?.status === 'ONGOING' ||
          roomStateDto.plan_stage === 'finalized';

        setIsFinalLocked(isPlanFinalized);
        setPhase2Error(null);
        setIsItineraryComplete(isPlanFinalized);
        if (isPlanFinalized) {
          setPlanStage('finalized');
          setPlanVersionLabel(
            latestPlan?.status === 'ONGOING'
              ? `Bản ${latestPlan.version_number} · Đang thích ứng`
              : `Bản ${latestPlan?.version_number || 2} · Đã khóa`
          );
          setIsPhase2Curating(false);
        } else if (hasStops) {
          setPlanStage('detailed');
          setPlanVersionLabel(`Bản ${latestPlan?.version_number || 1} · Đang bình chọn`);
          setIsPhase2Curating(false);
          const hasOpenOverview = allRealStops.some(
            (s) => Boolean(s.overviewRole) && !s.isSlotConfirmed
          );
          if (hasOpenOverview) {
            setActiveDayTab('overview');
          }
        } else if (roomStateDto.plan_stage === 'detailed') {
          setPlanStage('detailed');
          setPlanVersionLabel('v1 VOTING');
          setIsPhase2Curating(true);
        } else if (roomStateDto.plan_stage === 'proposals' || hasMacroRoadmap) {
          setPlanStage('proposals');
          setPlanVersionLabel('Đang chọn hướng đi');
          setIsPhase2Curating(false);
        } else {
          setPlanStage('empty');
          setPlanVersionLabel('Đang chuẩn bị');
          setIsPhase2Curating(false);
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
      const p = (evt.payload || {}) as Record<string, unknown>;
      const curState = useAppStore.getState();
      if (evt.type === 'user:unread_updated') {
        const targetRoomId = typeof p.event_id === 'string' ? p.event_id : '';
        const senderName = typeof p.sender_name === 'string' ? p.sender_name : 'Thành viên';
        const preview = typeof p.preview === 'string' ? p.preview : 'Tin nhắn mới';
        const isViewingThatRoom = curState.currentTab === 'room' && curState.activeTripId === targetRoomId;
        if (targetRoomId && !isViewingThatRoom) {
          setUnreadByRoom((prev) => ({
            ...prev,
            [targetRoomId]: (prev[targetRoomId] || 0) + 1,
          }));
          pushNotification({
            title: senderName,
            body: preview,
            tripId: targetRoomId,
            targetTab: 'room',
          });
        }
        return;
      }
      if (evt.type === 'user:trips_updated') {
        const evtRoomId = typeof p.event_id === 'string' ? p.event_id : '';
        const actionStr = typeof p.action === 'string' ? p.action : '';
        const isRemovedAction =
          actionStr === 'left_and_deleted' ||
          actionStr === 'deleted' ||
          actionStr === 'kicked';
        if (isRemovedAction && evtRoomId) {
          removedTripIdsRef.current.add(evtRoomId);
          setTrips((prev) => prev.filter((t) => t.id !== evtRoomId));
          if (curState.activeTripId === evtRoomId) {
            roomWsClient.disconnect();
            setIsInviteModalOpen(false);
            setActiveTripId('');
            setActivePlanId('');
            setHasSelectedRoom(false);
            setIsCreatingNewRoom(false);
            setCurrentTab('trips');
            window.scrollTo(0, 0);
          }
          void refetchEvents();
          void refetchMyJoinRequests();
          return;
        }
        void refetchEvents();
        void refetchMyJoinRequests();
        const curRoomId = curState.activeTripId;
        if (curRoomId && curRoomId !== 'empty-room' && !removedTripIdsRef.current.has(curRoomId)) {
          void hydrateActiveRoom(curRoomId);
        }
        if (p.action === 'request_approved') {
          pushNotification({
            title: 'Đã được duyệt vào phòng',
            body: 'Trưởng nhóm vừa chấp nhận yêu cầu tham gia chuyến đi của bạn.',
            tripId: typeof p.event_id === 'string' ? p.event_id : undefined,
            targetTab: 'trips',
          });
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
        const curRoomId = curState.activeTripId;
        if (curRoomId && curRoomId !== 'empty-room') {
          void hydrateActiveRoom(curRoomId);
        }
        if (p.action === 'join_requested') {
          pushNotification({
            title: 'Yêu cầu vào phòng mới',
            body: 'Có thành viên vừa xin tham gia phòng chuyến đi của bạn.',
            tripId: typeof p.event_id === 'string' ? p.event_id : undefined,
            targetTab: 'room',
          });
        }
        return;
      }
      if (evt.type === 'user:memories_updated') {
        void refetchMemories();
        return;
      }
      if (evt.type === 'user:friends_updated') {
        if (p.action === 'requested') {
          pushNotification({
            title: 'Lời mời kết bạn mới',
            body: 'Có người vừa gửi lời mời kết bạn tới bạn.',
            targetTab: 'friends',
          });
        } else if (p.action === 'accepted') {
          pushNotification({
            title: 'Đã trở thành bạn bè',
            body: 'Lời mời kết bạn vừa được chấp nhận.',
            targetTab: 'friends',
          });
        }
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
  }, [isLoggedIn, refetchEvents, refetchMyJoinRequests, refetchMemories, hydrateActiveRoom, pushNotification, setActiveTripId, setCurrentTab]);

  // Clear unread counter whenever user opens/views that room
  useEffect(() => {
    if (currentTab === 'room' && activeTripId && activeTripId !== 'empty-room') {
      setUnreadByRoom((prev) => {
        if (!prev[activeTripId]) return prev;
        const next = { ...prev };
        delete next[activeTripId];
        return next;
      });
    }
  }, [currentTab, activeTripId]);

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

      if (evt.type === 'chat:typing') {
        const p = (evt.payload || {}) as Record<string, unknown>;
        const isAiTyping = p.sender === 'concierge' || p.name === '@TripMate';
        if (isAiTyping) {
          const active = Boolean(p.is_typing);
          const taskType = typeof p.task_type === 'string' ? p.task_type.toUpperCase() : '';
          setIsConciergeTyping(active);
          if (taskType === 'CURATE_NEXT_STOP') {
            if (active) {
              setPhase2Error(null);
              setIsPhase2Curating(true);
            }
            setAgentLiveStatus(
              active
                ? '@TripMate AI đang đọc thảo luận nhóm & tìm điểm dừng tiếp theo...'
                : ''
            );
          } else {
            setAgentLiveStatus(
              active ? '@TripMate AI đang xử lý và soạn phản hồi...' : ''
            );
          }
        }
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
            : typeof agentResult?.question === 'string' && agentResult.question.trim()
            ? agentResult.question
            : typeof agentResult?.answer === 'string' && agentResult.answer.trim()
            ? agentResult.answer
            : '';
        if (!resolvedText) return;
        const remoteId =
          typeof payload.id === 'string'
            ? payload.id
            : typeof agentResult?.chat_message_id === 'string'
            ? agentResult.chat_message_id
            : typeof agentResult?.message_id === 'string'
            ? agentResult.message_id
            : undefined;
        const clientMsgId = typeof payload.client_msg_id === 'string' ? payload.client_msg_id : undefined;
        const rawReply =
          payload.reply_to && typeof payload.reply_to === 'object'
            ? (payload.reply_to as Record<string, unknown>)
            : null;
        const replyTo: ChatReplyRef | undefined =
          rawReply && typeof rawReply.id === 'string'
            ? {
                id: rawReply.id,
                role: typeof rawReply.role === 'string' ? rawReply.role : undefined,
                authorName: String(rawReply.author_name || rawReply.authorName || '@TripMate'),
                preview: String(rawReply.preview || ''),
              }
            : undefined;
        const resolvedTrace = Array.isArray(agentResult?.agentTrace)
          ? (agentResult.agentTrace as string[])
          : Array.isArray(payload.agentTrace)
          ? (payload.agentTrace as string[])
          : undefined;
        const typerName = String(payload.name || '');
        if (typerName) {
          setTypingUsers((prev) => prev.filter((n) => n !== typerName));
        }
        const isAiReply = payload.sender === 'concierge' || Boolean(agentResult);
        if (isAiReply) {
          setIsConciergeTyping(false);
          setAgentLiveStatus('');
          if (
            agentResult &&
            agentResult.phase === 'MICRO_CURATION' &&
            (agentResult.execution_status === 'max_steps_reached' ||
              agentResult.execution_status === 'error' ||
              agentResult.execution_status === 'awaiting_user_input')
          ) {
            setIsPhase2Curating(false);
            setPhase2Error(
              resolvedText ||
                'Không thể hoàn tất tìm kiếm địa điểm trong lượt vừa rồi. Bạn có thể nhấn "Thử tìm lại điểm này".'
            );
          }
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
              time:
                typeof payload.created_at === 'string' && payload.created_at
                  ? formatIsoToLocalHHMM(payload.created_at) || 'Vừa xong'
                  : formatIsoToLocalHHMM(new Date().toISOString()) || 'Vừa xong',
              text: resolvedText,
              replyTo,
              isSystemEvent: Boolean(payload.isSystemEvent),
              agentTrace: resolvedTrace,
              flightOptions: Array.isArray(payload.flightOptions)
                ? (payload.flightOptions as ChatMessage['flightOptions'])
                : undefined,
              hotelOptions: Array.isArray(payload.hotelOptions)
                ? (payload.hotelOptions as ChatMessage['hotelOptions'])
                : undefined,
              actionType:
                typeof payload.actionType === 'string'
                  ? (payload.actionType as ChatMessage['actionType'])
                  : undefined,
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
        if (typeof p.plan_id === 'string' && p.plan_id) {
          setActivePlanId(p.plan_id);
        }
        if (p.prep_state && typeof p.prep_state === 'object' && evt.user_id !== userId) {
          const ps = p.prep_state as Record<string, unknown>;
          setPrepState((prev) => ({
            ...prev,
            dest: typeof ps.dest === 'string' ? cleanFrontendPlaceholder(ps.dest) : prev.dest,
            days: typeof ps.days === 'string' ? cleanFrontendPlaceholder(ps.days) : prev.days,
            availableWindow:
              typeof ps.availableWindow === 'string' ? ps.availableWindow : prev.availableWindow,
            budget: typeof ps.budget === 'string' ? ps.budget : prev.budget,
            budgetMode:
              ps.budgetMode === 'total' || ps.budgetMode === 'per_person'
                ? ps.budgetMode
                : prev.budgetMode,
            groupSize:
              typeof ps.groupSize === 'number' && ps.groupSize >= 1 && ps.groupSize <= 100
                ? Math.round(ps.groupSize)
                : prev.groupSize,
            originCity: typeof ps.originCity === 'string' ? ps.originCity : prev.originCity,
            transitMode:
              ps.transitMode === 'FLIGHT' ||
              ps.transitMode === 'TRAIN' ||
              ps.transitMode === 'INTERCITY_BUS' ||
              ps.transitMode === 'NONE' ||
              ps.transitMode === ''
                ? ps.transitMode
                : prev.transitMode,
            isTransitPrebooked:
              typeof ps.isTransitPrebooked === 'boolean'
                ? ps.isTransitPrebooked
                : prev.isTransitPrebooked,
            outboundTimeWindow:
              typeof ps.outboundTimeWindow === 'string'
                ? ps.outboundTimeWindow
                : prev.outboundTimeWindow,
            returnTimeWindow:
              typeof ps.returnTimeWindow === 'string'
                ? ps.returnTimeWindow
                : prev.returnTimeWindow,
            flightTripType:
              ps.flightTripType === 'ROUND_TRIP' ||
              ps.flightTripType === 'ONE_WAY' ||
              ps.flightTripType === ''
                ? ps.flightTripType
                : prev.flightTripType,
            preferredAirline:
              typeof ps.preferredAirline === 'string'
                ? ps.preferredAirline
                : prev.preferredAirline,
            roomsCount:
              typeof ps.roomsCount === 'number' && ps.roomsCount >= 1
                ? ps.roomsCount
                : prev.roomsCount,
            hotelPreference:
              typeof ps.hotelPreference === 'string'
                ? ps.hotelPreference
                : prev.hotelPreference,
            isHotelPrebooked:
              typeof ps.isHotelPrebooked === 'boolean'
                ? ps.isHotelPrebooked
                : prev.isHotelPrebooked,
            theme: typeof ps.theme === 'string' ? ps.theme : prev.theme,
          }));
        }
        if (Array.isArray(p.proposals) && p.proposals.length > 0) {
          const mockTitles = new Set(Object.values(PROPOSALS).map((pr) => pr.title));
          const liveProps = (p.proposals as unknown as ProposalOption[]).filter(
            (pr) => pr && typeof pr.title === 'string' && !mockTitles.has(pr.title)
          );
          if (liveProps.length > 0) setProposals(liveProps);
        }
        if (
          p.plan_stage === 'empty' ||
          p.plan_stage === 'proposals' ||
          p.plan_stage === 'detailed' ||
          p.plan_stage === 'finalized'
        ) {
          setPlanStage(p.plan_stage);
          if (p.plan_stage === 'finalized') {
            setIsFinalLocked(true);
            setPlanVersionLabel('Bản 2 · Đã khóa');
            setIsPhase2Curating(false);
          } else if (p.plan_stage === 'detailed') {
            setIsFinalLocked(false);
          }
        }
        if (typeof p.invite_policy === 'string') {
          setTrips((prev) =>
            prev.map((tr) =>
              tr.id === activeTripId
                ? {
                    ...tr,
                    invitePolicy: (p.invite_policy as InvitePolicy) || tr.invitePolicy,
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
        const payload = evt.payload || {};
        const agentResult =
          payload.agent_result && typeof payload.agent_result === 'object'
            ? (payload.agent_result as Record<string, unknown>)
            : null;
        const incomingPlanId =
          typeof payload.plan_id === 'string' && payload.plan_id
            ? payload.plan_id
            : typeof agentResult?.plan_id === 'string' && agentResult.plan_id
            ? agentResult.plan_id
            : null;
        if (incomingPlanId) {
          setActivePlanId(incomingPlanId);
        }
        const action =
          typeof payload.action === 'string'
            ? payload.action
            : typeof agentResult?.action === 'string'
            ? agentResult.action
            : '';
        const execStatus =
          typeof payload.execution_status === 'string'
            ? payload.execution_status
            : typeof agentResult?.execution_status === 'string'
            ? agentResult.execution_status
            : '';
        const phaseVal =
          typeof payload.phase === 'string'
            ? payload.phase
            : typeof agentResult?.phase === 'string'
            ? agentResult.phase
            : '';

        if (
          action === 'curate_stop_failed' ||
          action === 'micro_curation_failed' ||
          (phaseVal === 'MICRO_CURATION' &&
            (execStatus === 'max_steps_reached' ||
              execStatus === 'error' ||
              execStatus === 'awaiting_user_input'))
        ) {
          setIsPhase2Curating(false);
          setIsConciergeTyping(false);
          setAgentLiveStatus('');
          const errMsg =
            typeof payload.error_message === 'string' && payload.error_message.trim()
              ? payload.error_message.trim()
              : typeof agentResult?.error_message === 'string' && agentResult.error_message.trim()
              ? agentResult.error_message.trim()
              : 'Quá trình tìm & kiểm chứng điểm dừng tiếp theo bị gián đoạn. Nhấn "Thử tìm lại điểm này" để tiếp tục.';
          setPhase2Error(errMsg);
          return;
        }

        if (action === 'curating_next_stop') {
          setPhase2Error(null);
          setIsPhase2Curating(true);
          setIsConciergeTyping(true);
          setAgentLiveStatus(
            '@TripMate AI đang tìm & kiểm chứng điểm tiếp theo (bám sát tọa độ điểm vừa chốt)...'
          );
          return;
        }

        if (action === 'macro_locked' || payload.macro_locked === true) {
          setPlanStage('detailed');
          setActiveDayTab('day1');
          setIsItineraryComplete(false);
          setPhase2Error(null);
          setIsPhase2Curating(true);
          setIsConciergeTyping(true);
          setAgentLiveStatus('@TripMate AI đang chuẩn bị vé máy bay / chỗ ở & điểm dừng đầu tiên...');
        } else {
          setIsConciergeTyping(false);
          setAgentLiveStatus('');
        }
        if (action === 'final_locked' || payload.final_locked === true) {
          setIsFinalLocked(true);
          setIsItineraryComplete(true);
          setPlanStage('finalized');
          setPlanVersionLabel('Bản 2 · Đã khóa');
          setIsPhase2Curating(false);
          setPhase2Error(null);
        }
        if (
          action === 'overview_logistics_curated' ||
          action === 'overview_logistics_pending' ||
          payload.open_overview_tab === true ||
          agentResult?.open_overview_tab === true
        ) {
          setPlanStage('detailed');
          setActiveDayTab('overview');
          setIsPhase2Curating(false);
          setPhase2Error(null);
        }
        if (action === 'stop_curated') {
          const completeFlag = Boolean(
            agentResult?.is_itinerary_complete ?? payload.is_itinerary_complete ?? false
          );
          setIsItineraryComplete(completeFlag);
          setIsPhase2Curating(false);
          setPhase2Error(null);
          const curatedDay = Number(agentResult?.day_number ?? payload.day_number ?? 0);
          if (curatedDay >= 1) {
            setActiveDayTab(`day${curatedDay}`);
          }
        }
        if (
          action === 'stop_reopened_with_candidate' ||
          action === 'stop_reopened' ||
          action === 'stop_inserted' ||
          action === 'stop_updated' ||
          action === 'stop_adapted'
        ) {
          setIsPhase2Curating(false);
          setPhase2Error(null);
          const affectedOverviewRole =
            typeof payload.overview_role === 'string' && payload.overview_role
              ? payload.overview_role
              : typeof agentResult?.overview_role === 'string' && agentResult.overview_role
              ? agentResult.overview_role
              : '';
          if (affectedOverviewRole) {
            setActiveDayTab('overview');
          } else {
            const affectedDay = Number(agentResult?.day_number ?? payload.day_number ?? 0);
            if (affectedDay >= 1) {
              setActiveDayTab(`day${affectedDay}`);
            }
          }
          const affectedStopId =
            typeof payload.new_stop_id === 'string' && payload.new_stop_id
              ? payload.new_stop_id
              : typeof agentResult?.new_stop_id === 'string' && agentResult.new_stop_id
              ? agentResult.new_stop_id
              : typeof payload.stop_id === 'string' && payload.stop_id
              ? payload.stop_id
              : typeof agentResult?.stop_id === 'string' && agentResult.stop_id
              ? agentResult.stop_id
              : null;
          if (affectedStopId) {
            setActiveStopId(affectedStopId);
          }
        }
        if (typeof agentResult?.summary === 'string' && agentResult.summary.trim()) {
          const summaryText = agentResult.summary.trim();
          const persistedMsgId =
            typeof agentResult.chat_message_id === 'string'
              ? agentResult.chat_message_id
              : typeof agentResult.message_id === 'string'
              ? agentResult.message_id
              : typeof payload.entry_id === 'string'
              ? `plan-upd-${payload.entry_id}`
              : undefined;
          const trace = Array.isArray(agentResult.agentTrace)
            ? (agentResult.agentTrace as string[])
            : undefined;
          setMessages((prev) => {
            if (persistedMsgId && prev.some((m) => m.remoteId === persistedMsgId)) return prev;
            return [
              ...prev,
              {
                id: Date.now() + Math.floor(Math.random() * 10000),
                remoteId: persistedMsgId,
                sender: 'concierge',
                name: '@TripMate',
                time: formatIsoToLocalHHMM(new Date().toISOString()) || 'Vừa xong',
                text: summaryText,
                agentTrace: trace,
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
            setActivePlanBudgetVnd(
              latest.total_budget && Number(latest.total_budget) > 0
                ? Number(latest.total_budget)
                : null
            );
            setActivePlanRoadmap(
              Array.isArray(latest.macro_roadmap)
                ? (latest.macro_roadmap as unknown as Record<string, unknown>[])
                : []
            );
            const mockTitles = new Set(Object.values(PROPOSALS).map((pr) => pr.title));
            setProposals((prev) => {
              const livePrev = prev.filter((p) => !mockTitles.has(p.title));
              const existingA = livePrev.find((p) => p.key === 'A') || null;
              const aiProposal = buildMacroProposalFromRoadmap(
                latest,
                prepStateLatestRef.current.dest || latest.title,
                prepStateLatestRef.current.budget || '',
                existingA
              );
              if (!aiProposal) return livePrev;
              return [aiProposal, ...livePrev.filter((p) => p.key !== 'A')];
            });
            if (latest.macro_roadmap?.length && !latest.stops?.length) {
              setPlanStage((prev) => (prev === 'empty' ? 'proposals' : prev));
            }
            if (latest.stops?.length) {
              const effectiveGroupSize =
                prepStateLatestRef.current.groupSize && prepStateLatestRef.current.groupSize >= 1
                  ? prepStateLatestRef.current.groupSize
                  : activeTripMembersLenRef.current;
              const partitioned = partitionStopsByDay(latest.stops, effectiveGroupSize);
              const allStops = Object.values(partitioned.byDay).flat();
              setDay1Stops(partitioned.day1);
              setDay2Stops(partitioned.day2);
              setDay3Stops(partitioned.day3);
              setStopsByDay(partitioned.byDay);
              setHotelInfo(deriveHotelFromStops(allStops));
              setIsPhase2Curating(false);
              setPhase2Error(null);
              if (latest.status === 'FINALIZED' || latest.status === 'ONGOING') {
                setIsFinalLocked(true);
                setPlanStage('finalized');
                setPlanVersionLabel(
                  latest.status === 'ONGOING'
                    ? `Bản ${latest.version_number} · Đang thích ứng`
                    : `Bản ${latest.version_number} · Đã khóa`
                );
              } else {
                setIsFinalLocked(false);
                setPlanStage('detailed');
                setPlanVersionLabel(`Bản ${latest.version_number} · Đang bình chọn`);
              }
            } else if (action === 'stop_removed') {
              setDay1Stops([]);
              setDay2Stops([]);
              setDay3Stops([]);
              setStopsByDay({});
              setHotelInfo(undefined);
              setIsPhase2Curating(false);
              setPhase2Error(null);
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
  activeTripMembersLenRef.current = Math.max(1, activeTrip.members.length);
  const activeRole: MemberRole =
    activeTrip.members.find(
      (m) =>
        (userId && m.userId === userId) ||
        m.name.includes(currentUser) ||
        (userEmail && m.note === userEmail)
    )?.role || (isLoggedIn && activeTrip.members.length === 0 ? 'host' : 'member');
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
        const [refetched] = await Promise.all([refetchEvents(), refetchMyJoinRequests()]);
        if (refetched.data?.length) {
          setTrips((prev) => {
            const byId = new Map(prev.map((t) => [t.id, t]));
            return refetched.data!.map((ev) => byId.get(ev.id) ?? ev);
          });
        }
        setIsCreatingNewRoom(false);
        setActiveTripId(res.event_id);
        setHasSelectedRoom(true);
        setCurrentTab('room');
        showNotice('Đã tham gia phòng chuyến đi qua link mời.', 'info');
        return true;
      }
      const res = await tripApi.joinByCode(cleanCode, parsed.mode, message);
      if (res.status === 'pending_approval') {
        await refetchMyJoinRequests();
        setIsCreatingNewRoom(false);
        setCurrentTab('trips');
        showNotice(`Đã gửi yêu cầu tham gia "${res.event_name}". Chờ Trưởng nhóm duyệt.`, 'info');
        return true;
      }
      const [refetched] = await Promise.all([refetchEvents(), refetchMyJoinRequests()]);
      if (refetched.data?.length) {
        setTrips((prev) => {
          const byId = new Map(prev.map((t) => [t.id, t]));
          return refetched.data!.map((ev) => byId.get(ev.id) ?? ev);
        });
      }
      setIsCreatingNewRoom(false);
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
        setFlightInfo(isLiveRoomId(nextTrip.id) ? undefined : nextTrip.flightInfo);
        setHotelInfo(isLiveRoomId(nextTrip.id) ? undefined : nextTrip.hotelInfo);
        setProposals([]);
        setVersionHistory([]);
        setActivePlanBudgetVnd(null);
        setActivePlanRoadmap([]);
        setIsPhase2Curating(false);
        setDay1Stops(nextTrip.day1Stops);
        setDay2Stops(nextTrip.day2Stops);
        setDay3Stops(nextTrip.day3Stops);
        setStopsByDay({
          1: nextTrip.day1Stops,
          2: nextTrip.day2Stops,
          3: nextTrip.day3Stops,
        });
        setActiveStopId(nextTrip.day1Stops[0]?.id || '');
        setActiveDayTab('overview');
        setMessages(nextTrip.messages);
        setChecklistItems(nextTrip.checklist);
        setWeatherAlert(null);
      } else {
        setActiveTripId(targetTripId);
      }
    }
    setIsCreatingNewRoom(false);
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
    budget?: string;
    scope?: TripScope;
    vibe?: string;
    invitePolicy?: InvitePolicy;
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

    const cleanDest = cleanFrontendPlaceholder(input.destination);
    const cleanDuration = cleanFrontendPlaceholder(input.duration);
    const startIso = input.startDate ? `${input.startDate.slice(0, 10)}T09:00:00Z` : null;
    const endIso = input.endDate ? `${input.endDate.slice(0, 10)}T18:00:00Z` : null;

    if (isLoggedIn) {
      try {
        const created = await tripApi.createEvent({
          name: input.title,
          destination: cleanDest || null,
          start_date: startIso,
          end_date: endIso,
          scope: chosenScope,
          invite_policy:
            chosenPolicy === 'FRIENDS_AUTO'
              ? 'FRIENDS_AUTO'
              : chosenPolicy === 'OPEN_FRIENDS'
                ? 'INSTANT'
                : 'APPROVAL_REQUIRED',
        });
        if (created?.id) {
          newId = created.id;
          const liveState = await tripApi
            .updateRoomState(newId, {
              invite_policy: chosenPolicy,
              prep_state: {
                dest: cleanDest,
                days: cleanDuration,
                availableWindow:
                  input.startDate && input.endDate ? `${input.startDate} → ${input.endDate}` : '',
                budget: input.budget || '',
                budgetMode: 'per_person',
                originCity: '',
                transitMode: '',
                isTransitPrebooked: false,
                theme: cleanFrontendPlaceholder(input.vibe),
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
    setProposals([]);
    setSelectedProposalKey('A');
    setActiveDayTab('overview');
    setFlightInfo(undefined);
    setHotelInfo(undefined);
    setVersionHistory([]);
    setActivePlanBudgetVnd(null);
    setActivePlanRoadmap([]);
    setIsPhase2Curating(false);
    setPlanVersionLabel(newTrip.planVersionLabel);
    setIsFinalLocked(false);
    setDay1Stops([]);
    setDay2Stops([]);
    setDay3Stops([]);
    setStopsByDay({});
    setActiveStopId('');
    setMessages(newTrip.messages);
    setChecklistItems([]);
    setReadyMembers({ [userId || currentUser]: false });
    setPrepState({
      dest: cleanDest,
      days: cleanDuration,
      availableWindow:
        input.startDate && input.endDate ? `${input.startDate} → ${input.endDate}` : '',
      budget: input.budget || '',
      budgetMode: 'per_person',
      originCity: '',
      transitMode: '',
      isTransitPrebooked: false,
      theme: cleanFrontendPlaceholder(input.vibe),
    });
    setIsCreatingNewRoom(false);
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
    appendAndSyncConciergeMessage({
      isSystemEvent: true,
      text: `${reqName} vừa gửi yêu cầu tham gia phòng. Trưởng nhóm mở mục "Mời bạn" để Phê duyệt hoặc Từ chối.`,
    });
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
    appendAndSyncConciergeMessage({
      isSystemEvent: true,
      text: `Trưởng nhóm đã xác nhận ${req.name} vào phòng với quyền Thành viên.`,
    });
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
      members: req ? t.members.filter((m) => !m.name.startsWith(req.name)) : t.members,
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

  const handleRejectFriend = (friendId: string) => {
    if (isLoggedIn && !friendId.startsWith('fr-')) {
      tripApi.rejectFriend(friendId).catch((err) => {
        showNotice(err instanceof ApiError ? err.message : 'Lỗi từ chối kết bạn.', 'error');
      });
    }
    setFriends((prev) => prev.filter((f) => f.id !== friendId));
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
    let clean = name.trim();
    if (!clean) return;
    const urlMatch = clean.match(/\/add-friend\/([^/?#]+)/i);
    if (urlMatch) clean = decodeURIComponent(urlMatch[1]);
    const existing = friends.find(
      (f) =>
        f.name.toLowerCase() === clean.toLowerCase() ||
        (f.note && f.note.toLowerCase() === clean.toLowerCase())
    );
    if (existing) {
      showNotice(
        existing.status === 'accepted'
          ? `Bạn và ${existing.name} đã là bạn bè.`
          : existing.status === 'pending_outgoing'
            ? `Bạn đã gửi lời mời kết bạn tới ${existing.name} rồi.`
            : `${existing.name} đã gửi lời mời kết bạn cho bạn — hãy bấm Xác nhận ở mục Lời mời kết bạn.`,
        'info'
      );
      return;
    }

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

  const handleInviteFriendToRoom = async (friendId: string, targetTripId?: string) => {
    const friend = friends.find((f) => f.id === friendId && f.status === 'accepted');
    const tripId = targetTripId || activeTripId;
    const targetTrip = trips.find((t) => t.id === tripId);
    if (!friend || !targetTrip) return;
    const already = targetTrip.members.find((m) => m.name.startsWith(friend.name));
    if (already) {
      showNotice(`${friend.name} đã có trong phòng rồi.`, 'info');
      return;
    }
    const isHostInTarget =
      (tripId === activeTripId && activeRole === 'host') ||
      targetTrip.members.some(
        (m) => m.role === 'host' && ((userId && m.userId === userId) || m.name === currentUser)
      );

    if (isLoggedIn && !tripId.startsWith('trip-')) {
      try {
        const res = await tripApi.inviteFriendToEvent(tripId, {
          friend_id: friend.id,
          email: friend.note?.includes('@') ? friend.note : undefined,
          name: friend.name,
        });
        if (res.status === 'pending_approval') {
          const newReq = {
            id: res.request_id || `req-${Date.now()}`,
            name: res.user_name || friend.name,
            note: `Được ${currentUser} mời vào phòng`,
            requestedAt: 'Vừa xong',
            status: 'pending' as const,
          };
          updateTripById(tripId, (t) => ({
            ...t,
            joinRequests: t.joinRequests.some((r) => r.id === newReq.id)
              ? t.joinRequests
              : [newReq, ...t.joinRequests],
          }));
          if (tripId === activeTripId) {
            appendAndSyncConciergeMessage({
              isSystemEvent: true,
              text: `${currentUser} đã mời ${friend.name} (Bạn bè) vào phòng · đang chờ Trưởng nhóm duyệt.`,
            });
          }
          showNotice(
            res.message || `Đã gửi đề xuất mời ${friend.name} — đang chờ Trưởng nhóm duyệt.`,
            'info'
          );
          return;
        }
        updateTripById(tripId, (t) => ({
          ...t,
          members: [
            ...t.members,
            {
              id: res.user_id || `mem-${Date.now()}`,
              name: res.user_name || friend.name,
              role: 'member',
              note: friend.note || 'Được mời từ danh sách bạn bè',
              joinedAt: 'Vừa mời',
            },
          ],
        }));
        if (tripId === activeTripId) {
          appendAndSyncConciergeMessage({
            isSystemEvent: true,
            text: `${currentUser} đã mời ${friend.name} (Bạn bè) vào phòng · đã tham gia Thành viên.`,
          });
        }
        showNotice(res.message || `Đã mời ${friend.name} vào phòng.`, 'info');
        return;
      } catch (err) {
        showNotice(
          err instanceof ApiError ? err.message : 'Không thể gửi lời mời vào phòng.',
          'error'
        );
        return;
      }
    }

    if (!isHostInTarget) {
      const newReq = {
        id: `req-${Date.now()}`,
        name: friend.name,
        note: `Được ${currentUser} mời vào phòng`,
        requestedAt: 'Vừa xong',
        status: 'pending' as const,
      };
      updateTripById(tripId, (t) => ({
        ...t,
        joinRequests: [newReq, ...t.joinRequests],
      }));
      if (tripId === activeTripId) {
        appendAndSyncConciergeMessage({
          isSystemEvent: true,
          text: `${currentUser} đã mời ${friend.name} (Bạn bè) vào phòng · đang chờ Trưởng nhóm duyệt.`,
        });
      }
      showNotice(`Đã gửi đề xuất mời ${friend.name} — đang chờ Trưởng nhóm duyệt.`, 'info');
      return;
    }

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
      members: [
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
      appendAndSyncConciergeMessage({
        isSystemEvent: true,
        text: `Trưởng nhóm đã gỡ ${target.name} khỏi danh sách thành viên phòng.`,
      });
    }
  };

  const handleLeaveRoom = async () => {
    const targetId = activeTripId;
    if (!targetId || targetId === 'empty-room') return;

    const finalizeExitRoom = () => {
      removedTripIdsRef.current.add(targetId);
      roomWsClient.disconnect();
      setIsInviteModalOpen(false);
      setTrips((prev) => prev.filter((t) => t.id !== targetId));
      setActiveTripId('');
      setActivePlanId('');
      setHasSelectedRoom(false);
      setIsCreatingNewRoom(false);
      setCurrentTab('trips');
      window.scrollTo(0, 0);
    };

    if (isLoggedIn && !targetId.startsWith('trip-')) {
      try {
        const res = await tripApi.leaveEvent(targetId);
        finalizeExitRoom();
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
        if (err instanceof ApiError && err.status === 404) {
          finalizeExitRoom();
          void refetchEvents();
          showNotice('Phòng đã được giải tán. Đã chuyển về danh sách chuyến đi.', 'info');
          return;
        }
        showNotice(err instanceof ApiError ? err.message : 'Không thể rời khỏi phòng.', 'error');
        return;
      }
    }
    finalizeExitRoom();
  };

  const handleDeleteRoom = async () => {
    const targetId = activeTripId;
    if (!targetId || targetId === 'empty-room') return;

    const finalizeDeleteRoom = () => {
      removedTripIdsRef.current.add(targetId);
      roomWsClient.disconnect();
      setIsInviteModalOpen(false);
      setTrips((prev) => prev.filter((t) => t.id !== targetId));
      setActiveTripId('');
      setActivePlanId('');
      setHasSelectedRoom(false);
      setIsCreatingNewRoom(false);
      setCurrentTab('trips');
      window.scrollTo(0, 0);
    };

    if (isLoggedIn && !targetId.startsWith('trip-')) {
      try {
        await tripApi.deleteEvent(targetId);
        finalizeDeleteRoom();
        void refetchEvents();
        showNotice('Đã xóa vĩnh viễn phòng chuyến đi.', 'info');
        return;
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          finalizeDeleteRoom();
          void refetchEvents();
          showNotice('Phòng đã được xóa. Đã chuyển về danh sách chuyến đi.', 'info');
          return;
        }
        showNotice(err instanceof ApiError ? err.message : 'Không thể xóa phòng.', 'error');
        return;
      }
    }
    finalizeDeleteRoom();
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
    const likeKey = userId || currentUser;
    updateTripById(tripId, (t) => ({
      ...t,
      memories: t.memories.map((m) => {
        if (m.id !== postId) return m;
        const liked = m.likes.includes(likeKey) || m.likes.includes(currentUser);
        return {
          ...m,
          likes: liked
            ? m.likes.filter((u) => u !== likeKey && u !== currentUser)
            : [...m.likes, likeKey],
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

  const activeDayNumber = useMemo(() => {
    const m = /^day(\d+)$/.exec(activeDayTab);
    return m ? Number(m[1]) : 1;
  }, [activeDayTab]);

  const currentStops = useMemo(() => {
    if (activeDayTab === 'overview') {
      const all = Object.values(stopsByDay).flat();
      return all.length > 0 ? all : [...day1Stops, ...day2Stops, ...day3Stops];
    }
    if (stopsByDay[activeDayNumber]) return stopsByDay[activeDayNumber];
    if (activeDayNumber === 1) return day1Stops;
    if (activeDayNumber === 2) return day2Stops;
    if (activeDayNumber === 3) return day3Stops;
    return [];
  }, [activeDayTab, activeDayNumber, stopsByDay, day1Stops, day2Stops, day3Stops]);

  const updateStopAcrossDays = (stopId: string, mapper: (stop: Stop) => Stop) => {
    const mapList = (list: Stop[]) =>
      list.some((s) => s.id === stopId) ? list.map((s) => (s.id === stopId ? mapper(s) : s)) : list;
    setStopsByDay((prev) => {
      let changed = false;
      const next: Record<number, Stop[]> = {};
      for (const [k, arr] of Object.entries(prev)) {
        const dayKey = Number(k);
        if (arr.some((s) => s.id === stopId)) {
          next[dayKey] = arr.map((s) => (s.id === stopId ? mapper(s) : s));
          changed = true;
        } else {
          next[dayKey] = arr;
        }
      }
      return changed ? next : prev;
    });
    setDay1Stops(mapList);
    setDay2Stops(mapList);
    setDay3Stops(mapList);
  };

  const setCurrentStopsForActiveDay = (updater: (prev: Stop[]) => Stop[]) => {
    const targetDay = activeDayTab === 'overview' ? 1 : activeDayNumber;
    setStopsByDay((prev) => {
      const existing =
        prev[targetDay] ??
        (targetDay === 1 ? day1Stops : targetDay === 2 ? day2Stops : targetDay === 3 ? day3Stops : []);
      return { ...prev, [targetDay]: updater(existing) };
    });
    if (targetDay === 1) {
      setDay1Stops(updater);
    } else if (targetDay === 2) {
      setDay2Stops(updater);
    } else if (targetDay === 3) {
      setDay3Stops(updater);
    }
  };

  const launchRoomAuthenticated = (payload: PlanningLaunchPayload) => {
    const start = payload.startDate || '';
    const end = payload.endDate || '';
    const title = payload.title?.trim() || (payload.destination ? `${payload.destination}${payload.duration ? ` · ${payload.duration}` : ''}` : 'Chuyến đi mới');
    void handleCreateTrip({
      title,
      destination: payload.destination,
      startDate: start,
      endDate: end,
      duration: payload.duration,
      scope: payload.scope,
      vibe: payload.vibe,
      invitePolicy: payload.invitePolicy,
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
    setIsCreatingNewRoom(false);
    setHasSelectedRoom(true);
    setCurrentTab('room');
    setMobileRoomPane('chat');
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'user',
        name: currentUser,
        time: formatIsoToLocalHHMM(new Date().toISOString()) || 'Vừa xong',
        text: '@TripMate Cuối tuần này tụi mình muốn đi đâu đó chill nhẹ cùng nhau.',
      },
    ]);
    setIsConciergeTyping(true);
    setTimeout(() => {
      setIsConciergeTyping(false);
      appendAndSyncConciergeMessage({
        time: '09:01',
        text: 'Nghe hấp dẫn đó! Nhóm mình dự định đi đâu (ví dụ Phố Cổ Hội An, Đà Nẵng hay Kyoto), đi mấy ngày, tầm bao nhiêu tiền mỗi người và có ai kiêng món gì không để mình gợi ý vài hướng đi hợp lý nhé?',
      });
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

    const isLiveRoom = Boolean(
      isLoggedIn && activeTripId && !activeTripId.startsWith('trip-') && activeTripId !== 'empty-room'
    );

    if (isLiveRoom) {
      const realDest =
        cleanFrontendPlaceholder(input.destination) ||
        cleanFrontendPlaceholder(activeTrip.destination) ||
        undefined;
      const realDur =
        cleanFrontendPlaceholder(input.duration) ||
        cleanFrontendPlaceholder(activeTrip.duration) ||
        undefined;
      const realBudget = input.budget?.trim() || undefined;
      const realTheme = cleanFrontendPlaceholder(input.theme) || undefined;
      const realOrigin = cleanFrontendPlaceholder(prepState.originCity) || undefined;
      const realTransit = prepState.transitMode || undefined;
      const realPrebooked = Boolean(prepState.isTransitPrebooked);
      const memberCount = Math.max(
        1,
        prepState.groupSize && prepState.groupSize >= 1
          ? prepState.groupSize
          : activeTrip.members.length
      );
      const { start_date, end_date } = resolveGeneratePlanDates(
        activeTrip.startDate,
        activeTrip.endDate,
        realDur
      );
      const budgetTier = inferBudgetTier(realBudget);
      const parsedBudgetVnd = parseBudgetVnd(realBudget, prepState.budgetMode, memberCount);
      if (realDest) {
        setTripTitle(realDur ? `${realDest} · ${realDur}` : realDest);
      }
      setIsConciergeTyping(true);
      setAgentLiveStatus('@TripMate AI đang kiểm tra thông tin phòng và soạn lịch trình...');
      tripApi
        .updateRoomState(activeTripId, {
          prep_state: {
            ...(realDest ? { dest: realDest } : {}),
            ...(realDur ? { days: realDur } : {}),
            ...(input.availableWindow?.trim() ? { availableWindow: input.availableWindow.trim() } : {}),
            ...(realBudget ? { budget: realBudget } : {}),
            ...(prepState.budgetMode ? { budgetMode: prepState.budgetMode } : {}),
            ...(realOrigin ? { originCity: realOrigin } : {}),
            ...(realTransit ? { transitMode: realTransit } : {}),
            isTransitPrebooked: realPrebooked,
            ...(realTheme ? { theme: realTheme } : {}),
          },
        })
        .catch(() => {});

      const promptParts: string[] = [];
      if (realDest) promptParts.push(`điểm đến: ${realDest}`);
      if (realDur) promptParts.push(`thời lượng: ${realDur}`);
      if (input.availableWindow?.trim()) promptParts.push(`lịch rảnh: ${input.availableWindow.trim()}`);
      if (realBudget) {
        const unitLabel = prepState.budgetMode === 'total' ? 'tổng cả nhóm' : 'mỗi người';
        promptParts.push(`ngân sách: ${realBudget} (${unitLabel})`);
      }
      if (realOrigin) promptParts.push(`xuất phát từ: ${realOrigin}`);
      if (realTransit) promptParts.push(`di chuyển liên tỉnh: ${realTransit}`);
      if (realPrebooked) promptParts.push('đã đặt vé liên tỉnh trước');
      if (realTheme) promptParts.push(`phong cách: ${realTheme}`);
      if (input.note?.trim()) promptParts.push(`ghi chú: ${input.note.trim()}`);

      tripApi
        .generatePlan(activeTripId, {
          destination: realDest ?? null,
          start_date: start_date ?? null,
          end_date: end_date ?? null,
          prompt:
            promptParts.length > 0
              ? `Lập lịch trình cho nhóm (${promptParts.join(', ')})`
              : 'Lập lịch trình cho nhóm dựa trên thông tin phòng hiện có',
          budget_tier: budgetTier ?? null,
          total_budget: parsedBudgetVnd ?? null,
          origin_city: realOrigin ?? null,
          transit_mode: realTransit ?? null,
          is_transit_prebooked: realPrebooked,
        })
        .then((plan) => {
          if (plan?.id) setActivePlanId(plan.id);
          showNotice('Đã gửi yêu cầu tới @TripMate AI. Nếu còn thiếu thông tin, AI sẽ hỏi ngay trong khung chat.', 'info');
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
      return;
    }

    setTripTitle(`${destName} · ${durName}`);
    setPlanStage('proposals');
    setProposals(dynamicProposals);
    appendAndSyncConciergeMessage({
      text: `${scheduleCalc} Mình đã tổng hợp 3 hướng đi phù hợp cho nhóm ở ${destName}. Mọi người xem bên phải rồi chọn hướng ưng ý nhé:`,
      filterValidation: {
        location: destName,
        duration: durName,
        budget: budgetName,
        constraints: [input.availableWindow || 'Linh hoạt giờ đi', themeName],
      },
      options: dynamicProposals,
    });
  };

  const handleAddCustomCandidate = (
    stopId: string,
    candInput: { name: string; desc: string; cost: string }
  ) => {
    const rawFeedback = candInput.name.trim();
    if (!rawFeedback) return;
    const isLiveRoom = Boolean(
      isLoggedIn && activeTripId && !activeTripId.startsWith('trip-') && activeTripId !== 'empty-room'
    );

    if (isLiveRoom) {
      if (activePlanId) {
        setIsConciergeTyping(true);
        setAgentLiveStatus('@TripMate AI đang tìm địa điểm phù hợp cho điểm dừng này...');
        tripApi
          .suggestStopCandidate(activeTripId, activePlanId, stopId, {
            place_name: rawFeedback,
            reason: candInput.desc.trim() || undefined,
          })
          .then((res) => {
            showNotice(
              res.message || 'Đã gửi yêu cầu tìm địa điểm thay thế cho @TripMate AI.',
              'info'
            );
            if (res.status === 'QUEUED_FOR_TRIPMATE') {
              return null;
            }
            setIsConciergeTyping(false);
            setAgentLiveStatus('');
            return tripApi.listPlans(activeTripId);
          })
          .then((plans) => {
            if (!plans) return;
            const latest = selectActivePlan(plans);
            if (!latest?.stops?.length) return;
            const effectiveGroupSize =
              prepStateLatestRef.current.groupSize && prepStateLatestRef.current.groupSize >= 1
                ? prepStateLatestRef.current.groupSize
                : Math.max(1, activeTrip.members.length);
            const partitioned = partitionStopsByDay(latest.stops, effectiveGroupSize);
            setDay1Stops(partitioned.day1);
            setDay2Stops(partitioned.day2);
            setDay3Stops(partitioned.day3);
            setStopsByDay(partitioned.byDay);
          })
          .catch((err) => {
            setIsConciergeTyping(false);
            setAgentLiveStatus('');
            showNotice(
              err instanceof ApiError
                ? `Không thể gửi đề xuất địa điểm: ${err.message}`
                : 'Không thể gửi đề xuất địa điểm tới máy chủ.',
              'error'
            );
          });
      } else {
        handleSendPrompt(`@TripMate Gợi ý thêm địa điểm "${rawFeedback}"`);
      }
      return;
    }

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

    appendAndSyncUserMessage(`@TripMate ${rawFeedback}`);
    appendAndSyncConciergeMessage({
      text: `${reviewedDesc} Mình đã thêm "${reviewedName}" lên bảng ở giữa để cả nhóm tiếp tục chọn nhé!`,
    });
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
    // Issue 105: Enforce single-choice voting per user across Stage 2 Phần 1 proposals
    // (clicking an already-liked proposal toggles it off; clicking another moves the vote cleanly).
    setProposals((prev) => {
      const target = prev.find((p) => p.key === key);
      const alreadyVotedTarget = Boolean(target?.votes?.includes(currentUser));
      const next = prev.map((p) => {
        const cleanedVotes = (p.votes || []).filter((v) => v !== currentUser);
        if (p.key !== key) {
          return { ...p, votes: cleanedVotes };
        }
        return {
          ...p,
          votes: alreadyVotedTarget ? cleanedVotes : [...cleanedVotes, currentUser],
          dislikes: alreadyVotedTarget
            ? p.dislikes
            : (p.dislikes || []).filter((v) => v !== currentUser),
        };
      });
      syncLiveRoomState({ proposals: next });
      return next;
    });
  };

  const handleDislikeProposal = (key: string) => {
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
    setProposals((prev) => {
      const next = prev.map((p) => {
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
                const already = opt.votes.includes(currentUser);
                const nextVotes = already
                  ? opt.votes.filter((v) => v !== currentUser)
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
      });
      syncLiveRoomState({ proposals: next });
      return next;
    });
  };

  const handleSuggestMacroOption = (feedback: string) => {
    const raw = feedback.trim();
    if (!raw) return;

    if (isLoggedIn && isLiveRoomId(activeTripId)) {
      if (activePlanId) {
        setIsConciergeTyping(true);
        setAgentLiveStatus('@TripMate AI đang cập nhật hướng đi theo góp ý của nhóm...');
        tripApi
          .suggestMacroOption(activeTripId, activePlanId, { feedback: raw })
          .then((res) => {
            showNotice(res.message || 'Đã gửi góp ý hướng đi tới @TripMate AI.', 'info');
          })
          .catch((err) => {
            setIsConciergeTyping(false);
            setAgentLiveStatus('');
            showNotice(
              err instanceof ApiError
                ? `Không thể gửi góp ý hướng đi: ${err.message}`
                : 'Không thể gửi góp ý hướng đi tới máy chủ.',
              'error'
            );
          });
      } else {
        handleSendPrompt(`@TripMate Góp ý hướng đi: ${raw}`);
      }
      return;
    }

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
    appendAndSyncUserMessage(`@TripMate Góp ý hướng đi: ${raw}`);
    appendAndSyncConciergeMessage({
      text: `${vibe} Mình đã thêm "${title}" vào danh sách hướng đi tổng thể để cả nhóm vote nhé!`,
    });
  };

  const handleSuggestDayTheme = (
    proposalKey: string,
    dayNum: number,
    feedback: string
  ) => {
    const raw = feedback.trim();
    if (!raw) return;

    if (isLoggedIn && isLiveRoomId(activeTripId)) {
      if (activePlanId) {
        setIsConciergeTyping(true);
        setAgentLiveStatus(`@TripMate AI đang cập nhật chủ đề Ngày ${dayNum}...`);
        tripApi
          .suggestDayTheme(activeTripId, activePlanId, {
            day_number: dayNum,
            suggested_theme: raw.slice(0, 255),
            note: raw,
          })
          .then((res) => {
            showNotice(res.message || `Đã gửi góp ý chủ đề Ngày ${dayNum} tới @TripMate AI.`, 'info');
            if (res.status === 'QUEUED_FOR_TRIPMATE') {
              return null;
            }
            return Promise.all([
              tripApi.listPlans(activeTripId),
              tripApi.getRoomState(activeTripId).catch(() => null),
            ]);
          })
          .then((bundle) => {
            if (!bundle) return;
            const [plans, roomStateDto] = bundle;
            const mockTitles = new Set(Object.values(PROPOSALS).map((pr) => pr.title));
            const serverProps = Array.isArray(roomStateDto?.proposals)
              ? (roomStateDto.proposals as unknown as ProposalOption[]).filter(
                  (pr) => pr && typeof pr.title === 'string' && !mockTitles.has(pr.title)
                )
              : [];
            if (serverProps.length > 0) {
              setProposals(serverProps);
              return;
            }
            const latest = selectActivePlan(plans);
            if (!latest) return;
            setProposals((prev) => {
              const livePrev = prev.filter((p) => !mockTitles.has(p.title));
              const existingA = livePrev.find((p) => p.key === 'A') || null;
              const aiProp = buildMacroProposalFromRoadmap(
                latest,
                prepStateLatestRef.current.dest || latest.title,
                prepStateLatestRef.current.budget || '',
                existingA
              );
              if (!aiProp) return livePrev;
              return [aiProp, ...livePrev.filter((p) => p.key !== 'A')];
            });
          })
          .catch((err) => {
            setIsConciergeTyping(false);
            setAgentLiveStatus('');
            showNotice(
              err instanceof ApiError
                ? `Không thể cập nhật chủ đề Ngày ${dayNum}: ${err.message}`
                : 'Không thể gửi góp ý chủ đề ngày tới máy chủ.',
              'error'
            );
          });
      } else {
        handleSendPrompt(`@TripMate Góp ý chủ đề Ngày ${dayNum}: ${raw}`);
      }
      return;
    }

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

    appendAndSyncUserMessage(`@TripMate Góp ý Ngày ${dayNum}: ${raw}`);
    appendAndSyncConciergeMessage({
      text: `${mainMission} Mình đã thêm lựa chọn này vào Ngày ${dayNum} để cả nhóm vote tiếp nhé!`,
    });
  };

  const handleConfirmProposal = async (opt: ProposalOption) => {
    if (activeRole !== 'host') return;
    const isLive = Boolean(isLoggedIn && isLiveRoomId(activeTripId));

    if (isLive) {
      let targetPlanId = activePlanId;
      if (!targetPlanId) {
        try {
          const plans = await tripApi.listPlans(activeTripId);
          const latest = selectActivePlan(plans);
          if (latest?.id) {
            targetPlanId = latest.id;
            setActivePlanId(latest.id);
          }
        } catch {
          // Fall through to missing-plan error below
        }
      }
      if (!targetPlanId) {
        showNotice('Chưa tìm thấy mã lịch trình đang hoạt động để khóa khung chính.', 'error');
        return;
      }
      setSelectedProposalKey(opt.key);
      setPlanStage('detailed');
      setActiveDayTab('day1');
      setIsItineraryComplete(false);
      setDay1Stops([]);
      setDay2Stops([]);
      setDay3Stops([]);
      setStopsByDay({});
      setHotelInfo(undefined);
      setPhase2Error(null);
      setIsPhase2Curating(true);
      setIsConciergeTyping(true);
      setAgentLiveStatus('@TripMate AI đang chuẩn bị vé máy bay / chỗ ở & điểm dừng đầu tiên...');
      setPlanVersionLabel('v1 VOTING');

      tripApi
        .lockMacroPlan(activeTripId, targetPlanId, { macro_locked: true })
        .then(() => {
          syncLiveRoomState({ plan_stage: 'detailed' });
        })
        .catch((err) => {
          setIsPhase2Curating(false);
          setIsConciergeTyping(false);
          setAgentLiveStatus('');
          setPhase2Error(
            err instanceof ApiError ? err.message : 'Không thể khóa hướng đi trên máy chủ.'
          );
          showNotice(
            err instanceof ApiError ? err.message : 'Không thể khóa hướng đi trên máy chủ.',
            'error'
          );
        });
      return;
    }

    setSelectedProposalKey(opt.key);
    setPlanStage('detailed');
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

    appendAndSyncConciergeMessage({
      isSystemEvent: true,
      text: `Đã chốt hướng đi chính (${opt.title}) · Mở danh sách điểm dừng chi tiết để cả nhóm chọn quán.`,
    });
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
    if (isLoggedIn && isLiveRoomId(activeTripId)) {
      const details = [
        prefs.duration?.trim() ? `thời lượng ${prefs.duration.trim()}` : '',
        prefs.budget?.trim() ? `ngân sách ${prefs.budget.trim()}` : '',
        prefs.availableWindow?.trim() ? `thời gian rảnh ${prefs.availableWindow.trim()}` : '',
        prefs.vibe?.trim() ? `phong cách ${prefs.vibe.trim()}` : '',
      ]
        .filter(Boolean)
        .join(', ');
      handleSendPrompt(
        details
          ? `@TripMate Nhóm chưa chốt điểm đến (${details}). Bạn gợi ý giúp vài điểm đến phù hợp nhé!`
          : '@TripMate Nhóm chưa chốt điểm đến. Bạn gợi ý giúp vài điểm đến phù hợp nhé!'
      );
      return;
    }

    const top3 = CURATED_DESTINATIONS.slice(0, 3);
    const durText = prefs.duration?.trim() || '3 ngày 2 đêm';
    const scheduleCalc = computeSuggestedSchedule(durText, prefs.availableWindow);
    setSuggestedDestinations(top3);
    appendAndSyncConciergeMessage({
      text: `Mình nhận thấy nhóm chưa chốt điểm đến. ${scheduleCalc} Đồng thời mình đã đưa 3 địa điểm gợi ý (${top3.map((d) => d.name).join(', ')}) lên bảng bên phải để cả nhóm chọn!`,
    });
  };

  const handleSelectSuggestedDestination = (dest: Destination) => {
    setSuggestedDestinations([]);
    handleCreateMacroProposals({
      destination: dest.name,
      duration: dest.suggestedDuration || '3 ngày 2 đêm',
      availableWindow: '',
      budget: prepState.budget || '',
      theme: dest.tag,
    });
  };

  const handleReactCandidate = (stopId: string, candidateId: string, reaction: 'like' | 'dislike') => {
    const isLive = Boolean(isLoggedIn && isLiveRoomId(activeTripId));

    if (isLive) {
      if (reaction !== 'like' || !activePlanId) return;
      // Issue 37 & 100: Optimistically update ONLY candidate votes across ALL days (handles Overview Day 3 return_flight!)
      updateStopAcrossDays(stopId, (stop) => {
        if (!stop.candidates) return stop;
        const updatedCands = stop.candidates.map((cand) => {
          if (cand.id === candidateId) {
            const nextVotes = cand.votes.includes(currentUser)
              ? cand.votes
              : [...cand.votes, currentUser];
            return { ...cand, votes: nextVotes, hearts: nextVotes.length };
          }
          const trimmed = cand.votes.filter((v) => v !== currentUser);
          return { ...cand, votes: trimmed, hearts: trimmed.length };
        });
        return { ...stop, candidates: updatedCands };
      });
      tripApi
        .voteStop(activeTripId, activePlanId, stopId, candidateId)
        .then((res) => {
          if (Array.isArray(res.candidates)) {
            const votersById = new Map(res.candidates.map((c) => [c.candidate_id, c.voters || []]));
            updateStopAcrossDays(stopId, (stop) => {
              if (!stop.candidates) return stop;
              return {
                ...stop,
                candidates: stop.candidates.map((cand) => {
                  const serverVoters = votersById.get(cand.id);
                  return serverVoters
                    ? { ...cand, votes: serverVoters, hearts: serverVoters.length }
                    : cand;
                }),
              };
            });
          }
        })
        .catch((err) => {
          showNotice(
            err instanceof ApiError ? `Không thể lưu phiếu chọn: ${err.message}` : 'Không thể lưu phiếu chọn lên máy chủ.',
            'error'
          );
          void hydrateActiveRoom(activeTripId);
        });
      return;
    }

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

    appendAndSyncConciergeMessage({
      text: `Mình thấy ${currentUser} chọn Không thích "${dislikedName}". Mình đã cập nhật lại bảng giữa sang "${replacementName}" để cả nhóm nắm tình hình và điều chỉnh nếu cần nhé!`,
    });
  };

  const voteCandidateInList = (stopId: string, candidateId: string) => {
    handleReactCandidate(stopId, candidateId, 'like');
  };

  const confirmStopInList = (stopId: string) => {
    const isLive = Boolean(isLoggedIn && isLiveRoomId(activeTripId));

    if (isLive) {
      if (activeRole !== 'host' || !activePlanId) return;
      const allLiveStopsLookup = Object.values(stopsByDay).flat();
      const targetStop =
        allLiveStopsLookup.find((s) => s.id === stopId) ||
        currentStops.find((s) => s.id === stopId);
      let topCandidateId: string | undefined;
      if (targetStop?.candidates && targetStop.candidates.length > 0) {
        const sorted = [...targetStop.candidates].sort(
          (a, b) => (b.votes?.length || 0) - (a.votes?.length || 0)
        );
        topCandidateId = sorted[0]?.id;
      }
      tripApi
        .lockStop(activeTripId, activePlanId, stopId, topCandidateId)
        .then(() => tripApi.listPlans(activeTripId))
        .then((plans) => {
          const latest = selectActivePlan(plans);
          if (!latest?.stops) return;
          const effectiveGroupSize =
            prepStateLatestRef.current.groupSize && prepStateLatestRef.current.groupSize >= 1
              ? prepStateLatestRef.current.groupSize
              : Math.max(1, activeTrip.members.length);
          const partitioned = partitionStopsByDay(latest.stops, effectiveGroupSize);
          const allActive = Object.values(partitioned.byDay).flat();
          setDay1Stops(partitioned.day1);
          setDay2Stops(partitioned.day2);
          setDay3Stops(partitioned.day3);
          setStopsByDay(partitioned.byDay);
          setHotelInfo(deriveHotelFromStops(allActive));
          setIsPhase2Curating(false);
          setPhase2Error(null);
          showNotice('Đã chốt điểm dừng. Cả nhóm bàn tiếp trong chat rồi gọi @TripMate khi sẵn sàng nhé.', 'info');
        })
        .catch((err) => {
          showNotice(
            err instanceof ApiError ? `Không thể chốt điểm dừng: ${err.message}` : 'Không thể chốt điểm dừng trên máy chủ.',
            'error'
          );
        });
      return;
    }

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

  const handleReopenStop = async (stopId: string) => {
    const isLive = Boolean(isLoggedIn && isLiveRoomId(activeTripId));
    if (!isLive || activeRole !== 'host' || isFinalLocked) return;

    let targetPlanId = activePlanId;
    if (!targetPlanId) {
      try {
        const fetched = await tripApi.listPlans(activeTripId);
        const latest = selectActivePlan(fetched);
        if (latest?.id) {
          targetPlanId = latest.id;
          setActivePlanId(latest.id);
        }
      } catch {
        // Ignore; handled below
      }
    }
    if (!targetPlanId) {
      showNotice('Chưa tìm thấy mã lịch trình đang hoạt động để mở lại bình chọn.', 'error');
      return;
    }

    try {
      await tripApi.reopenStop(activeTripId, targetPlanId, stopId);
      const plans = await tripApi.listPlans(activeTripId);
      const latest = selectActivePlan(plans);
      if (latest?.stops) {
        const effectiveGroupSize =
          prepStateLatestRef.current.groupSize && prepStateLatestRef.current.groupSize >= 1
            ? prepStateLatestRef.current.groupSize
            : Math.max(1, activeTrip.members.length);
        const partitioned = partitionStopsByDay(latest.stops, effectiveGroupSize);
        const allActive = Object.values(partitioned.byDay).flat();
        setDay1Stops(partitioned.day1);
        setDay2Stops(partitioned.day2);
        setDay3Stops(partitioned.day3);
        setStopsByDay(partitioned.byDay);
        setHotelInfo(deriveHotelFromStops(allActive));
      }
      setActiveStopId(stopId);
      showNotice('Đã mở lại bình chọn cho điểm dừng này.', 'info');
    } catch (err) {
      showNotice(
        err instanceof ApiError
          ? `Không thể mở lại điểm dừng: ${err.message}`
          : 'Không thể mở lại điểm dừng trên máy chủ.',
        'error'
      );
    }
  };

  const handleDeleteStop = async (stopId: string) => {
    const isLive = Boolean(isLoggedIn && isLiveRoomId(activeTripId));
    if (!isLive || activeRole !== 'host' || isFinalLocked) return;

    let targetPlanId = activePlanId;
    if (!targetPlanId) {
      try {
        const fetched = await tripApi.listPlans(activeTripId);
        const latest = selectActivePlan(fetched);
        if (latest?.id) {
          targetPlanId = latest.id;
          setActivePlanId(latest.id);
        }
      } catch {
        // Handled below
      }
    }
    if (!targetPlanId) {
      showNotice('Chưa tìm thấy mã lịch trình đang hoạt động để xóa điểm dừng.', 'error');
      return;
    }

    try {
      await tripApi.deleteStop(activeTripId, targetPlanId, stopId);
      const plans = await tripApi.listPlans(activeTripId);
      const latest = selectActivePlan(plans);
      const effectiveGroupSize =
        prepStateLatestRef.current.groupSize && prepStateLatestRef.current.groupSize >= 1
          ? prepStateLatestRef.current.groupSize
          : Math.max(1, activeTrip.members.length);
      const partitioned = partitionStopsByDay(latest?.stops || [], effectiveGroupSize);
      const allActive = Object.values(partitioned.byDay).flat();
      setDay1Stops(partitioned.day1);
      setDay2Stops(partitioned.day2);
      setDay3Stops(partitioned.day3);
      setStopsByDay(partitioned.byDay);
      setHotelInfo(deriveHotelFromStops(allActive));
      showNotice('Đã xóa điểm dừng khỏi lịch trình.', 'info');
    } catch (err) {
      showNotice(
        err instanceof ApiError
          ? `Không thể xóa điểm dừng: ${err.message}`
          : 'Không thể xóa điểm dừng trên máy chủ.',
        'error'
      );
    }
  };

  const handleFinalLock = async () => {
    if (activeRole !== 'host' || isFinalLocked) return;
    const isLive = Boolean(isLoggedIn && isLiveRoomId(activeTripId));

    if (isLive) {
      let targetPlanId = activePlanId;
      if (!targetPlanId) {
        try {
          const plans = await tripApi.listPlans(activeTripId);
          const latest = selectActivePlan(plans);
          if (latest?.id) {
            targetPlanId = latest.id;
            setActivePlanId(latest.id);
          }
        } catch {
          // Fall through to missing-plan error below
        }
      }
      if (!targetPlanId) {
        showNotice('Chưa tìm thấy mã lịch trình đang hoạt động để khóa chốt.', 'error');
        return;
      }
      try {
        const finalizedPlan = await tripApi.finalLockPlan(activeTripId, targetPlanId, {
          final_locked: true,
        });
        if (finalizedPlan?.id) setActivePlanId(finalizedPlan.id);
        const effectiveGroupSize =
          prepStateLatestRef.current.groupSize && prepStateLatestRef.current.groupSize >= 1
            ? prepStateLatestRef.current.groupSize
            : Math.max(1, activeTrip.members.length);
        const partitioned = partitionStopsByDay(finalizedPlan?.stops || [], effectiveGroupSize);
        const allStops = Object.values(partitioned.byDay).flat();
        setDay1Stops(partitioned.day1);
        setDay2Stops(partitioned.day2);
        setDay3Stops(partitioned.day3);
        setStopsByDay(partitioned.byDay);
        setHotelInfo(deriveHotelFromStops(allStops));
        if (finalizedPlan?.total_budget && Number(finalizedPlan.total_budget) > 0) {
          setActivePlanBudgetVnd(Number(finalizedPlan.total_budget));
        }
        setPlanStage('finalized');
        setIsFinalLocked(true);
        setIsPhase2Curating(false);
        setPlanVersionLabel(`Bản ${finalizedPlan?.version_number || 2} · Đã khóa`);
        showNotice('Đã khóa Lịch Trình Cuối và đồng bộ tới tất cả thành viên.', 'info');
      } catch (err) {
        showNotice(
          err instanceof ApiError ? err.message : 'Không thể khóa lịch cuối trên máy chủ.',
          'error'
        );
      }
      return;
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

    appendAndSyncConciergeMessage({
      time: formatIsoToLocalHHMM(new Date().toISOString()) || 'Vừa xong',
      isSystemEvent: true,
      text: 'Đã chốt Lịch Trình Cuối (Bản 2). Dữ liệu được lưu cố định và mở khóa xuất PDF / tệp lịch .ics.',
    });
  };

  const triggerRainAdaptation = () => {
    if (isLoggedIn && isLiveRoomId(activeTripId)) {
      handleSendPrompt(
        '@TripMate Trời đang đổ mưa lớn, hãy kiểm tra thời tiết và đề xuất đổi điểm ngoài trời gần nhất sang điểm trong nhà có mái che (bán kính <= 2.5km).'
      );
      return;
    }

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
  };

  const handleSelectBackupReplacement = (stopId: string, opt: BackupOption) => {
    if (isLoggedIn && isLiveRoomId(activeTripId) && activePlanId) {
      const oldStop =
        Object.values(stopsByDay)
          .flat()
          .find((s) => s.id === stopId) ||
        [...day1Stops, ...day2Stops, ...day3Stops].find((s) => s.id === stopId);
      const isDifferentVenue =
        Boolean(oldStop) &&
        opt.name.trim().toLowerCase() !== (oldStop?.name || '').trim().toLowerCase();
      const isSameOldCoords =
        Boolean(oldStop) &&
        Number.isFinite(opt.lat) &&
        Number.isFinite(opt.lng) &&
        Math.abs(opt.lat - (oldStop?.lat || 0)) < 1e-6 &&
        Math.abs(opt.lng - (oldStop?.lng || 0)) < 1e-6;
      const cleanAddress =
        opt.address && !opt.address.trim().toLowerCase().startsWith('cách điểm gốc')
          ? opt.address.trim()
          : undefined;
      const sendCoords =
        Number.isFinite(opt.lat) &&
        Number.isFinite(opt.lng) &&
        (opt.lat !== 0 || opt.lng !== 0) &&
        !(isDifferentVenue && isSameOldCoords);

      let createdNewStopId = '';
      const apiCall = isFinalLocked
        ? tripApi
            .adaptStop(activeTripId, activePlanId, stopId, {
              new_place_name: opt.name,
              new_place_ref_id: opt.placeRefId || opt.name,
              change_reason: opt.reason || 'Thay bằng điểm dự phòng trong chuyến đi',
              address: cleanAddress,
              lat: sendCoords ? opt.lat : undefined,
              lng: sendCoords ? opt.lng : undefined,
            })
            .then((adaptRes) => {
              const typedRes = adaptRes as {
                cloned_plan_id?: string | null;
                new_stop_id?: string | null;
              } | null;
              if (typeof typedRes?.cloned_plan_id === 'string' && typedRes.cloned_plan_id) {
                setActivePlanId(typedRes.cloned_plan_id);
              }
              if (typeof typedRes?.new_stop_id === 'string' && typedRes.new_stop_id) {
                createdNewStopId = typedRes.new_stop_id;
              }
            })
        : tripApi
            .swapStop(activeTripId, activePlanId, stopId, {
              target_backup_place_ref_id: opt.placeRefId || undefined,
              cycle_next: !opt.placeRefId,
              change_reason: opt.reason || 'Đổi sang điểm dự phòng',
            })
            .then((swapRes) => {
              const typedRes = swapRes as { new_stop_id?: string | null } | null;
              if (typeof typedRes?.new_stop_id === 'string' && typedRes.new_stop_id) {
                createdNewStopId = typedRes.new_stop_id;
              }
            });
      apiCall
        .then(() => tripApi.listPlans(activeTripId))
        .then((plans) => {
          const latest = selectActivePlan(plans);
          if (!latest?.stops) return;
          if (latest.id) setActivePlanId(latest.id);
          if (latest.status === 'ONGOING') {
            setPlanVersionLabel(`Bản ${latest.version_number} · Đang thích ứng`);
          }
          const effectiveGroupSize =
            prepStateLatestRef.current.groupSize && prepStateLatestRef.current.groupSize >= 1
              ? prepStateLatestRef.current.groupSize
              : Math.max(1, activeTrip.members.length);
          const partitioned = partitionStopsByDay(latest.stops, effectiveGroupSize);
          setDay1Stops(partitioned.day1);
          setDay2Stops(partitioned.day2);
          setDay3Stops(partitioned.day3);
          setStopsByDay(partitioned.byDay);
          if (createdNewStopId) {
            setActiveStopId(createdNewStopId);
          }
          showNotice(`Đã đổi điểm sang "${opt.name}".`, 'info');
        })
        .catch((err) => {
          showNotice(
            err instanceof ApiError ? `Không thể đổi điểm: ${err.message}` : 'Không thể đổi điểm trên máy chủ.',
            'error'
          );
        });
      setBackupModalStop(null);
      return;
    }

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
    if (isLoggedIn && isLiveRoomId(activeTripId) && activePlanId) {
      tripApi
        .fetchMoreBackups(activeTripId, activePlanId, stopId, {
          clarification_notes: preferenceNote.trim() || undefined,
        })
        .then((res) => {
          if (res.needs_clarification && res.clarification_question) {
            showNotice(res.clarification_question, 'info');
            return;
          }
          const mapped: BackupOption[] = (res.backup_options || []).map((b) => ({
            placeRefId: b.place_ref_id || undefined,
            name: b.place_name,
            address: (b.address || '').trim(),
            reason:
              typeof b.distance_km === 'number' && b.distance_km > 0
                ? `Phương án dự phòng · Cách điểm gốc ~${b.distance_km} km`
                : 'Phương án dự phòng gần khu vực này',
            lat: typeof b.lat === 'number' && Number.isFinite(b.lat) ? b.lat : 0,
            lng: typeof b.lng === 'number' && Number.isFinite(b.lng) ? b.lng : 0,
            cost: formatCostVnd(b.estimated_cost),
          }));
          if (mapped.length === 0) {
            showNotice('Chưa tìm thấy thêm điểm dự phòng phù hợp gần vị trí này.', 'info');
            return;
          }
          setCurrentStopsForActiveDay((prev) =>
            prev.map((s) =>
              s.id === stopId ? { ...s, backupPool: [...(s.backupPool || []), ...mapped] } : s
            )
          );
          setBackupModalStop((prev) =>
            prev && prev.id === stopId
              ? { ...prev, backupPool: [...(prev.backupPool || []), ...mapped] }
              : prev
          );
        })
        .catch((err) => {
          showNotice(
            err instanceof ApiError ? err.message : 'Không thể tìm thêm điểm dự phòng.',
            'error'
          );
        });
      return;
    }

    const newOption: BackupOption = {
      name: `Gợi ý dự phòng (${preferenceNote.slice(0, 28)})`,
      address: 'Trong bán kính 1km quanh điểm dừng hiện tại',
      reason: `Gợi ý bổ sung theo yêu cầu mới: "${preferenceNote}".`,
      lat: 0,
      lng: 0,
      cost: 'Theo thực tế',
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

  const handleOpenPlanHistory = async () => {
    setIsHistoryModalOpen(true);
    if (!isLoggedIn || !isLiveRoomId(activeTripId)) return;

    setIsHistoryLoading(true);
    try {
      let targetPlanId = activePlanId;
      let allPlans: Awaited<ReturnType<typeof tripApi.listPlans>> = [];
      if (!targetPlanId) {
        allPlans = await tripApi.listPlans(activeTripId);
        const latest = selectActivePlan(allPlans);
        if (latest?.id) {
          targetPlanId = latest.id;
          setActivePlanId(latest.id);
        }
      }

      if (!targetPlanId) {
        setVersionHistory([]);
        return;
      }

      const hist = await tripApi.getPlanStageHistory(activeTripId, targetPlanId);
      const formatHistoryTime = (dayNum?: number | null, startIso?: string | null) => {
        const hhmm = formatIsoToLocalHHMM(startIso) || '';
        const dayPrefix = dayNum ? `Ngày ${dayNum}` : '';
        return [dayPrefix, hhmm].filter(Boolean).join(' · ') || '--:--';
      };

      const mapHistoryStop = (s: {
        id?: string;
        day_number?: number | null;
        place_name: string;
        start_time?: string | null;
        stop_status?: string;
        up_votes?: number;
        selected_candidate_id?: string | null;
        candidate_options?: {
          candidate_id: string;
          place_name: string;
          address?: string | null;
          estimated_cost?: number;
          votes?: string[];
        }[] | null;
      }) => {
        const rawCandidates = Array.isArray(s.candidate_options) ? s.candidate_options : [];
        const normalizedPlace = (s.place_name || '').trim().toLowerCase();
        const mappedCandidates = rawCandidates.map((c) => {
          const voters = Array.isArray(c.votes) ? c.votes.map(String).filter(Boolean) : [];
          const isSelected = Boolean(
            (s.selected_candidate_id && c.candidate_id === s.selected_candidate_id) ||
              (!s.selected_candidate_id &&
                c.place_name.trim().toLowerCase() === normalizedPlace)
          );
          return {
            id: c.candidate_id,
            name: c.place_name,
            voters,
            votesCount: voters.length,
            isSelected,
            cost:
              typeof c.estimated_cost === 'number' && c.estimated_cost > 0
                ? formatCostVnd(c.estimated_cost)
                : undefined,
            address: c.address || undefined,
          };
        });
        return {
          id: s.id,
          name: s.place_name,
          time: formatHistoryTime(s.day_number, s.start_time),
          status: (s.stop_status || 'VOTING_OPEN') as NonNullable<Stop['status']>,
          upVotes: typeof s.up_votes === 'number' ? s.up_votes : undefined,
          candidates: mappedCandidates.length > 0 ? mappedCandidates : undefined,
        };
      };

      const allStageStops = [
        ...(hist.initial_stops || []),
        ...(hist.finalized_stops || []),
        ...(hist.ongoing_stops || []),
      ];

      const snapshots: PlanVersionSnapshot[] = (hist.version_chain || []).map((v) => {
        const byPlanId = allStageStops.filter((s) => s.plan_id === v.id);
        const dedupedByPlanId = Array.from(
          new Map(byPlanId.map((s, i) => [s.id || `${s.place_name}-${i}`, s])).values()
        );
        const stageBucket =
          v.status === 'FINALIZED'
            ? hist.finalized_stops
            : v.status === 'ONGOING'
            ? hist.ongoing_stops
            : hist.initial_stops;
        const resolvedStops =
          dedupedByPlanId.length > 0
            ? dedupedByPlanId
            : stageBucket.length > 0
            ? stageBucket
            : hist.ongoing_stops.length > 0
            ? hist.ongoing_stops
            : hist.finalized_stops.length > 0
            ? hist.finalized_stops
            : hist.initial_stops;

        const allSkipped = hist.rejected_or_skipped_stops || [];
        const hasPlanIdsOnSkipped = allSkipped.some((s) => Boolean(s.plan_id));
        const versionSkipped = hasPlanIdsOnSkipped
          ? allSkipped.filter((s) => s.plan_id === v.id)
          : v.status === 'ONGOING'
          ? allSkipped
          : [];

        return {
          version: `v${v.version_number}`,
          stageLabel:
            v.status === 'FINALIZED'
              ? 'Khóa lịch trình cuối'
              : v.status === 'ONGOING'
              ? 'Thích ứng trong chuyến đi'
              : 'Lịch trình đang bình chọn',
          status: (v.status === 'FINALIZED' || v.status === 'ONGOING'
            ? v.status
            : 'VOTING') as 'VOTING' | 'FINALIZED' | 'ONGOING',
          createdAt: formatIsoToLocalHHMM(v.created_at) || '',
          note: v.change_summary || 'Phiên bản lịch trình đã lưu trên hệ thống.',
          day1Summary: resolvedStops.map(mapHistoryStop),
          skippedNames: versionSkipped.map(
            (s) => `${s.place_name}${s.change_reason ? ` (${s.change_reason})` : ''}`
          ),
        };
      });

      if (snapshots.length > 0) {
        setVersionHistory(snapshots);
      } else {
        const plansFallback = allPlans.length > 0 ? allPlans : await tripApi.listPlans(activeTripId);
        setVersionHistory(
          plansFallback.map((p) => ({
            version: `v${p.version_number}`,
            stageLabel:
              p.status === 'FINALIZED'
                ? 'Khóa lịch trình cuối'
                : p.status === 'ONGOING'
                ? 'Thích ứng trong chuyến đi'
                : 'Lịch trình đang bình chọn',
            status: (p.status === 'FINALIZED' || p.status === 'ONGOING'
              ? p.status
              : 'VOTING') as 'VOTING' | 'FINALIZED' | 'ONGOING',
            createdAt: formatIsoToLocalHHMM(p.created_at) || '',
            note: p.change_summary || p.title || 'Phiên bản lịch trình đã lưu trên hệ thống.',
            day1Summary: (p.stops || [])
              .filter((s) => s.stop_status !== 'REJECTED_IN_VOTE' && s.stop_status !== 'SKIPPED_ON_TRIP')
              .map(mapHistoryStop),
            skippedNames: (p.stops || [])
              .filter((s) => s.stop_status === 'REJECTED_IN_VOTE' || s.stop_status === 'SKIPPED_ON_TRIP')
              .map((s) => `${s.place_name}${s.change_reason ? ` (${s.change_reason})` : ''}`),
          }))
        );
      }
    } catch {
      setVersionHistory([]);
    } finally {
      setIsHistoryLoading(false);
    }
  };

  const handleExportIcs = () => {
    const allStops =
      Object.keys(stopsByDay).length > 0
        ? Object.keys(stopsByDay)
            .map(Number)
            .sort((a, b) => a - b)
            .flatMap((d) => stopsByDay[d] || [])
        : [...day1Stops, ...day2Stops, ...day3Stops];
    void exportItineraryIcs(
      allStops,
      tripTitle,
      activeTripId,
      activeTrip.startDate,
      activePlanId || undefined
    );
  };

  const handleExportPdf = () => {
    const activeProposal = proposals.find((p) => p.key === selectedProposalKey);
    const dayThemes = (activeProposal?.daysOverview || [])
      .map((d) => ({
        day: d.day,
        theme: d.title || d.desc || '',
      }))
      .filter((d) => d.theme);
    void exportItineraryPdf({
      eventId: activeTripId,
      planId: activePlanId || undefined,
      tripTitle,
      destination: activeTrip.destination,
      scope: activeTrip.scope,
      startDate: activeTrip.startDate,
      endDate: activeTrip.endDate,
      duration: activeTrip.duration,
      versionLabel: planVersionLabel,
      statusLabel: isFinalLocked ? 'FINALIZED' : planStage.toUpperCase(),
      targetBudget: prepState.budget || undefined,
      memberNames: activeTrip.members.map((m) => m.name).filter(Boolean),
      dayThemes,
      day1Stops,
      day2Stops,
      day3Stops,
      stopsByDay,
    }).then((result) => {
      if (result.message) {
        showNotice(result.message, result.ok ? 'info' : 'error');
      }
    });
  };

  const appendAndSyncUserMessage = useCallback(
    (text: string) => {
      const clientMsgId = `cmsg-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      const displaySender = userProfile.fullName || currentUser;
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now() + Math.floor(Math.random() * 1000),
          clientMsgId,
          sender: 'user',
          name: displaySender,
          time: 'Vừa xong',
          text,
        },
      ]);
      if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-') && activeTripId !== 'empty-room') {
        tripApi
          .sendChatMessage(activeTripId, {
            content: text,
            role: 'USER',
            message_type: 'CHAT',
            metadata: { author_name: displaySender, client_msg_id: clientMsgId },
          })
          .catch((err) => {
            console.warn('[ChatSync] Failed to sync user message:', err);
          });
      }
    },
    [isLoggedIn, activeTripId, userProfile.fullName, currentUser]
  );

  const appendAndSyncConciergeMessage = useCallback(
    (msg: Omit<ChatMessage, 'id' | 'sender' | 'name' | 'time'> & { time?: string }) => {
      const clientMsgId = `ai-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      const fullMsg: ChatMessage = {
        ...msg,
        id: Date.now() + Math.floor(Math.random() * 1000),
        clientMsgId,
        sender: 'concierge',
        name: '@TripMate',
        time: msg.time || 'Vừa xong',
      };
      setMessages((prev) => [...prev, fullMsg]);
    },
    []
  );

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
    const activeReply = replyingTo;
    const mentionsAgent = lower.includes('@tripmate') || lower.includes('@agent');
    const isReplyingToAi = Boolean(
      activeReply &&
        (activeReply.role === 'AI' || activeReply.authorName.toLowerCase() === '@tripmate')
    );
    const triggersAgent = mentionsAgent || isReplyingToAi;
    const isLiveRoom = Boolean(
      isLoggedIn && activeTripId && !activeTripId.startsWith('trip-') && activeTripId !== 'empty-room'
    );

    if (isLiveRoom) {
      setReplyingTo(null);
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          clientMsgId,
          sender: 'user',
          name: displaySender,
          time: 'Vừa xong',
          text,
          replyTo: activeReply || undefined,
        },
      ]);
      if (triggersAgent) {
        setIsConciergeTyping(true);
        setAgentLiveStatus('Đang kết nối @TripMate AI...');
      }

      const outMeta: Record<string, unknown> = {
        author_name: displaySender,
        client_msg_id: clientMsgId,
      };
      if (activeReply) {
        outMeta.reply_to = {
          id: activeReply.id,
          role: activeReply.role,
          author_name: activeReply.authorName,
          preview: activeReply.preview,
        };
      }

      tripApi
        .sendChatMessage(activeTripId, {
          content: text,
          role: 'USER',
          message_type: 'CHAT',
          metadata: outMeta,
        })
        .then((savedMsg) => {
          // Attach authoritative backend UUID to optimistic local message so Reply works immediately
          if (savedMsg?.id) {
            setMessages((prev) =>
              prev.map((m) =>
                m.clientMsgId === clientMsgId ? { ...m, remoteId: savedMsg.id } : m
              )
            );
          }
          if (!triggersAgent) return;
          const inputFilter = (savedMsg.metadata?.input_filter ?? null) as Record<string, unknown> | null;
          const decision = typeof inputFilter?.decision === 'string' ? inputFilter.decision : '';
          const aiEnqueued = Boolean(inputFilter?.ai_enqueued);
          const taskType = typeof inputFilter?.task_type === 'string' ? inputFilter.task_type : '';

          if (decision === 'NEEDS_CLARIFICATION' || decision === 'PASS_CHAT_ONLY') {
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

          // Issue 111: Do NOT silently fall back to read-only SSE /api/v1/ai/chat/stream inside a
          // live room — surface an honest notice if the Worker queue failed to enqueue the task.
          setIsConciergeTyping(false);
          setAgentLiveStatus('');
          showNotice(
            'Không thể gửi yêu cầu tới @TripMate AI lúc này (hàng đợi xử lý tạm gián đoạn). Vui lòng thử lại.',
            'error'
          );
        })
        .catch((err) => {
          if (triggersAgent) {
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

    showNotice('Vui lòng đăng nhập và mở một phòng chuyến đi để trò chuyện với @TripMate AI.', 'info');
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
          replyingTo={replyingTo}
          onSelectReply={setReplyingTo}
          onClearReply={() => setReplyingTo(null)}
          onRequestJoin={() => {
            handleSimulateJoinRequest(currentUser, 'Xin tham gia thành viên để cùng bình chọn và thảo luận.');
            setIsInviteModalOpen(true);
          }}
          onOpenInvite={() => {
            setInviteModalInitialTab('room');
            setIsInviteModalOpen(true);
          }}
          pendingRequestCount={activeRole === 'host' ? pendingRequestCount : 0}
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
      const isCurrentLiveRoom = Boolean(isLoggedIn && isLiveRoomId(activeTripId));

      // Derive dynamic day summaries from real macro_roadmap / proposals / stopsByDay
      const dayNumSet = new Set<number>();
      Object.keys(stopsByDay).forEach((k) => {
        const n = Number(k);
        if (n >= 1 && (stopsByDay[n]?.length || 0) > 0) dayNumSet.add(n);
      });
      if (day1Stops.length > 0) dayNumSet.add(1);
      if (day2Stops.length > 0) dayNumSet.add(2);
      if (day3Stops.length > 0) dayNumSet.add(3);
      const activeMacroProp =
        proposals.find((p) => p.key === selectedProposalKey) || proposals[0];
      activeMacroProp?.daysOverview?.forEach((d) => {
        if (d.day >= 1) dayNumSet.add(d.day);
      });
      activePlanRoadmap.forEach((r, idx) => {
        const dNum = typeof r.day === 'number' ? r.day : typeof r.day_number === 'number' ? r.day_number : idx + 1;
        if (dNum >= 1) dayNumSet.add(dNum);
      });
      if (dayNumSet.size === 0) dayNumSet.add(1);

      const dynamicDaySummaries = Array.from(dayNumSet)
        .sort((a, b) => a - b)
        .map((dayNum) => {
          const dayStops =
            stopsByDay[dayNum] ||
            (dayNum === 1 ? day1Stops : dayNum === 2 ? day2Stops : dayNum === 3 ? day3Stops : []);
          const propDay = activeMacroProp?.daysOverview?.find((d) => d.day === dayNum);
          const roadmapDay = activePlanRoadmap.find(
            (r, idx) =>
              (typeof r.day === 'number'
                ? r.day
                : typeof r.day_number === 'number'
                ? r.day_number
                : idx + 1) === dayNum
          );
          const themeText =
            (propDay?.title && propDay.title.replace(/^Ngày\s*\d+\s*·\s*/i, '').trim()) ||
            String(roadmapDay?.theme || roadmapDay?.title || '').trim();
          const subtitleText =
            propDay?.desc ||
            String(roadmapDay?.summary || roadmapDay?.description || '').trim() ||
            (dayStops.length > 0
              ? dayStops
                  .slice(0, 3)
                  .map((s) => s.name)
                  .join(' → ')
              : undefined);
          return {
            day: dayNum,
            title: themeText ? `Ngày ${dayNum} · ${themeText}` : `Ngày ${dayNum}`,
            subtitle: subtitleText,
            stopsCount: dayStops.length,
          };
        });

      const budgetSummaryLabel = (() => {
        if (activePlanBudgetVnd && activePlanBudgetVnd > 0) {
          const pax = Math.max(
            1,
            prepState.groupSize && prepState.groupSize >= 1
              ? prepState.groupSize
              : activeTrip.members.length
          );
          const formatted = `${Math.round(activePlanBudgetVnd).toLocaleString('vi-VN')}đ`;
          return pax > 1 ? `Dự kiến ${formatted} (${pax} người)` : `Dự kiến ${formatted}`;
        }
        if (prepState.budget.trim()) {
          return prepState.budgetMode === 'total'
            ? `${prepState.budget.trim()} (Tổng nhóm)`
            : `${prepState.budget.trim()} / người`;
        }
        return undefined;
      })();

      const allLiveStopsForOverview = Object.values(stopsByDay).flat();
      const OVERVIEW_ROLE_ORDER: Record<string, number> = {
        outbound_flight: 0,
        return_flight: 1,
        hotel_booking: 2,
      };
      const overviewLogisticsStops = isCurrentLiveRoom
        ? allLiveStopsForOverview
            .filter((s) => Boolean(s.overviewRole))
            .sort(
              (a, b) =>
                (OVERVIEW_ROLE_ORDER[a.overviewRole || ''] ?? 9) -
                (OVERVIEW_ROLE_ORDER[b.overviewRole || ''] ?? 9)
            )
        : [];
      const hasDay1CuratedActivityStops = (stopsByDay[1] || day1Stops).some(
        (s) =>
          !s.overviewRole &&
          !s.isFixedAnchor &&
          !s.isHotelCheckout &&
          !s.isLuggageDrop &&
          (s.category || '').toUpperCase() !== 'TRANSPORT'
      );
      const effectiveFlightInfo = isCurrentLiveRoom
        ? deriveFlightFromStops(allLiveStopsForOverview, prepState, activeTrip)
        : flightInfo;
      const effectiveHotelInfo = isCurrentLiveRoom
        ? deriveHotelFromStops(allLiveStopsForOverview, prepState)
        : hotelInfo;

      const transitSummary =
        !effectiveFlightInfo &&
        (prepState.transitMode ||
          prepState.originCity ||
          prepState.outboundTimeWindow ||
          prepState.returnTimeWindow)
          ? {
              modeLabel: prepState.transitMode
                ? formatTransportMode(prepState.transitMode)
                : 'Tự túc',
              routeLabel:
                prepState.originCity && (prepState.dest || activeTrip.destination)
                  ? `${prepState.originCity} → ${prepState.dest || activeTrip.destination}`
                  : prepState.originCity || '',
              prebooked: prepState.isTransitPrebooked,
              outboundTimeWindow: prepState.outboundTimeWindow,
              returnTimeWindow: prepState.returnTimeWindow,
            }
          : undefined;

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
              prepStateLatestRef.current = resolved;
              if (
                isLoggedIn &&
                activeTripId &&
                !activeTripId.startsWith('trip-') &&
                activeTripId !== 'empty-room'
              ) {
                if (prepSyncTimerRef.current) window.clearTimeout(prepSyncTimerRef.current);
                prepSyncTimerRef.current = window.setTimeout(() => {
                  tripApi.updateRoomState(activeTripId, { prep_state: resolved as unknown as Record<string, unknown> }).catch(() => {});
                }, 1200);
              }
              return resolved;
            });
          }}
          onBlurPrepSync={() => {
            if (
              isLoggedIn &&
              activeTripId &&
              !activeTripId.startsWith('trip-') &&
              activeTripId !== 'empty-room'
            ) {
              if (prepSyncTimerRef.current) window.clearTimeout(prepSyncTimerRef.current);
              tripApi
                .updateRoomState(activeTripId, {
                  prep_state: prepStateLatestRef.current as unknown as Record<string, unknown>,
                })
                .catch(() => {});
            }
          }}
          readyMembers={readyMembers}
          onToggleReadyMember={handleToggleReadyMember}
          flightInfo={effectiveFlightInfo}
          onUpdateFlightInfo={(next) => {
            setFlightInfo(next);
            appendAndSyncConciergeMessage({
              text: `Đã cập nhật vé máy bay ${next.fromCity} → ${next.toAirport} (${next.departFlight} · ngày ${next.departDate} – ${next.returnDate}) vào bảng lịch trình nhóm.`,
            });
          }}
          hotelInfo={effectiveHotelInfo}
          onUpdateHotelInfo={setHotelInfo}
          overviewLogisticsStops={overviewLogisticsStops}
          hasDay1ActivityStops={hasDay1CuratedActivityStops}
          suggestedDestinations={suggestedDestinations}
          onSuggestDestinations={handleSuggestDestinations}
          onSelectSuggestedDestination={handleSelectSuggestedDestination}
          stops={currentStops}
          activeStopId={activeStopId}
          setActiveStopId={setActiveStopId}
          onVote={handleVote}
          onVoteCandidate={voteCandidateInList}
          onConfirmStop={confirmStopInList}
          onReopenStop={handleReopenStop}
          onDeleteStop={handleDeleteStop}
          onOpenFoodModal={setSelectedFoodStop}
          onOpenBackupModal={setBackupModalStop}
          onOpenHistory={handleOpenPlanHistory}
          onFinalLock={handleFinalLock}
          onExportIcs={handleExportIcs}
          onExportPdf={handleExportPdf}
          activeDayTab={activeDayTab}
          setActiveDayTab={setActiveDayTab}
          day1Count={day1Stops.length}
          day2Count={day2Stops.length}
          day3Count={day3Stops.length}
          daySummaries={dynamicDaySummaries}
          budgetSummaryLabel={budgetSummaryLabel}
          transitSummary={transitSummary}
          isCuratingStops={isPhase2Curating}
          curatingError={phase2Error}
          isItineraryComplete={isItineraryComplete}
          onCurateNextStop={(targetDay) => {
            if (!isLiveRoomId(activeTripId) || !activePlanId || isFinalLocked) return;
            setPhase2Error(null);
            setIsPhase2Curating(true);
            setIsConciergeTyping(true);
            setAgentLiveStatus(
              targetDay
                ? `@TripMate AI đang tìm & kiểm chứng điểm dừng tiếp theo cho Ngày ${targetDay}...`
                : '@TripMate AI đang tìm & kiểm chứng điểm dừng tiếp theo (bám sát tọa độ đã chốt)...'
            );
            tripApi
              .curateNextStop(
                activeTripId,
                activePlanId,
                targetDay && targetDay >= 1 ? { target_day: targetDay } : {}
              )
              .catch((err) => {
                setIsPhase2Curating(false);
                setIsConciergeTyping(false);
                setAgentLiveStatus('');
                setPhase2Error(
                  err instanceof ApiError
                    ? err.message
                    : 'Không thể khởi chạy tìm kiếm điểm tiếp theo.'
                );
              });
          }}
          onRetryMicroCuration={(targetDay) => {
            if (!isLiveRoomId(activeTripId) || !activePlanId || isFinalLocked) return;
            setPhase2Error(null);
            setIsPhase2Curating(true);
            setIsConciergeTyping(true);
            setAgentLiveStatus('@TripMate AI đang thử tìm & kiểm chứng lại điểm dừng này...');
            tripApi
              .curateNextStop(
                activeTripId,
                activePlanId,
                targetDay && targetDay >= 1 ? { target_day: targetDay } : {}
              )
              .catch((err) => {
                setIsPhase2Curating(false);
                setIsConciergeTyping(false);
                setAgentLiveStatus('');
                setPhase2Error(
                  err instanceof ApiError
                    ? err.message
                    : 'Không thể khởi chạy lại tìm kiếm địa điểm.'
                );
              });
          }}
          isLiveRoom={isCurrentLiveRoom}
          totalDay1={day1Stops.length}
          totalDay2={day2Stops.length}
          totalDay3={day3Stops.length}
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
          setIsCreatingNewRoom(false);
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
        unreadByRoom={unreadByRoom}
        notifications={notifications}
        onMarkNotificationsRead={() =>
          setNotifications((prev) => prev.map((n) => ({ ...n, read: true })))
        }
        onSelectNotification={(item) => {
          setNotifications((prev) =>
            prev.map((n) => (n.id === item.id ? { ...n, read: true } : n))
          );
          if (item.tripId) {
            handleSelectTrip(
              item.tripId,
              item.targetTab === 'memories' || item.targetTab === 'checklist' ? item.targetTab : 'room'
            );
          } else if (item.targetTab) {
            setCurrentTab(item.targetTab);
          }
        }}
        onOpenHistory={() => {
          void handleOpenPlanHistory();
        }}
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
            unreadByRoom={unreadByRoom}
            activeTripId={activeTripId}
            currentUser={currentUser}
            currentUserId={userId}
            currentUserEmail={userEmail}
            currentUserFullName={userProfile.fullName}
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
          {/* Desktop Interactive Dock / Split / Merge-Tabs / Float Workspace (>= 1024px only) */}
          {isDesktopViewport ? (
            <div className="flex flex-1 min-h-0">
              <WorkspaceDock
                layout={workspaceLayout}
                onChangeLayout={setWorkspaceLayout}
                renderPane={(paneId, headerCtx) => renderWorkspacePane(paneId, headerCtx)}
              />
            </div>
          ) : (
            <>
              {/* Mobile Single-Pane View (< 1024px) */}
              <div className="flex-1 min-h-0 flex flex-col bg-pureWhite overflow-hidden">
                {renderWorkspacePane(mobileRoomPane)}
              </div>

              {/* Persistent Mobile Bottom 3-Tab Switcher (< 1024px) */}
              <nav
                aria-label="Chuyển bảng làm việc"
                className="shrink-0 border-t border-ash bg-pureWhite px-2 py-1.5 pb-[max(0.375rem,env(safe-area-inset-bottom))] flex items-center gap-1.5 z-30 shadow-[0_-2px_10px_rgba(24,34,48,0.06)]"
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
            </>
          )}
        </div>
      )}

      {!isBlockedByAuth && currentTab === 'memories' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <MemoriesView
            trips={tripsWithMemories}
            activeTripId={activeTripId}
            initialFilterTripId={blogTripFilter}
            currentUser={currentUser}
            currentUserId={userId}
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
            currentUserId={userId}
            friends={friends}
            trips={trips}
            onAcceptFriend={handleAcceptFriend}
            onRejectFriend={handleRejectFriend}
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
            currentUserId={userId}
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
                    bio: next.bio || '',
                    quote: next.quote || '',
                    cover_url: next.coverUrl || '',
                    interests: next.interests || [],
                    photos: next.photos || [],
                  })
                  .then(() => {
                    showNotice('Đã lưu hồ sơ cá nhân.', 'info');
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
                  .then(() => {
                    showNotice('Đã lưu cài đặt hệ thống.', 'info');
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
          macroProposals={proposals}
          selectedProposalKey={selectedProposalKey}
          isLoading={isHistoryLoading}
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
          activeRole={activeRole}
          friends={friends}
          onChangeInvitePolicy={(next: InvitePolicy) => {
            updateActiveTrip((t) => ({ ...t, invitePolicy: next }));
            if (isLoggedIn && activeTripId && !activeTripId.startsWith('trip-')) {
              tripApi.updateRoomState(activeTripId, { invite_policy: next }).catch(() => {});
            }
          }}
          onSimulateJoinRequest={handleSimulateJoinRequest}
          onApproveRequest={handleApproveRequest}
          onRejectRequest={handleRejectRequest}
          onChangeMemberRole={handleChangeMemberRole}
          onKickMember={handleKickMember}
          onLeaveRoom={handleLeaveRoom}
          onDeleteRoom={handleDeleteRoom}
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
