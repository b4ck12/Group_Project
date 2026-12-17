import { useState } from 'react';
import { I18nProvider, LanguageToggle } from './i18n/index.tsx';
import { LandingPage } from './features/landing/pages/LandingPage.tsx';
import { LoginPage } from './features/auth/pages/LoginPage.tsx';
import { RegisterPage } from './features/auth/pages/RegisterPage.tsx';
import { ForgotPasswordPage } from './features/auth/pages/ForgotPasswordPage.tsx';
import { ProfilePage, type ProfileState } from './features/auth/pages/ProfilePage.tsx';
import { RoomDashboardPage } from './features/event/pages/RoomDashboardPage.tsx';
import { CreateRoomModal } from './features/event/components/CreateRoomModal.tsx';
import { InviteModal, type JoinRequestItem } from './features/event/components/InviteModal.tsx';
import { MapboxCanvas } from './components/map/MapboxCanvas.tsx';
import { RoomChatPage } from './features/chat/pages/RoomChatPage.tsx';
import {
  MacroRoadmapCard,
  type MacroDirectionOption,
} from './features/chat/components/MacroRoadmapCard.tsx';
import { ConsensusHeader } from './features/plan/components/ConsensusHeader.tsx';
import { InteractiveTimeline } from './features/plan/components/InteractiveTimeline.tsx';
import { AlternativeOptionsModal } from './features/plan/components/AlternativeOptionsModal.tsx';
import { DishRecommendationCard } from './features/plan/components/DishRecommendationCard.tsx';
import { PlanHistoryViewer } from './features/plan/components/PlanHistoryViewer.tsx';
import { AdaptationToast } from './features/plan/components/AdaptationToast.tsx';
import { ChecklistPage, type ChecklistItem } from './features/checklist/pages/ChecklistPage.tsx';
import { MemoriesPage, type MemoryPostItem } from './features/memories/pages/MemoriesPage.tsx';
import { FriendsPage, type FriendItem } from './features/friends/pages/FriendsPage.tsx';
import { AdminDashboardPage } from './features/admin/pages/AdminDashboardPage.tsx';
import { Card } from './components/ui/index.ts';
import type { ChatMessageResponse } from './types/chat.ts';
import type { EventScope } from './types/event.ts';
import type { PlanStageHistoryResponse, PlanStopResponse } from './types/plan.ts';

type AppView =
  | 'landing'
  | 'login'
  | 'register'
  | 'forgot'
  | 'room'
  | 'memories'
  | 'checklist'
  | 'friends'
  | 'admin'
  | 'profile';

const INITIAL_PROPOSALS: MacroDirectionOption[] = [
  {
    key: 'A',
    title: 'Di sản Phố Cổ & Ẩm thực địa phương',
    tag: 'Vừa sức · Dễ đi bộ',
    estCost: '3.200.000đ / ng',
    vibe: 'Đi bộ quanh phố cổ, nhịp vừa sức, có sẵn phần chay không cay.',
    votesCount: 3,
    hasVoted: true,
    daysOverview: [
      {
        day: 1,
        title: 'Ngày 1 · Di sản Phố Cổ',
        themeOptions: [
          {
            id: 'd1-t1',
            themeTitle: 'Di sản Phố Cổ & Thả đèn sông Hoài',
            mainMission: 'Check-in trung tâm, đi bộ cụm di tích cổ bán kính gần và thả hoa đăng tối.',
            votesCount: 2,
            hasVoted: true,
          },
          {
            id: 'd1-t2',
            themeTitle: 'Nghỉ trưa hồi sức & Dạo chợ đêm',
            mainMission: 'Nhận phòng nghỉ ngơi buổi sáng, chiều tham quan nhẹ nhàng.',
            votesCount: 0,
          },
        ],
      },
      {
        day: 2,
        title: 'Ngày 2 · Rừng Dừa & Trà Quế',
        themeOptions: [
          {
            id: 'd2-t1',
            themeTitle: 'Rừng Dừa, Làng Rau Trà Quế & Biển An Bàng',
            mainMission: 'Đi thuyền thúng sáng, nấu ăn vườn rau (có bếp chay riêng) và hóng gió biển.',
            votesCount: 2,
            hasVoted: true,
          },
        ],
      },
    ],
  },
  {
    key: 'B',
    title: 'Biển Đảo Cù Lao Chàm & Làng Nghề',
    tag: 'Ngoài trời',
    estCost: '3.600.000đ / ng',
    vibe: 'Đi cano ra đảo buổi sáng, lặn ngắm san hô và thăm làng nghề.',
    votesCount: 1,
    daysOverview: [
      {
        day: 1,
        title: 'Ngày 1 · Đảo Cù Lao Chàm',
        themeOptions: [
          {
            id: 'b-d1',
            themeTitle: 'Cano ra đảo & Lặn san hô',
            mainMission: 'Xuất phát sớm bến Cửa Đại, lặn ngắm san hô Bãi Ông.',
            votesCount: 1,
          },
        ],
      },
    ],
  },
];

