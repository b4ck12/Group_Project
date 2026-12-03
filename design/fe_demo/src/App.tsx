import React, { useState, useEffect } from 'react';
import { Navbar, AppTab } from './components/Navbar';
import { LandingPage } from './components/LandingPage';
import { Footer } from './components/Footer';
import { ChatPanel } from './components/ChatPanel';
import { TimelinePanel } from './components/TimelinePanel';
import { MapPanel } from './components/MapPanel';
import {
  WorkspaceDock,
  WorkspaceLayoutState,
  PaneId,
  PaneHeaderContext,
  createDefaultWorkspaceLayout,
} from './components/WorkspaceDock';
import { ChecklistView } from './components/ChecklistView';
import { FriendsView } from './components/FriendsView';
import { BillingView } from './components/BillingView';
import { AdminView } from './components/AdminView';
import { TripsView } from './components/TripsView';
import { MemoriesView } from './components/MemoriesView';
import { ProfileSettingsView } from './components/ProfileSettingsView';
import { AuthModal } from './components/AuthModal';
import { FoodModal } from './components/FoodModal';
import { PlanHistoryModal } from './components/PlanHistoryModal';
import { AlternativeOptionsModal } from './components/AlternativeOptionsModal';
import { InviteModal } from './components/InviteModal';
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
  DEMO_SCENARIO_STEPS,
  CURATED_DESTINATIONS,
  DEFAULT_USER_PROFILE,
  DEFAULT_APP_SETTINGS,
  SAMPLE_FLIGHT_OPTIONS,
  SAMPLE_HOTEL_OPTIONS,
  DEFAULT_HOIAN_HOTEL,
  INITIAL_FRIENDS,
  INITIAL_WALLET_STATE,
  TOKEN_RATE_PER_1000_VND,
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
  AgentFlightOption,
  AgentHotelOption,
  UserProfile,
  AppSettings,
  Destination,
  MemberRole,
  InvitePolicy,
  FriendContact,
  WalletState,
  BillingTransaction,
  PaymentGatewayId,
  PlanTier,
  TripEvent,
  ChecklistItem,
  TripMemoryPost,
  TripSatisfactionVote,
} from './types';

