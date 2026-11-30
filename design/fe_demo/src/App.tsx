import React, { useState, useEffect } from 'react';
import { Navbar } from './components/Navbar';
import { LandingPage } from './components/LandingPage';
import { Footer } from './components/Footer';
import { ChatPanel } from './components/ChatPanel';
import { TimelinePanel } from './components/TimelinePanel';
import { MapPanel } from './components/MapPanel';
import { ChecklistView } from './components/ChecklistView';
import { AdminView } from './components/AdminView';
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
  DEMO_SCENARIO_STEPS,
  CURATED_DESTINATIONS,
  getDestinationSamplePreset,
} from './data/mockData';
import {
  Stop,
  ChatMessage,
  ProposalOption,
  BackupOption,
  PlanVersionSnapshot,
  PlanningLaunchPayload,
  TripScope,
  FlightSelection,
  Destination,
} from './types';

export function App() {
  const [currentTab, setCurrentTab] = useState<'landing' | 'room' | 'checklist' | 'admin'>('landing');
  const [mobileRoomPane, setMobileRoomPane] = useState<'chat' | 'timeline' | 'map'>('timeline');
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [userEmail, setUserEmail] = useState('an.nguyen@gmail.com');
  const [activeRole, setActiveRole] = useState<'host' | 'member'>('host');
  const [activeScope, setActiveScope] = useState<TripScope>('VACATION');
  const [tripTitle, setTripTitle] = useState('Phố Cổ Hội An · 3 ngày 2 đêm');

  // Modals
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [selectedFoodStop, setSelectedFoodStop] = useState<Stop | null>(null);
  const [isHistoryModalOpen, setIsHistoryModalOpen] = useState(false);
  const [isInviteModalOpen, setIsInviteModalOpen] = useState(false);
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

  const [planVersionLabel, setPlanVersionLabel] = useState<string>('v1 VOTING');
  const [isFinalLocked, setIsFinalLocked] = useState<boolean>(false);
  const [weatherAlert, setWeatherAlert] = useState<string | null>(null);
  const [versionHistory, setVersionHistory] = useState<PlanVersionSnapshot[]>(INITIAL_VERSION_HISTORY);

  // Chat & Scenario state
  const [messages, setMessages] = useState<ChatMessage[]>(INITIAL_CHAT_MESSAGES);
  const [inputMsg, setInputMsg] = useState('');
  const [isConciergeTyping, setIsConciergeTyping] = useState(false);
  const [scriptStepIndex, setScriptStepIndex] = useState<number>(1);
  const [isAutoPlaying, setIsAutoPlaying] = useState(false);

  // Flight & "Not sure where to go" state
  const [flightInfo, setFlightInfo] = useState<FlightSelection>({
    fromCity: 'Hà Nội (HAN)',
    toAirport: 'Đà Nẵng (DAD)',
    departDate: '2026-12-12',
    returnDate: '2026-12-14',
    departFlight: 'VN163 · 06:30 - 07:50',
    returnFlight: 'VN174 · 16:15 - 17:40',
    estPrice: '1.850.000đ khứ hồi / ng',
  });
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
                ? `${memberName} đã chốt ý kiến ban đầu (${readyCount}/${Object.keys(next).length} Ready). Bấm nút tìm trên bảng hoặc nhắn "@TripMate bắt đầu tìm lịch" để mình khởi chạy!`
                : `${memberName} đã chốt ý kiến ban đầu (${readyCount}/${Object.keys(next).length} Ready).`,
          },
        ]);
      }
      return next;
    });
  };

  const currentUser = activeRole === 'host' ? 'An' : 'Minh';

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
    setPlanVersionLabel('v1 VOTING');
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
    setCurrentTab('room');
    setMobileRoomPane('chat');
    window.scrollTo(0, 0);
  };

  const handleTestMissingFilter = () => {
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
    setProposals((prev) =>
      prev.map((p) => {
        if (p.key !== key) return p;
        const votes = p.votes || [];
        const exists = votes.includes(currentUser);
        const nextVotes = exists ? votes.filter((v) => v !== currentUser) : [...votes, currentUser];
        return { ...p, votes: nextVotes };
      })
    );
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
    setPlanVersionLabel('v2 FINALIZED');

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
          stageLabel: 'Final Lock · Khóa lịch trình trước chuyến đi',
          status: 'FINALIZED',
          createdAt: 'Trước giờ đi · Host An xác nhận',
          note: 'Đóng băng Plan v1 thành bản v2 cố định (12 điểm dừng trong 3 ngày), mở khóa xuất PDF và .ics.',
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
        name: 'TripMate Final Lock',
        time: '12:00',
        isSystemEvent: true,
        text: 'Đã chốt Lịch Trình Cuối (Plan v2 FINALIZED). Dữ liệu được đóng băng bất biến và mở khóa xuất PDF / tệp lịch .ics.',
      },
    ]);
  };

  const triggerRainAdaptation = () => {
    setWeatherAlert('24°C · Mưa dông 15:30');
    setActiveDayTab('day1');
    setPlanStage('finalized');
    setIsFinalLocked(true);
    setPlanVersionLabel('v3 ONGOING');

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
            name: 'Nhà Cổ Tấn Ký & Thưởng Trà Trong Nhà (Indoor)',
            time: '14:45 - 16:45',
            category: 'indoor',
            categoryTag: 'THAY THẾ TRONG NHÀ · v3',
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
            adaptationReason: 'Mưa dông lúc 15:30 trùng khung giờ sân thượng ngoài trời → Giữ nguyên v2 và tạo v3 chèn Nhà Cổ Tấn Ký (cách 300m).',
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
          stageLabel: 'On-Trip Rain Adaptation · Đổi điểm 15:30',
          status: 'ONGOING',
          createdAt: '15:25 · Trong chuyến đi',
          note: 'Nhân bản từ Plan v2: không xóa lịch sử cũ, đánh dấu chặng sân thượng là Bỏ qua (SKIPPED) và thêm Nhà Cổ Tấn Ký (ADAPTED).',
          day1Summary: [
            { name: 'Ga Đà Nẵng → Hội An', time: '08:00 - 09:15', status: 'FINALIZED_LOCKED' },
            { name: 'Bánh Mì Phượng (Không cay)', time: '09:30 - 10:30', status: 'FINALIZED_LOCKED' },
            { name: 'Hội Quán Quảng Đông', time: '10:45 - 12:00', status: 'FINALIZED_LOCKED' },
            { name: 'Bếp Cuốn Hội An (Mặn & Chay)', time: '12:15 - 14:15', status: 'FINALIZED_LOCKED' },
            { name: 'Faifo Coffee Sân Thượng (Ngoài trời)', time: '14:45 - 16:45', status: 'SKIPPED_ON_TRIP' },
            { name: 'Nhà Cổ Tấn Ký & Trà Đạo (Indoor · v3)', time: '14:45 - 16:45', status: 'ADAPTED_ON_TRIP' },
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

  // Strict 9-step chronological scenario matching docs/ (Natural CHAT + @TripMate AGENT_QA / AGENT_TRIGGER)
  const executeScenarioStep = (stepNum: number) => {
    if (stepNum > DEMO_SCENARIO_STEPS.length) return;

    if (stepNum === 1) {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Minh',
          time: '09:01',
          text: 'Cuối tuần tới nhóm mình chốt Hội An 3N2Đ đi nha. Nhắc trước là t ăn chay trường với không ăn được cay, mọi người đừng xếp mấy quán cách xa nhau quá nha.',
        },
        {
          id: Date.now() + 1,
          sender: 'user',
          name: 'An (Trưởng nhóm)',
          time: '09:02',
          text: '@TripMate Nhóm tớ 3 người đi Hội An 3 ngày 2 đêm, ăn chơi tầm 4.5tr/người, có bạn Minh ăn chay không cay. Gợi ý giúp 3 hướng đi để tụi tớ bàn nhé.',
        },
      ]);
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
            text: 'Mình đã tổng hợp nhu cầu của cả nhóm và lên sẵn 3 hướng đi phù hợp quanh Hội An. Mọi người xem giới thiệu rồi chọn hướng ưng ý nhất nhé:',
            filterValidation: {
              location: 'Phố Cổ Hội An',
              duration: '3 Ngày 2 Đêm',
              budget: '4.5tr / ng',
              constraints: ['Chay không cay · Dễ đi bộ'],
            },
            options: Object.values(PROPOSALS),
          },
        ]);
      }, 650);
    } else if (stepNum === 2) {
      setProposals((prev) =>
        prev.map((p) => (p.key === 'A' ? { ...p, votes: ['An', 'Minh', 'Huyền'] } : p))
      );
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'friend',
          name: 'Huyền',
          time: '09:04',
          text: 'T thấy hướng Di sản Phố Cổ & Ẩm thực hợp lý nhất đó, đi bộ quanh phố cổ đỡ mất sức hơn chạy đi đảo xa.',
        },
        {
          id: Date.now() + 1,
          sender: 'friend',
          name: 'Minh',
          time: '09:04',
          text: 'T cũng nghiêng về hướng này, vừa giữ đúng nhịp vừa tách sẵn phần chay dễ ngồi chung bàn. Ok chốt hướng này đi An!',
        },
      ]);
      setTimeout(() => {
        setPlanStage('detailed');
        setActiveDayTab('overview');
        setDay1Stops(INITIAL_REVEALED_STOPS);
        setPlanVersionLabel('Đang bàn');
        setMessages((prev) => [
          ...prev,
          {
            id: Date.now() + 2,
            sender: 'concierge',
            name: '@TripMate',
            time: '09:05',
            isSystemEvent: true,
            text: 'Cả nhóm đã thống nhất hướng Phố Cổ (3/3 đồng ý) · Mở chi tiết Ngày 1, Ngày 2, Ngày 3 để chọn từng quán.',
          },
        ]);
      }, 600);
    } else if (stepNum === 3) {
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
          text: 'Sáng đầu t thấy ghé Bánh Mì Phượng ổn áp hơn Madam Khánh, vỏ giòn với tiện đường đi bộ sang Hội Quán luôn.',
        },
        {
          id: Date.now() + 1,
          sender: 'friend',
          name: 'Minh',
          time: '09:11',
          text: 'Ok luôn, miễn quán chịu bỏ riêng ớt với làm được ổ nấm đậu hũ chay cho t là được 👍',
        },
      ]);
    } else if (stepNum === 4) {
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
          text: 'Từ Hội Quán sang Bếp Cuốn chỉ khoảng 800m đi bộ (~10 phút). Quán có sẵn Combo Đậu Hũ Nấm Chay Không Cay cho Minh dùng chung bàn với Mẹt cuốn thịt nướng của An và Huyền.',
        },
        {
          id: Date.now() + 3,
          sender: 'friend',
          name: 'Minh',
          time: '09:17',
          text: 'Ngồi chung bàn được là quá chuẩn luôn rồi, t thấy quán này ok nhất 👍',
        },
      ]);
    } else if (stepNum === 5) {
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
          text: 'Chiều 14:45 hay chạy thẳng ra biển An Bàng hóng gió đi mọi người? T thấy ra biển chụp ảnh chill hơn.',
        },
        {
          id: Date.now() + 1,
          sender: 'user',
          name: 'An',
          time: '09:22',
          text: 'Biển An Bàng cách Phố Cổ tới 3.8km lận, tối mình còn quay về thả hoa đăng sông Hoài nữa. T thấy chiều N1 ngồi Faifo Coffee ngay Trần Phú (cách 500m) rồi dời An Bàng sang chiều Ngày 2 đỡ mất công di chuyển.',
        },
        {
          id: Date.now() + 2,
          sender: 'friend',
          name: 'Huyền',
          time: '09:22',
          text: 'À ờ ha, nghe hợp lý đấy! Vậy chiều nay ngồi Faifo nha.',
        },
      ]);
    } else if (stepNum === 6) {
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
          text: 'Tối đi thuyền hoa đăng sông Hoài nhẹ nhàng, Ngày 2 đi Rừng Dừa - Trà Quế - biển An Bàng, sáng Ngày 3 ghé Làng Gốm Thanh Hà rồi trưa ra sân bay là vừa sức lắm. T đồng ý hết các chặng còn lại nha.',
        },
        {
          id: Date.now() + 1,
          sender: 'concierge',
          name: 'TripMate Assistant',
          time: '09:28',
          isSystemEvent: true,
          text: 'Đã xác nhận đủ 12 chặng Ngày 1, Ngày 2 (Rừng Dừa, Trà Quế, An Bàng) và Ngày 3 (Làng Gốm Thanh Hà)!',
        },
      ]);
    } else if (stepNum === 7) {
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
        },
      ]);
    } else if (stepNum === 8) {
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now(),
          sender: 'user',
          name: 'An (Trưởng phòng)',
          time: '11:58',
          text: 'Mọi người xem kỹ lại hết 3 ngày nhé, không còn ai đổi ý nữa thì tớ bấm đóng băng bản v2 trước giờ khởi hành luôn nha!',
        },
      ]);
      setActiveRole('host');
      handleFinalLock();
    } else if (stepNum === 9) {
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
          text: '@TripMate Trời sắp mưa dông 15:30 đúng khung Faifo ngoài trời rồi, đổi giúp tụi tớ sang điểm có mái che gần nhất mà vẫn giữ nguyên lịch sử v2 nhé!',
        },
      ]);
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
            text: 'Đã nhân bản Plan v2 → Plan v3 (ONGOING). Chặng "Faifo Coffee Sân Thượng" được đánh dấu Bỏ qua (vẫn lưu lịch sử v2) và chèn "Nhà Cổ Tấn Ký & Thưởng Trà Trong Nhà" cách 300m.',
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
                text: `Đang ở Bước Chuẩn bị (${readyCount}/${totalReady} Ready${effectiveDest ? ` · Điểm đến: ${effectiveDest}` : ' · Chưa chốt điểm đến'}). Hãy bấm "Chốt ý kiến ban đầu (Ready)" ở bảng giữa hoặc nhắn "@TripMate chốt luôn và bắt đầu tìm" để mình chạy bước tạo hướng đi / gợi ý nơi đến nhé!`,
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

      setIsConciergeTyping(true);
      setTimeout(() => {
        setIsConciergeTyping(false);
        const reply =
          lower.includes('vé') || lower.includes('bay') || lower.includes('chuyến bay')
            ? `Các chuyến bay khứ hồi phù hợp (${flightInfo.fromCity} → ${flightInfo.toAirport}, ${flightInfo.departDate} – ${flightInfo.returnDate}): VN163 (06:30–07:50, 1.850.000đ), VJ507 (08:15–09:35, 1.490.000đ), QH103 (10:00–11:20, 1.680.000đ).`
            : lower.includes('ngày') || lower.includes('lịch rảnh') || lower.includes('sắp xếp')
            ? 'Dựa theo thời gian rảnh của cả nhóm, khung ngày giờ tối ưu nhất là Thứ Sáu 12/12 (bay sáng 07:30) – Chủ Nhật 14/12 (về 18:00), vừa đủ 3 ngày 2 đêm và tránh kẹt giờ cao điểm.'
            : lower.includes('lưu ý') || lower.includes('chay') || lower.includes('ớt') || lower.includes('cay') || lower.includes('dị ứng')
            ? 'Đã ghi nhận lưu ý ăn uống & sức khỏe của nhóm vào hồ sơ chuyến đi! Khi gợi ý quán ăn, @TripMate sẽ ưu tiên địa điểm phục vụ được cho mọi thành viên (ví dụ tách riêng gia vị cay hoặc có thực đơn riêng).'
            : lower.includes('2.5km') || lower.includes('bán kính') || lower.includes('đi bộ') || lower.includes('xa') || lower.includes('khoảng cách')
            ? 'Toàn bộ các điểm ăn sáng, tham quan, ăn trưa và thưởng trà trong trung tâm Phố Cổ đều nằm trong bán kính ≤ 0.8km (di chuyển 5–10 phút, tối ưu quãng đường).'
            : lower.includes('ngân sách') || lower.includes('giá') || lower.includes('budget') || lower.includes('tiền')
            ? 'Chi phí ăn uống & vé tham quan dự kiến ~3.200.000đ/người (tách riêng khỏi vé máy bay và phòng nghỉ).'
            : lower.includes('giờ') || lower.includes('dự phòng') || lower.includes('nắng')
            ? 'Mỗi chặng ngoài trời buổi chiều đều gắn sẵn rổ 3 điểm thay thế có mái che (Nhà Cổ Tấn Ký, Xưởng Gốm Trà Lụa, Bảo tàng Trần Phú) cách chỉ 300–350m.'
            : 'Đã ghi nhận yêu cầu của nhóm! Bạn có thể hỏi @TripMate về tìm vé máy bay, tính ngày giờ phù hợp, ghi chú ăn uống hoặc khoảng cách giữa các điểm.';

        setMessages((prev) => [
          ...prev,
          {
            id: Date.now() + 1,
            sender: 'concierge',
            name: '@TripMate',
            time: 'Vừa xong',
            text: reply,
          },
        ]);
      }, 500);
    }
  };

  const nextStepObj = DEMO_SCENARIO_STEPS.find((s) => s.stepIndex === scriptStepIndex) || null;

  return (
    <>
      <Navbar
        currentTab={currentTab}
        setCurrentTab={setCurrentTab}
        isLoggedIn={isLoggedIn}
        userEmail={userEmail}
        onOpenAuth={() => setIsAuthModalOpen(true)}
        onLogout={() => setIsLoggedIn(false)}
        onEnterDemo={() => {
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
        onToggleRole={() => setActiveRole((r) => (r === 'host' ? 'member' : 'host'))}
        activeScope={activeScope}
        planVersionLabel={planVersionLabel}
        onOpenHistory={() => setIsHistoryModalOpen(true)}
        onOpenInvite={() => setIsInviteModalOpen(true)}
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

      {currentTab === 'room' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] lg:h-[calc(100dvh-60px)] lg:overflow-hidden flex flex-col">
          {/* Mobile Pane Switcher (< 1024px) */}
          <div className="lg:hidden px-3 pt-2.5 pb-2 flex items-center gap-1.5 bg-pureWhite border-b border-ash shrink-0">
            {[
              { id: 'chat', label: 'Thảo luận (@TripMate)' },
              { id: 'timeline', label: 'Lịch trình & Vote' },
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

          <div className="w-full p-3 lg:p-4 flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 gap-3.5 lg:overflow-hidden">
            <ChatPanel
              messages={messages}
              inputMsg={inputMsg}
              setInputMsg={setInputMsg}
              isConciergeTyping={isConciergeTyping}
              onSendChat={handleSendChat}
              onSendPrompt={handleSendPrompt}
              onApplyOption={handleConfirmProposal}
              currentStepIndex={scriptStepIndex}
              nextStep={nextStepObj}
              onExecuteNextStep={() => executeScenarioStep(scriptStepIndex)}
              onResetDemo={() => resetToDemoRoom()}
              isAutoPlaying={isAutoPlaying}
              onToggleAutoPlay={() => setIsAutoPlaying((prev) => !prev)}
              activeRole={activeRole}
              onTestMissingFilter={handleTestMissingFilter}
              onTriggerRainAdaptation={triggerRainAdaptation}
              className={`${mobileRoomPane === 'chat' ? 'flex h-[calc(100dvh-124px)] min-h-[420px]' : 'hidden'} lg:flex lg:h-full min-h-0`}
            />

            <TimelinePanel
              planStage={planStage}
              proposals={proposals}
              selectedProposalKey={selectedProposalKey}
              onSelectProposal={setSelectedProposalKey}
              onVoteProposal={handleVoteProposal}
              onConfirmProposal={handleConfirmProposal}
              onCreateMacroProposals={handleCreateMacroProposals}
              onAddCustomCandidate={handleAddCustomCandidate}
              onReactCandidate={handleReactCandidate}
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
              currentUser={currentUser}
              activeScope={activeScope}
              planVersionLabel={planVersionLabel}
              isFinalLocked={isFinalLocked}
              tripTitle={tripTitle}
              className={`${mobileRoomPane === 'timeline' ? 'flex min-h-[540px]' : 'hidden'} lg:flex lg:h-full min-h-0`}
            />

            <MapPanel
              stops={currentStops}
              activeStopId={activeStopId}
              setActiveStopId={setActiveStopId}
              weatherAlert={weatherAlert}
              tripTitle={tripTitle}
              className={`${mobileRoomPane === 'map' ? 'flex h-[calc(100dvh-124px)] min-h-[400px]' : 'hidden'} lg:flex lg:h-full min-h-0`}
            />
          </div>
        </div>
      )}

      {currentTab === 'checklist' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <ChecklistView tripTitle={tripTitle} onGoToRoom={() => setCurrentTab('room')} />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {currentTab === 'admin' && (
        <div className="tm-workspace-shell bg-canvas text-ink min-h-[calc(100dvh-60px)] flex flex-col justify-between">
          <AdminView
            planStage={planStage}
            planVersionLabel={planVersionLabel}
            isRainAdapted={planVersionLabel.includes('v3')}
            tripTitle={tripTitle}
          />
          <Footer variant="compact" onEnterDemo={() => setCurrentTab('room')} />
        </div>
      )}

      {isAuthModalOpen && (
        <AuthModal
          onClose={() => setIsAuthModalOpen(false)}
          onSuccess={() => {
            setIsLoggedIn(true);
            setUserEmail('an.nguyen@gmail.com');
            setIsAuthModalOpen(false);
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