const INITIAL_STOPS: PlanStopResponse[] = [
  {
    id: 'stop_1',
    plan_id: 'plan_1',
    order: 1,
    place_name: 'Bánh Mì Phượng Hội An',
    day_number: 1,
    lat: 15.8788,
    lng: 108.3324,
    address: '2B Phan Chu Trinh, Hội An',
    note: 'Có ổ nấm đậu hũ chay và tách riêng tương ớt.',
    estimated_cost: 35000,
    stop_status: 'VOTING_OPEN',
    is_initial_stop: true,
    is_finalized_stop: false,
    up_votes: 2,
    down_votes: 0,
    candidate_options: [
      {
        candidate_id: 'cand_1',
        place_name: 'Bánh Mì Phượng (Bỏ riêng ớt)',
        category: 'FOOD',
        address: '2B Phan Chu Trinh, Hội An',
        estimated_cost: 35000,
        description: 'Vỏ bánh giòn rụm, có ổ nấm đậu hũ chay riêng cho nhóm.',
        is_indoor_backup: false,
      },
      {
        candidate_id: 'cand_2',
        place_name: 'Madam Khánh · The Banh Mi Queen',
        category: 'FOOD',
        address: '115 Trần Cao Vân, Hội An',
        estimated_cost: 30000,
        description: 'Không gian ngồi lại thoáng mát, phục vụ nhanh.',
        is_indoor_backup: false,
      },
    ],
    backup_options: [
      {
        option_index: 2,
        place_name: 'Nhà Cổ Tấn Ký (Có mái che)',
        place_ref_id: 'bk_tanky',
        category: 'ATTRACTION',
        estimated_cost: 120000,
        distance_km: 0.3,
      },
    ],
    recommended_dishes: [
      { dish_name: 'Bánh mì thập cẩm (tách ớt)', estimated_price: 35000, tags: ['Đặc sản'], dietary_match: true },
      { dish_name: 'Bánh mì nấm đậu hũ chay', estimated_price: 30000, tags: ['Chay'], dietary_match: true },
    ],
  },
  {
    id: 'stop_2',
    plan_id: 'plan_1',
    order: 2,
    place_name: 'Chùa Cầu & Phố Cổ Hội An',
    day_number: 1,
    lat: 15.8772,
    lng: 108.3261,
    address: 'Nguyễn Thị Minh Khai, Hội An',
    note: 'Đi bộ cụm di tích cổ bán kính ≤ 600m.',
    estimated_cost: 120000,
    stop_status: 'SELECTED_AFTER_VOTE',
    is_initial_stop: true,
    is_finalized_stop: true,
    up_votes: 3,
    down_votes: 0,
  },
];

const INITIAL_MESSAGES: ChatMessageResponse[] = [
  {
    id: 'm1',
    event_id: 'evt_001',
    user_id: 'usr_001',
    role: 'USER',
    message_type: 'CHAT',
    content: 'Mình vừa mở phòng Hội An 3N2Đ cuối tuần này. Cả nhà xem hướng đi ở bảng giữa hoặc mở Phụ lục Chuẩn bị để chỉnh lại nhé!',
    created_at: new Date().toISOString(),
  },
  {
    id: 'm2',
    event_id: 'evt_001',
    user_id: null,
    role: 'AI',
    message_type: 'AGENT_QA',
    content: '@TripMate đã tổng hợp 2 hướng đi hoàn chỉnh cho nhóm ở Hội An. Mọi người bấm Thích hoặc góp ý ngay trên từng phần nhé!',
    created_at: new Date().toISOString(),
  },
];