export function App() {
  const [currentTab, setCurrentTab] = useState<AppTab>('landing');
  const [mobileRoomPane, setMobileRoomPane] = useState<'chat' | 'timeline' | 'map'>('timeline');
  const [workspaceLayout, setWorkspaceLayout] = useState<WorkspaceLayoutState>(createDefaultWorkspaceLayout);
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [userEmail, setUserEmail] = useState('an.nguyen@gmail.com');
  const [activeScope, setActiveScope] = useState<TripScope>('VACATION');
  const [trips, setTrips] = useState<TripEvent[]>(INITIAL_TRIP_EVENTS);
  const [activeTripId, setActiveTripId] = useState<string>('trip-hoian');
  const [hasSelectedRoom, setHasSelectedRoom] = useState<boolean>(false);
  const [blogTripFilter, setBlogTripFilter] = useState<string>('ALL');
  const [tripTitle, setTripTitle] = useState('Phố Cổ Hội An · 3 ngày 2 đêm');
  const [checklistItems, setChecklistItems] = useState<ChecklistItem[]>(INITIAL_CHECKLIST);

  // Modals
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [selectedFoodStop, setSelectedFoodStop] = useState<Stop | null>(null);
  const [isHistoryModalOpen, setIsHistoryModalOpen] = useState(false);
  const [isInviteModalOpen, setIsInviteModalOpen] = useState(false);
  const [inviteModalInitialTab, setInviteModalInitialTab] = useState<'room' | 'requests' | 'friends'>('room');
  const [backupModalStop, setBackupModalStop] = useState<Stop | null>(null);

  // Room Planning State
  const [planStage, setPlanStage] = useState<'empty' | 'proposals' | 'detailed' | 'finalized'>('empty');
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
  const [scriptStepIndex, setScriptStepIndex] = useState<number>(1);
  const [isAutoPlaying, setIsAutoPlaying] = useState(false);

  // Profile & Workspace Settings state
  const [userProfile, setUserProfile] = useState<UserProfile>(DEFAULT_USER_PROFILE);
  const [appSettings, setAppSettings] = useState<AppSettings>(DEFAULT_APP_SETTINGS);
  const [friends, setFriends] = useState<FriendContact[]>(INITIAL_FRIENDS);
  const [wallet, setWallet] = useState<WalletState>(INITIAL_WALLET_STATE);

  const consumeAgentTokens = (used: number) => {
    setWallet((prev) => {
      let nextBalance = Math.max(0, prev.tokenBalance - used);
      const nextUsed = prev.monthlyUsedTokens + used;
      let nextTransactions = prev.transactions;

      if (prev.payAsYouGoEnabled && nextBalance < 10000) {
        const addedTokens = Math.round((prev.autoTopUpAmountVnd / 1000) * TOKEN_RATE_PER_1000_VND);
        nextBalance += addedTokens;
        nextTransactions = [
          {
            id: `tx-auto-${Date.now()}`,
            title: `Tự động nạp Pay-as-you-go (${prev.autoTopUpAmountVnd.toLocaleString('vi-VN')}đ)`,
            type: 'pay_as_you_go',
            amountVnd: prev.autoTopUpAmountVnd,
            tokensAdded: addedTokens,
            gateway: prev.preferredGateway,
            status: 'success',
            createdAt: 'Vừa xong',
          },
          ...prev.transactions,
        ];
      }

      return {
        ...prev,
        tokenBalance: nextBalance,
        monthlyUsedTokens: nextUsed,
        transactions: nextTransactions,
      };
    });
  };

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
  const [readyMembers, setReadyMembers] = useState<Record<string, boolean>>({
    An: false,
    Minh: true,
    'Huyền': true,
  });

  const handleToggleReadyMember = (memberName: string) => {
    if (activeRole === 'guest') return;
    setReadyMembers((prev) => {
      const next = { ...prev, [memberName]: !prev[memberName] };
      const readyCount = Object.values(next).filter(Boolean).length;
      if (memberName === currentUser && next[memberName]) {
        setMessages((msgs) => [
          ...msgs,
          {
            id: Date.now(),
            sender: 'concierge',
            name: '@TripMate',
            time: 'Vừa xong',
            isSystemEvent: true,
            text:
              readyCount === Object.keys(next).length
                ? `${memberName} đã xác nhận sẵn sàng (${readyCount}/${Object.keys(next).length}). Bấm nút tìm trên bảng hoặc nhắn "@TripMate bắt đầu tìm lịch" để mình khởi chạy!`
                : `${memberName} đã xác nhận sẵn sàng (${readyCount}/${Object.keys(next).length}).`,
          },
        ]);
      }
      return next;
    });
  };

  const currentUser = userProfile.shortName || 'An';
  const activeTrip = trips.find((t) => t.id === activeTripId) || trips[0];
  const activeRole: MemberRole =
    activeTrip.members.find((m) => m.name.startsWith(currentUser))?.role || 'guest';
  const pendingRequestCount = activeTrip.joinRequests.filter((r) => r.status === 'pending').length;

  const handleSwitchAccount = (accountName: 'An' | 'Bảo' | 'Dương') => {
    const emailMap = {
      An: 'an.nguyen@gmail.com',
      Bảo: 'bao.tran@gmail.com',
      Dương: 'duong.le@gmail.com',
    };
    const fullNameMap = {
      An: 'Nguyễn Minh An',
      Bảo: 'Trần Gia Bảo',
      Dương: 'Lê Thùy Dương',
    };
    setIsLoggedIn(true);
    setUserEmail(emailMap[accountName]);
    setUserProfile((prev) => ({
      ...prev,
      shortName: accountName,
      fullName: fullNameMap[accountName],
      email: emailMap[accountName],
    }));
  };

  const handleJoinByCode = (code: string) => {
    const normalized = code.toLowerCase();
    const matched = trips.find(
      (t) =>
        normalized.includes(t.id.replace('trip-', '')) ||
        normalized.includes(t.destination.toLowerCase()) ||
        (normalized.includes('dalat') && t.id === 'trip-dalat') ||
        (normalized.includes('phuquoc') && t.id === 'trip-phuquoc') ||
        (normalized.includes('hoian') && t.id === 'trip-hoian')
    );

    if (matched) {
      const exists = matched.members.find((m) => m.name.startsWith(currentUser));
      const hostMember = matched.members.find((m) => m.role === 'host');
      const isFriendWithHost =
        matched.invitePolicy === 'OPEN_FRIENDS' ||
        friends.some((f) => f.status === 'accepted' && hostMember?.name.startsWith(f.name));

      if (matched.invitePolicy === 'OPEN_FRIENDS' && isFriendWithHost) {
        updateTripById(matched.id, (t) => {
          const already = t.members.find((m) => m.name.startsWith(currentUser));
          return {
            ...t,
            members: already
              ? t.members.map((m) => (m.id === already.id && m.role === 'guest' ? { ...m, role: 'member', note: 'Bạn bè tự vào phòng' } : m))
              : [
                  ...t.members,
                  {
                    id: `mem-${Date.now()}`,
                    name: currentUser,
                    role: 'member',
                    note: `Bạn bè tự vào qua mã ${code}`,
                    joinedAt: 'Vừa xong',
                  },
                ],
            messages: [
              ...t.messages,
              {
                id: Date.now(),
                sender: 'concierge',
                name: '@TripMate',
                time: 'Vừa xong',
                isSystemEvent: true,
                text: `${currentUser} (Bạn bè) vừa tự vào phòng qua chế độ Phòng mở.`,
              },
            ],
          };
        });
      } else if (!exists) {
        updateTripById(matched.id, (t) => ({
          ...t,
          joinRequests: [
            {
              id: `req-${Date.now()}`,
              name: currentUser,
              note: `Xin tham gia bằng mã ${code}`,
              requestedAt: 'Vừa xong',
              status: 'pending',
            },
            ...t.joinRequests,
          ],
          members: t.allowGuestPreview
            ? [
                ...t.members,
                {
                  id: `mem-${Date.now()}`,
                  name: currentUser,
                  role: 'guest',
                  note: `Đang xem qua · chờ Trưởng nhóm duyệt (${code})`,
                  joinedAt: 'Vừa xong',
                },
              ]
            : t.members,
        }));
      }
      handleSelectTrip(matched.id, 'room');
      return;
    }

    // New invited room where user joins as Member
    const cleanTitle = code.toUpperCase().includes('-')
      ? `Chuyến đi nhóm · ${code.toUpperCase()}`
      : `${code} · 3 ngày 2 đêm`;
    const newId = `trip-${Date.now()}`;
    const joinedTrip: TripEvent = {
      id: newId,
      title: cleanTitle,
      destination: code.includes('-') ? 'Điểm đến theo mã mời' : code,
      startDate: '2027-02-20',
      endDate: '2027-02-22',
      duration: '3 ngày 2 đêm',
      scope: 'VACATION',
      coverImage: 'assets/img/photo-f67525414.webp',
      status: 'PLANNING',
      invitePolicy: 'APPROVAL_REQUIRED',
      allowGuestPreview: true,
      members: [
        { id: `host-${Date.now()}`, name: 'Trưởng nhóm phòng', role: 'host', note: 'Chủ phòng tạo mã mời', joinedAt: 'Hôm qua' },
        { id: `mem-${Date.now()}`, name: currentUser, role: 'member', note: `Tham gia bằng mã ${code}`, joinedAt: 'Vừa xong' },
      ],
      joinRequests: [],
      planStage: 'empty',
      selectedProposalKey: 'A',
      planVersionLabel: 'Bản 1 · Đang bình chọn',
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
          isSystemEvent: true,
          text: `${currentUser} đã tham gia phòng "${cleanTitle}" với vai trò Thành viên qua mã mời ${code}.`,
        },
      ],
      checklist: [],
      memories: [],
      ratings: [],
    };
    setTrips((prev) => [joinedTrip, ...prev]);
  };

  const updateActiveTrip = (updater: (trip: TripEvent) => TripEvent) => {
    setTrips((prev) => prev.map((t) => (t.id === activeTripId ? updater(t) : t)));
  };

  const updateTripById = (tripId: string, updater: (trip: TripEvent) => TripEvent) => {
    setTrips((prev) => prev.map((t) => (t.id === tripId ? updater(t) : t)));
  };

  const handleSelectTrip = (
    targetTripId: string,
    targetTab: 'room' | 'memories' | 'checklist' | 'admin' = 'room'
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

  const handleCreateTrip = (input: {
    title: string;
    destination: string;
    startDate: string;
    endDate: string;
    duration: string;
  }) => {
    const newId = `trip-${Date.now()}`;
    const newTrip: TripEvent = {
      id: newId,
      title: input.title,
      destination: input.destination,
      startDate: input.startDate,
      endDate: input.endDate,
      duration: input.duration,
      scope: 'VACATION',
      coverImage: 'assets/img/photo-f137548489.webp',
      status: 'PLANNING',
      invitePolicy: appSettings.defaultInvitePolicy,
      allowGuestPreview: appSettings.defaultAllowGuestPreview,
      members: [
        {
          id: `host-${Date.now()}`,
          name: currentUser === 'An' ? 'An (Bạn)' : currentUser,
          role: 'host',
          note: 'Trưởng nhóm tạo phòng',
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
          text: `Đã tạo phòng "${input.title}" tách biệt hoàn toàn. Mọi người điền mong muốn ở bảng giữa hoặc gọi @TripMate để bắt đầu nhé!`,
        },
      ],
      checklist: [],
      memories: [],
      ratings: [],
    };
    setTrips((prev) => [newTrip, ...prev]);
    setActiveTripId(newId);
    setTripTitle(newTrip.title);
    setPlanStage('empty');
    setPlanVersionLabel(newTrip.planVersionLabel);
    setIsFinalLocked(false);
    setDay1Stops([]);
    setDay2Stops([]);
    setDay3Stops([]);
    setMessages(newTrip.messages);
    setChecklistItems([]);
    setPrepState({
      dest: input.destination === 'Chưa chốt điểm đến' ? '' : input.destination,
      days: input.duration,
      availableWindow: `${input.startDate} → ${input.endDate}`,
      budget: '',
      theme: '',
    });
    setHasSelectedRoom(true);
    setCurrentTab('room');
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
    const req = activeTrip.joinRequests.find((r) => r.id === reqId);
    updateActiveTrip((t) => ({
      ...t,
      joinRequests: t.joinRequests.map((r) => (r.id === reqId ? { ...r, status: 'rejected' } : r)),
      members: req ? t.members.filter((m) => !(m.name.startsWith(req.name) && m.role === 'guest')) : t.members,
    }));
  };

  const handleAcceptFriend = (friendId: string) => {
    setFriends((prev) =>
      prev.map((f) => (f.id === friendId ? { ...f, status: 'accepted', online: true } : f))
    );
  };

  const handleRemoveFriend = (friendId: string) => {
    setFriends((prev) => prev.filter((f) => f.id !== friendId));
  };

  const handleAddFriend = (name: string, note?: string) => {
    const clean = name.trim();
    if (!clean) return;
    const exists = friends.some((f) => f.name.toLowerCase() === clean.toLowerCase());
    if (exists) return;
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
    updateActiveTrip((t) => ({
      ...t,
      members: t.members.map((m) => (m.id === memberId ? { ...m, role } : m)),
    }));
  };

  const handleKickMember = (memberId: string) => {
    if (activeRole !== 'host') return;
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

  // Post-Trip Memories & Ratings handlers (scoped explicitly per tripId)
  const handleAddMemory = (
    tripId: string,
    post: Omit<TripMemoryPost, 'id' | 'createdAt' | 'likes' | 'comments'>
  ) => {
    const newPost: TripMemoryPost = {
      ...post,
      id: `mem-${Date.now()}`,
      createdAt: 'Vừa xong',
      likes: [],
      comments: [],
    };
    updateTripById(tripId, (t) => ({ ...t, memories: [newPost, ...t.memories] }));
  };

  const handleToggleLikeMemory = (tripId: string, postId: string) => {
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

  const handleSelectFlightOption = (opt: AgentFlightOption) => {
    const [fromCity, toAirport] = opt.route.split('↔').map((s) => s.trim());
    setFlightInfo({
      fromCity: fromCity || 'Hà Nội (HAN)',
      toAirport: toAirport || 'Đà Nẵng (DAD)',
      departDate: '2026-12-12',
      returnDate: '2026-12-14',
      departFlight: `${opt.code.split('/')[0]?.trim() || opt.code} · ${opt.departTime.replace('Đi ', '')}`,
      returnFlight: `${opt.code.split('/')[1]?.trim() || opt.code} · ${opt.returnTime.replace('Về ', '')}`,
      estPrice: opt.price,
    });
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        isSystemEvent: true,
        text: `Đã cập nhật vé ${opt.airline} (${opt.code} · ${opt.price}) vào thẻ Chuyến bay ở mục Tổng Quan.`,
      },
    ]);
  };

  const handleSelectHotelOption = (opt: AgentHotelOption) => {
    setHotelInfo({
      name: opt.name,
      area: opt.area,
      distanceToCenter: opt.distance,
      checkIn: '12/12 (gửi đồ 09:15)',
      checkOut: '14/12 (12:00)',
      pricePerNight: opt.pricePerNight,
      perPersonEst: opt.perPersonEst,
      amenities: opt.amenities,
    });
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'concierge',
        name: '@TripMate',
        time: 'Vừa xong',
        isSystemEvent: true,
        text: `Đã chốt khách sạn "${opt.name}" (${opt.distance} · ${opt.perPersonEst}) vào bảng Tổng Quan lịch trình.`,
      },
    ]);
  };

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

  // Auto-play demo interval
  useEffect(() => {
    if (!isAutoPlaying || currentTab !== 'room') return;
    if (scriptStepIndex > DEMO_SCENARIO_STEPS.length) {
      setIsAutoPlaying(false);
      return;
    }
    const timer = setTimeout(() => {
      executeScenarioStep(scriptStepIndex);
    }, 3200);
    return () => clearTimeout(timer);
  }, [isAutoPlaying, scriptStepIndex, currentTab]);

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

  const resetToDemoRoom = (customTitle?: string, scope?: TripScope, destinationName?: string) => {
    if (customTitle) setTripTitle(customTitle);
    if (scope) setActiveScope(scope);

    const preset = destinationName ? getDestinationSamplePreset(destinationName) : null;
    if (preset) {
      setPlanStage('detailed');
      setProposals(Object.values(PROPOSALS));
      setSelectedProposalKey('A');
      setActiveDayTab('day1');
      setDay1Stops(preset.day1Stops);
      setDay2Stops(preset.day2Stops);
      setDay3Stops(preset.day3Stops);
      setActiveStopId(preset.day1Stops[0]?.id || 'stop-1');
      setPlanVersionLabel('Lịch mẫu');
      setIsFinalLocked(false);
      setWeatherAlert(null);
      setVersionHistory(INITIAL_VERSION_HISTORY);
      setScriptStepIndex(1);
      setIsAutoPlaying(false);
      setMessages(preset.introMessages);
      return;
    }

    setPlanStage('empty');
    setProposals(Object.values(PROPOSALS));
    setSelectedProposalKey('A');
    setActiveDayTab('overview');
    setDay1Stops(INITIAL_REVEALED_STOPS);
    setDay2Stops(ALL_DAY_2_STOPS.slice(0, 1));
    setDay3Stops(ALL_DAY_3_STOPS.slice(0, 1));
    setActiveStopId('stop-1');
    setPlanVersionLabel('Bản 1 · Đang bình chọn');
    setIsFinalLocked(false);
    setWeatherAlert(null);
    setVersionHistory(INITIAL_VERSION_HISTORY);
    setScriptStepIndex(1);
    setIsAutoPlaying(false);
    setMessages(INITIAL_CHAT_MESSAGES);
  };

  const handleLaunchRoom = (payload: PlanningLaunchPayload) => {
    const formatted = `${payload.destination} · ${payload.duration}`;
    resetToDemoRoom(formatted, payload.scope, payload.destination);
    setHasSelectedRoom(true);
    setCurrentTab('room');
    setMobileRoomPane('chat');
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
    const destName = input.destination?.trim() || 'Phố Cổ Hội An';
    const durName = input.duration?.trim() || '3 ngày 2 đêm';
    const budgetName = input.budget?.trim() || '~4.5 triệu / người';
    const themeName = input.theme?.trim() || 'Linh hoạt';
    const scheduleCalc = computeSuggestedSchedule(durName, input.availableWindow);

    const cleanTitle = `${destName} · ${durName}`;
    setTripTitle(cleanTitle);
    setPlanStage('proposals');
    setProposals(
      Object.values(PROPOSALS).map((p, idx) =>
        idx === 0 && input.theme ? { ...p, tag: `${p.tag} · ${themeName}` } : p
      )
    );
    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'user',
        name: 'An (Trưởng nhóm)',
        time: '09:02',
        text: `@TripMate Cả nhóm đã chốt ý kiến ban đầu: đi ${destName} (${durName}${input.availableWindow ? `, rảnh ${input.availableWindow}` : ''}, ngân sách ${budgetName}, phong cách ${themeName}). Nhờ @TripMate tính ngày giờ phù hợp và gợi ý 3 hướng đi nhé!`,
      },
      {
        id: Date.now() + 1,
        sender: 'concierge',
        name: '@TripMate',
        time: '09:02',
        text: `${scheduleCalc} Mình đã tổng hợp 3 hướng đi phù hợp cho nhóm ở ${destName}. Mọi người xem bên phải rồi chọn hướng ưng ý nhé (nếu cần tra vé máy bay hoặc lưu ý ăn uống cứ nhắn trực tiếp tại đây):`,
        filterValidation: {
          location: destName,
          duration: durName,
          budget: budgetName,
          constraints: [input.availableWindow || 'Linh hoạt giờ đi', themeName],
        },
        options: Object.values(PROPOSALS),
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

  const handleVoteProposal = (key: string) => {
    if (activeRole === 'guest') return;
    setProposals((prev) =>
      prev.map((p) => {
        if (p.key !== key) return p;
        const votes = p.votes || [];
        const exists = votes.includes(currentUser);
        const nextVotes = exists ? votes.filter((v) => v !== currentUser) : [...votes, currentUser];
        return {
          ...p,
          votes: nextVotes,
          dislikes: exists ? p.dislikes : (p.dislikes || []).filter((v) => v !== currentUser),
        };
      })
    );
  };

  const handleDislikeProposal = (key: string) => {
    if (activeRole === 'guest') return;
    setProposals((prev) =>
      prev.map((p) => {
        if (p.key !== key) return p;
        const dislikes = p.dislikes || [];
        const exists = dislikes.includes(currentUser);
        return {
          ...p,
          dislikes: exists ? dislikes.filter((v) => v !== currentUser) : [...dislikes, currentUser],
          votes: exists ? p.votes : (p.votes || []).filter((v) => v !== currentUser),
        };
      })
    );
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
    setSelectedProposalKey(opt.key);
    setPlanStage('detailed');
    setActiveDayTab('overview');
    setDay1Stops(INITIAL_REVEALED_STOPS);
    setActiveStopId('stop-1');
    setPlanVersionLabel('v1 VOTING');

    setMessages((prev) => [
      ...prev,
      {
        id: Date.now(),
        sender: 'concierge',
        name: '@TripMate',
        time: '09:05',
        isSystemEvent: true,
        text: `Đã chốt hướng đi chính (${opt.title}) · Mở danh sách điểm dừng chi tiết 3 ngày để cả nhóm chọn quán.`,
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

    const finalizeList = (list: Stop[]): Stop[] =>
      list.map((s) => ({
        ...s,
        isSlotConfirmed: true,
        status: s.status === 'SKIPPED_ON_TRIP' ? 'SKIPPED_ON_TRIP' : 'FINALIZED_LOCKED',
      }));

    const fullD1 = day1Stops.length < ALL_DAY_1_STOPS.length ? finalizeList(ALL_DAY_1_STOPS) : finalizeList(day1Stops);
    const fullD2 = finalizeList(ALL_DAY_2_STOPS);
    const fullD3 = finalizeList(ALL_DAY_3_STOPS);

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
            image: 'assets/img-stops/photo-f196906153.webp',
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
      image: 'assets/img-stops/photo-f196847144.webp',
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
    const events = [...day1Stops, ...day2Stops, ...day3Stops]
      .filter((s) => s.status !== 'SKIPPED_ON_TRIP')
      .map((s, idx) =>
        [
          'BEGIN:VEVENT',
          `UID:tripmate-${s.id}-${idx}@tripmate.app`,
          `SUMMARY:${s.name.replace(/[,;]/g, ' ')}`,
          `LOCATION:${s.address.replace(/[,;]/g, ' ')}`,
          `DESCRIPTION:${s.time} - ${s.cost}`,
          'END:VEVENT',
        ].join('\r\n')
      )
      .join('\r\n');

    const icsContent = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//TripMate//Itinerary//VI', events, 'END:VCALENDAR'].join('\r\n');
    const blob = new Blob([icsContent], { type: 'text/calendar;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'TripMate-HoiAn-3N2D.ics';
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportPdf = () => {
    window.print();
  };

  // Strict 11-step chronological scenario (Needs -> Flights -> Hotels -> Macro -> Day1..3 Voting -> Backups -> Finalize -> Rain Adapt)
  const executeScenarioStep = (stepNum: number) => {
    if (stepNum > DEMO_SCENARIO_STEPS.length) return;
    consumeAgentTokens(750);

    if (stepNum === 1) {
      setPrepState({
        dest: 'Phố Cổ Hội An',
        days: '3 ngày 2 đêm',
        availableWindow: '12/12 – 14/12',
        budget: '~4.5 triệu / người',
        theme: 'Di sản & Ẩm thực · Chay không cay · Dễ đi bộ',
      });
      setReadyMembers({ An: true, Minh: true, 'Huyền': true });
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Minh',
          time: '09:01',
          text: 'Chốt thông tin cơ bản Hội An 3N2Đ (12/12–14/12), ngân sách ~4.5tr nhé. Tớ ăn chay trường không cay và thích nhịp vừa sức, đi bộ gần nhau.',
        },
        {
          id: Date.now() + 1,
          sender: 'user',
          name: 'An (Trưởng nhóm)',
          time: '09:02',
          text: '@TripMate Đã có đủ thời gian, ngân sách và sở thích phong cách của cả nhóm rồi. Gợi ý giúp 3 hướng tổng thể và chủ đề nhiệm vụ chính từng ngày nhé!',
        },
      ]);
      setAgentLiveStatus('Đang đọc thông tin cơ bản & chia chủ đề nhiệm vụ chính từng ngày...');
      setIsConciergeTyping(true);
      setTimeout(() => {
        setIsConciergeTyping(false);
        setPlanStage('proposals');
        setMessages((prev) => [
          ...prev,
          {
            id: Date.now() + 2,
            sender: 'concierge',
            name: '@TripMate',
            time: '09:02',
            text: 'Dựa trên thời gian (12/12–14/12), ngân sách ~4.5tr và lưu ý món chay không cay, mình đã lên 3 hướng tổng thể kèm chủ đề nhiệm vụ chính cho Ngày 1–3 ở bảng giữa để cả nhóm bình chọn trước khi chọn quán:',
            agentTrace: [
              'Đọc thông tin cơ bản: Phố Cổ Hội An · 3N2Đ (12/12–14/12) · ~4.5tr/ng',
              'Áp dụng ràng buộc phong cách: đi bộ vừa sức, có thực đơn chay tách gia vị cay',
              'Tạo Macro Plan gồm 3 hướng tổng thể và phương án chủ đề cho Ngày 1, Ngày 2, Ngày 3',
            ],
            filterValidation: {
              location: 'Phố Cổ Hội An',
              duration: '3 Ngày 2 Đêm',
              budget: '4.5tr / ng',
              constraints: ['12/12 – 14/12', 'Chay không cay · Dễ đi bộ'],
            },
            options: Object.values(PROPOSALS),
          },
        ]);
      }, 650);
    } else if (stepNum === 2) {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'user',
          name: 'An (Trưởng nhóm)',
          time: '09:03',
          text: '@TripMate Trước khi chốt lịch chi tiết, tìm giúp tụi tớ vé máy bay khứ hồi Hà Nội ↔ Đà Nẵng đi sáng 12/12, về chiều 14/12 nhé!',
        },
      ]);
      setAgentLiveStatus('Đang quét giờ bay HAN ↔ DAD (12/12 – 14/12) khớp giờ xe đón...');
      setIsConciergeTyping(true);
      setTimeout(() => {
        setIsConciergeTyping(false);
        setFlightInfo({
          fromCity: 'Hà Nội (HAN)',
          toAirport: 'Đà Nẵng (DAD)',
          departDate: '2026-12-12',
          returnDate: '2026-12-14',
          departFlight: 'VN163 · 06:30 - 07:50',
          returnFlight: 'VN174 · 16:15 - 17:40',
          estPrice: '1.850.000đ khứ hồi / ng',
        });
        setMessages((prev) => [
          ...prev,
          {
            id: Date.now() + 1,
            sender: 'concierge',
            name: '@TripMate',
            time: '09:03',
            text: 'Mình đã tra 3 cặp vé khứ hồi Hà Nội ↔ Đà Nẵng khớp giờ xe đón 08:00 tại sân bay. Bạn có thể bấm chọn trực tiếp chuyến bay ưng ý dưới đây:',
            agentTrace: [
              'Đối chiếu 3 hãng bay khởi hành khung sáng 06:30–08:30 ngày 12/12',
              'Khớp thời gian hạ cánh Đà Nẵng với chặng xe 7 chỗ về Hội An (08:00)',
              'Tự động gắn phương án đề xuất VN163 / VN174 vào thẻ Tổng Quan',
            ],
            flightOptions: SAMPLE_FLIGHT_OPTIONS,
          },
        ]);
      }, 650);
    } else if (stepNum === 3) {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Huyền',
          time: '09:04',
          text: '@TripMate Tìm luôn giúp nhóm 3 khách sạn hoặc nhà nghỉ sạch sẽ gần Phố Cổ, đi bộ ra Chùa Cầu gần thôi và có bữa sáng món chay cho Minh nhé!',
        },
      ]);
      setAgentLiveStatus('Đang lọc 3 khách sạn cách Phố Cổ ≤ 600m & kiểm tra bữa sáng chay...');
      setIsConciergeTyping(true);
      setTimeout(() => {
        setIsConciergeTyping(false);
        setHotelInfo(DEFAULT_HOIAN_HOTEL);
        setMessages((prev) => [
          ...prev,
          {
            id: Date.now() + 1,
            sender: 'concierge',
            name: '@TripMate',
            time: '09:04',
            text: 'Mình đã lọc ra 3 chỗ ở cách trục đi bộ Phố Cổ dưới 600m, cho gửi hành lý sớm từ 09:15 và có thực đơn bữa sáng chay riêng cho Minh:',
            agentTrace: [
              'Lọc lưu trú bán kính ≤ 600m quanh trục Trần Phú / Chùa Cầu',
              'Kiểm tra chính sách gửi hành lý sớm lúc 09:15 khớp giờ xe đến',
              'Xác nhận có thực đơn sáng chay không cay · Gắn mặc định Little Riverside',
            ],
            hotelOptions: SAMPLE_HOTEL_OPTIONS,
          },
        ]);
      }, 650);
    } else if (stepNum === 4) {
      setProposals((prev) =>
        prev.map((p) => (p.key === 'A' ? { ...p, votes: ['An', 'Minh', 'Huyền'] } : p))
      );
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Huyền',
          time: '09:05',
          text: 'Hướng Di sản Phố Cổ chuẩn gu rồi! Ngày 1 đi Phố Cổ & Hoa Đăng, Ngày 2 Rừng Dừa - Trà Quế - An Bàng, Ngày 3 Làng Gốm Thanh Hà là đủ trải nghiệm.',
        },
        {
          id: Date.now() + 1,
          sender: 'friend',
          name: 'Minh',
          time: '09:05',
          text: 'Tớ đồng ý hết chủ đề 3 ngày đó nha An. Chốt khung luôn để chuyển sang chọn quán ăn & điểm dừng chi tiết nhé!',
        },
      ]);
      setTimeout(() => {
        setPlanStage('detailed');
        setActiveDayTab('overview');
        setDay1Stops(INITIAL_REVEALED_STOPS);
        setPlanVersionLabel('Bản 1 · Đang bình chọn');
        setMessages((prev) => [
          ...prev,
          {
            id: Date.now() + 2,
            sender: 'concierge',
            name: '@TripMate',
            time: '09:06',
            isSystemEvent: true,
            text: 'Cả nhóm đã chốt hướng Phố Cổ & Chủ đề 3 ngày (3/3 đồng ý) · Mở Tổng quan và danh sách điểm dừng chi tiết để chọn từng quán.',
          },
        ]);
      }, 600);
    } else if (stepNum === 5) {
      setActiveDayTab('day1');
      setDay1Stops([
        ALL_DAY_1_STOPS[0],
        {
          ...ALL_DAY_1_STOPS[1],
          name: 'Bánh Mì Phượng (Bỏ riêng ớt)',
          selectedCandidateId: 'cand-banhmi-1',
          isSlotConfirmed: true,
          status: 'SELECTED_AFTER_VOTE',
          votesUp: 3,
          voters: ['An', 'Minh', 'Huyền'],
        },
        ALL_DAY_1_STOPS[2],
      ]);
      setActiveStopId('stop-2');
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Huyền',
          time: '09:10',
          text: 'Sáng đầu tớ thấy ghé Bánh Mì Phượng ổn áp hơn Madam Khánh, vỏ giòn với tiện đường đi bộ sang Hội Quán luôn.',
        },
        {
          id: Date.now() + 1,
          sender: 'friend',
          name: 'Minh',
          time: '09:11',
          text: 'Được luôn, miễn quán chịu bỏ riêng ớt với làm được ổ nấm đậu hũ chay cho tớ là quá ổn.',
        },
      ]);
    } else if (stepNum === 6) {
      setActiveDayTab('day1');
      setDay1Stops([
        ...ALL_DAY_1_STOPS.slice(0, 4).map((s) =>
          s.id === 'stop-1' || s.id === 'stop-2' || s.id === 'stop-3'
            ? {
                ...s,
                name: s.id === 'stop-3' ? 'Bếp Cuốn Hội An (Thực Đơn Chay & Mặn)' : s.id === 'stop-2' ? 'Hội Quán Quảng Đông & Chùa Cầu' : 'Bánh Mì Phượng (Bỏ riêng ớt)',
                selectedCandidateId: s.id === 'stop-3' ? 'cand-lunch-2' : s.id === 'stop-2' ? 'cand-her-1' : 'cand-banhmi-1',
                isSlotConfirmed: true,
                status: 'SELECTED_AFTER_VOTE' as const,
                votesUp: 3,
                voters: ['An', 'Minh', 'Huyền'],
              }
            : s
        ),
        ALL_DAY_1_STOPS[4],
      ]);
      setActiveStopId('stop-3');
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'user',
          name: 'An',
          time: '09:15',
          text: 'Ghé Hội Quán Quảng Đông chụp ảnh xong trưa sang Bếp Cuốn Hội An ăn luôn nhé.',
        },
        {
          id: Date.now() + 1,
          sender: 'friend',
          name: 'Huyền',
          time: '09:15',
          text: '@TripMate Từ Hội Quán Quảng Đông qua Bếp Cuốn đi bộ có xa không, với Minh ăn chay trường có món riêng ngồi chung bàn được không?',
        },
        {
          id: Date.now() + 2,
          sender: 'concierge',
          name: '@TripMate',
          time: '09:16',
          text: 'Từ Hội Quán sang Bếp Cuốn chỉ khoảng 800m đi bộ (~10 phút). Quán có sẵn suất Đậu Hũ Nấm Chay Không Cay cho Minh dùng chung bàn với Mẹt cuốn thịt nướng của An và Huyền.',
          agentTrace: [
            'Tính khoảng cách thực tế Trần Phú → Trần Cao Vân: 800m (~10 phút đi bộ)',
            'Xác minh thực đơn Bếp Cuốn có riêng suất đậu hũ nấm chay tách gia vị cay',
          ],
        },
        {
          id: Date.now() + 3,
          sender: 'friend',
          name: 'Minh',
          time: '09:17',
          text: 'Ngồi chung bàn được là quá chuẩn luôn rồi, tớ thấy quán này hợp lý nhất.',
        },
      ]);
    } else if (stepNum === 7) {
      setActiveDayTab('day1');
      setDay1Stops(
        ALL_DAY_1_STOPS.map((s) => {
          if (s.id === 'stop-4') {
            return {
              ...s,
              name: 'Faifo Coffee Sân Thượng Ngắm Mái Ngói',
              selectedCandidateId: 'cand-aft-1',
              isSlotConfirmed: true,
              status: 'SELECTED_AFTER_VOTE',
              votesUp: 3,
              voters: ['An', 'Minh', 'Huyền'],
            };
          }
          if (s.id === 'stop-5') return s;
          return {
            ...s,
            name: s.id === 'stop-3' ? 'Bếp Cuốn Hội An (Thực Đơn Chay & Mặn)' : s.id === 'stop-2' ? 'Hội Quán Quảng Đông & Chùa Cầu' : s.id === 'stop-1' ? 'Bánh Mì Phượng (Bỏ riêng ớt)' : s.name,
            selectedCandidateId: s.id === 'stop-3' ? 'cand-lunch-2' : s.id === 'stop-2' ? 'cand-her-1' : s.id === 'stop-1' ? 'cand-banhmi-1' : undefined,
            isSlotConfirmed: true,
            status: 'SELECTED_AFTER_VOTE',
            votesUp: 3,
            voters: ['An', 'Minh', 'Huyền'],
          };
        })
      );
      setActiveStopId('stop-4');
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Huyền',
          time: '09:21',
          text: 'Chiều 14:45 hay chạy thẳng ra biển An Bàng hóng gió đi mọi người? Tớ thấy ra biển chụp ảnh mát hơn.',
        },
        {
          id: Date.now() + 1,
          sender: 'user',
          name: 'An',
          time: '09:22',
          text: 'Biển An Bàng cách Phố Cổ tới 3.8km lận, tối mình còn quay về thả hoa đăng sông Hoài nữa. Tớ thấy chiều Ngày 1 ngồi Faifo ngay Trần Phú (cách 500m) rồi dời An Bàng sang chiều Ngày 2 đỡ mất công đi lại.',
        },
        {
          id: Date.now() + 2,
          sender: 'friend',
          name: 'Huyền',
          time: '09:22',
          text: 'À đúng rồi ha, nghe hợp lý đấy! Vậy chiều nay ngồi Faifo nha.',
        },
      ]);
    } else if (stepNum === 8) {
      const confirmAll = (arr: Stop[]): Stop[] =>
        arr.map((s) => ({
          ...s,
          name:
            s.id === 'stop-3'
              ? 'Bếp Cuốn Hội An (Thực Đơn Chay & Mặn)'
              : s.id === 'stop-2'
              ? 'Hội Quán Quảng Đông & Chùa Cầu'
              : s.id === 'stop-1'
              ? 'Bánh Mì Phượng (Bỏ riêng ớt)'
              : s.id === 'stop-4'
              ? 'Faifo Coffee Sân Thượng Ngắm Mái Ngói'
              : s.id === 'stop-5'
              ? 'Thuyền Hoa Đăng Sông Hoài & Phố Đèn Lồng'
              : s.name,
          isSlotConfirmed: true,
          status: 'SELECTED_AFTER_VOTE',
          votesUp: 3,
          voters: ['An', 'Minh', 'Huyền'],
        }));
      setDay1Stops(confirmAll(ALL_DAY_1_STOPS));
      setDay2Stops(confirmAll(ALL_DAY_2_STOPS));
      setDay3Stops(confirmAll(ALL_DAY_3_STOPS));
      setActiveDayTab('day1');
      setActiveStopId('stop-5');
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Minh',
          time: '09:28',
          text: 'Tối đi thuyền hoa đăng sông Hoài nhẹ nhàng, Ngày 2 đi Rừng Dừa - Trà Quế - biển An Bàng, sáng Ngày 3 ghé Làng Gốm Thanh Hà rồi trưa ra sân bay là vừa sức lắm. Tớ đồng ý hết các chặng còn lại nha.',
        },
        {
          id: Date.now() + 1,
          sender: 'concierge',
          name: 'Trợ lý TripMate',
          time: '09:28',
          isSystemEvent: true,
          text: 'Đã xác nhận đủ 12 chặng Ngày 1, Ngày 2 (Rừng Dừa, Trà Quế, An Bàng) và Ngày 3 (Làng Gốm Thanh Hà)!',
        },
      ]);
    } else if (stepNum === 9) {
      const aftStop = day1Stops.find((s) => s.id === 'stop-4') || ALL_DAY_1_STOPS[4];
      setActiveStopId('stop-4');
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Huyền',
          time: '09:34',
          text: 'À mà ngồi sân thượng Faifo lỡ mai chiều trời nắng gắt quá hoặc mưa bất chợt thì chạy đâu hả mọi người?',
        },
        {
          id: Date.now() + 1,
          sender: 'user',
          name: 'An',
          time: '09:35',
          text: `@TripMate Giữ giúp tụi tớ sẵn rổ quán có mái che quanh 300–350m cho khung 14:45 nhé (${aftStop.backupPool?.length || 3} điểm), chưa cần đổi lịch chính đâu.`,
        },
        {
          id: Date.now() + 2,
          sender: 'concierge',
          name: '@TripMate',
          time: '09:35',
          text: 'Đã lưu sẵn rổ 3 phương án dự phòng trong nhà cách dưới 400m cho khung 14:45–16:45 (Nhà Cổ Tấn Ký, Xưởng Gốm Trà Lụa, Bảo tàng Trần Phú) nếu thời tiết thay đổi.',
          agentTrace: [
            'Quét điểm trong nhà bán kính ≤ 400m quanh Faifo Coffee',
            'Lưu 3 điểm vào Rổ dự phòng của chặng 14:45 mà giữ nguyên lịch chính',
          ],
        },
      ]);
    } else if (stepNum === 10) {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'user',
          name: 'An (Trưởng nhóm)',
          time: '11:58',
          text: 'Mọi người xem kỹ lại hết 3 ngày nhé, không còn ai đổi ý nữa thì tớ bấm đóng băng Bản 2 trước giờ khởi hành luôn nha!',
        },
      ]);
      handleFinalLock();
    } else if (stepNum === 11) {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Huyền',
          time: '15:23',
          text: 'Ủa mọi người ơi, Hội An đang kéo mây đen xì với báo mưa dông lúc 15:30 đúng giờ ngồi Faifo sân thượng ngoài trời rồi!',
        },
        {
          id: Date.now() + 1,
          sender: 'friend',
          name: 'Minh',
          time: '15:24',
          text: '@TripMate Trời sắp mưa dông 15:30 đúng khung Faifo ngoài trời rồi, đổi giúp tụi tớ sang điểm có mái che gần nhất mà vẫn giữ nguyên lịch sử Bản 2 nhé!',
        },
      ]);
      setAgentLiveStatus('Phát hiện mưa dông 15:30 · Đang trích điểm trong nhà cách 300m...');
      setIsConciergeTyping(true);
      setTimeout(() => {
        setIsConciergeTyping(false);
        triggerRainAdaptation();
        setMessages((prev) => [
          ...prev,
          {
            id: Date.now() + 2,
            sender: 'concierge',
            name: '@TripMate',
            time: '15:25',
            text: 'Đã nhân bản Bản 2 → Bản 3 (Đang thực hiện). Chặng "Faifo Coffee Sân Thượng" được đánh dấu Bỏ qua (vẫn lưu lịch sử Bản 2) và chèn "Nhà Cổ Tấn Ký & Thưởng Trà Trong Nhà" cách 300m.',
            agentTrace: [
              'Kiểm tra cảnh báo thời tiết 24°C · mưa dông 15:30 trùng điểm ngoài trời',
              'Giữ nguyên toàn bộ Bản 2 trong Nhật ký phiên bản để đối chiếu',
              'Tạo Bản 3 chèn Nhà Cổ Tấn Ký (trong nhà, cách 300m đi bộ dưới hiên)',
            ],
          },
        ]);
      }, 650);
    }

    setScriptStepIndex((prev) => prev + 1);
  };

  const handleSendChat = (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputMsg.trim()) return;
    handleSendPrompt(inputMsg);
    setInputMsg('');
  };

  const handleSendPrompt = (text: string) => {
    const lower = text.toLowerCase();
    const mentionsAgent = lower.includes('@tripmate') || lower.includes('@agent');

    if (mentionsAgent && lower.includes('mưa') && lower.includes('15:30')) {
      setMessages((prev) => [
        ...prev,
        { id: Date.now(), sender: 'user', name: currentUser, time: '15:24', text },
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
      { id: Date.now(), sender: 'user', name: currentUser, time: 'Vừa xong', text },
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

  const nextStepObj = DEMO_SCENARIO_STEPS.find((s) => s.stepIndex === scriptStepIndex) || null;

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
          onSendPrompt={handleSendPrompt}
          onApplyOption={handleConfirmProposal}
          onSelectFlightOption={handleSelectFlightOption}
          onSelectHotelOption={handleSelectHotelOption}
          currentStepIndex={scriptStepIndex}
          nextStep={nextStepObj}
          onExecuteNextStep={() => executeScenarioStep(scriptStepIndex)}
          onResetDemo={() => resetToDemoRoom()}
          isAutoPlaying={isAutoPlaying}
          onToggleAutoPlay={() => setIsAutoPlaying((prev) => !prev)}
          activeRole={activeRole}
          onRequestJoin={() => {
            handleSimulateJoinRequest(currentUser, 'Xin tham gia thành viên để cùng bình chọn và thảo luận.');
            setIsInviteModalOpen(true);
          }}
          onTestMissingFilter={handleTestMissingFilter}
          onTriggerRainAdaptation={triggerRainAdaptation}
          tokenBalance={wallet.tokenBalance}
          onOpenBilling={() => setCurrentTab('billing')}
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
          onUpdatePrepState={setPrepState}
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

  return (
    <>
      <Navbar
        currentTab={currentTab}
        setCurrentTab={(tab) => {
          if (tab === 'memories') setBlogTripFilter('ALL');
          setCurrentTab(tab);
        }}
        isLoggedIn={isLoggedIn}
        userEmail={userEmail}
        userName={userProfile.shortName}
        activeTripTitle={tripTitle}
        trips={trips}
        activeTripId={activeTripId}
        onSwitchRoom={(id) =>
          handleSelectTrip(
            id,
            currentTab === 'memories' || currentTab === 'checklist' ? currentTab : 'room'
          )
        }
        onOpenAuth={() => setIsAuthModalOpen(true)}
        onLogout={() => {
          setIsLoggedIn(false);
          setHasSelectedRoom(false);
          setCurrentTab('landing');
        }}
        onEnterDemo={() => {
          setHasSelectedRoom(true);
          setCurrentTab('room');
          window.scrollTo(0, 0);
        }}
        onQuickSelectDestination={(dest) =>
          handleLaunchRoom({
            destination: dest.name,
            duration: dest.suggestedDuration || '3 ngày 2 đêm',
            scope: dest.suggestedScope || 'VACATION',
            vibe: dest.tag,
          })
        }
        activeRole={activeRole}
        hasSelectedRoom={hasSelectedRoom}
        onSwitchAccount={handleSwitchAccount}
        activeScope={activeScope}
        planVersionLabel={planVersionLabel}
        tripsCount={trips.length}
        pendingRequestCount={pendingRequestCount}
        friendsCount={friends.filter((f) => f.status === 'accepted').length}
        pendingFriendRequestsCount={friends.filter((f) => f.status === 'pending_incoming').length}
        tokenBalance={wallet.tokenBalance}
        planTier={wallet.planTier}
        checklistCount={checklistItems.length}
        memoriesCount={trips.reduce((sum, t) => sum + t.memories.length, 0)}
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
            onRunFilterGuardDemo={handleTestMissingFilter}
          />
          <Footer
            variant="landing"
            onEnterDemo={() => {
              setCurrentTab('room');
              window.scrollTo(0, 0);
            }}
          />
        </>
      )}

      {currentTab === 'trips' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <TripsView
            trips={trips}
            activeTripId={activeTripId}
            currentUser={currentUser}
            onSelectTrip={handleSelectTrip}
            onOpenTripRequests={(tripId) => {
              handleSelectTrip(tripId, 'room');
              setInviteModalInitialTab('requests');
              setIsInviteModalOpen(true);
            }}
            onCreateTrip={handleCreateTrip}
            onJoinByCode={handleJoinByCode}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {currentTab === 'room' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] lg:h-[calc(100dvh-60px)] lg:overflow-hidden flex flex-col">
          {/* Mobile Pane Switcher (< 1024px) */}
          <div className="lg:hidden px-3 pt-2.5 pb-2 flex items-center gap-1.5 bg-pureWhite border-b border-ash shrink-0">
            {[
              { id: 'chat', label: 'Thảo luận (@TripMate)' },
              { id: 'timeline', label: 'Lịch trình & Chọn' },
              { id: 'map', label: 'Bản đồ cụm' },
            ].map((pane) => (
              <button
                key={pane.id}
                type="button"
                onClick={() => setMobileRoomPane(pane.id as 'chat' | 'timeline' | 'map')}
                className={`flex-1 py-2 px-2 rounded-lg text-xs font-semibold transition-colors ${
                  mobileRoomPane === pane.id
                    ? 'bg-navy text-pureWhite'
                    : 'bg-surface border border-ash text-graphite'
                }`}
              >
                {pane.label}
              </button>
            ))}
          </div>

          {/* Desktop Interactive Dock / Split / Merge-Tabs / Float Workspace */}
          <div className="hidden lg:flex flex-1 min-h-0">
            <WorkspaceDock
              layout={workspaceLayout}
              onChangeLayout={setWorkspaceLayout}
              renderPane={(paneId, headerCtx) => renderWorkspacePane(paneId, headerCtx)}
            />
          </div>

          {/* Mobile Single-Pane View (< 1024px) */}
          <div className="lg:hidden flex-1 min-h-0 flex flex-col bg-pureWhite">
            {renderWorkspacePane(mobileRoomPane)}
          </div>
        </div>
      )}

      {currentTab === 'memories' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <MemoriesView
            trips={trips}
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

      {currentTab === 'checklist' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <ChecklistView
            tripTitle={tripTitle}
            items={checklistItems}
            onChangeItems={setChecklistItems}
            onGoToRoom={() => setCurrentTab('room')}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {currentTab === 'billing' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <BillingView
            wallet={wallet}
            onSelectGateway={(gateway: PaymentGatewayId) =>
              setWallet((w) => ({
                ...w,
                preferredGateway: gateway,
                payAsYouGoEnabled:
                  gateway === 'card' || gateway === 'momo' ? w.payAsYouGoEnabled : false,
              }))
            }
            onTogglePayAsYouGo={(enabled: boolean) =>
              setWallet((w) => {
                const ok = w.preferredGateway === 'card' || w.preferredGateway === 'momo';
                return { ...w, payAsYouGoEnabled: ok ? enabled : false };
              })
            }
            onUpdateAutoTopUp={(amountVnd: number, capVnd: number) =>
              setWallet((w) => ({ ...w, autoTopUpAmountVnd: amountVnd, payAsYouGoCapVnd: capVnd }))
            }
            onCompleteCheckout={(
              tx: Omit<BillingTransaction, 'id' | 'createdAt' | 'status'>,
              upgradeTier?: PlanTier
            ) =>
              setWallet((w) => ({
                ...w,
                planTier: upgradeTier || w.planTier,
                tokenBalance: w.tokenBalance + tx.tokensAdded,
                transactions: [
                  {
                    ...tx,
                    id: `tx-${Date.now()}`,
                    status: 'success',
                    createdAt: 'Vừa xong',
                  },
                  ...w.transactions,
                ],
              }))
            }
            onOpenPaymentSettings={() => setCurrentTab('payment')}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {currentTab === 'friends' && (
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

      {currentTab === 'admin' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <AdminView
            trips={trips}
            activeTrip={activeTrip}
            activeRole={activeRole}
            friends={friends}
            onSelectTrip={(id) => handleSelectTrip(id, 'admin')}
            onChangeInvitePolicy={(next: InvitePolicy) => updateActiveTrip((t) => ({ ...t, invitePolicy: next }))}
            onToggleGuestPreview={(next: boolean) => updateActiveTrip((t) => ({ ...t, allowGuestPreview: next }))}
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

      {(currentTab === 'profile' ||
        currentTab === 'settings' ||
        currentTab === 'payment' ||
        currentTab === 'history') && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <ProfileSettingsView
            initialSection={
              currentTab === 'payment'
                ? 'payment'
                : currentTab === 'history'
                ? 'history'
                : currentTab === 'settings'
                ? 'settings'
                : 'profile'
            }
            profile={userProfile}
            settings={appSettings}
            wallet={wallet}
            tripsCount={trips.length}
            memoriesCount={trips.reduce((sum, t) => sum + t.memories.length, 0)}
            onSaveProfile={(next) => {
              setUserProfile(next);
              setUserEmail(next.email);
            }}
            onSaveSettings={setAppSettings}
            onSelectPaymentMethod={(gw) =>
              setWallet((w) => ({
                ...w,
                preferredGateway: gw,
                payAsYouGoEnabled: gw === 'card' || gw === 'momo' ? w.payAsYouGoEnabled : false,
              }))
            }
            onOpenBilling={() => setCurrentTab('billing')}
            onBackToRoom={() => setCurrentTab('room')}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {isAuthModalOpen && (
        <AuthModal
          onClose={() => setIsAuthModalOpen(false)}
          onSuccess={(account) => {
            setIsLoggedIn(true);
            setUserEmail(account.email);
            setUserProfile((prev) => ({
              ...prev,
              shortName: account.name,
              email: account.email,
              fullName:
                account.name === 'An'
                  ? 'Nguyễn Minh An'
                  : account.name === 'Bảo'
                  ? 'Trần Gia Bảo'
                  : account.name === 'Dương'
                  ? 'Lê Thùy Dương'
                  : account.name,
            }));
            setIsAuthModalOpen(false);
            setHasSelectedRoom(false);
            setCurrentTab('trips');
            window.scrollTo(0, 0);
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
          initialTab={inviteModalInitialTab}
          trips={trips}
          members={activeTrip.members}
          joinRequests={activeTrip.joinRequests}
          invitePolicy={activeTrip.invitePolicy}
          allowGuestPreview={activeTrip.allowGuestPreview}
          activeRole={activeRole}
          friends={friends}
          onChangeInvitePolicy={(next: InvitePolicy) => updateActiveTrip((t) => ({ ...t, invitePolicy: next }))}
          onToggleGuestPreview={(next: boolean) => updateActiveTrip((t) => ({ ...t, allowGuestPreview: next }))}
          onSimulateJoinRequest={handleSimulateJoinRequest}
          onApproveRequest={handleApproveRequest}
          onRejectRequest={handleRejectRequest}
          onChangeMemberRole={handleChangeMemberRole}
          onKickMember={handleKickMember}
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
    </>
  );
}
export default App;
