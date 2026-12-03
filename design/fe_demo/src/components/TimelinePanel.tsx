import React, { useState } from 'react';
import {
  Utensils,
  Navigation,
  AlertCircle,
  CheckCircle2,
  Compass,
  ArrowRight,
  Layers,
  Clock,
  ShieldCheck,
  Check,
  Lock,
  Download,
  Printer,
  RefreshCw,
  CloudRain,
  Plus,
  ThumbsUp,
  ThumbsDown,
  Plane,
  Building2,
  ExternalLink,
  MapPin,
  Eye,
  EyeOff
} from 'lucide-react';
import { Stop, ProposalOption, TripScope, FlightSelection, HotelSelection, Destination, MemberRole } from '../types';
import { PaneHeaderContext, PaneHeaderControls, PaneHeaderTitleGroup } from './WorkspaceDock';

function getGoogleMapsUrl(name: string, address?: string): string {
  const query = [name, address].filter(Boolean).join(', ');
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`;
}

interface TimelinePanelProps {
  planStage: 'empty' | 'proposals' | 'detailed' | 'finalized';
  proposals: ProposalOption[];
  selectedProposalKey: string;
  onSelectProposal: (key: string) => void;
  onVoteProposal: (key: string) => void;
  onDislikeProposal?: (key: string) => void;
  onReactDayTheme?: (
    proposalKey: string,
    dayNum: number,
    themeId: string,
    reaction: 'like' | 'dislike'
  ) => void;
  onConfirmProposal: (opt: ProposalOption) => void;
  onCreateMacroProposals?: (input: {
    destination: string;
    duration: string;
    availableWindow: string;
    budget: string;
    theme: string;
  }) => void;
  onAddCustomCandidate?: (
    stopId: string,
    candidate: { name: string; desc: string; cost: string }
  ) => void;
  onReactCandidate?: (stopId: string, candidateId: string, reaction: 'like' | 'dislike') => void;
  onSuggestMacroOption?: (feedback: string) => void;
  onSuggestDayTheme?: (proposalKey: string, dayNum: number, feedback: string) => void;
  showAllPlanDetails?: boolean;
  onToggleShowAllDetails?: () => void;
  prepState?: {
    dest: string;
    days: string;
    availableWindow: string;
    budget: string;
    theme: string;
  };
  onUpdatePrepState?: React.Dispatch<
    React.SetStateAction<{
      dest: string;
      days: string;
      availableWindow: string;
      budget: string;
      theme: string;
    }>
  >;
  readyMembers?: Record<string, boolean>;
  onToggleReadyMember?: (memberName: string) => void;
  flightInfo?: FlightSelection;
  onUpdateFlightInfo?: (next: FlightSelection) => void;
  hotelInfo?: HotelSelection;
  onUpdateHotelInfo?: (next: HotelSelection) => void;
  suggestedDestinations?: Destination[];
  onSuggestDestinations?: (prefs: {
    vibe: string;
    duration: string;
    availableWindow: string;
    budget: string;
  }) => void;
  onSelectSuggestedDestination?: (dest: Destination) => void;
  stops: Stop[];
  activeStopId: string;
  setActiveStopId: (id: string) => void;
  onVote: (stopId: string, type: 'up' | 'down' | 'heart') => void;
  onVoteCandidate?: (stopId: string, candidateId: string) => void;
  onConfirmStop?: (stopId: string) => void;
  onOpenFoodModal: (stop: Stop) => void;
  onOpenBackupModal: (stop: Stop) => void;
  onOpenHistory: () => void;
  onFinalLock?: () => void;
  onExportIcs?: () => void;
  onExportPdf?: () => void;
  activeDayTab: 'overview' | 'day1' | 'day2' | 'day3';
  setActiveDayTab: (tab: 'overview' | 'day1' | 'day2' | 'day3') => void;
  day1Count: number;
  day2Count: number;
  day3Count: number;
  totalDay1?: number;
  totalDay2?: number;
  totalDay3?: number;
  activeRole?: MemberRole;
  onRequestJoin?: () => void;
  currentUser?: string;
  activeScope?: TripScope;
  planVersionLabel?: string;
  isFinalLocked?: boolean;
  tripTitle?: string;
  dockHeader?: PaneHeaderContext;
  className?: string;
}

export const TimelinePanel: React.FC<TimelinePanelProps> = ({
  planStage,
  proposals,
  selectedProposalKey,
  onSelectProposal,
  onVoteProposal,
  onDislikeProposal,
  onReactDayTheme,
  onConfirmProposal,
  onCreateMacroProposals,
  onAddCustomCandidate,
  onReactCandidate,
  onSuggestMacroOption,
  onSuggestDayTheme,
  showAllPlanDetails = false,
  onToggleShowAllDetails,
  prepState,
  onUpdatePrepState,
  readyMembers: readyMembersProp,
  onToggleReadyMember,
  flightInfo,
  onUpdateFlightInfo,
  hotelInfo,
  onUpdateHotelInfo,
  suggestedDestinations = [],
  onSuggestDestinations,
  onSelectSuggestedDestination,
  stops,
  activeStopId,
  setActiveStopId,
  onVote,
  onVoteCandidate,
  onConfirmStop,
  onOpenFoodModal,
  onOpenBackupModal,
  onOpenHistory,
  onFinalLock,
  onExportIcs,
  onExportPdf,
  activeDayTab,
  setActiveDayTab,
  day1Count,
  day2Count,
  day3Count,
  totalDay1 = 6,
  totalDay2 = 3,
  totalDay3 = 3,
  activeRole = 'host',
  onRequestJoin,
  currentUser = 'An',
  activeScope = 'VACATION',
  planVersionLabel = 'Đang bàn',
  isFinalLocked = false,
  tripTitle = 'Phố Cổ Hội An · 3 ngày 2 đêm',
  dockHeader,
  className = '',
}) => {
  const [localPrepDest, setLocalPrepDest] = useState('');
  const [localPrepDays, setLocalPrepDays] = useState('');
  const [localPrepAvailableWindow, setLocalPrepAvailableWindow] = useState('');
  const [localPrepBudget, setLocalPrepBudget] = useState('');
  const [localPrepTheme, setLocalPrepTheme] = useState('');
  const [localReadyMembers, setLocalReadyMembers] = useState<Record<string, boolean>>({
    An: false,
    Minh: true,
    'Huyền': true,
  });

  const prepDest = prepState ? prepState.dest : localPrepDest;
  const prepDays = prepState ? prepState.days : localPrepDays;
  const prepAvailableWindow = prepState ? prepState.availableWindow : localPrepAvailableWindow;
  const prepBudget = prepState ? prepState.budget : localPrepBudget;
  const prepTheme = prepState ? prepState.theme : localPrepTheme;
  const readyMembers = readyMembersProp || localReadyMembers;

  const setPrepDest = (v: string) =>
    onUpdatePrepState ? onUpdatePrepState((p) => ({ ...p, dest: v })) : setLocalPrepDest(v);
  const setPrepDays = (v: string) =>
    onUpdatePrepState ? onUpdatePrepState((p) => ({ ...p, days: v })) : setLocalPrepDays(v);
  const setPrepAvailableWindow = (v: string) =>
    onUpdatePrepState ? onUpdatePrepState((p) => ({ ...p, availableWindow: v })) : setLocalPrepAvailableWindow(v);
  const setPrepBudget = (v: string) =>
    onUpdatePrepState ? onUpdatePrepState((p) => ({ ...p, budget: v })) : setLocalPrepBudget(v);
  const setPrepTheme = (v: string) =>
    onUpdatePrepState ? onUpdatePrepState((p) => ({ ...p, theme: v })) : setLocalPrepTheme(v);

  const [addingForStopId, setAddingForStopId] = useState<string | null>(null);
  const [customName, setCustomName] = useState('');
  const [addingMacroFeedback, setAddingMacroFeedback] = useState(false);
  const [macroFeedbackText, setMacroFeedbackText] = useState('');
  const [addingThemeDay, setAddingThemeDay] = useState<number | null>(null);
  const [dayThemeFeedback, setDayThemeFeedback] = useState('');
  const [expandedStopId, setExpandedStopId] = useState<string | null>(null);
  const [collapsedPendingIds, setCollapsedPendingIds] = useState<Record<string, boolean>>({});
  const [expandedCandId, setExpandedCandId] = useState<string | null>(null);

  const readyCount = Object.values(readyMembers).filter(Boolean).length;
  const totalReadyMembers = Object.keys(readyMembers).length;
  const allMembersReady = readyCount === totalReadyMembers;
  const isCurrentUserReady = Boolean(readyMembers[currentUser]);

  const handleToggleReady = (memberName: string) => {
    if (onToggleReadyMember) {
      onToggleReadyMember(memberName);
      return;
    }
    setLocalReadyMembers((prev) => ({
      ...prev,
      [memberName]: !prev[memberName],
    }));
  };

  const handleCallAgentAfterReady = () => {
    if (!allMembersReady) return;
    const trimmedDest = prepDest.trim();
    if (!trimmedDest && onSuggestDestinations) {
      onSuggestDestinations({
        vibe: prepTheme.trim(),
        duration: prepDays.trim(),
        availableWindow: prepAvailableWindow.trim(),
        budget: prepBudget.trim(),
      });
      return;
    }
    if (onCreateMacroProposals) {
      onCreateMacroProposals({
        destination: trimmedDest,
        duration: prepDays.trim(),
        availableWindow: prepAvailableWindow.trim(),
        budget: prepBudget.trim(),
        theme: prepTheme.trim(),
      });
    }
  };

  // VIEW 1: UNIFIED PREPARATION FORM + READY-TO-FIND LOBBY
  if (planStage === 'empty') {
    return (
      <div className={`h-full w-full min-h-0 bg-pureWhite flex flex-col overflow-hidden ${className}`}>
        {/* Unified 48px Pane Header */}
        <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
          <PaneHeaderTitleGroup
            ctx={dockHeader}
            title={<h3 className="text-[14px] font-semibold text-ink truncate">Chuẩn bị chuyến đi</h3>}
            badge={
              <span className="text-[12px] font-mono text-muted shrink-0">
                · {readyCount}/{totalReadyMembers} sẵn sàng
              </span>
            }
          />
          <PaneHeaderControls ctx={dockHeader} />
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-5 py-4 bg-pureWhite space-y-5">
          {activeRole === 'guest' && (
            <div className="pb-3 border-b border-ash flex flex-wrap items-center justify-between gap-2 text-[12px]">
              <span className="text-ink">
                Bạn đang <strong>xem qua lịch trình</strong> · Cần được duyệt để cùng chọn điểm.
              </span>
              {onRequestJoin && (
                <button
                  type="button"
                  onClick={onRequestJoin}
                  className="px-2.5 py-1 rounded-[7px] bg-navy text-pureWhite font-medium"
                >
                  Xin vào nhóm
                </button>
              )}
            </div>
          )}
          <div className="space-y-3.5">
            <div>
              <label className="text-[12px] font-medium text-ink block mb-1">
                Điểm đến
              </label>
              <input
                type="text"
                value={prepDest}
                onChange={(e) => setPrepDest(e.target.value)}
                placeholder="VD: Phố Cổ Hội An, Đà Lạt (hoặc để trống)..."
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-[12px] font-medium text-ink block mb-1">Thời lượng</label>
                <input
                  type="text"
                  value={prepDays}
                  onChange={(e) => setPrepDays(e.target.value)}
                  placeholder="VD: 3 ngày 2 đêm, cuối tuần..."
                  className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[12px] font-medium text-ink block mb-1">Ngân sách dự kiến</label>
                <input
                  type="text"
                  value={prepBudget}
                  onChange={(e) => setPrepBudget(e.target.value)}
                  placeholder="VD: ~4.5 triệu / người"
                  className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
            </div>

            <div>
              <label className="text-[12px] font-medium text-ink block mb-1">
                Thời gian có thể sắp xếp để đi
              </label>
              <input
                type="text"
                value={prepAvailableWindow}
                onChange={(e) => setPrepAvailableWindow(e.target.value)}
                placeholder="VD: 12/12 - 15/12 hoặc rảnh thứ 6 - CN hàng tuần..."
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>

            <div>
              <label className="text-[12px] font-medium text-ink block mb-1.5">Phong cách chuyến đi</label>
              <div className="flex flex-wrap gap-1.5 mb-2">
                {['Di sản & Ẩm thực', 'Biển & Làng nghề', 'Nghỉ dưỡng nhẹ nhàng', 'Khám phá tự do'].map((theme) => (
                  <button
                    key={theme}
                    type="button"
                    onClick={() => setPrepTheme(theme)}
                    className={`px-3 py-1 rounded-[7px] text-[12px] font-medium border transition-colors ${
                      prepTheme === theme
                        ? 'bg-navy text-pureWhite border-navy'
                        : 'bg-canvas border-[#dfd7c9] text-graphite hover:bg-surface'
                    }`}
                  >
                    {theme}
                  </button>
                ))}
              </div>
              <input
                type="text"
                value={prepTheme}
                onChange={(e) => setPrepTheme(e.target.value)}
                placeholder="Hoặc tự gõ phong cách riêng (VD: Chụp ảnh, đi chill, cafe...)"
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>

            <div className="pt-4 border-t border-ash space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[12px] font-medium text-ink">
                  Trạng thái sẵn sàng của nhóm
                </span>
                <span className={`text-[12px] font-medium ${allMembersReady ? 'text-moss' : 'text-muted'}`}>
                  {readyCount}/{totalReadyMembers} thành viên đã sẵn sàng
                </span>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {Object.entries(readyMembers).map(([member, isReady]) => (
                  <button
                    key={member}
                    type="button"
                    onClick={() => handleToggleReady(member)}
                    className={`px-2.5 py-1 rounded-[7px] text-[12px] font-medium border flex items-center gap-1 transition-colors ${
                      isReady
                        ? 'bg-moss/10 border-moss/30 text-moss'
                        : 'bg-canvas border-[#dfd7c9] text-muted'
                    }`}
                  >
                    {isReady ? <Check className="w-3 h-3" /> : <Clock className="w-3 h-3" />}
                    <span>{member === currentUser ? `${member} (Bạn)` : member}</span>
                    <span>· {isReady ? 'Sẵn sàng' : 'Đang đợi'}</span>
                  </button>
                ))}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
                <button
                  type="button"
                  disabled={activeRole === 'guest'}
                  onClick={() => handleToggleReady(currentUser)}
                  className={`h-10 rounded-[8px] text-[13px] font-medium flex items-center justify-center gap-1.5 border transition-colors ${
                    activeRole === 'guest'
                      ? 'bg-surface border-ash text-muted cursor-not-allowed'
                      : isCurrentUserReady
                      ? 'bg-moss/10 border-moss/40 text-moss hover:bg-moss/15'
                      : 'bg-pureWhite border-navy text-navy hover:bg-surface'
                  }`}
                >
                  <CheckCircle2 className="w-4 h-4" />
                  <span>
                    {activeRole === 'guest'
                      ? 'Cần tham gia để xác nhận'
                      : isCurrentUserReady
                      ? 'Đã xác nhận sẵn sàng'
                      : 'Xác nhận sẵn sàng'}
                  </span>
                </button>

                <button
                  type="button"
                  disabled={!allMembersReady || activeRole === 'guest'}
                  onClick={handleCallAgentAfterReady}
                  className={`h-10 rounded-[8px] text-[13px] font-medium flex items-center justify-center gap-1.5 transition-colors ${
                    allMembersReady && activeRole !== 'guest'
                      ? 'bg-navy hover:bg-navy/90 text-pureWhite cursor-pointer'
                      : 'bg-surface border border-ash text-muted cursor-not-allowed'
                  }`}
                >
                  <Compass className="w-4 h-4" />
                  <span>
                    {allMembersReady
                      ? 'Gọi @TripMate tìm & tính ngày giờ'
                      : `Chờ chốt đủ (${readyCount}/${totalReadyMembers})`}
                  </span>
                </button>
              </div>
            </div>

          </div>

          {/* Suggested Destinations when destination was left blank */}
          {suggestedDestinations.length > 0 && (
            <div className="pt-4 border-t border-ash">
              <p className="text-[12px] font-medium text-ink mb-2">
                Gợi ý điểm đến từ @TripMate:
              </p>
              <div className="divide-y divide-ash">
                {suggestedDestinations.map((dest) => (
                  <div
                    key={dest.id}
                    className="py-3 flex items-start gap-3"
                  >
                    <img
                      src={dest.image}
                      alt={dest.name}
                      className="w-20 h-16 rounded-[8px] object-cover shrink-0 bg-surface"
                    />
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between gap-2">
                        <h4 className="text-[13px] font-medium text-ink truncate">{dest.name}</h4>
                        <span className="text-[11px] text-muted shrink-0">{dest.country}</span>
                      </div>
                      <p className="text-[12px] text-graphite line-clamp-2 mt-0.5">{dest.desc}</p>
                      {onSelectSuggestedDestination && (
                        <button
                          type="button"
                          onClick={() => onSelectSuggestedDestination(dest)}
                          className="mt-2 h-8 px-3 rounded-[7px] bg-navy text-pureWhite text-[12px] font-medium"
                        >
                          Chọn &amp; Lên lịch
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  // VIEW 2: MACRO PROPOSALS VOTING (Consensus Stage 1: Direction + Per-Day Theme & Main Mission)
  if (planStage === 'proposals') {
    const totalMembers = 3;
    const leadingProp = proposals.reduce(
      (prev, current) => ((current.votes?.length || 0) > (prev.votes?.length || 0) ? current : prev),
      proposals[0]
    );
    const activeMacro = proposals.find((p) => p.key === selectedProposalKey) || leadingProp;
    const leadingVotes = leadingProp.votes?.length || 0;
    const leadingPercent = Math.round((leadingVotes / totalMembers) * 100);
    const isQuorumReached = leadingVotes >= 2;

    return (
      <div className={`h-full w-full min-h-0 bg-pureWhite flex flex-col overflow-hidden ${className}`}>
        {/* Unified 48px Pane Header */}
        <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
          <PaneHeaderTitleGroup
            ctx={dockHeader}
            title={<h3 className="text-[14px] font-semibold text-ink truncate">Chủ đề &amp; Hướng đi</h3>}
            badge={
              <span className={`text-[12px] font-mono font-medium shrink-0 ${isQuorumReached ? 'text-moss' : 'text-terracotta'}`}>
                · {leadingVotes}/{totalMembers} chọn
              </span>
            }
          />
          <PaneHeaderControls ctx={dockHeader} />
        </div>

        <div className="px-4 py-2 border-b border-ash bg-canvas/40 space-y-1.5 shrink-0">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-muted">
            <span className="truncate">
              Thông tin đã chốt:{' '}
              <strong className="text-ink font-medium">
                {prepDest || 'Phố Cổ Hội An'} · {prepDays || '3 ngày 2 đêm'}
                {prepAvailableWindow ? ` (${prepAvailableWindow})` : ''} · {prepBudget || '~4.5tr/ng'}
              </strong>
            </span>
            <span className="font-mono shrink-0">{leadingPercent}%</span>
          </div>
          {prepTheme && (
            <p className="text-[11px] text-moss truncate">
              Sở thích &amp; phong cách: {prepTheme}
            </p>
          )}
          <div className="w-full h-1 bg-ash rounded-full overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-500 ${isQuorumReached ? 'bg-moss' : 'bg-ochre'}`}
              style={{ width: `${leadingPercent}%` }}
            ></div>
          </div>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-4 py-3.5 space-y-4 bg-pureWhite">
          {/* Macro Direction Picker — PlanStop-consistent rows */}
          <div className="rounded-[10px] bg-canvas/75 px-3.5 py-2.5 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12.5px] font-semibold text-ink">
                1. Chọn hướng đi tổng thể ({proposals.length})
              </span>
              {onToggleShowAllDetails ? (
                <button
                  type="button"
                  onClick={onToggleShowAllDetails}
                  className="inline-flex items-center gap-1 text-[11.5px] font-medium text-navy hover:underline"
                >
                  {showAllPlanDetails ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                  <span>{showAllPlanDetails ? 'Thu gọn chi tiết' : 'Mở hết chi tiết'}</span>
                </button>
              ) : (
                <span className="text-[11.5px] text-muted">Bấm để xem chi tiết</span>
              )}
            </div>

            <div className="space-y-1">
              {proposals.map((prop) => {
                const isSelected = selectedProposalKey === prop.key;
                const hasUserVoted = prop.votes?.includes(currentUser);
                const hasDisliked = prop.dislikes?.includes(currentUser);
                const isExpanded = showAllPlanDetails || expandedCandId === `macro-${prop.key}`;

                return (
                  <div
                    key={prop.key}
                    onClick={() => {
                      onSelectProposal(prop.key);
                      setExpandedCandId((prev) =>
                        prev === `macro-${prop.key}` ? null : `macro-${prop.key}`
                      );
                    }}
                    className={`py-2 px-2.5 -mx-1 rounded-[8px] transition-colors cursor-pointer ${
                      isExpanded || isSelected ? 'bg-pureWhite' : 'hover:bg-pureWhite/70'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <span
                          className={`w-5 h-5 rounded-full font-mono text-[11px] font-medium flex items-center justify-center shrink-0 ${
                            isSelected ? 'bg-navy text-pureWhite' : 'bg-surface text-ink'
                          }`}
                        >
                          {prop.key}
                        </span>
                        <span className="text-[13px] font-medium text-ink truncate">
                          {prop.title}
                        </span>
                      </div>

                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onVoteProposal(prop.key);
                          }}
                          title={hasUserVoted ? `Đã thích (${prop.votes?.length || 0})` : 'Thích'}
                          aria-label={hasUserVoted ? `Đã thích hướng ${prop.key}` : `Thích hướng ${prop.key}`}
                          className={`h-7 px-2 rounded-[6px] text-[12px] font-medium inline-flex items-center gap-1 transition-colors ${
                            hasUserVoted
                              ? 'bg-moss/15 text-moss'
                              : 'text-muted hover:text-ink hover:bg-surface'
                          }`}
                        >
                          <ThumbsUp className="w-3.5 h-3.5" />
                          {(prop.votes?.length || 0) > 0 && <span>{prop.votes?.length}</span>}
                        </button>
                        {onDislikeProposal && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onDislikeProposal(prop.key);
                            }}
                            title="Không thích"
                            aria-label={`Không thích hướng ${prop.key}`}
                            className={`w-7 h-7 rounded-[6px] text-[12px] inline-flex items-center justify-center transition-colors ${
                              hasDisliked
                                ? 'bg-terracotta/15 text-terracotta'
                                : 'text-muted hover:text-terracotta hover:bg-terracotta/10'
                            }`}
                          >
                            <ThumbsDown className="w-3.5 h-3.5" />
                          </button>
                        )}
                      </div>
                    </div>

                    {isExpanded && (
                      <div className="mt-2.5 space-y-2 text-[12.5px] text-graphite">
                        {prop.image && (
                          <div className="w-full rounded-[10px] overflow-hidden bg-surface">
                            <img src={prop.image} alt={prop.title} className="w-full h-auto max-h-[420px] object-contain block" />
                          </div>
                        )}
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                          <div className="flex flex-wrap items-center gap-2 min-w-0">
                            <span className="text-muted">{prop.tag}</span>
                            <a
                              href={getGoogleMapsUrl(prepDest || 'Hội An', prop.title)}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="inline-flex items-center gap-1 text-[12px] font-medium text-navy hover:underline shrink-0"
                            >
                              <MapPin className="w-3 h-3" />
                              <span>Google Maps</span>
                              <ExternalLink className="w-3 h-3" />
                            </a>
                          </div>
                          <span className="font-medium text-navy">{prop.estCost}</span>
                        </div>
                        <p className="leading-relaxed">{prop.vibe}</p>
                        {prop.totalTripEst && (
                          <p className="text-[11.5px] text-muted">{prop.totalTripEst}</p>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {onSuggestMacroOption && (
              addingMacroFeedback ? (
                <div className="pt-1 flex items-center gap-2">
                  <input
                    type="text"
                    value={macroFeedbackText}
                    onChange={(e) => setMacroFeedbackText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && macroFeedbackText.trim()) {
                        onSuggestMacroOption(macroFeedbackText.trim());
                        setMacroFeedbackText('');
                        setAddingMacroFeedback(false);
                      }
                    }}
                    placeholder="Góp ý hoặc đề xuất hướng đi khác cho @TripMate..."
                    className="flex-1 h-9 px-3 rounded-[8px] bg-pureWhite text-[12.5px] text-ink focus:outline-none focus:ring-1 focus:ring-navy"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      if (!macroFeedbackText.trim()) return;
                      onSuggestMacroOption(macroFeedbackText.trim());
                      setMacroFeedbackText('');
                      setAddingMacroFeedback(false);
                    }}
                    className="h-9 px-3 rounded-[8px] bg-navy text-pureWhite text-[12px] font-medium shrink-0"
                  >
                    Gửi
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setAddingMacroFeedback(false);
                      setMacroFeedbackText('');
                    }}
                    className="h-9 px-2.5 rounded-[8px] text-[12px] text-muted hover:text-ink shrink-0"
                  >
                    Hủy
                  </button>
                </div>
              ) : (
                <div className="pt-1">
                  <button
                    type="button"
                    onClick={() => setAddingMacroFeedback(true)}
                    className="h-8 px-2.5 rounded-[7px] bg-pureWhite text-[12px] font-medium text-ink hover:bg-surface inline-flex items-center gap-1"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    <span>Góp ý / Đề xuất hướng đi</span>
                  </button>
                </div>
              )
            )}
          </div>

          {/* Per-Day Theme & Main Mission Picker — identical PlanStop voting pattern */}
          {activeMacro?.daysOverview && (
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2 px-0.5">
                <span className="text-[12.5px] font-semibold text-ink">
                  2. Chủ đề &amp; Nhiệm vụ chính từng ngày (Hướng {activeMacro.key})
                </span>
                <span className="text-[11.5px] text-muted">Chọn trước khi tìm quán</span>
              </div>

              {activeMacro.daysOverview.map((dayPlan) => {
                const selectedOpt =
                  dayPlan.themeOptions?.find((t) => t.id === dayPlan.selectedThemeId) ||
                  dayPlan.themeOptions?.[0];

                return (
                  <div
                    key={dayPlan.day}
                    className="rounded-[10px] bg-canvas/75 px-3.5 py-2.5 space-y-2"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <span className="text-[11.5px] font-medium text-navy block">
                          Ngày {dayPlan.day}
                        </span>
                        <h4 className="text-[13.5px] font-semibold text-ink truncate">
                          {selectedOpt ? selectedOpt.themeTitle : dayPlan.title}
                        </h4>
                      </div>
                      <span className="text-[11.5px] text-moss font-medium shrink-0">
                        Chủ đề ngày
                      </span>
                    </div>

                    {dayPlan.themeOptions && dayPlan.themeOptions.length > 0 ? (
                      <div className="space-y-1">
                        <span className="text-[11.5px] font-medium text-muted block">
                          Chọn chủ đề ({dayPlan.themeOptions.length})
                        </span>
                        {dayPlan.themeOptions.map((opt) => {
                          const hasVoted = opt.votes.includes(currentUser);
                          const hasDisliked = opt.dislikes?.includes(currentUser);
                          const isExpanded = showAllPlanDetails || expandedCandId === opt.id;
                          return (
                            <div
                              key={opt.id}
                              onClick={() =>
                                setExpandedCandId((prev) => (prev === opt.id ? null : opt.id))
                              }
                              className={`py-2 px-2.5 -mx-1 rounded-[8px] transition-colors cursor-pointer ${
                                isExpanded ? 'bg-pureWhite' : 'hover:bg-pureWhite/70'
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-[13px] font-medium text-ink truncate">
                                  {opt.themeTitle}
                                </span>
                                <div className="flex items-center gap-1 shrink-0">
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onReactDayTheme?.(
                                        activeMacro.key,
                                        dayPlan.day,
                                        opt.id,
                                        'like'
                                      );
                                    }}
                                    title={hasVoted ? `Đã thích (${opt.votes.length})` : 'Thích'}
                                    aria-label={hasVoted ? `Đã thích (${opt.votes.length})` : 'Thích'}
                                    className={`h-7 px-2 rounded-[6px] text-[12px] font-medium inline-flex items-center gap-1 transition-colors ${
                                      hasVoted
                                        ? 'bg-moss/15 text-moss'
                                        : 'text-muted hover:text-ink hover:bg-surface'
                                    }`}
                                  >
                                    <ThumbsUp className="w-3.5 h-3.5" />
                                    {opt.votes.length > 0 && <span>{opt.votes.length}</span>}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onReactDayTheme?.(
                                        activeMacro.key,
                                        dayPlan.day,
                                        opt.id,
                                        'dislike'
                                      );
                                    }}
                                    title="Không thích"
                                    aria-label="Không thích"
                                    className={`w-7 h-7 rounded-[6px] text-[12px] inline-flex items-center justify-center transition-colors ${
                                      hasDisliked
                                        ? 'bg-terracotta/15 text-terracotta'
                                        : 'text-muted hover:text-terracotta hover:bg-terracotta/10'
                                    }`}
                                  >
                                    <ThumbsDown className="w-3.5 h-3.5" />
                                  </button>
                                </div>
                              </div>
                              {isExpanded && (
                                <p className="mt-2 text-[12.5px] text-graphite leading-relaxed">
                                  {opt.mainMission}
                                </p>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <p className="text-[12.5px] text-graphite leading-relaxed">{dayPlan.desc}</p>
                    )}

                    {onSuggestDayTheme && activeMacro && (
                      addingThemeDay === dayPlan.day ? (
                        <div className="pt-1 flex items-center gap-2">
                          <input
                            type="text"
                            value={dayThemeFeedback}
                            onChange={(e) => setDayThemeFeedback(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter' && dayThemeFeedback.trim()) {
                                onSuggestDayTheme(activeMacro.key, dayPlan.day, dayThemeFeedback.trim());
                                setDayThemeFeedback('');
                                setAddingThemeDay(null);
                              }
                            }}
                            placeholder={`Góp ý / sửa chủ đề Ngày ${dayPlan.day} cho @TripMate...`}
                            className="flex-1 h-9 px-3 rounded-[8px] bg-pureWhite text-[12.5px] text-ink focus:outline-none focus:ring-1 focus:ring-navy"
                          />
                          <button
                            type="button"
                            onClick={() => {
                              if (!dayThemeFeedback.trim()) return;
                              onSuggestDayTheme(activeMacro.key, dayPlan.day, dayThemeFeedback.trim());
                              setDayThemeFeedback('');
                              setAddingThemeDay(null);
                            }}
                            className="h-9 px-3 rounded-[8px] bg-navy text-pureWhite text-[12px] font-medium shrink-0"
                          >
                            Gửi
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setAddingThemeDay(null);
                              setDayThemeFeedback('');
                            }}
                            className="h-9 px-2.5 rounded-[8px] text-[12px] text-muted hover:text-ink shrink-0"
                          >
                            Hủy
                          </button>
                        </div>
                      ) : (
                        <div className="pt-1">
                          <button
                            type="button"
                            onClick={() => {
                              setAddingThemeDay(dayPlan.day);
                              setDayThemeFeedback('');
                            }}
                            className="h-8 px-2.5 rounded-[7px] bg-pureWhite text-[12px] font-medium text-ink hover:bg-surface inline-flex items-center gap-1"
                          >
                            <Plus className="w-3.5 h-3.5" />
                            <span>Góp ý / Sửa chủ đề Ngày {dayPlan.day}</span>
                          </button>
                        </div>
                      )
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div
          className={`p-3 border-t flex flex-wrap items-center justify-between gap-2 transition-colors shrink-0 ${
            isQuorumReached ? 'bg-moss/10 border-moss/30' : 'bg-surface border-ash'
          }`}
        >
          <div>
            <div className="text-xs font-bold text-ink flex items-center gap-1.5">
              <ShieldCheck className={`w-4 h-4 ${isQuorumReached ? 'text-moss' : 'text-muted'}`} />
              <span>Chốt khung &amp; chủ đề (Vòng 1)</span>
            </div>
            <p className="text-[10px] text-graphite">
              {activeRole !== 'host'
                ? 'Chỉ Trưởng nhóm có quyền bấm Chốt Khung Chính.'
                : isQuorumReached
                ? `Đã đạt ${leadingVotes}/3 phiếu. Sẵn sàng chốt để mở chọn quán từng ngày.`
                : 'Cần từ 2/3 phiếu ủng hộ trước khi chốt khung.'}
            </p>
          </div>

          <button
            type="button"
            disabled={!isQuorumReached || activeRole !== 'host'}
            onClick={() => onConfirmProposal(leadingProp)}
            className={`px-4 py-2 rounded-xl text-xs font-bold flex items-center gap-1.5 transition-all ${
              isQuorumReached && activeRole === 'host'
                ? 'bg-navy text-pureWhite hover:bg-navy/90 shadow-sm'
                : 'bg-ash text-muted border border-ash/80 cursor-not-allowed opacity-70'
            }`}
          >
            <span>Chốt Khung Chính</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    );
  }

  // VIEW 3: DETAILED TIMELINE & FINAL LOCK + ON-TRIP ADAPTATION
  const dayTabsInline = (
    <div className="flex items-center gap-3.5 h-full overflow-x-auto no-scrollbar">
      <button
        type="button"
        onClick={() => setActiveDayTab('overview')}
        className={`h-full text-[13px] transition-colors inline-flex items-center gap-1 shrink-0 border-b-2 ${
          activeDayTab === 'overview'
            ? 'border-navy text-ink font-semibold'
            : 'border-transparent text-muted hover:text-ink font-medium'
        }`}
      >
        <Layers className="w-3.5 h-3.5" />
        <span>Tổng Quan</span>
      </button>

      <button
        type="button"
        onClick={() => setActiveDayTab('day1')}
        className={`h-full text-[13px] transition-colors inline-flex items-center gap-1 shrink-0 border-b-2 ${
          activeDayTab === 'day1'
            ? 'border-navy text-ink font-semibold'
            : 'border-transparent text-muted hover:text-ink font-medium'
        }`}
      >
        <Clock className="w-3.5 h-3.5" />
        <span>Ngày 1 ({day1Count}/{totalDay1})</span>
      </button>

      {activeScope !== 'DAY_HANGOUT' && (
        <>
          <button
            type="button"
            onClick={() => setActiveDayTab('day2')}
            className={`h-full text-[13px] transition-colors shrink-0 border-b-2 inline-flex items-center ${
              activeDayTab === 'day2'
                ? 'border-navy text-ink font-semibold'
                : 'border-transparent text-muted hover:text-ink font-medium'
            }`}
          >
            <span>Ngày 2 ({day2Count}/{totalDay2})</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveDayTab('day3')}
            className={`h-full text-[13px] transition-colors shrink-0 border-b-2 inline-flex items-center ${
              activeDayTab === 'day3'
                ? 'border-navy text-ink font-semibold'
                : 'border-transparent text-muted hover:text-ink font-medium'
            }`}
          >
            <span>Ngày 3 ({day3Count}/{totalDay3})</span>
          </button>
        </>
      )}
    </div>
  );

  const isMultiPaneTabs = Boolean(dockHeader && dockHeader.tabGroup.length > 1);

  return (
    <div className={`h-full w-full min-h-0 bg-pureWhite flex flex-col overflow-hidden ${className}`}>
      {/* Unified 48px Pane Header */}
      <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
        {isMultiPaneTabs ? (
          <PaneHeaderTitleGroup
            ctx={dockHeader}
            title={<h3 className="text-[14px] font-semibold text-ink">Lịch trình</h3>}
          />
        ) : (
          <PaneHeaderTitleGroup
            ctx={dockHeader}
            title={dayTabsInline}
          />
        )}

        <div className="flex items-center gap-1.5 shrink-0">
          {!isFinalLocked && onFinalLock && (
            <button
              type="button"
              disabled={activeRole !== 'host'}
              onClick={onFinalLock}
              className={`h-7 px-2.5 rounded-[6px] text-[12px] font-medium inline-flex items-center gap-1 ${
                activeRole === 'host'
                  ? 'bg-moss text-pureWhite hover:bg-moss/90'
                  : 'bg-surface text-muted cursor-not-allowed'
              }`}
              title={activeRole === 'host' ? 'Khóa lịch trình cuối' : 'Chỉ Trưởng nhóm được khóa'}
            >
              <Lock className="w-3 h-3" />
              <span className="hidden sm:inline">{activeRole === 'host' ? 'Khóa lịch' : 'Chỉ Host'}</span>
            </button>
          )}
          <PaneHeaderControls ctx={dockHeader} />
        </div>
      </div>

      {/* Sub-tabs row ONLY when merged with another pane's tab header */}
      {isMultiPaneTabs && (
        <div className="h-[38px] px-4 border-b border-ash bg-canvas/40 flex items-center justify-between gap-2 shrink-0">
          {dayTabsInline}
        </div>
      )}

      {/* Compact Export / Rain Status strip ONLY when finalized/locked */}
      {isFinalLocked && (
        <div className="px-4 py-2 border-b border-ash bg-moss/5 flex flex-wrap items-center justify-between gap-2 text-[12px] shrink-0">
          <span className="font-medium text-moss flex items-center gap-1.5">
            <CheckCircle2 className="w-3.5 h-3.5" />
            <span>{planVersionLabel.includes('Bản 3') || planVersionLabel.includes('v3') || planVersionLabel.includes('mưa') ? 'Đã cập nhật điểm trú mưa 15:30' : 'Đã khóa lịch trình cuối'}</span>
          </span>
          <div className="flex items-center gap-2">
            {onExportPdf && (
              <button
                type="button"
                onClick={onExportPdf}
                className="text-[12px] font-medium text-ink hover:text-navy inline-flex items-center gap-1"
              >
                <Printer className="w-3.5 h-3.5" /> Xuất PDF
              </button>
            )}
            {onExportIcs && (
              <button
                type="button"
                onClick={onExportIcs}
                className="h-7 px-2.5 rounded-[6px] bg-navy text-pureWhite font-medium hover:bg-navy/90 inline-flex items-center gap-1 text-[12px]"
              >
                <Download className="w-3.5 h-3.5" /> Lưu lịch (.ics)
              </button>
            )}
          </div>
        </div>
      )}

      {/* OVERVIEW TAB — Clean borderless rows like YouTube/Facebook */}
      {activeDayTab === 'overview' ? (
        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-5 py-4 space-y-3 bg-pureWhite">
          <div className="pb-2 space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="text-[12px] font-medium text-moss inline-flex items-center gap-1">
                <CheckCircle2 className="w-3.5 h-3.5" /> Đã chọn hướng Phố Cổ
              </span>
              <span className="text-[12px] font-mono text-muted">~3.2tr ăn chơi / ng</span>
            </div>
            <h3 className="text-[15px] font-semibold text-ink">{tripTitle}</h3>
            <p className="text-[13px] text-graphite leading-relaxed">
              Các điểm ăn uống và tham quan đều được xếp gần nhau dễ đi bộ, có sẵn phần chay không cay và phương án có mái che khi trời mưa.
            </p>
          </div>

          {flightInfo && (
            <div className="px-3.5 py-2.5 rounded-[10px] bg-canvas/70 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <Plane className="w-4 h-4 text-navy shrink-0" />
                <div className="min-w-0">
                  <span className="text-[13px] font-medium text-ink block truncate">
                    Vé máy bay: {flightInfo.fromCity} → {flightInfo.toAirport}
                  </span>
                  <span className="text-[12px] text-muted block truncate">
                    Đi {flightInfo.departDate} ({flightInfo.departFlight}) · Về {flightInfo.returnDate} ({flightInfo.returnFlight})
                  </span>
                </div>
              </div>
              <span className="text-[12px] font-mono font-medium text-moss shrink-0">{flightInfo.estPrice}</span>
            </div>
          )}

          {hotelInfo && (
            <div className="px-3.5 py-2.5 rounded-[10px] bg-canvas/70 flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <Building2 className="w-4 h-4 text-moss shrink-0" />
                <div className="min-w-0">
                  <span className="text-[13px] font-medium text-ink block truncate">
                    Lưu trú: {hotelInfo.name} ({hotelInfo.distanceToCenter})
                  </span>
                  <span className="text-[12px] text-muted block truncate">
                    {hotelInfo.area} · Nhận {hotelInfo.checkIn} – Trả {hotelInfo.checkOut} · {hotelInfo.amenities.join(', ')}
                  </span>
                </div>
              </div>
              <span className="text-[12px] font-mono font-medium text-navy shrink-0">{hotelInfo.perPersonEst}</span>
            </div>
          )}

          <div className="px-3.5 py-3 rounded-[10px] bg-surface/65 flex items-center justify-between gap-3">
            <div>
              <span className="text-[11px] font-medium text-moss block">Bình chọn từng quán</span>
              <h4 className="text-[13px] font-medium text-ink mt-0.5">Mở Ngày 1 để bỏ phiếu các điểm dừng</h4>
            </div>
            <button
              type="button"
              onClick={() => setActiveDayTab('day1')}
              className="h-8 px-3 rounded-[7px] text-[12px] font-medium bg-navy text-pureWhite hover:bg-navy/90 flex items-center gap-1 shrink-0"
            >
              <span>Xem Ngày 1</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="space-y-1 pt-1">
            <div
              onClick={() => setActiveDayTab('day1')}
              className="px-3.5 py-3 rounded-[10px] hover:bg-canvas cursor-pointer transition-colors"
            >
              <div className="flex items-center justify-between mb-1">
                <span className="text-[13px] font-semibold text-ink">Ngày 1 · Di sản &amp; Phố Đèn Lồng</span>
                <span className="text-[12px] font-mono text-moss">{day1Count}/{totalDay1} điểm</span>
              </div>
              <p className="text-[12px] text-graphite">
                Đón Đà Nẵng → Bánh Mì Phượng → Hội quán Quảng Đông → Bếp Cuốn (Mặn &amp; Chay) → Chiều 14:45 → Đêm Hoa Đăng.
              </p>
            </div>

            {activeScope !== 'DAY_HANGOUT' && (
              <>
                <div
                  onClick={() => setActiveDayTab('day2')}
                  className="px-3.5 py-3 rounded-[10px] hover:bg-canvas cursor-pointer transition-colors"
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-[13px] font-semibold text-ink">Ngày 2 · Rừng Dừa, Trà Quế &amp; Biển An Bàng</span>
                    <span className="text-[12px] font-mono text-navy">{day2Count}/{totalDay2} điểm</span>
                  </div>
                  <p className="text-[12px] text-graphite">
                    Thuyền thúng Cẩm Thanh → Làng rau Trà Quế (Chay &amp; Gà) → Hoàng hôn biển An Bàng.
                  </p>
                </div>

                <div
                  onClick={() => setActiveDayTab('day3')}
                  className="px-3.5 py-3 rounded-[10px] hover:bg-canvas cursor-pointer transition-colors"
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-[13px] font-semibold text-ink">Ngày 3 · Làng Gốm Thanh Hà &amp; Trở Về</span>
                    <span className="text-[12px] font-mono text-navy">{day3Count}/{totalDay3} điểm</span>
                  </div>
                  <p className="text-[12px] text-graphite">
                    Làng gốm Thanh Hà → Mua đèn lồng &amp; trà thảo mộc → Xe trả Sân bay Đà Nẵng.
                  </p>
                </div>
              </>
            )}
          </div>
        </div>
      ) : (
        /* DETAILED DAY STOPS LIST — Calm collapsed rows, click to expand details & menu/backup */
        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-3.5 py-3 space-y-1.5 bg-pureWhite">
          <div className="px-2 pb-1.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
            <button
              type="button"
              onClick={() => setActiveDayTab('overview')}
              className="text-navy font-medium hover:underline"
            >
              ← Tổng quan lịch trình
            </button>
            <div className="flex items-center gap-3">
              {onToggleShowAllDetails && (
                <button
                  type="button"
                  onClick={onToggleShowAllDetails}
                  className="inline-flex items-center gap-1 text-[11.5px] font-medium text-navy hover:underline"
                >
                  {showAllPlanDetails ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                  <span>{showAllPlanDetails ? 'Thu gọn chi tiết' : 'Mở hết chi tiết'}</span>
                </button>
              )}
              <span className="text-muted">
                {activeDayTab === 'day1' && `Ngày 1 · ${stops.length}/${totalDay1} điểm`}
                {activeDayTab === 'day2' && `Ngày 2 · ${stops.length}/${totalDay2} điểm`}
                {activeDayTab === 'day3' && `Ngày 3 · ${stops.length}/${totalDay3} điểm`}
              </span>
            </div>
          </div>

          {stops.map((stop, index) => {
            const isSkipped = stop.status === 'SKIPPED_ON_TRIP';
            const isAdapted = stop.status === 'ADAPTED_ON_TRIP';
            const isPendingVote = !stop.isSlotConfirmed && !isSkipped && !isAdapted;
            const isExpanded = showAllPlanDetails
              ? true
              : isPendingVote
              ? !collapsedPendingIds[stop.id]
              : expandedStopId === stop.id;
            const isProposalActive = stop.votesDown >= 2 && !stop.isSwapped && !isSkipped;

            return (
              <div
                key={stop.id}
                onClick={() => {
                  setActiveStopId(stop.id);
                  if (isPendingVote) {
                    setCollapsedPendingIds((prev) => ({ ...prev, [stop.id]: !prev[stop.id] }));
                  } else {
                    setExpandedStopId((cur) => (cur === stop.id ? null : stop.id));
                  }
                }}
                className={`px-3.5 py-3 rounded-[10px] transition-colors cursor-pointer ${
                  isSkipped
                    ? 'bg-surface/40 opacity-75'
                    : isAdapted
                    ? 'bg-moss/8'
                    : isExpanded
                    ? 'bg-canvas'
                    : 'hover:bg-canvas/65'
                }`}
              >
                {/* Collapsed Single-Line Clean Summary */}
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span
                      className={`w-5 h-5 rounded-full text-[11px] font-semibold flex items-center justify-center shrink-0 ${
                        isSkipped ? 'bg-muted text-pureWhite' : isAdapted ? 'bg-moss text-pureWhite' : 'bg-navy text-pureWhite'
                      }`}
                    >
                      {index + 1}
                    </span>
                    {stop.isSlotConfirmed && (
                      <span className="text-[13px] text-muted shrink-0">
                        {stop.time.split(/\s*[—-]\s*/)[0]}
                      </span>
                    )}
                    <h4 className={`text-[13.5px] font-medium truncate ${isSkipped ? 'line-through text-terracotta' : 'text-ink'}`}>
                      {stop.name}
                    </h4>
                    {isSkipped && (
                      <span className="text-[12px] text-terracotta shrink-0 inline-flex items-center gap-1">
                        <CloudRain className="w-3.5 h-3.5" /> Bỏ qua
                      </span>
                    )}
                    {isAdapted && (
                      <span className="text-[12px] text-moss shrink-0 inline-flex items-center gap-1">
                        <ShieldCheck className="w-3.5 h-3.5" /> Mái che
                      </span>
                    )}
                    {!stop.isSlotConfirmed && !isSkipped && !isAdapted && (
                      <span className="text-[12px] text-navy shrink-0">· Đang chọn</span>
                    )}
                  </div>
                  {stop.isSlotConfirmed && (
                    <span className="text-[13px] text-muted shrink-0">{stop.cost}</span>
                  )}
                </div>

                {/* Expanded Stop Details */}
                {isExpanded && (
                  <div className="mt-3 pl-7.5 space-y-3" onClick={(e) => e.stopPropagation()}>
                    {/* Only show transit, banner photo & full itinerary info once Stop is confirmed or adapted */}
                    {stop.isSlotConfirmed && stop.transitFromPrev && (
                      <p className="text-[12.5px] text-muted flex items-center gap-1.5">
                        <Navigation className="w-3.5 h-3.5 text-navy rotate-90 shrink-0" />
                        <span>
                          {stop.transitFromPrev.mode} ({stop.transitFromPrev.distance} · {stop.transitFromPrev.duration})
                        </span>
                      </p>
                    )}

                    <p className="text-[13px] text-graphite leading-relaxed">{stop.desc}</p>

                    {stop.agentUpdateNote && (
                      <p className="text-[12.5px] text-navy">
                        <strong>@TripMate: </strong>
                        {stop.agentUpdateNote.replace(/^@TripMate đã ghi nhận /, '')}
                      </p>
                    )}

                    {isAdapted && stop.replacedFromName && (
                      <p className="text-[12.5px] text-moss">
                        <strong>Bản 2 → Bản 3:</strong> {stop.adaptationReason || `Thay cho ${stop.replacedFromName} để tránh mưa lớn.`}
                      </p>
                    )}

                    {(stop.isSlotConfirmed || isAdapted) && stop.image && (
                      <div className="w-full rounded-[10px] overflow-hidden bg-surface">
                        <img src={stop.image} alt={stop.name} className="w-full h-auto max-h-[420px] object-contain block" />
                      </div>
                    )}

                    {isAdapted && stop.address && (
                      <p className="text-[12.5px] text-graphite inline-flex items-center gap-1.5 flex-wrap">
                        <span>{stop.address}</span>
                        <a
                          href={getGoogleMapsUrl(stop.name, stop.address)}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-1 text-navy hover:underline font-medium"
                        >
                          <MapPin className="w-3 h-3" />
                          <span>Google Maps</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      </p>
                    )}

                    {isProposalActive && (
                      <p className="text-[12.5px] text-ochre flex items-center gap-1.5">
                        <AlertCircle className="w-4 h-4 shrink-0" />
                        <span>{stop.votesDown}/3 phiếu đề xuất đổi — mở Rổ dự phòng bên dưới.</span>
                      </p>
                    )}

                    {/* Candidates List: Default = ONLY Name + Like/Dislike icons. Click row = Full details (photo, price, address, review)! */}
                    {((stop.candidates && stop.candidates.length > 0) || onAddCustomCandidate) && !isSkipped && !isAdapted && (
                      <div className="space-y-1.5 pt-1">
                        {stop.isSlotConfirmed ? (
                          <p className="text-[12.5px] text-moss inline-flex items-center gap-1.5 flex-wrap">
                            <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                            <span>Đã chốt · {stop.address}</span>
                            {stop.address && (
                              <a
                                href={getGoogleMapsUrl(stop.name, stop.address)}
                                target="_blank"
                                rel="noopener noreferrer"
                                onClick={(e) => e.stopPropagation()}
                                className="inline-flex items-center gap-1 text-navy hover:underline font-medium ml-1"
                              >
                                <MapPin className="w-3 h-3" />
                                <span>Google Maps</span>
                                <ExternalLink className="w-3 h-3" />
                              </a>
                            )}
                          </p>
                        ) : (
                          <>
                            {stop.candidates && stop.candidates.length > 0 && (
                              <div className="space-y-1">
                                <span className="text-[12.5px] font-medium text-ink block mb-1">
                                  Chọn phương án ({stop.candidates.length})
                                </span>
                                {stop.candidates.map((cand) => {
                                  const hasVoted = cand.votes?.includes(currentUser);
                                  const isCandOpen = showAllPlanDetails || expandedCandId === cand.id;

                                  return (
                                    <div
                                      key={cand.id}
                                      onClick={() =>
                                        setExpandedCandId((cur) => (cur === cand.id ? null : cand.id))
                                      }
                                      className={`py-2 px-2.5 -mx-1 rounded-[8px] transition-colors cursor-pointer ${
                                        isCandOpen ? 'bg-pureWhite' : 'hover:bg-pureWhite/70'
                                      }`}
                                    >
                                      <div className="flex items-center justify-between gap-2">
                                        <span className="text-[13px] font-medium text-ink truncate">
                                          {cand.name}
                                        </span>
                                        <div className="flex items-center gap-1 shrink-0">
                                          <button
                                            type="button"
                                            onClick={(e) => {
                                              e.stopPropagation();
                                              onReactCandidate
                                                ? onReactCandidate(stop.id, cand.id, 'like')
                                                : onVoteCandidate?.(stop.id, cand.id);
                                            }}
                                            title={hasVoted ? `Đã thích (${cand.votes.length})` : 'Thích'}
                                            aria-label={hasVoted ? `Đã thích (${cand.votes.length})` : 'Thích'}
                                            className={`h-7 px-2 rounded-[6px] text-[12px] font-medium inline-flex items-center gap-1 transition-colors ${
                                              hasVoted
                                                ? 'bg-moss/15 text-moss'
                                                : 'text-muted hover:text-ink hover:bg-surface'
                                            }`}
                                          >
                                            <ThumbsUp className="w-3.5 h-3.5" />
                                            {cand.votes.length > 0 && <span>{cand.votes.length}</span>}
                                          </button>
                                          {onReactCandidate && (
                                            <button
                                              type="button"
                                              onClick={(e) => {
                                                e.stopPropagation();
                                                onReactCandidate(stop.id, cand.id, 'dislike');
                                              }}
                                              className={`w-7 h-7 rounded-[6px] text-[12px] inline-flex items-center justify-center transition-colors ${
                                                cand.dislikes?.includes(currentUser)
                                                  ? 'bg-terracotta/15 text-terracotta'
                                                  : 'text-muted hover:text-terracotta hover:bg-terracotta/10'
                                              }`}
                                              title="Không thích"
                                              aria-label="Không thích"
                                            >
                                              <ThumbsDown className="w-3.5 h-3.5" />
                                            </button>
                                          )}
                                        </div>
                                      </div>

                                      {/* Expanded Rich Details on Click (photo, price, address, review, preference match) */}
                                      {isCandOpen && (
                                        <div className="mt-2.5 space-y-2 text-[12.5px] text-graphite">
                                          {cand.image && (
                                            <div className="w-full rounded-[10px] overflow-hidden bg-surface">
                                              <img src={cand.image} alt={cand.name} className="w-full h-auto max-h-[420px] object-contain block" />
                                            </div>
                                          )}
                                          <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                                            <div className="flex flex-wrap items-center gap-2 min-w-0">
                                              <span className="text-muted">{cand.address}</span>
                                              {cand.address && (
                                                <a
                                                  href={getGoogleMapsUrl(cand.name, cand.address)}
                                                  target="_blank"
                                                  rel="noopener noreferrer"
                                                  onClick={(e) => e.stopPropagation()}
                                                  className="inline-flex items-center gap-1 text-[12px] font-medium text-navy hover:underline shrink-0"
                                                >
                                                  <MapPin className="w-3 h-3" />
                                                  <span>Google Maps</span>
                                                  <ExternalLink className="w-3 h-3" />
                                                </a>
                                              )}
                                            </div>
                                            <span className="font-medium text-navy shrink-0">{cand.cost}</span>
                                          </div>
                                          <p className="leading-relaxed">{cand.desc}</p>
                                          {cand.matchedDesire && (
                                            <p className="text-[12px] text-moss">
                                              Hợp {cand.matchedDesire.member}: {cand.matchedDesire.desire}
                                            </p>
                                          )}
                                        </div>
                                      )}
                                    </div>
                                  );
                                })}
                              </div>
                            )}

                            {onAddCustomCandidate && (
                              addingForStopId === stop.id ? (
                                <div className="pt-2 space-y-2">
                                  <div className="flex items-center gap-2">
                                    <input
                                      type="text"
                                      value={customName}
                                      onChange={(e) => setCustomName(e.target.value)}
                                      placeholder="Đề xuất quán khác cho @TripMate..."
                                      className="flex-1 h-9 px-3 rounded-[8px] bg-pureWhite text-[12.5px] text-ink focus:outline-none focus:ring-1 focus:ring-navy"
                                    />
                                    <button
                                      type="button"
                                      onClick={() => {
                                        if (!customName.trim()) return;
                                        onAddCustomCandidate(stop.id, { name: customName, desc: '', cost: '' });
                                        setCustomName('');
                                        setAddingForStopId(null);
                                      }}
                                      className="h-9 px-3 rounded-[8px] bg-navy text-pureWhite text-[12px] font-medium shrink-0"
                                    >
                                      Gửi
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setAddingForStopId(null)}
                                      className="h-9 px-2.5 rounded-[8px] text-[12px] text-muted hover:text-ink shrink-0"
                                    >
                                      Hủy
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <div className="flex flex-wrap items-center gap-2 pt-1.5">
                                  <button
                                    type="button"
                                    onClick={() => setAddingForStopId(stop.id)}
                                    className="h-8 px-2.5 rounded-[7px] bg-pureWhite text-[12px] font-medium text-ink hover:bg-surface inline-flex items-center gap-1"
                                  >
                                    <Plus className="w-3.5 h-3.5" />
                                    <span>Đề xuất khác</span>
                                  </button>

                                  {onConfirmStop && (
                                    <button
                                      type="button"
                                      onClick={() => onConfirmStop(stop.id)}
                                      disabled={activeRole !== 'host'}
                                      className={`h-8 px-3 rounded-[7px] text-[12px] font-medium flex items-center gap-1 ${
                                        activeRole === 'host'
                                          ? 'bg-navy text-pureWhite hover:bg-navy/90'
                                          : 'bg-surface text-muted cursor-not-allowed'
                                      }`}
                                    >
                                      <Check className="w-3.5 h-3.5" />
                                      <span>{activeRole === 'host' ? 'Chốt điểm này' : 'Chỉ Host chốt'}</span>
                                    </button>
                                  )}
                                </div>
                              )
                            )}
                          </>
                        )}
                      </div>
                    )}

                    {/* Backup Pool & Menu — strictly inside expanded stop view */}
                    {(((stop.backupPool || stop.backupOption) && !isSkipped) || (stop.dishes && stop.dishes.length > 0)) && (
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        {(stop.backupPool || stop.backupOption) && !isSkipped && (
                          <button
                            type="button"
                            onClick={() => onOpenBackupModal(stop)}
                            className="h-8 px-3 rounded-[7px] text-[12px] font-medium text-navy bg-pureWhite hover:bg-surface inline-flex items-center gap-1.5"
                          >
                            <RefreshCw className="w-3.5 h-3.5" />
                            <span>Rổ dự phòng</span>
                          </button>
                        )}
                        {stop.dishes && stop.dishes.length > 0 && (
                          <button
                            type="button"
                            onClick={() => onOpenFoodModal(stop)}
                            className="h-8 px-3 rounded-[7px] text-[12px] font-medium text-ink bg-pureWhite hover:bg-surface inline-flex items-center gap-1.5"
                          >
                            <Utensils className="w-3.5 h-3.5 text-terracotta" />
                            <span>Thực đơn quán</span>
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
