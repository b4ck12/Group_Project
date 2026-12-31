import React, { useState } from 'react';
import {
  Utensils,
  Navigation,
  AlertCircle,
  CheckCircle2,
  ArrowRight,
  Layers,
  Clock,
  ShieldCheck,
  Check,
  Lock,
  Download,
  Printer,
  RefreshCw,
  RotateCcw,
  CloudRain,
  Plus,
  ThumbsUp,
  Plane,
  Building2,
  ExternalLink,
  MapPin,
  Eye,
  EyeOff,
  Trash2
} from 'lucide-react';
import { Stop, ProposalOption, TripScope, FlightSelection, HotelSelection, Destination, MemberRole, RoomMember, PrepState } from '../../types';
import { PaneHeaderControls, PaneHeaderTitleGroup } from '../../components/WorkspaceDock';
import type { PaneHeaderContext } from '../../components/workspaceDockUtils';
import { useTranslation } from '../../i18n/context.ts';
import { PrepStageView } from './PrepStageView';

function getGoogleMapsUrl(name: string, address?: string, lat?: number, lng?: number): string {
  const cleanAddress =
    address && !address.trim().toLowerCase().startsWith('cách điểm gốc') ? address.trim() : '';
  const query = [name, cleanAddress].filter(Boolean).join(', ');
  if (query) {
    return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`;
  }
  if (
    typeof lat === 'number' &&
    typeof lng === 'number' &&
    Number.isFinite(lat) &&
    Number.isFinite(lng) &&
    (lat !== 0 || lng !== 0)
  ) {
    return `https://www.google.com/maps/search/?api=1&query=${lat.toFixed(6)},${lng.toFixed(6)}`;
  }
  return 'https://www.google.com/maps';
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
  prepState?: PrepState;
  onUpdatePrepState?: React.Dispatch<React.SetStateAction<PrepState>>;
  onBlurPrepSync?: () => void;
  readyMembers?: Record<string, boolean>;
  onToggleReadyMember?: (memberName: string) => void;
  flightInfo?: FlightSelection;
  onUpdateFlightInfo?: (next: FlightSelection) => void;
  hotelInfo?: HotelSelection;
  onUpdateHotelInfo?: (next: HotelSelection) => void;
  overviewLogisticsStops?: Stop[];
  hasDay1ActivityStops?: boolean;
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
  onReopenStop?: (stopId: string) => void;
  onDeleteStop?: (stopId: string) => void;
  onOpenFoodModal: (stop: Stop) => void;
  onOpenBackupModal: (stop: Stop) => void;
  onOpenHistory: () => void;
  onFinalLock?: () => void;
  onExportIcs?: () => void;
  onExportPdf?: () => void;
  activeDayTab: string;
  setActiveDayTab: (tab: string) => void;
  day1Count: number;
  day2Count: number;
  day3Count: number;
  daySummaries?: { day: number; title: string; subtitle?: string; stopsCount: number }[];
  budgetSummaryLabel?: string;
  transitSummary?: {
    modeLabel: string;
    routeLabel: string;
    prebooked?: boolean;
    outboundTimeWindow?: string;
    returnTimeWindow?: string;
  };
  isCuratingStops?: boolean;
  curatingError?: string | null;
  isItineraryComplete?: boolean;
  onCurateNextStop?: (targetDay?: number) => void;
  onRetryMicroCuration?: (targetDay?: number) => void;
  isLiveRoom?: boolean;
  totalDay1?: number;
  totalDay2?: number;
  totalDay3?: number;
  activeRole?: MemberRole;
  onRequestJoin?: () => void;
  currentUser?: string;
  currentUserId?: string;
  roomMembers?: RoomMember[];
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
  onDislikeProposal: _onDislikeProposal,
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
  onBlurPrepSync,
  readyMembers: readyMembersProp,
  onToggleReadyMember,
  flightInfo,
  onUpdateFlightInfo: _onUpdateFlightInfo,
  hotelInfo,
  onUpdateHotelInfo: _onUpdateHotelInfo,
  overviewLogisticsStops = [],
  hasDay1ActivityStops: hasDay1ActivityStopsProp,
  suggestedDestinations = [],
  onSuggestDestinations,
  onSelectSuggestedDestination,
  stops,
  activeStopId: _activeStopId,
  setActiveStopId,
  onVote: _onVote,
  onVoteCandidate,
  onConfirmStop,
  onReopenStop,
  onDeleteStop,
  onOpenFoodModal,
  onOpenBackupModal,
  onOpenHistory: _onOpenHistory,
  onFinalLock,
  onExportIcs,
  onExportPdf,
  activeDayTab,
  setActiveDayTab,
  day1Count,
  day2Count,
  day3Count,
  daySummaries,
  budgetSummaryLabel,
  transitSummary,
  isCuratingStops = false,
  curatingError = null,
  isItineraryComplete = false,
  onCurateNextStop,
  onRetryMicroCuration,
  isLiveRoom = false,
  totalDay1: _totalDay1 = 0,
  totalDay2: _totalDay2 = 0,
  totalDay3: _totalDay3 = 0,
  activeRole = 'host',
  onRequestJoin,
  currentUser = 'Thành viên',
  currentUserId = '',
  roomMembers = [],
  activeScope = 'VACATION',
  planVersionLabel = 'Đang bàn',
  isFinalLocked = false,
  tripTitle = 'Chuyến đi của nhóm',
  dockHeader,
  className = '',
}) => {
  const { t } = useTranslation();
  const [localPrepDest, setLocalPrepDest] = useState('');
  const [localPrepDays, setLocalPrepDays] = useState('');
  const [localPrepAvailableWindow, setLocalPrepAvailableWindow] = useState('');
  const [localPrepBudget, setLocalPrepBudget] = useState('');
  const [localPrepTheme, setLocalPrepTheme] = useState('');
  const [localReadyMembers, setLocalReadyMembers] = useState<Record<string, boolean>>({});

  const prepDest = prepState ? prepState.dest : localPrepDest;
  const prepDays = prepState ? prepState.days : localPrepDays;
  const prepAvailableWindow = prepState ? prepState.availableWindow : localPrepAvailableWindow;
  const prepBudget = prepState ? prepState.budget : localPrepBudget;
  const prepBudgetMode = prepState?.budgetMode ?? 'per_person';
  const prepOriginCity = prepState?.originCity ?? '';
  const prepTransitMode = prepState?.transitMode ?? '';
  const prepIsTransitPrebooked = Boolean(prepState?.isTransitPrebooked);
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
  const setPrepBudgetMode = (mode: 'per_person' | 'total') =>
    onUpdatePrepState?.((p) => ({ ...p, budgetMode: mode }));
  const setPrepOriginCity = (v: string) =>
    onUpdatePrepState?.((p) => ({ ...p, originCity: v }));
  const setPrepTransitMode = (v: '' | 'FLIGHT' | 'TRAIN' | 'INTERCITY_BUS' | 'NONE') =>
    onUpdatePrepState?.((p) => ({ ...p, transitMode: v }));
  const setPrepIsTransitPrebooked = (v: boolean) =>
    onUpdatePrepState?.((p) => ({ ...p, isTransitPrebooked: v }));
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
  const [flightDetailsOpen, setFlightDetailsOpen] = useState(false);
  const [hotelDetailsOpen, setHotelDetailsOpen] = useState(false);

  const selfKey = currentUserId || currentUser;
  const readyMemberChips =
    roomMembers.length > 0
      ? roomMembers.map((m) => {
          const key = m.userId || m.id;
          const isSelf = Boolean(
            (currentUserId && m.userId === currentUserId) ||
              (!currentUserId && m.name.includes(currentUser))
          );
          return {
            key,
            name: m.name,
            isReady: Boolean(readyMembers[key]),
            isSelf,
          };
        })
      : Object.entries(readyMembers).map(([key, isReady]) => ({
          key,
          name: key === currentUserId ? currentUser : key,
          isReady,
          isSelf: key === selfKey || key === currentUser,
        }));

  const readyCount = readyMemberChips.filter((c) => c.isReady).length;
  const totalReadyMembers = Math.max(1, readyMemberChips.length);
  const allMembersReady = readyMemberChips.length > 0 && readyCount === readyMemberChips.length;
  const isCurrentUserReady = Boolean(
    readyMemberChips.find((c) => c.isSelf)?.isReady ?? readyMembers[selfKey]
  );

  const handleToggleReady = () => {
    if (onToggleReadyMember) {
      onToggleReadyMember(selfKey);
      return;
    }
    setLocalReadyMembers((prev) => ({
      ...prev,
      [selfKey]: !prev[selfKey],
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
      <PrepStageView
        dockHeader={dockHeader}
        className={className}
        activeRole={activeRole}
        activeScope={activeScope}
        currentUser={currentUser}
        onRequestJoin={onRequestJoin}
        prepDest={prepDest}
        setPrepDest={setPrepDest}
        prepDays={prepDays}
        setPrepDays={setPrepDays}
        prepAvailableWindow={prepAvailableWindow}
        setPrepAvailableWindow={setPrepAvailableWindow}
        prepBudget={prepBudget}
        setPrepBudget={setPrepBudget}
        prepBudgetMode={prepBudgetMode}
        setPrepBudgetMode={setPrepBudgetMode}
        prepOriginCity={prepOriginCity}
        setPrepOriginCity={setPrepOriginCity}
        prepTransitMode={prepTransitMode}
        setPrepTransitMode={setPrepTransitMode}
        prepIsTransitPrebooked={prepIsTransitPrebooked}
        setPrepIsTransitPrebooked={setPrepIsTransitPrebooked}
        prepTheme={prepTheme}
        setPrepTheme={setPrepTheme}
        onBlurPrepSync={onBlurPrepSync}
        readyMembers={readyMembers}
        readyMemberChips={readyMemberChips}
        readyCount={readyCount}
        totalReadyMembers={totalReadyMembers}
        allMembersReady={allMembersReady}
        isCurrentUserReady={isCurrentUserReady}
        onToggleReady={handleToggleReady}
        onCallAgentAfterReady={handleCallAgentAfterReady}
        suggestedDestinations={suggestedDestinations}
        onSelectSuggestedDestination={onSelectSuggestedDestination}
      />
    );
  }

  // VIEW 2: MACRO PROPOSALS VOTING (Consensus Stage 1: Direction + Per-Day Theme & Main Mission)
  if (planStage === 'proposals') {
    if (proposals.length === 0) {
      return (
        <div className={`h-full w-full min-h-0 bg-surface flex flex-col overflow-hidden ${className}`}>
          <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
            <PaneHeaderTitleGroup
              ctx={dockHeader}
              title={<h3 className="text-[14px] font-semibold text-ink truncate">{t('room.macroTitle')}</h3>}
            />
            <PaneHeaderControls ctx={dockHeader} />
          </div>
          <div className="flex-1 flex flex-col items-center justify-center p-6 text-center space-y-3">
            <p className="text-[13.5px] text-muted max-w-sm">
              {t('room.emptyMacroHint')}
            </p>
          </div>
        </div>
      );
    }

    const totalMembers = Math.max(1, roomMembers.length);
    const leadingProp = proposals.reduce(
      (prev, current) => ((current.votes?.length || 0) > (prev.votes?.length || 0) ? current : prev),
      proposals[0]
    );
    const activeMacro = proposals.find((p) => p.key === selectedProposalKey) || leadingProp;
    const leadingVotes = leadingProp?.votes?.length || 0;
    const requiredQuorum = totalMembers <= 1 ? 1 : Math.ceil(totalMembers * 0.6);
    const isQuorumReached = leadingVotes >= requiredQuorum;

    return (
      <div className={`h-full w-full min-h-0 bg-surface flex flex-col overflow-hidden ${className}`}>
        {/* Unified 48px Pane Header */}
        <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
          <PaneHeaderTitleGroup
            ctx={dockHeader}
            title={<h3 className="text-[14px] font-semibold text-ink truncate">{t('room.macroTitle')}</h3>}
            badge={
              <span className={`text-[12px] font-mono font-medium shrink-0 ${isQuorumReached ? 'text-moss' : 'text-terracotta'}`}>
                · {leadingVotes}/{totalMembers} chọn
              </span>
            }
          />
          <PaneHeaderControls ctx={dockHeader} />
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-3.5 py-3 space-y-3 bg-surface">
          {/* PHẦN 1: HƯỚNG ĐI TỔNG THỂ */}
          <div className="rounded-[10px] bg-pureWhite border border-[#dfd7c9] p-3 space-y-2">
            <div className="flex items-center justify-between gap-2 pb-1.5 border-b border-ash">
              <span className="text-[12.5px] font-semibold text-ink truncate">
                {t('plan.part1')}
              </span>
              {onToggleShowAllDetails && (
                <button
                  type="button"
                  onClick={onToggleShowAllDetails}
                  className="inline-flex items-center gap-1 text-[11.5px] font-medium text-navy hover:underline shrink-0"
                >
                  {showAllPlanDetails ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                  <span>{showAllPlanDetails ? t('plan.collapseDetails') : t('plan.showAllDetails')}</span>
                </button>
              )}
            </div>

            <div className="space-y-1">
              {proposals.map((prop) => {
                const isSelected = selectedProposalKey === prop.key;
                const hasUserVoted = prop.votes?.includes(currentUser);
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
                    className={`py-2 px-2.5 rounded-[8px] border transition-colors cursor-pointer ${
                      isSelected
                        ? 'bg-canvas border-navy/40'
                        : isExpanded
                        ? 'bg-canvas border-[#dfd7c9]'
                        : 'bg-canvas/55 border-transparent hover:bg-canvas hover:border-[#dfd7c9]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[13px] font-semibold text-ink truncate">
                        {prop.title}
                      </span>

                      <div className="flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onVoteProposal(prop.key);
                          }}
                          title={hasUserVoted ? `Đã thích (${prop.votes?.length || 0})` : 'Thích'}
                          aria-label={hasUserVoted ? `Đã thích ${prop.title}` : `Thích ${prop.title}`}
                          className={`h-7 px-2.5 rounded-[6px] text-[12px] font-medium inline-flex items-center gap-1 transition-colors ${
                            hasUserVoted
                              ? 'bg-moss/15 text-moss'
                              : 'text-muted hover:text-ink hover:bg-surface'
                          }`}
                        >
                          <ThumbsUp className="w-3.5 h-3.5" />
                          {(prop.votes?.length || 0) > 0 && <span>{prop.votes?.length}</span>}
                        </button>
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
                              href={getGoogleMapsUrl(prepDest || tripTitle, prop.title)}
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

          {/* PHẦN 2: CHỦ ĐỀ & NHIỆM VỤ TỪNG NGÀY */}
          {activeMacro?.daysOverview && (
            <div className="rounded-[10px] bg-pureWhite border border-[#dfd7c9] p-3 space-y-2.5">
              <div className="flex items-center justify-between gap-2 pb-1.5 border-b border-ash">
                <span className="text-[12.5px] font-semibold text-ink truncate">
                  <span className="text-moss">Phần 2</span> · Chủ đề từng ngày
                </span>
              </div>

              {activeMacro.daysOverview.map((dayPlan) => {
                const hasThemeOptions = Boolean(
                  dayPlan.themeOptions && dayPlan.themeOptions.length > 0
                );

                return (
                  <div
                    key={dayPlan.day}
                    className="rounded-[8px] bg-canvas border border-[#e6dfd3] px-3 py-2 space-y-1.5"
                  >
                    <div className="min-w-0">
                      <span className="text-[11px] font-semibold text-navy block">
                        Ngày {dayPlan.day}
                      </span>
                      {!hasThemeOptions && (
                        <h4 className="text-[13.5px] font-semibold text-ink truncate">
                          {dayPlan.title}
                        </h4>
                      )}
                    </div>

                    {hasThemeOptions && dayPlan.themeOptions ? (
                      <div className="space-y-1">
                        {dayPlan.themeOptions.map((opt) => {
                          const hasVoted = opt.votes.includes(currentUser);
                          const isExpanded = showAllPlanDetails || expandedCandId === opt.id;
                          return (
                            <div
                              key={opt.id}
                              onClick={() =>
                                setExpandedCandId((prev) => (prev === opt.id ? null : opt.id))
                              }
                              className={`py-2 px-2.5 rounded-[8px] border transition-colors cursor-pointer ${
                                isExpanded
                                  ? 'bg-pureWhite border-[#dfd7c9]'
                                  : 'bg-pureWhite/70 border-transparent hover:bg-pureWhite hover:border-[#dfd7c9]'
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
                                    className={`h-7 px-2.5 rounded-[6px] text-[12px] font-medium inline-flex items-center gap-1 transition-colors ${
                                      hasVoted
                                        ? 'bg-moss/15 text-moss'
                                        : 'text-muted hover:text-ink hover:bg-surface'
                                    }`}
                                  >
                                    <ThumbsUp className="w-3.5 h-3.5" />
                                    {opt.votes.length > 0 && <span>{opt.votes.length}</span>}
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

          <div className="pt-1 pb-2 flex justify-end">
            <button
              type="button"
              disabled={!isQuorumReached || activeRole !== 'host'}
              onClick={() => onConfirmProposal(leadingProp)}
              className={`h-10 px-5 rounded-[10px] text-[13px] font-semibold inline-flex items-center gap-1.5 transition-all ${
                isQuorumReached && activeRole === 'host'
                  ? 'bg-navy text-pureWhite hover:bg-navy/90 shadow-sm'
                  : 'bg-ash text-muted border border-[#dfd7c9] cursor-not-allowed opacity-70'
              }`}
            >
              <span>Chốt Khung Chính</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>
    );
  }

  // VIEW 3: DETAILED TIMELINE & FINAL LOCK + ON-TRIP ADAPTATION
  const resolvedDaySummaries: { day: number; title: string; subtitle?: string; stopsCount: number }[] =
    daySummaries && daySummaries.length > 0
      ? daySummaries
      : activeScope === 'DAY_HANGOUT'
      ? [{ day: 1, title: 'Ngày 1', stopsCount: day1Count }]
      : (() => {
          const fallbackDays: { day: number; title: string; stopsCount: number }[] = [
            { day: 1, title: 'Ngày 1', stopsCount: day1Count },
          ];
          if (day2Count > 0 || !isLiveRoom) {
            fallbackDays.push({ day: 2, title: 'Ngày 2', stopsCount: day2Count });
          }
          if (day3Count > 0 || !isLiveRoom) {
            fallbackDays.push({ day: 3, title: 'Ngày 3', stopsCount: day3Count });
          }
          return fallbackDays;
        })();

  const totalAllStops = resolvedDaySummaries.reduce((acc, item) => acc + item.stopsCount, 0);
  const activeDayNumber = activeDayTab.startsWith('day')
    ? Number(activeDayTab.slice(3)) || undefined
    : undefined;
  const triggerCurateNext = onCurateNextStop || onRetryMicroCuration;
  const showCuratingError = isLiveRoom && !isFinalLocked && Boolean(curatingError);
  const showCuratingPlaceholder =
    isLiveRoom && !isFinalLocked && !showCuratingError && isCuratingStops;

  // Issue 100: Stage 3 Interactive Overview Logistics cards (`outbound_flight`, `return_flight`, `hotel_booking`)
  const hasInteractiveOverview = isLiveRoom && overviewLogisticsStops.length > 0;
  const openOverviewStops = overviewLogisticsStops.filter(
    (s) => !s.isSlotConfirmed && s.status !== 'SKIPPED_ON_TRIP' && s.status !== 'ADAPTED_ON_TRIP'
  );
  const hasOpenOverviewLogistics = hasInteractiveOverview && openOverviewStops.length > 0;
  const lockedOverviewCount = overviewLogisticsStops.length - openOverviewStops.length;
  const overviewHasFlightCard = overviewLogisticsStops.some(
    (s) => s.overviewRole === 'outbound_flight' || s.overviewRole === 'return_flight'
  );
  const overviewHasHotelCard = overviewLogisticsStops.some(
    (s) => s.overviewRole === 'hotel_booking'
  );

  // On Ngày 1..N tabs, hide still-VOTING_OPEN overviewRole cards so users vote in one clean place (`Tổng Quan`)
  const visibleDayStops =
    activeDayTab === 'overview'
      ? stops
      : stops.filter((s) => !(Boolean(s.overviewRole) && !s.isSlotConfirmed));

  const hasOpenVotingOnCurrentDay = visibleDayStops.some(
    (s) => !s.isSlotConfirmed && s.status !== 'SKIPPED_ON_TRIP' && s.status !== 'ADAPTED_ON_TRIP'
  );

  const hasDay1ActivityStops =
    typeof hasDay1ActivityStopsProp === 'boolean'
      ? hasDay1ActivityStopsProp
      : day1Count >
        overviewLogisticsStops.filter((s) => (s.dayNumber || 1) === 1).length;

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

      {resolvedDaySummaries.map((d) => {
        const tabKey = `day${d.day}`;
        return (
          <button
            key={tabKey}
            type="button"
            onClick={() => setActiveDayTab(tabKey)}
            className={`h-full text-[13px] transition-colors inline-flex items-center gap-1 shrink-0 border-b-2 ${
              activeDayTab === tabKey
                ? 'border-navy text-ink font-semibold'
                : 'border-transparent text-muted hover:text-ink font-medium'
            }`}
          >
            {d.day === 1 && <Clock className="w-3.5 h-3.5" />}
            <span>Ngày {d.day}</span>
          </button>
        );
      })}
    </div>
  );

  const isMultiPaneTabs = Boolean(dockHeader && dockHeader.tabGroup.length > 1);

  return (
    <div className={`h-full w-full min-h-0 bg-surface flex flex-col overflow-hidden ${className}`}>
      {/* Unified 48px Pane Header */}
      <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
        {isMultiPaneTabs ? (
          <PaneHeaderTitleGroup
            ctx={dockHeader}
            title={<h3 className="text-[14px] font-semibold text-ink">{t('room.tabPlan')}</h3>}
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
              <span className="hidden sm:inline">{activeRole === 'host' ? t('plan.finalLock') : 'Host'}</span>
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

      {/* Compact Export / Status strip — available both when locked AND while editing once stops exist */}
      {(isFinalLocked || totalAllStops > 0) && (
        <div
          className={`px-4 py-2 border-b border-ash flex flex-wrap items-center justify-between gap-2 text-[12px] shrink-0 ${
            isFinalLocked ? 'bg-moss/5' : 'bg-canvas/70'
          }`}
        >
          <span
            className={`font-medium flex items-center gap-1.5 ${
              isFinalLocked ? 'text-moss' : 'text-graphite'
            }`}
          >
            {isFinalLocked ? (
              <>
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>
                  {planVersionLabel.includes('Bản 3') ||
                  planVersionLabel.includes('v3') ||
                  planVersionLabel.includes('Đang thích ứng') ||
                  planVersionLabel.includes('mưa')
                    ? isLiveRoom
                      ? planVersionLabel || 'Bản 3 · Đang thích ứng'
                      : 'Đã cập nhật điểm trú mưa 15:30'
                    : 'Đã khóa lịch trình cuối'}
                </span>
              </>
            ) : (
              <>
                <Layers className="w-3.5 h-3.5 text-navy" />
                <span>
                  {planVersionLabel || 'Bản nháp'} · {totalAllStops} điểm dừng (có thể xuất PDF bất cứ lúc nào)
                </span>
              </>
            )}
          </span>
          <div className="flex items-center gap-2">
            {onExportPdf && (
              <button
                type="button"
                onClick={onExportPdf}
                className="h-7 px-2.5 rounded-[6px] border border-[#dfd7c9] bg-pureWhite text-ink font-medium hover:bg-surface inline-flex items-center gap-1 text-[12px]"
              >
                <Printer className="w-3.5 h-3.5" /> Xuất PDF
              </button>
            )}
            {onExportIcs && (
              <button
                type="button"
                onClick={onExportIcs}
                className="h-7 px-2.5 rounded-[6px] border border-[#dfd7c9] bg-pureWhite text-ink font-medium hover:bg-surface inline-flex items-center gap-1 text-[12px]"
              >
                <Download className="w-3.5 h-3.5" /> Lưu lịch (.ics)
              </button>
            )}
          </div>
        </div>
      )}

      {/* OVERVIEW TAB — Clean scannable cards derived strictly from real trip plan data */}
      {activeDayTab === 'overview' ? (
        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-3.5 sm:px-5 py-4 space-y-3 bg-surface">
          <div className="rounded-[12px] bg-pureWhite border border-[#dfd7c9] p-3.5 space-y-1">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <h3 className="text-[15px] font-semibold text-ink">{tripTitle}</h3>
              {budgetSummaryLabel && (
                <span className="text-[12px] font-mono font-medium text-navy shrink-0">
                  {budgetSummaryLabel}
                </span>
              )}
            </div>
            {resolvedDaySummaries.length > 0 && (
              <p className="text-[12px] text-muted">
                {resolvedDaySummaries.length} ngày
                {totalAllStops > 0 ? ` · ${totalAllStops} điểm dừng đã kiểm chứng` : ''}
              </p>
            )}
          </div>

          {showCuratingError && (
            <div className="rounded-[12px] bg-pureWhite border border-terracotta/40 px-4 py-4 flex items-start gap-3">
              <AlertCircle className="w-4 h-4 mt-0.5 text-terracotta shrink-0" />
              <div className="space-y-2.5 min-w-0 flex-1">
                <div className="space-y-1">
                  <p className="text-[13px] font-semibold text-ink">
                    Không thể hoàn tất tìm kiếm Điểm #{totalAllStops + 1}
                  </p>
                  <p className="text-[12px] text-graphite leading-relaxed">
                    {curatingError}
                  </p>
                </div>
                {triggerCurateNext && (
                  <button
                    type="button"
                    onClick={() => triggerCurateNext(activeDayNumber)}
                    className="h-8 px-3.5 rounded-[8px] bg-navy text-pureWhite text-[12px] font-medium hover:bg-navy/90 inline-flex items-center gap-1.5"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    <span>Thử tìm lại điểm này</span>
                  </button>
                )}
              </div>
            </div>
          )}

          {showCuratingPlaceholder && (
            <div className="rounded-[12px] bg-pureWhite border border-navy/25 px-4 py-4 flex items-start gap-3">
              <div className="w-4 h-4 mt-0.5 rounded-full border-2 border-navy border-t-transparent animate-spin shrink-0" />
              <div className="space-y-1 min-w-0">
                <p className="text-[13px] font-semibold text-ink">
                  @TripMate AI đang tìm &amp; kiểm chứng Điểm #{totalAllStops + 1}...
                </p>
                <p className="text-[12px] text-muted leading-relaxed">
                  {totalAllStops === 0
                    ? 'Đang lọc tọa độ GPS, khoảng cách cụm ≤ 2.5km và ngân sách cho điểm dừng đầu tiên.'
                    : 'Đang bám sát tọa độ điểm vừa chốt (≤ 2.5km) và ngân sách còn lại của nhóm.'}
                </p>
              </div>
            </div>
          )}

          {hasInteractiveOverview ? (
            <div className="space-y-2.5">
              {hasOpenOverviewLogistics && !isFinalLocked && (
                <div className="rounded-[10px] bg-navy/5 border border-navy/20 px-3.5 py-2.5 flex items-center justify-between gap-2 flex-wrap">
                  <span className="text-[12.5px] font-medium text-ink">
                    Chốt{' '}
                    {overviewHasFlightCard && overviewHasHotelCard
                      ? 'vé máy bay & chỗ nghỉ'
                      : overviewHasFlightCard
                      ? 'chuyến bay'
                      : 'chỗ lưu trú'}{' '}
                    ({lockedOverviewCount}/{overviewLogisticsStops.length}) trước khi xếp lịch từng ngày
                  </span>
                  <span className="text-[11.5px] text-muted">
                    Bấm vào phương án để xem chi tiết &amp; giá
                  </span>
                </div>
              )}

              {overviewLogisticsStops.map((ovStop) => {
                const isOvFlight =
                  ovStop.overviewRole === 'outbound_flight' ||
                  ovStop.overviewRole === 'return_flight' ||
                  (ovStop.category || '').toUpperCase() === 'TRANSPORT';
                const isOvHotel = ovStop.overviewRole === 'hotel_booking';
                const ovHeaderLabel =
                  ovStop.overviewRole === 'outbound_flight'
                    ? 'Chuyến bay đi'
                    : ovStop.overviewRole === 'return_flight'
                    ? 'Chuyến bay về'
                    : 'Lưu trú / Khách sạn';
                const isOvPending = !ovStop.isSlotConfirmed;
                const isOvExpanded = showAllPlanDetails
                  ? true
                  : isOvPending
                  ? !collapsedPendingIds[ovStop.id]
                  : expandedStopId === ovStop.id;

                return (
                  <div
                    key={ovStop.id}
                    onClick={() => {
                      setActiveStopId(ovStop.id);
                      if (isOvPending) {
                        setCollapsedPendingIds((prev) => ({
                          ...prev,
                          [ovStop.id]: !prev[ovStop.id],
                        }));
                      } else {
                        setExpandedStopId((cur) => (cur === ovStop.id ? null : ovStop.id));
                      }
                    }}
                    className={`rounded-[12px] bg-pureWhite border px-3.5 py-3 transition-colors cursor-pointer ${
                      isOvPending
                        ? 'border-navy/35 shadow-[0_1px_2px_rgba(24,34,48,0.04)]'
                        : 'border-[#dfd7c9] hover:border-navy/30'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2.5">
                      <div className="flex items-center gap-2.5 min-w-0">
                        {isOvFlight ? (
                          <Plane className="w-4 h-4 text-navy shrink-0" />
                        ) : (
                          <Building2 className="w-4 h-4 text-moss shrink-0" />
                        )}
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="text-[13px] font-semibold text-ink">
                              {ovHeaderLabel}
                            </span>
                            {ovStop.dayNumber && (
                              <span className="text-[11.5px] font-mono text-muted">
                                · Ngày {ovStop.dayNumber}
                              </span>
                            )}
                            {isOvHotel && ovStop.roomsCount && (
                              <span className="text-[11.5px] text-muted">
                                · {ovStop.roomsCount} phòng
                              </span>
                            )}
                            <span
                              className={`text-[11.5px] font-medium ${
                                isOvPending ? 'text-navy' : 'text-moss'
                              }`}
                            >
                              {isOvPending ? '· Đang bình chọn' : '· Đã chốt'}
                            </span>
                          </div>
                          {!isOvPending && (
                            <p className="text-[12.5px] text-graphite truncate mt-0.5">
                              {ovStop.name}
                            </p>
                          )}
                        </div>
                      </div>
                      {!isOvPending && ovStop.cost && (
                        <span className="text-[12.5px] font-mono font-medium text-navy shrink-0">
                          {ovStop.cost}
                        </span>
                      )}
                    </div>

                    {isOvExpanded && (
                      <div
                        className="mt-2.5 pl-6 space-y-2.5"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {ovStop.isSlotConfirmed ? (
                          <div className="space-y-1.5">
                            {ovStop.desc && (
                              <p className="text-[12.5px] text-graphite leading-relaxed">
                                {ovStop.desc}
                              </p>
                            )}
                            {isOvHotel && (ovStop.checkInTime || ovStop.checkOutTime || ovStop.hotelPhone) && (
                              <p className="text-[12px] text-muted">
                                {[
                                  ovStop.checkInTime && ovStop.checkOutTime
                                    ? `Nhận ${ovStop.checkInTime} – Trả ${ovStop.checkOutTime}${
                                        ovStop.checkInOutIsDefault ? ' (chuẩn tham khảo)' : ''
                                      }`
                                    : '',
                                  ovStop.hotelPhone ? `SĐT: ${ovStop.hotelPhone}` : '',
                                  ovStop.amenities && ovStop.amenities.length > 0
                                    ? ovStop.amenities.slice(0, 4).join(', ')
                                    : '',
                                ]
                                  .filter(Boolean)
                                  .join(' · ')}
                              </p>
                            )}
                            <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                              <p className="text-[12px] text-moss inline-flex items-center gap-1.5 flex-wrap">
                                <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                                <span>
                                  Đã chốt
                                  {ovStop.address ? ` · ${ovStop.address}` : ''}
                                </span>
                                {!isOvFlight && ovStop.address && (
                                  <a
                                    href={getGoogleMapsUrl(ovStop.name, ovStop.address, ovStop.lat, ovStop.lng)}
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
                              {!isFinalLocked && activeRole === 'host' && onReopenStop && (
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onReopenStop(ovStop.id);
                                  }}
                                  className="h-7 px-2.5 rounded-[7px] bg-pureWhite border border-[#dfd7c9] text-[12px] font-medium text-ink hover:bg-surface hover:border-navy/40 inline-flex items-center gap-1 shrink-0 transition-colors"
                                >
                                  <RotateCcw className="w-3.5 h-3.5 text-navy" />
                                  <span>Mở lại chọn</span>
                                </button>
                              )}
                            </div>
                          </div>
                        ) : (
                          <>
                            {ovStop.candidates && ovStop.candidates.length > 0 && (
                              <div className="space-y-1.5">
                                {ovStop.candidates.map((cand) => {
                                  const hasVoted = cand.votes?.includes(currentUser);
                                  const isCandOpen = showAllPlanDetails || expandedCandId === cand.id;
                                  return (
                                    <div
                                      key={cand.id}
                                      onClick={() =>
                                        setExpandedCandId((cur) => (cur === cand.id ? null : cand.id))
                                      }
                                      className={`py-2 px-3 rounded-[9px] border transition-colors cursor-pointer ${
                                        isCandOpen
                                          ? 'bg-canvas border-[#dfd7c9]'
                                          : 'bg-canvas/55 border-transparent hover:bg-surface hover:border-[#dfd7c9]'
                                      }`}
                                    >
                                      <div className="flex items-center justify-between gap-2">
                                        <span className="text-[13px] font-medium text-ink truncate">
                                          {cand.name}
                                        </span>
                                        <div className="flex items-center gap-2 shrink-0">
                                          {cand.cost && (
                                            <span className="text-[12px] font-mono font-medium text-navy">
                                              {cand.cost}
                                            </span>
                                          )}
                                          <button
                                            type="button"
                                            onClick={(e) => {
                                              e.stopPropagation();
                                              if (onReactCandidate) {
                                                onReactCandidate(ovStop.id, cand.id, 'like');
                                              } else {
                                                onVoteCandidate?.(ovStop.id, cand.id);
                                              }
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
                                        </div>
                                      </div>

                                      {isCandOpen && (
                                        <div className="mt-2 space-y-1.5 text-[12.5px] text-graphite">
                                          <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
                                            <div className="flex flex-wrap items-center gap-2 min-w-0">
                                              <span className="text-muted">{cand.address}</span>
                                              {!isOvFlight && cand.address && (
                                                <a
                                                  href={getGoogleMapsUrl(cand.name, cand.address, cand.lat, cand.lng)}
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
                                            {cand.cost && (
                                              <span className="font-medium text-navy shrink-0">
                                                {cand.cost}
                                              </span>
                                            )}
                                          </div>
                                          {cand.desc && (
                                            <p className="leading-relaxed">{cand.desc}</p>
                                          )}
                                        </div>
                                      )}
                                    </div>
                                  );
                                })}
                              </div>
                            )}

                            {onAddCustomCandidate &&
                              (addingForStopId === ovStop.id ? (
                                <div className="pt-1 space-y-1.5">
                                  <div className="flex items-center gap-2">
                                    <input
                                      type="text"
                                      value={customName}
                                      onChange={(e) => setCustomName(e.target.value)}
                                      onKeyDown={(e) => {
                                        if (e.key === 'Enter' && customName.trim()) {
                                          onAddCustomCandidate(ovStop.id, {
                                            name: customName,
                                            desc: '',
                                            cost: '',
                                          });
                                          setCustomName('');
                                          setAddingForStopId(null);
                                        }
                                      }}
                                      placeholder={
                                        isOvFlight
                                          ? 'Góp ý giờ bay / hãng bay (vd: bay sau 9h sáng, Vietnam Airlines)...'
                                          : 'Góp ý chỗ lưu trú (vd: khách sạn 4 sao gần biển, 2 phòng dưới 2tr)...'
                                      }
                                      className="flex-1 h-9 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:ring-1 focus:ring-navy"
                                    />
                                    <button
                                      type="button"
                                      onClick={() => {
                                        if (!customName.trim()) return;
                                        onAddCustomCandidate(ovStop.id, {
                                          name: customName,
                                          desc: '',
                                          cost: '',
                                        });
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
                                <div className="flex flex-wrap items-center gap-2 pt-1">
                                  <button
                                    type="button"
                                    onClick={() => setAddingForStopId(ovStop.id)}
                                    className="h-8 px-2.5 rounded-[7px] bg-canvas border border-[#dfd7c9] text-[12px] font-medium text-ink hover:bg-surface inline-flex items-center gap-1"
                                  >
                                    <Plus className="w-3.5 h-3.5" />
                                    <span>{t('plan.suggestOther')}</span>
                                  </button>
                                  {onConfirmStop && (
                                    <button
                                      type="button"
                                      onClick={() => onConfirmStop(ovStop.id)}
                                      disabled={activeRole !== 'host'}
                                      className={`h-8 px-3 rounded-[7px] text-[12px] font-medium flex items-center gap-1 ${
                                        activeRole === 'host'
                                          ? 'bg-navy text-pureWhite hover:bg-navy/90'
                                          : 'bg-surface text-muted cursor-not-allowed'
                                      }`}
                                    >
                                      <Check className="w-3.5 h-3.5" />
                                      <span>
                                        {activeRole === 'host' ? 'Chốt điểm này' : 'Chỉ Host chốt'}
                                      </span>
                                    </button>
                                  )}
                                </div>
                              ))}
                          </>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}

              {!overviewHasFlightCard && transitSummary && (
                <div className="rounded-[12px] bg-pureWhite border border-[#dfd7c9] px-3.5 py-3">
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Navigation className="w-4 h-4 text-navy shrink-0" />
                      <span className="text-[13px] font-semibold text-ink truncate">
                        Di chuyển: {transitSummary.modeLabel}
                        {transitSummary.routeLabel ? ` · ${transitSummary.routeLabel}` : ''}
                      </span>
                    </div>
                    {transitSummary.prebooked && (
                      <span className="text-[11.5px] font-medium text-moss shrink-0">
                        Đã đặt trước
                      </span>
                    )}
                  </div>
                  {(transitSummary.outboundTimeWindow || transitSummary.returnTimeWindow) && (
                    <p className="text-[12px] text-muted mt-1 pl-6">
                      {[
                        transitSummary.outboundTimeWindow
                          ? `Đi: ${transitSummary.outboundTimeWindow}`
                          : '',
                        transitSummary.returnTimeWindow
                          ? `Về: ${transitSummary.returnTimeWindow}`
                          : '',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </p>
                  )}
                </div>
              )}

              {!hasOpenOverviewLogistics && !isFinalLocked && (
                <div className="rounded-[12px] bg-moss/10 border border-moss/30 px-3.5 py-3 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[12.5px] font-medium text-ink">
                    Đã chốt xong hậu cần Tổng Quan — sẵn sàng xếp lịch chi tiết từng ngày!
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setActiveDayTab('day1');
                      if (!hasDay1ActivityStops && triggerCurateNext) {
                        triggerCurateNext(1);
                      }
                    }}
                    className="h-8 px-3.5 rounded-[8px] bg-navy text-pureWhite text-[12px] font-semibold hover:bg-navy/90 inline-flex items-center gap-1.5 shrink-0"
                  >
                    <span>Bắt đầu lên lịch Ngày 1</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              )}
            </div>
          ) : (
            <>
              {flightInfo ? (
                <div
                  onClick={() => setFlightDetailsOpen((v) => !v)}
                  className="rounded-[12px] bg-pureWhite border border-[#dfd7c9] px-3.5 py-3 cursor-pointer hover:bg-canvas/70 transition-colors"
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Plane className="w-4 h-4 text-navy shrink-0" />
                      <span className="text-[13px] font-semibold text-ink truncate">
                        Vé máy bay: {flightInfo.fromCity} → {flightInfo.toAirport}
                      </span>
                    </div>
                    <span className="text-[12px] font-mono font-medium text-moss shrink-0">{flightInfo.estPrice}</span>
                  </div>
                  {flightDetailsOpen && (
                    <div className="text-[12px] text-muted mt-1.5 pl-6 space-y-0.5">
                      {flightInfo.departFlight && (
                        <p>
                          Đi {flightInfo.departDate} · {flightInfo.departFlight}
                        </p>
                      )}
                      {flightInfo.returnFlight && (
                        <p>
                          Về {flightInfo.returnDate} · {flightInfo.returnFlight}
                        </p>
                      )}
                    </div>
                  )}
                </div>
              ) : transitSummary ? (
                <div className="rounded-[12px] bg-pureWhite border border-[#dfd7c9] px-3.5 py-3">
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Navigation className="w-4 h-4 text-navy shrink-0" />
                      <span className="text-[13px] font-semibold text-ink truncate">
                        Di chuyển: {transitSummary.modeLabel}
                        {transitSummary.routeLabel ? ` · ${transitSummary.routeLabel}` : ''}
                      </span>
                    </div>
                    {transitSummary.prebooked && (
                      <span className="text-[11.5px] font-medium text-moss shrink-0">Đã đặt trước</span>
                    )}
                  </div>
                  {(transitSummary.outboundTimeWindow || transitSummary.returnTimeWindow) && (
                    <p className="text-[12px] text-muted mt-1 pl-6">
                      {[
                        transitSummary.outboundTimeWindow
                          ? `Đi: ${transitSummary.outboundTimeWindow}`
                          : '',
                        transitSummary.returnTimeWindow
                          ? `Về: ${transitSummary.returnTimeWindow}`
                          : '',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </p>
                  )}
                </div>
              ) : null}

              {hotelInfo && (
                <div
                  onClick={() => setHotelDetailsOpen((v) => !v)}
                  className="rounded-[12px] bg-pureWhite border border-[#dfd7c9] px-3.5 py-3 cursor-pointer hover:bg-canvas/70 transition-colors"
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Building2 className="w-4 h-4 text-moss shrink-0" />
                      <span className="text-[13px] font-semibold text-ink truncate">
                        Lưu trú: {hotelInfo.name}
                        {hotelInfo.distanceToCenter ? ` (${hotelInfo.distanceToCenter})` : ''}
                      </span>
                    </div>
                    {hotelInfo.perPersonEst && (
                      <span className="text-[12px] font-mono font-medium text-navy shrink-0">{hotelInfo.perPersonEst}</span>
                    )}
                  </div>
                  {hotelDetailsOpen && (
                    <p className="text-[12px] text-muted mt-1.5 pl-6">
                      {[
                        hotelInfo.area,
                        hotelInfo.checkIn && hotelInfo.checkOut
                          ? `Nhận ${hotelInfo.checkIn} – Trả ${hotelInfo.checkOut}`
                          : '',
                        hotelInfo.amenities.length > 0 ? hotelInfo.amenities.join(', ') : '',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </p>
                  )}
                </div>
              )}
            </>
          )}

          <div className="space-y-2 pt-1">
            {resolvedDaySummaries.map((d) => (
              <div
                key={d.day}
                onClick={() => setActiveDayTab(`day${d.day}`)}
                className="rounded-[12px] bg-pureWhite border border-[#dfd7c9] px-3.5 py-3 hover:bg-canvas/70 cursor-pointer transition-colors space-y-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13.5px] font-semibold text-ink truncate">
                    {d.title}
                  </span>
                  {d.stopsCount > 0 && (
                    <span className="text-[12px] font-mono text-muted shrink-0">
                      {d.stopsCount} điểm
                    </span>
                  )}
                </div>
                {d.subtitle && (
                  <p className="text-[12px] text-muted line-clamp-2">{d.subtitle}</p>
                )}
              </div>
            ))}
          </div>
        </div>
      ) : (
        /* DETAILED DAY STOPS LIST — Calm collapsed rows, click to expand details & menu/backup */
        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-3.5 py-3 space-y-2 bg-surface">
          {hasOpenOverviewLogistics && !isFinalLocked && (
            <button
              type="button"
              onClick={() => setActiveDayTab('overview')}
              className="w-full text-left rounded-[12px] bg-navy/5 border border-navy/25 px-3.5 py-2.5 flex items-center justify-between gap-2 hover:bg-navy/10 transition-colors"
            >
              <span className="text-[12.5px] font-medium text-ink">
                Đang bình chọn Vé máy bay / Chỗ lưu trú ở tab <strong>Tổng Quan</strong> ({lockedOverviewCount}/{overviewLogisticsStops.length}) — chốt trước khi xếp lịch ngày này
              </span>
              <ArrowRight className="w-4 h-4 text-navy shrink-0" />
            </button>
          )}
          {visibleDayStops.length === 0 && !showCuratingPlaceholder && !showCuratingError && !hasOpenOverviewLogistics && (
            <div className="rounded-[12px] bg-pureWhite border border-dashed border-[#dfd7c9] px-4 py-5 text-center space-y-2.5">
              <p className="text-[13px] text-muted">
                Chưa có điểm dừng nào cho ngày này. Nhấn nút bên dưới hoặc nhắn @TripMate để tìm điểm dừng thật nhé.
              </p>
              {isLiveRoom && !isFinalLocked && triggerCurateNext && (
                <button
                  type="button"
                  onClick={() => triggerCurateNext(activeDayNumber)}
                  className="h-8 px-3.5 rounded-[8px] bg-navy text-pureWhite text-[12px] font-medium hover:bg-navy/90 inline-flex items-center gap-1.5"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>Tìm điểm tiếp theo</span>
                </button>
              )}
            </div>
          )}
          {onToggleShowAllDetails && (
            <div className="px-1 pb-1 flex items-center justify-end text-[12.5px]">
              <button
                type="button"
                onClick={onToggleShowAllDetails}
                className="inline-flex items-center gap-1 text-[11.5px] font-medium text-navy hover:underline"
              >
                {showAllPlanDetails ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                <span>{showAllPlanDetails ? 'Thu gọn chi tiết' : 'Mở hết chi tiết'}</span>
              </button>
            </div>
          )}

          {visibleDayStops.map((stop, index) => {
            const isSkipped = stop.status === 'SKIPPED_ON_TRIP';
            const isAdapted = stop.status === 'ADAPTED_ON_TRIP';
            const isTransportStop = (stop.category || '').toUpperCase() === 'TRANSPORT';
            const isTransportMilestone =
              isTransportStop &&
              stop.isSlotConfirmed &&
              (!stop.candidates || stop.candidates.length === 0);
            const isFixedCheckout = Boolean(
              stop.isHotelCheckout || stop.isLuggageDrop || stop.isFixedAnchor
            );
            const canOpenBackupPool =
              !isTransportStop &&
              !isFixedCheckout &&
              !isSkipped &&
              (isLiveRoom || (stop.backupPool && stop.backupPool.length > 0) || Boolean(stop.backupOption));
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
                className={`px-3.5 py-3 rounded-[12px] border transition-colors cursor-pointer ${
                  isSkipped
                    ? 'bg-pureWhite/60 border-[#e6dfd3] opacity-75'
                    : isAdapted
                    ? 'bg-moss/10 border-moss/30'
                    : isExpanded
                    ? 'bg-pureWhite border-navy/30 shadow-[0_1px_2px_rgba(24,34,48,0.04)]'
                    : 'bg-pureWhite border-[#dfd7c9] hover:border-navy/30'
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
                    {stop.time && stop.time !== 'Chưa ấn định' && (
                      <span className="text-[12.5px] font-mono text-muted shrink-0">
                        {stop.time.replace(/\s*[-—]\s*/, '–')}
                      </span>
                    )}
                    {(() => {
                      const isVotingWithCandidates =
                        !stop.isSlotConfirmed &&
                        !isSkipped &&
                        !isAdapted &&
                        Boolean(stop.candidates && stop.candidates.length > 0);
                      const cleanSlot = stop.slotTitle?.trim() || '';
                      const showSlotPrefix =
                        Boolean(cleanSlot) &&
                        cleanSlot.toLowerCase() !== (stop.name || '').trim().toLowerCase();
                      if (isVotingWithCandidates) {
                        return (
                          <h4 className="text-[13.5px] font-medium truncate text-ink">
                            {cleanSlot || stop.name}
                          </h4>
                        );
                      }
                      return (
                        <h4
                          className={`text-[13.5px] font-medium truncate ${
                            isSkipped ? 'line-through text-terracotta' : 'text-ink'
                          }`}
                        >
                          {showSlotPrefix && (
                            <span className="text-muted font-normal">{cleanSlot} · </span>
                          )}
                          {stop.name}
                        </h4>
                      );
                    })()}
                    {isSkipped && (
                      <span className="text-[12px] text-terracotta shrink-0 inline-flex items-center gap-1">
                        <CloudRain className="w-3.5 h-3.5" /> Bỏ qua
                      </span>
                    )}
                    {isAdapted && (
                      <span className="text-[12px] text-moss shrink-0 inline-flex items-center gap-1">
                        <ShieldCheck className="w-3.5 h-3.5" /> {isLiveRoom ? 'Thay thế' : 'Mái che'}
                      </span>
                    )}
                    {!stop.isSlotConfirmed && !isSkipped && !isAdapted && (
                      <span className="text-[12px] text-navy shrink-0">· Đang chọn</span>
                    )}
                  </div>
                  {(stop.isSlotConfirmed || !stop.candidates || stop.candidates.length === 0) && stop.cost && (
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

                    {(stop.isSlotConfirmed || isAdapted || !stop.candidates || stop.candidates.length === 0) && (
                      <p className="text-[13px] text-graphite leading-relaxed">{stop.desc}</p>
                    )}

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

                    {isAdapted && (
                      <p className="text-[12.5px] text-graphite inline-flex items-center gap-1.5 flex-wrap">
                        {stop.address && <span>{stop.address}</span>}
                        <a
                          href={getGoogleMapsUrl(stop.name, stop.address, stop.lat, stop.lng)}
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
                    {!isTransportMilestone &&
                      !isFixedCheckout &&
                      ((stop.candidates && stop.candidates.length > 0) ||
                        onAddCustomCandidate ||
                        (stop.isSlotConfirmed && isLiveRoom && !isFinalLocked && activeRole === 'host' && onReopenStop)) &&
                      !isSkipped &&
                      !isAdapted && (
                      <div className="space-y-1.5 pt-1">
                        {stop.isSlotConfirmed ? (
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <p className="text-[12.5px] text-moss inline-flex items-center gap-1.5 flex-wrap">
                              <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                              <span>Đã chốt · {stop.address}</span>
                              {!isTransportStop && stop.address && (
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
                            {isLiveRoom && !isFinalLocked && activeRole === 'host' && (onReopenStop || onDeleteStop) && (
                              <div className="flex items-center gap-1.5 shrink-0">
                                {onReopenStop && (
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      setCollapsedPendingIds((prev) => {
                                        if (!prev[stop.id]) return prev;
                                        const next = { ...prev };
                                        delete next[stop.id];
                                        return next;
                                      });
                                      onReopenStop(stop.id);
                                    }}
                                    className="h-7 px-2.5 rounded-[7px] bg-pureWhite border border-[#dfd7c9] text-[12px] font-medium text-ink hover:bg-surface hover:border-navy/40 inline-flex items-center gap-1 shrink-0 transition-colors"
                                  >
                                    <RotateCcw className="w-3.5 h-3.5 text-navy" />
                                    <span>Mở lại chọn</span>
                                  </button>
                                )}
                                {onDeleteStop && !stop.overviewRole && (
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onDeleteStop(stop.id);
                                    }}
                                    className="h-7 px-2.5 rounded-[7px] bg-pureWhite border border-[#dfd7c9] text-[12px] font-medium text-terracotta hover:bg-terracotta/10 hover:border-terracotta/40 inline-flex items-center gap-1 shrink-0 transition-colors"
                                    title="Xóa điểm dừng này khỏi lịch trình"
                                  >
                                    <Trash2 className="w-3.5 h-3.5" />
                                    <span>Xóa điểm</span>
                                  </button>
                                )}
                              </div>
                            )}
                          </div>
                        ) : (
                          <>
                            {stop.candidates && stop.candidates.length > 0 && (
                              <div className="space-y-1.5">
                                {stop.candidates.map((cand) => {
                                  const hasVoted = cand.votes?.includes(currentUser);
                                  const isCandOpen = showAllPlanDetails || expandedCandId === cand.id;

                                  return (
                                    <div
                                      key={cand.id}
                                      onClick={() =>
                                        setExpandedCandId((cur) => (cur === cand.id ? null : cand.id))
                                      }
                                      className={`py-2 px-3 rounded-[9px] border transition-colors cursor-pointer ${
                                        isCandOpen
                                          ? 'bg-canvas border-[#dfd7c9]'
                                          : 'bg-canvas/55 border-transparent hover:bg-surface hover:border-[#dfd7c9]'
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
                                                if (onReactCandidate) {
                                                  onReactCandidate(stop.id, cand.id, 'like');
                                                } else {
                                                  onVoteCandidate?.(stop.id, cand.id);
                                                }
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
                                              {!isTransportStop && cand.address && (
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
                                            {cand.cost && (
                                              <span className="font-medium text-navy shrink-0">{cand.cost}</span>
                                            )}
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
                                <div className="pt-2 space-y-1.5">
                                  <div className="flex items-center gap-2">
                                    <input
                                      type="text"
                                      value={customName}
                                      onChange={(e) => setCustomName(e.target.value)}
                                      onKeyDown={(e) => {
                                        if (e.key === 'Enter' && customName.trim()) {
                                          onAddCustomCandidate(stop.id, { name: customName, desc: '', cost: '' });
                                          setCustomName('');
                                          setAddingForStopId(null);
                                        }
                                      }}
                                      placeholder="Nhập tên quán hoặc góp ý cho @TripMate (vd: tìm cafe view núi, đi chỗ khác)..."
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
                                  <p className="text-[11px] text-muted">
                                    @TripMate AI sẽ tự tìm địa điểm thực tế phù hợp (địa chỉ, giá, bản đồ) và thêm vào danh sách bình chọn.
                                  </p>
                                </div>
                              ) : (
                                <div className="flex flex-wrap items-center gap-2 pt-1.5">
                                  <button
                                    type="button"
                                    onClick={() => setAddingForStopId(stop.id)}
                                    className="h-8 px-2.5 rounded-[7px] bg-pureWhite text-[12px] font-medium text-ink hover:bg-surface inline-flex items-center gap-1"
                                  >
                                    <Plus className="w-3.5 h-3.5" />
                                    <span>{t('plan.suggestOther')}</span>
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

                                  {isLiveRoom &&
                                    !isFinalLocked &&
                                    activeRole === 'host' &&
                                    onDeleteStop &&
                                    !stop.overviewRole && (
                                      <button
                                        type="button"
                                        onClick={() => onDeleteStop(stop.id)}
                                        className="h-8 px-2.5 rounded-[7px] bg-pureWhite border border-[#dfd7c9] text-[12px] font-medium text-terracotta hover:bg-terracotta/10 hover:border-terracotta/40 inline-flex items-center gap-1"
                                        title="Xóa điểm dừng này khỏi lịch trình"
                                      >
                                        <Trash2 className="w-3.5 h-3.5" />
                                        <span>Xóa điểm</span>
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
                    {(canOpenBackupPool || (stop.dishes && stop.dishes.length > 0)) && (
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        {canOpenBackupPool && (
                          <button
                            type="button"
                            onClick={() => onOpenBackupModal(stop)}
                            className="h-8 px-3 rounded-[7px] text-[12px] font-medium text-navy bg-pureWhite hover:bg-surface inline-flex items-center gap-1.5"
                          >
                            <RefreshCw className="w-3.5 h-3.5" />
                            <span>{t('plan.backupPool')}</span>
                          </button>
                        )}
                        {stop.dishes && stop.dishes.length > 0 && (
                          <button
                            type="button"
                            onClick={() => onOpenFoodModal(stop)}
                            className="h-8 px-3 rounded-[7px] text-[12px] font-medium text-ink bg-pureWhite hover:bg-surface inline-flex items-center gap-1.5"
                          >
                            <Utensils className="w-3.5 h-3.5 text-terracotta" />
                            <span>{t('plan.menu')}</span>
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}

          {/* Progressive Per-Stop Curation Status / Error / Next-Stop Footer (Issues 55 & 56) */}
          {showCuratingPlaceholder && (
            <div className="rounded-[12px] bg-pureWhite border border-navy/25 px-3.5 py-3.5 flex items-start gap-3">
              <div className="w-4 h-4 mt-0.5 rounded-full border-2 border-navy border-t-transparent animate-spin shrink-0" />
              <div className="space-y-0.5 min-w-0">
                <p className="text-[13px] font-semibold text-ink">
                  {totalAllStops === 0
                    ? '@TripMate AI đang tìm & kiểm chứng Điểm #1...'
                    : `@TripMate AI đang tìm Điểm #${totalAllStops + 1} (bám sát tọa độ điểm vừa chốt)...`}
                </p>
                <p className="text-[12px] text-muted leading-relaxed">
                  {totalAllStops === 0
                    ? 'Tính chặng khởi hành (nếu đi liên tỉnh), xác thực bản đồ thật theo thời gian di chuyển và chuẩn bị 2–3 lựa chọn để nhóm bình chọn.'
                    : 'Xác thực bản đồ thật, tối ưu thời gian di chuyển theo nhóm điểm và chuẩn bị 2–3 lựa chọn để nhóm bình chọn.'}
                </p>
              </div>
            </div>
          )}

          {showCuratingError && (
            <div className="rounded-[12px] bg-pureWhite border border-terracotta/40 px-3.5 py-3.5 flex items-start gap-3">
              <AlertCircle className="w-4 h-4 mt-0.5 text-terracotta shrink-0" />
              <div className="space-y-2 min-w-0 flex-1">
                <p className="text-[12.5px] font-semibold text-ink">
                  Chưa tìm được Điểm #{totalAllStops + 1}
                </p>
                <p className="text-[12px] text-graphite leading-relaxed">{curatingError}</p>
                <div className="flex flex-wrap items-center gap-2 pt-0.5">
                  {triggerCurateNext && (
                    <button
                      type="button"
                      onClick={() => triggerCurateNext(activeDayNumber)}
                      className="h-8 px-3 rounded-[8px] bg-navy text-pureWhite text-[12px] font-medium hover:bg-navy/90 inline-flex items-center gap-1.5"
                    >
                      <RefreshCw className="w-3.5 h-3.5" />
                      <span>Thử tìm lại điểm này</span>
                    </button>
                  )}
                  {activeRole === 'host' && onFinalLock && totalAllStops > 0 && (
                    <button
                      type="button"
                      onClick={onFinalLock}
                      className="h-8 px-3 rounded-[8px] bg-moss text-pureWhite text-[12px] font-medium hover:bg-moss/90 inline-flex items-center gap-1.5"
                    >
                      <Lock className="w-3.5 h-3.5" />
                      <span>Khóa lịch</span>
                    </button>
                  )}
                </div>
              </div>
            </div>
          )}

          {isLiveRoom &&
            !isFinalLocked &&
            !showCuratingPlaceholder &&
            !showCuratingError &&
            !hasOpenOverviewLogistics &&
            visibleDayStops.length > 0 &&
            !hasOpenVotingOnCurrentDay &&
            triggerCurateNext && (
              <div className="rounded-[12px] bg-pureWhite border border-[#dfd7c9] px-3.5 py-3 flex flex-wrap items-center justify-between gap-2">
                <p className="text-[12px] text-graphite">
                  {isItineraryComplete
                    ? 'Lịch trình đã đủ các chặng chính. Cả nhóm có thể bàn thêm rồi gọi @TripMate hoặc khóa lịch.'
                    : 'Đã chốt điểm vừa rồi. Cả nhóm bàn thoải mái trong chat rồi tag @TripMate hoặc bấm "Tìm điểm tiếp theo" nhé.'}
                </p>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => triggerCurateNext(activeDayNumber)}
                    className="h-8 px-3 rounded-[8px] bg-navy text-pureWhite text-[12px] font-medium hover:bg-navy/90 inline-flex items-center gap-1.5"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    <span>Tìm điểm tiếp theo</span>
                  </button>
                  {activeRole === 'host' && onFinalLock && totalAllStops > 0 && (
                    <button
                      type="button"
                      onClick={onFinalLock}
                      className="h-8 px-3 rounded-[8px] bg-moss text-pureWhite text-[12px] font-medium hover:bg-moss/90 inline-flex items-center gap-1.5"
                    >
                      <Lock className="w-3.5 h-3.5" />
                      <span>Khóa lịch</span>
                    </button>
                  )}
                </div>
              </div>
            )}
        </div>
      )}
    </div>
  );
};