function TripMateAppContent() {
  const [view, setView] = useState<AppView>('landing');
  const [isLoggedIn, setIsLoggedIn] = useState(true);
  const [tripTitle, setTripTitle] = useState('Phố Cổ Hội An · 3 ngày 2 đêm');
  const [scope, setScope] = useState<EventScope>('VACATION');
  const [planStage, setPlanStage] = useState<'proposals' | 'detailed'>('proposals');
  const [activeDayTab, setActiveDayTab] = useState<'overview' | 'day1' | 'day2' | 'day3'>('overview');
  const [isFinalLocked, setIsFinalLocked] = useState(false);

  const [profile, setProfile] = useState<ProfileState>({
    fullName: 'Hà Đăng Huy',
    email: 'hadanghuy@example.com',
    avatar: '🧭',
    homeCity: 'Hà Nội',
    dietaryTags: ['Không ăn cay'],
    showAllPlanDetails: false,
    showAgentTrace: true,
  });

  const [messages, setMessages] = useState<ChatMessageResponse[]>(INITIAL_MESSAGES);
  const [proposals, setProposals] = useState<MacroDirectionOption[]>(INITIAL_PROPOSALS);
  const [selectedProposalKey, setSelectedProposalKey] = useState('A');
  const [stops, setStops] = useState<PlanStopResponse[]>(INITIAL_STOPS);
  const [activeStopId, setActiveStopId] = useState('stop_1');
  const [votedCandidates, setVotedCandidates] = useState<string[]>(['cand_1']);

  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [isInviteOpen, setIsInviteOpen] = useState(false);
  const [backupStop, setBackupStop] = useState<PlanStopResponse | null>(null);
  const [dishesStop, setDishesStop] = useState<PlanStopResponse | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [rainToast, setRainToast] = useState(false);

  const [joinRequests, setJoinRequests] = useState<JoinRequestItem[]>([
    { id: 'jr_1', name: 'Bảo', note: 'Xin vào nhóm để cùng bình chọn quán ăn.' },
  ]);

  const [checklist, setChecklist] = useState<ChecklistItem[]>([
    { id: 'c1', label: 'CCCD / Hộ chiếu & vé máy bay', category: 'Giấy tờ', is_checked: true },
    { id: 'c2', label: 'Áo mưa mỏng / Ô gấp gọn', category: 'Cá nhân', is_checked: false },
  ]);

  const [memories, setMemories] = useState<MemoryPostItem[]>([
    {
      id: 'mem_1',
      tripId: 'evt_001',
      tripTitle: 'Phố Cổ Hội An · 3 ngày 2 đêm',
      locationArea: 'Hội An',
      author: 'Hà Đăng Huy',
      title: 'Chiều phố cổ & đèn lồng sông Hoài',
      caption: 'Lộ trình đi bộ rất vừa sức, quán ăn có sẵn món chay cho cả nhóm.',
      rating: 5,
      likesCount: 4,
      createdAt: 'Hôm qua',
    },
  ]);

  const [friends, setFriends] = useState<FriendItem[]>([
    { id: 'f1', name: 'Minh', email: 'minh@gmail.com', homeCity: 'Hà Nội', status: 'accepted' },
    { id: 'f2', name: 'Huyền', email: 'huyen@gmail.com', homeCity: 'Đà Nẵng', status: 'accepted' },
    { id: 'f3', name: 'Bảo', email: 'bao@gmail.com', homeCity: 'TP.HCM', status: 'pending_incoming' },
  ]);

  const mockHistory: PlanStageHistoryResponse = {
    plan_id: 'plan_1',
    event_id: 'evt_001',
    version_chain: [
      { id: 'v1', event_id: 'evt_001', title: tripTitle, version_number: 1, status: 'VOTING', is_ai_generated: true, is_active: !isFinalLocked, created_at: '', stops: [] },
      ...(isFinalLocked
        ? [{ id: 'v2', event_id: 'evt_001', title: tripTitle, version_number: 2, status: 'FINALIZED' as const, is_ai_generated: true, is_active: true, change_summary: 'Chốt lịch chính thức', created_at: '', stops: [] }]
        : []),
    ],
    initial_stops: stops,
    finalized_stops: stops.filter((s) => s.is_finalized_stop),
    ongoing_stops: stops.filter((s) => s.stop_status === 'ADAPTED_ON_TRIP'),
    rejected_or_skipped_stops: stops.filter((s) => s.stop_status === 'SKIPPED_ON_TRIP'),
  };

  const handleSendMessage = (content: string, type: 'CHAT' | 'PREP_FORM' | 'AGENT_QA' = 'CHAT') => {
    setMessages((prev) => [
      ...prev,
      {
        id: `m_${Date.now()}`,
        event_id: 'evt_001',
        user_id: 'usr_001',
        role: 'USER',
        message_type: type,
        content,
        created_at: new Date().toISOString(),
      },
    ]);
    if (type === 'PREP_FORM' || type === 'AGENT_QA') {
      setTimeout(() => {
        setMessages((prev) => [
          ...prev,
          {
            id: `ai_${Date.now()}`,
            event_id: 'evt_001',
            user_id: null,
            role: 'AI',
            message_type: 'AGENT_QA',
            content: '@TripMate đã ghi nhận thông tin mới và cập nhật lên bảng giữa cho cả nhóm!',
            created_at: new Date().toISOString(),
          },
        ]);
      }, 220);
    }
  };

  return (
    <div className="min-h-screen bg-[#faf7f2] text-[#182230] flex flex-col">
      {view !== 'landing' && (
        <header className="h-[60px] px-4 sm:px-6 border-b border-[#e6dfd3] bg-[#ffffff] flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setView('landing')}
              className="text-[15px] font-semibold text-[#12305c] shrink-0"
            >
              TripMate AI
            </button>
            <nav className="hidden md:flex items-center gap-1.5 text-[13px]">
              {(
                [
                  { id: 'room', label: 'Phòng nhóm' },
                  { id: 'memories', label: 'Nhật ký' },
                  { id: 'checklist', label: 'Checklist' },
                  { id: 'friends', label: 'Bạn bè' },
                  { id: 'admin', label: 'Quản trị' },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setView(tab.id)}
                  className={`px-3 py-1.5 rounded-[8px] font-medium transition-colors ${
                    view === tab.id ? 'bg-[#f4efe6] text-[#12305c]' : 'text-[#52606d] hover:text-[#182230]'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </nav>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <LanguageToggle className="hidden sm:inline-flex" />
            <button
              type="button"
              onClick={() => setIsCreateOpen(true)}
              className="h-9 px-3 rounded-[8px] border border-[#dfd7c9] bg-[#ffffff] text-[12.5px] font-medium hover:bg-[#f4efe6]"
            >
              + Tạo phòng
            </button>
            <button
              type="button"
              onClick={() => setIsInviteOpen(true)}
              className="h-9 px-3 rounded-[8px] border border-[#dfd7c9] bg-[#ffffff] text-[12.5px] font-medium hover:bg-[#f4efe6]"
            >
              Quản lý ({joinRequests.length})
            </button>
            {isLoggedIn ? (
              <button
                type="button"
                onClick={() => setView('profile')}
                title="Hồ sơ cá nhân & Avatar"
                className="w-9 h-9 rounded-full bg-[#12305c] text-[#ffffff] text-[13px] font-semibold flex items-center justify-center overflow-hidden"
              >
                {profile.avatar || profile.fullName.slice(0, 2).toUpperCase()}
              </button>
            ) : (
              <button
                type="button"
                onClick={() => setView('login')}
                className="h-9 px-3 rounded-[8px] bg-[#12305c] text-[#ffffff] text-[12.5px] font-medium"
              >
                Đăng nhập
              </button>
            )}
          </div>
        </header>
      )}

      {view === 'landing' && (
        <LandingPage
          onEnterDemo={(nextScope) => {
            setScope(nextScope);
            setView('room');
          }}
          onOpenAuth={(mode) => setView(mode)}
        />
      )}

      {view === 'login' && (
        <LoginPage
          onSuccess={(u) => {
            setIsLoggedIn(true);
            setProfile((p) => ({ ...p, fullName: u.name, email: u.email }));
            setView('room');
          }}
          onGoRegister={() => setView('register')}
          onGoForgot={() => setView('forgot')}
        />
      )}

      {view === 'register' && (
        <RegisterPage
          onSuccess={(u) => {
            setIsLoggedIn(true);
            setProfile((p) => ({ ...p, fullName: u.name, email: u.email }));
            setView('room');
          }}
          onGoLogin={() => setView('login')}
        />
      )}

      {view === 'forgot' && <ForgotPasswordPage onGoLogin={() => setView('login')} />}

      {view === 'profile' && <ProfilePage profile={profile} onSave={setProfile} />}

      {view === 'room' && (
        <RoomDashboardPage
          chatPane={
            <RoomChatPage
              messages={messages}
              onSendMessage={handleSendMessage}
              onSubmitPrepForm={(prep) => {
                setTripTitle(`${prep.destination} · ${prep.duration}`);
                setPlanStage('proposals');
              }}
            />
          }
          timelinePane={
            <Card tone="pure" className="h-full flex flex-col overflow-hidden">
              <ConsensusHeader
                title={planStage === 'proposals' ? 'Chủ đề & Hướng đi' : 'Lịch trình nhóm'}
                isHost
                isFinalLocked={isFinalLocked}
                planVersionLabel={isFinalLocked ? 'v2 FINALIZED' : 'v1 VOTING'}
                onFinalLock={() => {
                  setIsFinalLocked(true);
                  setRainToast(true);
                }}
                onExportPdf={() => window.print()}
                onExportIcs={() => {}}
                onOpenHistory={() => setHistoryOpen(true)}
              />
              {planStage === 'proposals' ? (
                <div className="flex-1 min-h-0 overflow-y-auto tm-scroll">
                  <MacroRoadmapCard
                    proposals={proposals}
                    selectedKey={selectedProposalKey}
                    isHost
                    showAllDetails={profile.showAllPlanDetails}
                    onToggleShowAllDetails={() =>
                      setProfile((p) => ({ ...p, showAllPlanDetails: !p.showAllPlanDetails }))
                    }
                    onSelectProposal={setSelectedProposalKey}
                    onVoteProposal={(key) =>
                      setProposals((prev) =>
                        prev.map((p) =>
                          p.key === key
                            ? { ...p, hasVoted: !p.hasVoted, votesCount: p.hasVoted ? Math.max(0, p.votesCount - 1) : p.votesCount + 1 }
                            : p
                        )
                      )
                    }
                    onSuggestMacroOption={(fb) => {
                      const nextKey = `C${proposals.length + 1}`;
                      setProposals((prev) => [
                        ...prev,
                        {
                          key: nextKey,
                          title: fb,
                          tag: '@TripMate bổ sung',
                          estCost: '~3.1tr / ng',
                          vibe: `@TripMate đã xem xét góp ý ("${fb}") và bổ sung hướng đi mới.`,
                          votesCount: 1,
                          hasVoted: true,
                          daysOverview: prev[0]?.daysOverview ?? [],
                        },
                      ]);
                      setSelectedProposalKey(nextKey);
                    }}
                    onConfirmMacroPlan={() => {
                      setPlanStage('detailed');
                      setActiveDayTab('overview');
                    }}
                  />
                </div>
              ) : (
                <InteractiveTimeline
                  tripTitle={tripTitle}
                  scope={scope}
                  activeDayTab={activeDayTab}
                  onChangeDayTab={setActiveDayTab}
                  stops={stops}
                  flightInfo={{
                    route: 'Vé máy bay: Hà Nội (HAN) → Đà Nẵng (DAD)',
                    estPrice: '~2.1tr/ng',
                    details: 'Đi 12/12 (VN163 · 06:30) · Về 14/12 (VN174 · 16:15)',
                  }}
                  hotelInfo={{
                    name: 'Lưu trú: Little Riverside Hoi An (Cách phố cổ 350m)',
                    perPersonEst: '~950k/ng',
                    details: 'Cẩm Châu · Nhận 14:00 – Trả 12:00 · Ăn sáng, hồ bơi',
                  }}
                  currentUser={profile.fullName}
                  isHost
                  showAllDetails={profile.showAllPlanDetails}
                  onToggleShowAllDetails={() =>
                    setProfile((p) => ({ ...p, showAllPlanDetails: !p.showAllPlanDetails }))
                  }
                  votedCandidateIds={votedCandidates}
                  onVoteCandidate={(_stopId, candId) =>
                    setVotedCandidates((prev) =>
                      prev.includes(candId) ? prev.filter((id) => id !== candId) : [...prev, candId]
                    )
                  }
                  onConfirmStop={(stopId) =>
                    setStops((prev) =>
                      prev.map((s) =>
                        s.id === stopId
                          ? { ...s, is_finalized_stop: true, stop_status: 'SELECTED_AFTER_VOTE' }
                          : s
                      )
                    )
                  }
                  onOpenBackupModal={setBackupStop}
                  onOpenDishesModal={setDishesStop}
                />
              )}
            </Card>
          }
          mapPane={
            <MapboxCanvas
              stops={stops}
              activeStopId={activeStopId}
              onSelectStop={setActiveStopId}
              weatherAlert={rainToast ? 'Mưa 15:30' : null}
            />
          }
        />
      )}

      {view === 'checklist' && (
        <ChecklistPage
          tripTitle={tripTitle}
          items={checklist}
          onToggleItem={(id) =>
            setChecklist((prev) =>
              prev.map((i) => (i.id === id ? { ...i, is_checked: !i.is_checked } : i))
            )
          }
          onAddItem={(label, category) =>
            setChecklist((prev) => [...prev, { id: `c_${Date.now()}`, label, category, is_checked: false }])
          }
          onDeleteItem={(id) => setChecklist((prev) => prev.filter((i) => i.id !== id))}
        />
      )}

      {view === 'memories' && (
        <MemoriesPage
          posts={memories}
          onToggleLike={(postId) =>
            setMemories((prev) =>
              prev.map((p) =>
                p.id === postId
                  ? { ...p, hasLiked: !p.hasLiked, likesCount: p.hasLiked ? p.likesCount - 1 : p.likesCount + 1 }
                  : p
              )
            )
          }
          onAddComment={(_postId, _text) => {}}
        />
      )}

      {view === 'friends' && (
        <FriendsPage
          friends={friends}
          onAccept={(id) =>
            setFriends((prev) => prev.map((f) => (f.id === id ? { ...f, status: 'accepted' } : f)))
          }
          onRemove={(id) => setFriends((prev) => prev.filter((f) => f.id !== id))}
          onAddFriend={(name, email) =>
            setFriends((prev) => [
              ...prev,
              { id: `f_${Date.now()}`, name, email, homeCity: 'Hà Nội', status: 'pending_outgoing' },
            ])
          }
          onInviteToRoom={() => setIsInviteOpen(true)}
        />
      )}

      {view === 'admin' && (
        <AdminDashboardPage
          metrics={{
            activeRooms: 12,
            totalTokensUsed: 148200,
            cacheHitRatePct: 84,
            avgLatencyMs: 215,
            roomLogs: [
              { roomId: 'evt_001', title: tripTitle, tokens: 12450, ttftMs: 180, cacheHit: true },
            ],
          }}
        />
      )}

      <CreateRoomModal
        open={isCreateOpen}
        onClose={() => setIsCreateOpen(false)}
        onCreate={(payload) => {
          setTripTitle(payload.title);
          setScope(payload.scope);
          setPlanStage('proposals');
          setView('room');
        }}
      />

      <InviteModal
        open={isInviteOpen}
        roomTitle={tripTitle}
        inviteCode="HOIAN-2026"
        isHost
        members={[
          { id: 'u1', name: profile.fullName, role: 'HOST' },
          { id: 'u2', name: 'Minh', role: 'MEMBER' },
          { id: 'u3', name: 'Huyền', role: 'MEMBER' },
        ]}
        joinRequests={joinRequests}
        onApproveRequest={(id) => setJoinRequests((prev) => prev.filter((r) => r.id !== id))}
        onRejectRequest={(id) => setJoinRequests((prev) => prev.filter((r) => r.id !== id))}
        onClose={() => setIsInviteOpen(false)}
      />

      {backupStop && (
        <AlternativeOptionsModal
          open={Boolean(backupStop)}
          stopName={backupStop.place_name}
          options={backupStop.backup_options ?? []}
          isLocked={isFinalLocked}
          onSelectReplacement={(opt) => {
            setStops((prev) =>
              prev.map((s) =>
                s.id === backupStop.id
                  ? { ...s, place_name: opt.place_name, stop_status: 'ADAPTED_ON_TRIP' }
                  : s
              )
            );
            setBackupStop(null);
          }}
          onFetchMore={() => {}}
          onClose={() => setBackupStop(null)}
        />
      )}

      {dishesStop && (
        <DishRecommendationCard
          open={Boolean(dishesStop)}
          stopName={dishesStop.place_name}
          address={dishesStop.address}
          dishes={dishesStop.recommended_dishes ?? []}
          onClose={() => setDishesStop(null)}
        />
      )}

      <PlanHistoryViewer
        open={historyOpen}
        history={mockHistory}
        onClose={() => setHistoryOpen(false)}
      />

      <AdaptationToast
        visible={rainToast}
        message="🌧️ Dự báo mưa lúc 15:30 tại Hội An: gợi ý đổi sang điểm có mái che."
        onAction={() => {
          setBackupStop(stops[0]);
          setRainToast(false);
        }}
        onDismiss={() => setRainToast(false)}
      />
    </div>
  );
}

export default function App() {
  return (
    <I18nProvider>
      <TripMateAppContent />
    </I18nProvider>
  );
}
