import React, { useState } from 'react';
import {
  Utensils,
  Navigation,
  AlertCircle,
  CheckCircle2,
  Compass,
  ArrowRight,
  Calendar,
  Layers,
  Clock,
  ShieldCheck,
  Check,
  Lock,
  History,
  Download,
  Printer,
  RefreshCw,
  CloudRain,
  Plus,
  ThumbsUp,
  ThumbsDown,
  Plane,
  Building2
} from 'lucide-react';
import { Stop, ProposalOption, TripScope, FlightSelection, HotelSelection, Destination, MemberRole } from '../types';

interface TimelinePanelProps {
  planStage: 'empty' | 'proposals' | 'detailed' | 'finalized';
  proposals: ProposalOption[];
  selectedProposalKey: string;
  onSelectProposal: (key: string) => void;
  onVoteProposal: (key: string) => void;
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
  className?: string;
}

export const TimelinePanel: React.FC<TimelinePanelProps> = ({
  planStage,
  proposals,
  selectedProposalKey,
  onSelectProposal,
  onVoteProposal,
  onConfirmProposal,
  onCreateMacroProposals,
  onAddCustomCandidate,
  onReactCandidate,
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
      <div className={`lg:col-span-5 min-h-0 bg-pureWhite rounded-2xl border border-[#dfd7c9] flex flex-col overflow-hidden ${className}`}>
        <div className="px-4 py-3 border-b border-ash bg-pureWhite flex items-center justify-between shrink-0">
          <div>
            <h3 className="text-[14px] font-medium text-ink">Chuẩn bị chuyến đi</h3>
            <p className="text-[12px] text-muted">
              Nhập ý kiến hoặc để trống để @TripMate gợi ý
            </p>
          </div>
          <span className="px-2.5 py-0.5 rounded-full text-[12px] font-medium bg-canvas border border-ash text-muted">
            {readyCount}/{totalReadyMembers} sẵn sàng
          </span>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll p-4 bg-canvas/60 space-y-3.5">
          {activeRole === 'viewer' && (
            <div className="p-3 rounded-xl bg-pureWhite border border-ochre/40 flex flex-wrap items-center justify-between gap-2 text-[12px]">
              <span className="text-ink">
                Đang ở chế độ <strong>Chỉ xem</strong> · Cần được duyệt để tham gia.
              </span>
              {onRequestJoin && (
                <button
                  type="button"
                  onClick={onRequestJoin}
                  className="px-2.5 py-1 rounded-lg bg-navy text-pureWhite font-medium"
                >
                  Xin vào nhóm
                </button>
              )}
            </div>
          )}
          <div className="p-4 rounded-xl bg-pureWhite border border-[#dfd7c9] space-y-3">
            <div>
              <label className="text-[12px] font-medium text-ink block mb-1">
                Muốn đi đâu? <span className="text-muted font-normal">(Để trống nếu chưa biết đi đâu)</span>
              </label>
              <input
                type="text"
                value={prepDest}
                onChange={(e) => setPrepDest(e.target.value)}
                placeholder="Để trống để @TripMate tự gợi ý, hoặc nhập VD: Phố Cổ Hội An, Đà Lạt..."
                className="w-full h-10 px-3 rounded-xl bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label className="text-[12px] font-medium text-ink block mb-1">Thời gian đi (tự nhập)</label>
                <input
                  type="text"
                  value={prepDays}
                  onChange={(e) => setPrepDays(e.target.value)}
                  placeholder="VD: 3 ngày 2 đêm, cuối tuần..."
                  className="w-full h-10 px-3 rounded-xl bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[12px] font-medium text-ink block mb-1">Ngân sách dự kiến</label>
                <input
                  type="text"
                  value={prepBudget}
                  onChange={(e) => setPrepBudget(e.target.value)}
                  placeholder="VD: ~4.5 triệu / người"
                  className="w-full h-10 px-3 rounded-xl bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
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
                className="w-full h-10 px-3 rounded-xl bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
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
                    className={`px-3 py-1.5 rounded-full text-[12px] font-medium border transition-colors ${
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
                className="w-full h-10 px-3 rounded-xl bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>

            <div className="p-3 rounded-xl bg-canvas border border-ash space-y-2.5">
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
                    className={`px-2.5 py-1 rounded-full text-[12px] font-medium border flex items-center gap-1 transition-colors ${
                      isReady
                        ? 'bg-moss/10 border-moss/30 text-moss'
                        : 'bg-pureWhite border-[#dfd7c9] text-muted'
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
                  disabled={activeRole === 'viewer'}
                  onClick={() => handleToggleReady(currentUser)}
                  className={`h-10 rounded-xl text-[13px] font-medium flex items-center justify-center gap-1.5 border transition-colors ${
                    activeRole === 'viewer'
                      ? 'bg-surface border-ash text-muted cursor-not-allowed'
                      : isCurrentUserReady
                      ? 'bg-moss/10 border-moss/40 text-moss hover:bg-moss/15'
                      : 'bg-pureWhite border-navy text-navy hover:bg-surface'
                  }`}
                >
                  <CheckCircle2 className="w-4 h-4" />
                  <span>
                    {activeRole === 'viewer'
                      ? 'Chỉ xem (Không thể chốt)'
                      : isCurrentUserReady
                      ? 'Đã xác nhận sẵn sàng'
                      : 'Xác nhận sẵn sàng'}
                  </span>
                </button>

                <button
                  type="button"
                  disabled={!allMembersReady || activeRole === 'viewer'}
                  onClick={handleCallAgentAfterReady}
                  className={`h-10 rounded-xl text-[13px] font-medium flex items-center justify-center gap-1.5 transition-colors ${
                    allMembersReady && activeRole !== 'viewer'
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

            <p className="text-[11px] text-muted">
              Vé máy bay, tìm giờ bay &amp; lưu ý ăn uống/sức khỏe trao đổi trực tiếp trong khung chat bên trái.
            </p>
          </div>

          {/* Suggested Destinations when destination was left blank */}
          {suggestedDestinations.length > 0 && (
            <div className="space-y-2.5">
              <p className="text-[12px] font-medium text-ink">
                @TripMate nhận thấy nhóm chưa có điểm đến — Chọn 1 nơi gợi ý bên dưới:
              </p>
              {suggestedDestinations.map((dest) => (
                <div
                  key={dest.id}
                  className="p-3 rounded-xl bg-pureWhite border border-[#dfd7c9] flex items-start gap-3"
                >
                  <img
                    src={dest.image}
                    alt={dest.name}
                    className="w-20 h-16 rounded-lg object-cover shrink-0 border border-ash"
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
                        className="mt-2 h-8 px-3 rounded-lg bg-navy text-pureWhite text-[12px] font-medium"
                      >
                        Chọn nơi này &amp; Lên lịch
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          <p className="text-[12px] text-muted text-center">
            Hoặc nhắn tự nhiên ở khung chat bên trái và nhấn <strong className="text-ink font-medium">Chạy bước tiếp</strong> để xem nhóm Hội An bàn bạc.
          </p>
        </div>
      </div>
    );
  }

  // VIEW 2: MACRO PROPOSALS VOTING (Consensus Stage 1)
  if (planStage === 'proposals') {
    const totalMembers = 3;
    const leadingProp = proposals.reduce(
      (prev, current) => ((current.votes?.length || 0) > (prev.votes?.length || 0) ? current : prev),
      proposals[0]
    );
    const leadingVotes = leadingProp.votes?.length || 0;
    const leadingPercent = Math.round((leadingVotes / totalMembers) * 100);
    const isQuorumReached = leadingVotes >= 2;

    return (
      <div className={`lg:col-span-5 min-h-0 bg-pureWhite rounded-2xl border border-[#dfd7c9] flex flex-col overflow-hidden ${className}`}>
        <div className="px-4 py-3 border-b border-ash bg-pureWhite shrink-0">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h3 className="text-[14px] font-medium text-ink">Chọn hướng đi chính cho chuyến đi</h3>
              <p className="text-[12px] text-muted">
                Cả nhóm xem giới thiệu từng hướng rồi chọn hướng phù hợp nhất để mở chi tiết từng ngày.
              </p>
            </div>
            <span className="px-2.5 py-0.5 rounded-full text-[12px] font-medium bg-surface border border-ash text-ink shrink-0">
              3 gợi ý
            </span>
          </div>

          <div className="mt-2.5 pt-2 border-t border-ash space-y-1.5">
            <div className="flex items-center justify-between text-[12px]">
              <span className="font-medium text-graphite">Mức độ đồng ý:</span>
              <span className={`font-mono font-medium ${isQuorumReached ? 'text-moss' : 'text-terracotta'}`}>
                {leadingVotes}/{totalMembers} ({leadingPercent}%) chọn {leadingProp.title}
              </span>
            </div>
            <div className="w-full h-1.5 bg-ash rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-500 ${isQuorumReached ? 'bg-moss' : 'bg-ochre'}`}
                style={{ width: `${leadingPercent}%` }}
              ></div>
            </div>
          </div>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll p-3 space-y-3 bg-canvas/60">
          {proposals.map((prop) => {
            const isSelected = selectedProposalKey === prop.key;
            const hasUserVoted = prop.votes?.includes(currentUser);

            return (
              <div
                key={prop.key}
                onClick={() => onSelectProposal(prop.key)}
                className={`p-3.5 rounded-xl border transition-colors cursor-pointer ${
                  isSelected
                    ? 'border-navy bg-pureWhite'
                    : 'border-[#dfd7c9] hover:border-navy/40 bg-pureWhite'
                }`}
              >
                {prop.image && (
                  <div className="mb-2.5 h-28 w-full rounded-lg overflow-hidden bg-surface border border-ash">
                    <img src={prop.image} alt={prop.title} className="w-full h-full object-cover" />
                  </div>
                )}
                <div className="flex items-center justify-between gap-2 mb-1.5">
                  <div className="flex items-center gap-2 min-w-0">
                    <span
                      className={`w-5 h-5 rounded-full font-mono text-[11px] font-medium flex items-center justify-center shrink-0 ${
                        isSelected ? 'bg-navy text-pureWhite' : 'bg-surface text-ink'
                      }`}
                    >
                      {prop.key}
                    </span>
                    <h4 className="text-[14px] font-medium text-ink truncate">{prop.title}</h4>
                  </div>
                  <span className="px-2.5 py-0.5 rounded-full text-[11px] bg-surface border border-ash text-graphite shrink-0">
                    {prop.tag}
                  </span>
                </div>

                <p className="text-[11px] text-graphite">{prop.vibe}</p>

                {prop.daysOverview && (
                  <div className="mt-2.5 pt-2 border-t border-ash/60 space-y-1.5">
                    {prop.daysOverview.map((d) => (
                      <div key={d.day} className="text-[10px] text-graphite flex items-start gap-1.5">
                        <Calendar className="w-3 h-3 text-ochre shrink-0 mt-0.5" />
                        <div>
                          <strong className="text-ink">{d.title}: </strong>
                          <span className="text-muted">{d.desc}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                <div className="mt-3 pt-2.5 border-t border-ash/60 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="text-[10px] font-mono font-bold text-navy block">{prop.estCost}</span>
                    {prop.totalTripEst && <span className="text-[9px] text-muted">{prop.totalTripEst}</span>}
                  </div>

                  <div className="flex items-center gap-2">
                    {prop.votes && prop.votes.length > 0 && (
                      <span className="text-[10px] text-moss font-semibold">
                        {prop.votes.join(', ')} ({prop.votes.length}/3)
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onVoteProposal(prop.key);
                      }}
                      className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-all flex items-center gap-1 shadow-xs ${
                        hasUserVoted
                          ? 'bg-moss text-pureWhite'
                          : 'bg-pureWhite border border-navy text-navy hover:bg-navy/5'
                      }`}
                    >
                      {hasUserVoted && <Check className="w-3.5 h-3.5" />}
                      <span>{hasUserVoted ? 'Đã Bỏ Phiếu' : `Bỏ Phiếu ${prop.key}`}</span>
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        <div
          className={`p-3 border-t flex flex-wrap items-center justify-between gap-2 transition-colors ${
            isQuorumReached ? 'bg-moss/10 border-moss/30' : 'bg-surface border-ash'
          }`}
        >
          <div>
            <div className="text-xs font-bold text-ink flex items-center gap-1.5">
              <ShieldCheck className={`w-4 h-4 ${isQuorumReached ? 'text-moss' : 'text-muted'}`} />
              <span>Chốt khung chính (Đồng thuận Vòng 1)</span>
            </div>
            <p className="text-[10px] text-graphite">
              {activeRole !== 'host'
                ? 'Chỉ Trưởng nhóm có quyền bấm Chốt Khung Chính.'
                : isQuorumReached
                ? `Đã đạt ${leadingVotes}/3 phiếu. Sẵn sàng chốt khung để mở lịch chi tiết.`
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
  return (
    <div className={`lg:col-span-5 min-h-0 bg-pureWhite rounded-2xl border border-[#dfd7c9] flex flex-col overflow-hidden ${className}`}>
      {/* Header Tabs + Version Status Bar — Editorial Underline Tabs aligned with Landing Page */}
      <div className="px-4 pt-3 pb-2.5 border-b border-ash bg-pureWhite space-y-2.5 shrink-0">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-ash pb-1">
          <div className="flex items-center gap-4 overflow-x-auto no-scrollbar">
            <button
              type="button"
              onClick={() => setActiveDayTab('overview')}
              className={`pb-2 text-[13px] transition-colors flex items-center gap-1.5 shrink-0 border-b-2 -mb-[5px] ${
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
              className={`pb-2 text-[13px] transition-colors flex items-center gap-1.5 shrink-0 border-b-2 -mb-[5px] ${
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
                  className={`pb-2 text-[13px] transition-colors shrink-0 border-b-2 -mb-[5px] ${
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
                  className={`pb-2 text-[13px] transition-colors shrink-0 border-b-2 -mb-[5px] ${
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

          <button
            type="button"
            onClick={onOpenHistory}
            className="h-7 px-2.5 mb-1 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12px] font-medium text-ink hover:bg-surface flex items-center gap-1 shrink-0"
          >
            <History className="w-3.5 h-3.5 text-navy" />
            <span>Lịch sử</span>
          </button>
        </div>

        {/* Lock / Export Action Bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 text-[12px]">
          {isFinalLocked ? (
            <>
              <span className="font-medium text-moss flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4" />
                <span>{planVersionLabel.includes('Bản 3') || planVersionLabel.includes('v3') || planVersionLabel.includes('mưa') ? 'Đã cập nhật điểm trú mưa 15:30' : 'Đã khóa lịch trình cuối'}</span>
              </span>
              <div className="flex items-center gap-1.5">
                {onExportPdf && (
                  <button
                    type="button"
                    onClick={onExportPdf}
                    className="px-2.5 py-1 rounded-lg bg-pureWhite border border-[#dfd7c9] text-ink font-medium hover:bg-surface flex items-center gap-1 text-[12px]"
                  >
                    <Printer className="w-3.5 h-3.5" /> Xuất PDF
                  </button>
                )}
                {onExportIcs && (
                  <button
                    type="button"
                    onClick={onExportIcs}
                    className="px-2.5 py-1 rounded-lg bg-navy text-pureWhite font-medium hover:bg-navy/90 flex items-center gap-1 text-[12px]"
                  >
                    <Download className="w-3.5 h-3.5" /> Lưu lịch (.ics)
                  </button>
                )}
              </div>
            </>
          ) : (
            <>
              <span className="text-graphite">
                Chọn xong các điểm có thể <strong className="text-ink font-medium">Khóa lịch trình</strong> trước giờ đi.
              </span>
              {onFinalLock && (
                <button
                  type="button"
                  disabled={activeRole !== 'host'}
                  onClick={onFinalLock}
                  className={`px-3 py-1 rounded-lg text-[12px] font-medium flex items-center gap-1 ${
                    activeRole === 'host'
                      ? 'bg-moss text-pureWhite hover:bg-moss/90'
                      : 'bg-surface border border-ash text-muted cursor-not-allowed'
                  }`}
                >
                  <Lock className="w-3.5 h-3.5" />
                  <span>{activeRole === 'host' ? 'Khóa lịch trình' : 'Chỉ Trưởng nhóm khóa'}</span>
                </button>
              )}
            </>
          )}
        </div>
      </div>

      {/* OVERVIEW TAB */}
      {activeDayTab === 'overview' ? (
        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll p-4 space-y-3 bg-canvas/60">
          <div className="p-3.5 rounded-xl bg-pureWhite border border-[#dfd7c9] space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="px-2.5 py-0.5 rounded-full text-[12px] font-medium bg-moss/10 text-moss inline-flex items-center gap-1">
                <CheckCircle2 className="w-3.5 h-3.5" /> Đã chọn hướng Phố Cổ
              </span>
              <span className="text-[12px] font-mono text-muted">~3.2tr ăn chơi / ng</span>
            </div>
            <h3 className="text-sm font-bold text-ink">{tripTitle}</h3>
            <p className="text-[13px] text-graphite leading-relaxed">
              Các điểm ăn uống và tham quan đều được xếp gần nhau dễ đi bộ, có sẵn phần chay không cay và phương án có mái che khi trời mưa.
            </p>
          </div>

          {flightInfo && (
            <div className="p-3.5 rounded-xl bg-pureWhite border border-[#dfd7c9] flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <div className="w-8 h-8 rounded-lg bg-surface border border-ash text-navy flex items-center justify-center shrink-0">
                  <Plane className="w-4 h-4" />
                </div>
                <div className="min-w-0">
                  <span className="text-[12px] font-medium text-ink block truncate">
                    Vé máy bay: {flightInfo.fromCity} → {flightInfo.toAirport}
                  </span>
                  <span className="text-[11px] text-muted block truncate">
                    Đi {flightInfo.departDate} ({flightInfo.departFlight}) · Về {flightInfo.returnDate} ({flightInfo.returnFlight})
                  </span>
                </div>
              </div>
              <span className="text-[12px] font-mono font-medium text-moss shrink-0">{flightInfo.estPrice}</span>
            </div>
          )}

          {hotelInfo && (
            <div className="p-3.5 rounded-xl bg-pureWhite border border-[#dfd7c9] flex items-center justify-between gap-3">
              <div className="flex items-center gap-2.5 min-w-0">
                <div className="w-8 h-8 rounded-lg bg-surface border border-ash text-moss flex items-center justify-center shrink-0">
                  <Building2 className="w-4 h-4" />
                </div>
                <div className="min-w-0">
                  <span className="text-[12px] font-medium text-ink block truncate">
                    Lưu trú: {hotelInfo.name} ({hotelInfo.distanceToCenter})
                  </span>
                  <span className="text-[11px] text-muted block truncate">
                    {hotelInfo.area} · Nhận {hotelInfo.checkIn} – Trả {hotelInfo.checkOut} · {hotelInfo.amenities.join(', ')}
                  </span>
                </div>
              </div>
              <span className="text-[12px] font-mono font-medium text-navy shrink-0">{hotelInfo.perPersonEst}</span>
            </div>
          )}

          <div className="p-3.5 rounded-xl bg-pureWhite border border-[#dfd7c9] flex items-center justify-between gap-3">
            <div>
              <span className="text-[12px] font-medium text-moss block">Bình chọn từng quán</span>
              <h4 className="text-[13px] font-medium text-ink mt-0.5">Mở Ngày 1 để bỏ phiếu các điểm dừng</h4>
            </div>
            <button
              type="button"
              onClick={() => setActiveDayTab('day1')}
              className="h-9 px-3 rounded-xl text-[12px] font-medium bg-navy text-pureWhite hover:bg-navy/90 flex items-center gap-1 shrink-0"
            >
              <span>Xem Ngày 1</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="space-y-2.5">
            <div
              onClick={() => setActiveDayTab('day1')}
              className="p-3.5 rounded-xl bg-pureWhite border border-[#dfd7c9] hover:border-navy/50 cursor-pointer transition-colors"
            >
              <div className="flex items-center justify-between mb-1">
                <span className="text-[13px] font-medium text-ink">Ngày 1 · Di sản &amp; Phố Đèn Lồng</span>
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
                  className="p-3.5 rounded-xl bg-pureWhite border border-[#dfd7c9] hover:border-navy/50 cursor-pointer transition-colors"
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-[13px] font-medium text-ink">Ngày 2 · Rừng Dừa, Trà Quế &amp; Biển An Bàng</span>
                    <span className="text-[12px] font-mono text-navy">{day2Count}/{totalDay2} điểm</span>
                  </div>
                  <p className="text-[12px] text-graphite">
                    Thuyền thúng Cẩm Thanh → Làng rau Trà Quế (Chay &amp; Gà) → Hoàng hôn biển An Bàng.
                  </p>
                </div>

                <div
                  onClick={() => setActiveDayTab('day3')}
                  className="p-3.5 rounded-xl bg-pureWhite border border-[#dfd7c9] hover:border-navy/50 cursor-pointer transition-colors"
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-[13px] font-medium text-ink">Ngày 3 · Làng Gốm Thanh Hà &amp; Trở Về</span>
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
        /* DETAILED DAY STOPS LIST */
        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll p-3 space-y-3.5 bg-canvas/55">
          <div className="flex items-center justify-between px-1 text-[11px]">
            <button
              type="button"
              onClick={() => setActiveDayTab('overview')}
              className="text-navy font-bold hover:underline"
            >
              ← Tổng quan lịch trình
            </button>
            <span className="text-muted font-mono">
              {activeDayTab === 'day1' && `Ngày 1: ${stops.length}/${totalDay1} chặng`}
              {activeDayTab === 'day2' && `Ngày 2: ${stops.length}/${totalDay2} chặng`}
              {activeDayTab === 'day3' && `Ngày 3: ${stops.length}/${totalDay3} chặng`}
            </span>
          </div>

          {stops.map((stop, index) => {
            const isActive = stop.id === activeStopId;
            const isSkipped = stop.status === 'SKIPPED_ON_TRIP';
            const isAdapted = stop.status === 'ADAPTED_ON_TRIP';
            const isProposalActive = stop.votesDown >= 2 && !stop.isSwapped && !isSkipped;

            return (
              <div key={stop.id} className="relative">
                {/* Transit Connector */}
                {stop.transitFromPrev && (
                  <div className="my-2 ml-5 pl-3.5 border-l-2 border-dashed border-ash py-1 flex flex-wrap items-center gap-2 text-[12px] text-muted">
                    <Navigation className="w-3.5 h-3.5 text-navy rotate-90 shrink-0" />
                    <span>{stop.transitFromPrev.mode}</span>
                    <span className="font-mono font-medium text-ink">
                      ({stop.transitFromPrev.distance} · {stop.transitFromPrev.duration})
                    </span>
                    {stop.transitFromPrev.haversineOk ? (
                      <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-moss/10 text-moss">
                        Đi bộ gần
                      </span>
                    ) : (
                      <span className="px-2 py-0.5 rounded-full text-[11px] bg-surface border border-ash text-graphite">
                        Chặng ngoài phố cổ
                      </span>
                    )}
                  </div>
                )}

                {/* Stop Card */}
                <div
                  onClick={() => setActiveStopId(stop.id)}
                  className={`p-3.5 rounded-xl border transition-colors cursor-pointer ${
                    isSkipped
                      ? 'bg-surface/60 border-terracotta/30 opacity-75'
                      : isAdapted
                      ? 'bg-moss/5 border-moss'
                      : isActive
                      ? 'border-navy bg-pureWhite'
                      : 'border-[#dfd7c9] hover:border-navy/40 bg-pureWhite'
                  }`}
                >
                  {/* Top Metadata Line */}
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span
                        className={`w-5 h-5 rounded-full font-mono text-[11px] font-medium flex items-center justify-center ${
                          isSkipped ? 'bg-muted text-pureWhite' : isAdapted ? 'bg-moss text-pureWhite' : 'bg-navy text-pureWhite'
                        }`}
                      >
                        {index + 1}
                      </span>
                      <span className="font-mono text-[12px] font-medium text-ink">{stop.time}</span>
                      {!isAdapted && !isSkipped && (
                        <span className="px-2 py-0.5 text-[11px] font-medium rounded-full bg-canvas border border-ash text-graphite">
                          {stop.categoryTag}
                        </span>
                      )}
                      {isSkipped && (
                        <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-terracotta/15 text-terracotta flex items-center gap-1">
                          <CloudRain className="w-3 h-3" /> Bỏ qua do mưa 15:30
                        </span>
                      )}
                      {isAdapted && (
                        <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium bg-moss text-pureWhite flex items-center gap-1">
                          <ShieldCheck className="w-3 h-3" /> Điểm thay thế có mái che (Bản 3)
                        </span>
                      )}
                      {stop.status === 'FINALIZED_LOCKED' && !isAdapted && !isSkipped && (
                        <span className="px-2 py-0.5 rounded-full text-[11px] font-mono bg-surface border border-ash text-navy">
                          Đã chốt Bản 2
                        </span>
                      )}
                    </div>
                    <span className="font-mono text-[12px] text-muted font-medium shrink-0">{stop.cost}</span>
                  </div>

                  {/* Title & Progressive Disclosure Desc (visible on click or hover) */}
                  <div className="group/stop">
                    <div className="flex items-start justify-between gap-2">
                      <h4 className={`text-[14px] font-medium leading-snug ${isSkipped ? 'line-through text-terracotta' : 'text-ink'}`}>
                        {stop.name}
                      </h4>
                      {!isActive && !isAdapted && !isSkipped && (
                        <span className="text-[11px] text-muted shrink-0 group-hover/stop:text-navy">
                          Chi tiết
                        </span>
                      )}
                    </div>

                    {(isActive || isAdapted || isSkipped || !stop.isSlotConfirmed) && (
                      <p className="mt-1 text-[13px] text-graphite leading-relaxed">{stop.desc}</p>
                    )}

                    {/* Subtle hover summary when collapsed */}
                    {!isActive && stop.isSlotConfirmed && !isAdapted && !isSkipped && (
                      <p className="hidden group-hover/stop:block mt-1 text-[12px] text-muted leading-snug">
                        {stop.desc}
                      </p>
                    )}
                  </div>

                  {/* Agent live update banner in middle panel */}
                  {stop.agentUpdateNote && (
                    <div className="mt-2 p-2.5 rounded-xl bg-surface border border-[#dfd7c9] text-[12px] text-ink">
                      <strong className="text-navy font-medium">@TripMate: </strong>
                      {stop.agentUpdateNote.replace(/^@TripMate đã ghi nhận /, '')}
                    </div>
                  )}

                  {isAdapted && stop.replacedFromName && (
                    <div className="mt-2 p-2 rounded-lg bg-moss/10 border border-moss/30 text-[11px] text-moss">
                      <strong>Bản 2 → Bản 3:</strong> {stop.adaptationReason || `Thay cho ${stop.replacedFromName} để tránh mưa lớn.`}
                    </div>
                  )}

                  {stop.image && (isActive || isAdapted) && (
                    <div className="mt-2.5 relative h-28 w-full rounded-lg overflow-hidden bg-surface border border-ash/50">
                      <img src={stop.image} alt={stop.name} className="w-full h-full object-cover" />
                    </div>
                  )}

                  {isProposalActive && (
                    <div className="mt-2.5 p-2 rounded-lg bg-ochre/10 border border-ochre/30 text-[11px] text-ink flex items-start gap-1.5">
                      <AlertCircle className="w-4 h-4 text-ochre shrink-0 mt-0.5" />
                      <span>
                        <strong>{stop.votesDown}/3 phiếu đề xuất đổi:</strong> thêm 1 phiếu hoặc mở Rổ dự phòng.
                      </span>
                    </div>
                  )}

                  {/* Candidates Voting (shown cleanly when open or when active) */}
                  {((stop.candidates && stop.candidates.length > 0) || onAddCustomCandidate) && !isSkipped && !isAdapted && (!stop.isSlotConfirmed || isActive) && (
                    <div className="mt-2.5 pt-2.5 border-t border-ash">
                      {stop.isSlotConfirmed ? (
                        <div className="flex items-center justify-between gap-2 text-[12px] text-moss font-medium">
                          <span className="inline-flex items-center gap-1.5">
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            Đã chốt điểm dừng này
                          </span>
                          <span className="text-[11px] text-muted font-normal">{stop.address}</span>
                        </div>
                      ) : (
                        <div className="space-y-2">
                          {stop.candidates && stop.candidates.length > 0 && (
                            <>
                              <div className="flex items-center justify-between text-[12px]">
                                <span className="font-medium text-ink">
                                  Chọn phương án ({stop.candidates.length})
                                </span>
                              </div>

                              <div className="space-y-2">
                                {stop.candidates.map((cand) => {
                                  const isWinning = stop.selectedCandidateId
                                    ? stop.selectedCandidateId === cand.id
                                    : stop.name === cand.name;
                                  const hasVoted = cand.votes?.includes(currentUser);

                                  return (
                                    <div
                                      key={cand.id}
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        onVoteCandidate?.(stop.id, cand.id);
                                      }}
                                      className={`group/cand p-2.5 rounded-xl border text-left transition-colors cursor-pointer flex items-start gap-2.5 ${
                                        isWinning
                                          ? 'bg-surface border-navy'
                                          : 'bg-canvas border-ash hover:border-navy/40'
                                      }`}
                                    >
                                      {cand.image && (
                                        <img
                                          src={cand.image}
                                          alt={cand.name}
                                          className="w-14 h-12 rounded-lg object-cover shrink-0 border border-ash bg-surface"
                                        />
                                      )}
                                      <div className="flex-1 min-w-0">
                                        <div className="flex items-center justify-between gap-2">
                                          <div className="flex items-center gap-1.5 min-w-0">
                                            <span className="text-[13px] font-medium text-ink truncate">{cand.name}</span>
                                            {cand.matchedDesire && (
                                              <span className="px-2 py-0.5 rounded-full bg-moss/10 text-moss text-[11px] font-medium shrink-0">
                                                Hợp {cand.matchedDesire.member}
                                              </span>
                                            )}
                                          </div>
                                          <span className="text-[11px] font-mono text-muted shrink-0">{cand.cost}</span>
                                        </div>
                                        <p className={`text-[12px] text-graphite leading-snug mt-0.5 ${isWinning ? 'block' : 'hidden group-hover/cand:block'}`}>
                                          {cand.desc}
                                        </p>
                                        <div className="mt-2 pt-1.5 border-t border-ash flex flex-wrap items-center justify-between gap-2 text-[11px]">
                                          <span className="text-muted">
                                            {cand.votes.length > 0 ? `${cand.votes.join(', ')} thích` : 'Chưa có người chọn'}
                                            {cand.dislikes && cand.dislikes.length > 0 ? ` · ${cand.dislikes.join(', ')} không thích` : ''}
                                          </span>
                                          <div className="flex items-center gap-1.5">
                                            <button
                                              type="button"
                                              onClick={(e) => {
                                                e.stopPropagation();
                                                onReactCandidate
                                                  ? onReactCandidate(stop.id, cand.id, 'like')
                                                  : onVoteCandidate?.(stop.id, cand.id);
                                              }}
                                              className={`px-2.5 py-1 rounded-lg text-[11px] font-medium inline-flex items-center gap-1 transition-colors ${
                                                hasVoted
                                                  ? 'bg-moss text-pureWhite'
                                                  : 'bg-pureWhite border border-[#dfd7c9] text-ink hover:bg-surface'
                                              }`}
                                            >
                                              <ThumbsUp className="w-3 h-3" />
                                              <span>{hasVoted ? 'Đã thích' : 'Thích'}</span>
                                            </button>
                                            {onReactCandidate && (
                                              <button
                                                type="button"
                                                onClick={(e) => {
                                                  e.stopPropagation();
                                                  onReactCandidate(stop.id, cand.id, 'dislike');
                                                }}
                                                className={`px-2.5 py-1 rounded-lg text-[11px] font-medium inline-flex items-center gap-1 transition-colors ${
                                                  cand.dislikes?.includes(currentUser)
                                                    ? 'bg-terracotta text-pureWhite'
                                                    : 'bg-pureWhite border border-[#dfd7c9] text-graphite hover:text-terracotta'
                                                }`}
                                                title="Báo @TripMate không thích phương án này để đổi gợi ý"
                                              >
                                                <ThumbsDown className="w-3 h-3" />
                                                <span>Không thích</span>
                                              </button>
                                            )}
                                          </div>
                                        </div>
                                      </div>
                                    </div>
                                  );
                                })}
                              </div>
                            </>
                          )}

                          {/* User Feedback / Custom Suggestion -> AI Reviews & Adds Option */}
                          {onAddCustomCandidate && (
                            addingForStopId === stop.id ? (
                              <div
                                onClick={(e) => e.stopPropagation()}
                                className="p-3 rounded-xl bg-canvas border border-[#dfd7c9] space-y-2"
                              >
                                <p className="text-[12px] font-medium text-ink">
                                  Góp ý, nhận xét các quán trên hoặc tự đề xuất quán bạn thích để @TripMate xem xét:
                                </p>
                                <div className="flex items-center gap-2">
                                  <input
                                    type="text"
                                    value={customName}
                                    onChange={(e) => setCustomName(e.target.value)}
                                    placeholder="VD: Muốn quán gần sông hơn, hoặc thử Cơm Gà Bà Buội..."
                                    className="flex-1 h-9 px-3 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12px] text-ink focus:outline-none focus:border-navy"
                                  />
                                  <button
                                    type="button"
                                    onClick={() => {
                                      if (!customName.trim()) return;
                                      onAddCustomCandidate(stop.id, {
                                        name: customName,
                                        desc: '',
                                        cost: '',
                                      });
                                      setCustomName('');
                                      setAddingForStopId(null);
                                    }}
                                    className="h-9 px-3 rounded-lg bg-navy text-pureWhite text-[12px] font-medium shrink-0"
                                  >
                                    Gửi @TripMate xem xét
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setAddingForStopId(null)}
                                    className="h-9 px-2.5 rounded-lg bg-pureWhite border border-ash text-[12px] text-graphite shrink-0"
                                  >
                                    Hủy
                                  </button>
                                </div>
                              </div>
                            ) : (
                              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setAddingForStopId(stop.id);
                                  }}
                                  className="h-8 px-2.5 rounded-lg bg-canvas border border-[#dfd7c9] text-[12px] font-medium text-ink hover:bg-surface inline-flex items-center gap-1"
                                >
                                  <Plus className="w-3.5 h-3.5" />
                                  <span>Góp ý / Đề xuất quán khác cho @TripMate</span>
                                </button>

                                {onConfirmStop && (
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      onConfirmStop(stop.id);
                                    }}
                                    disabled={activeRole !== 'host'}
                                    className={`h-8 px-3 rounded-lg text-[12px] font-medium flex items-center gap-1 ${
                                      activeRole === 'host'
                                        ? 'bg-navy text-pureWhite hover:bg-navy/90'
                                        : 'bg-surface border border-ash text-muted cursor-not-allowed'
                                    }`}
                                  >
                                    <Check className="w-3.5 h-3.5" />
                                    <span>{activeRole === 'host' ? 'Chốt điểm này' : 'Chỉ Trưởng nhóm chốt'}</span>
                                  </button>
                                )}
                              </div>
                            )
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Footer Actions (NO like/heart/dislike spam — only Backup Pool & Menu) */}
                  {((stop.backupPool || stop.backupOption) && !isSkipped) || (stop.dishes && stop.dishes.length > 0) ? (
                    <div className="mt-3 pt-2.5 border-t border-ash flex flex-wrap items-center justify-end gap-2">
                      {(stop.backupPool || stop.backupOption) && !isSkipped && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpenBackupModal(stop);
                          }}
                          className="h-8 px-2.5 rounded-lg text-[12px] font-medium text-navy bg-surface border border-[#dfd7c9] hover:bg-ash/50 flex items-center gap-1"
                        >
                          <RefreshCw className="w-3.5 h-3.5" />
                          <span>Rổ dự phòng</span>
                        </button>
                      )}

                      {stop.dishes && stop.dishes.length > 0 && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpenFoodModal(stop);
                          }}
                          className="h-8 px-2.5 rounded-lg text-[12px] font-medium text-ink bg-canvas border border-[#dfd7c9] hover:bg-surface flex items-center gap-1"
                        >
                          <Utensils className="w-3.5 h-3.5 text-terracotta" />
                          <span>Thực đơn</span>
                        </button>
                      )}
                    </div>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
