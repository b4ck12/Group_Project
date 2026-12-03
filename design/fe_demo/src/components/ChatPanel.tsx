import React, { useRef, useEffect, useState } from 'react';
import {
  Send,
  CheckCircle2,
  AtSign,
  Play,
  Pause,
  RotateCcw,
  ArrowRight,
  CloudRain,
  Filter,
  Plane,
  Building2,
  Check,
  ChevronRight
} from 'lucide-react';
import { AgentFlightOption, AgentHotelOption, ChatMessage, MemberRole, ProposalOption } from '../types';
import { DemoStep, DEMO_SCENARIO_STEPS } from '../data/mockData';
import { PaneHeaderContext, PaneHeaderControls, PaneHeaderTitleGroup } from './WorkspaceDock';

interface ChatPanelProps {
  messages: ChatMessage[];
  inputMsg: string;
  setInputMsg: (v: string) => void;
  isConciergeTyping: boolean;
  agentLiveStatus?: string;
  showAgentTrace?: boolean;
  onSendChat: (e: React.FormEvent) => void;
  onSendPrompt: (text: string) => void;
  onApplyOption: (opt: ProposalOption) => void;
  onSelectFlightOption?: (opt: AgentFlightOption) => void;
  onSelectHotelOption?: (opt: AgentHotelOption) => void;
  currentStepIndex: number;
  nextStep: DemoStep | null;
  onExecuteNextStep: () => void;
  onResetDemo: () => void;
  isAutoPlaying: boolean;
  onToggleAutoPlay: () => void;
  activeRole?: MemberRole;
  onRequestJoin?: () => void;
  onTestMissingFilter?: () => void;
  onTriggerRainAdaptation?: () => void;
  tokenBalance?: number;
  onOpenBilling?: () => void;
  dockHeader?: PaneHeaderContext;
  className?: string;
}

const AGENT_PROMPT_CHIPS = [
  '@TripMate Tìm vé máy bay',
  '@TripMate Tìm khách sạn',
  '@TripMate Tính giờ đi hợp lý?',
  '@TripMate Ghi nhận lưu ý nhóm',
  '@TripMate Mưa 15:30 đổi điểm!',
];

const getInitials = (name: string) => {
  if (name.includes('Minh')) return { code: 'MN', cls: 'bg-[#d8e8dc] text-[#1d4b37]' };
  if (name.includes('Huyền')) return { code: 'HY', cls: 'bg-[#d9e6f0] text-[#1b3f63]' };
  if (name.includes('An')) return { code: 'AN', cls: 'bg-[#f1dcd5] text-[#7c341f]' };
  return { code: 'TM', cls: 'bg-surface border border-[#dfd7c9] text-navy' };
};

export const ChatPanel: React.FC<ChatPanelProps> = ({
  messages,
  inputMsg,
  setInputMsg,
  isConciergeTyping,
  agentLiveStatus = 'Đang đọc ngữ cảnh nhóm & lọc phương án phù hợp...',
  showAgentTrace = true,
  onSendChat,
  onSendPrompt,
  onApplyOption,
  onSelectFlightOption,
  onSelectHotelOption,
  currentStepIndex,
  nextStep,
  onExecuteNextStep,
  onResetDemo,
  isAutoPlaying,
  onToggleAutoPlay,
  activeRole = 'host',
  onRequestJoin,
  onTestMissingFilter,
  onTriggerRainAdaptation,
  tokenBalance,
  onOpenBilling,
  dockHeader,
  className = ''
}) => {
  const chatEndRef = useRef<HTMLDivElement>(null);
  const [expandedTraces, setExpandedTraces] = useState<Record<number, boolean>>({});
  const [expandedChatOpts, setExpandedChatOpts] = useState<Record<string, boolean>>({});

  const toggleTrace = (id: number) =>
    setExpandedTraces((prev) => ({ ...prev, [id]: !prev[id] }));
  const toggleChatOpt = (key: string) =>
    setExpandedChatOpts((prev) => ({ ...prev, [key]: !prev[key] }));

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [messages, isConciergeTyping]);

  const insertAgentTag = () => {
    if (!inputMsg.includes('@TripMate')) {
      setInputMsg(`@TripMate ${inputMsg}`);
    }
  };

  const renderMessageContent = (text: string) => {
    if (!text.includes('@TripMate') && !text.includes('@agent')) return text;

    const parts = text.split(/(@TripMate|@agent)/g);
    return parts.map((part, i) =>
      part === '@TripMate' || part === '@agent' ? (
        <span
          key={i}
          className="inline-flex items-center px-1.5 py-0.5 rounded bg-navy/10 text-navy font-medium text-[12px] mx-0.5"
        >
          @TripMate
        </span>
      ) : (
        part
      )
    );
  };

  const completedSteps = Math.min(currentStepIndex - 1, DEMO_SCENARIO_STEPS.length);
  const progressPct = Math.round((completedSteps / DEMO_SCENARIO_STEPS.length) * 100);

  return (
    <div
      className={`h-full w-full min-h-0 bg-pureWhite flex flex-col overflow-hidden ${className}`}
    >
      {/* Unified 48px Pane Header */}
      <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
        <PaneHeaderTitleGroup
          ctx={dockHeader}
          title={<h3 className="text-[14px] font-semibold text-ink truncate">Thảo luận nhóm</h3>}
          badge={
            <span className="text-[12px] text-muted shrink-0">
              · 3 người
            </span>
          }
        />

        <div className="flex items-center gap-2 shrink-0">
          <div className="hidden sm:flex -space-x-1.5 shrink-0">
            <span className="w-6 h-6 rounded-full bg-[#f1dcd5] text-[#7c341f] border-2 border-pureWhite text-[10px] font-medium flex items-center justify-center" title="An (Trưởng phòng)">
              AN
            </span>
            <span className="w-6 h-6 rounded-full bg-[#d8e8dc] text-[#1d4b37] border-2 border-pureWhite text-[10px] font-medium flex items-center justify-center" title="Minh (Thành viên)">
              MN
            </span>
            <span className="w-6 h-6 rounded-full bg-[#d9e6f0] text-[#1b3f63] border-2 border-pureWhite text-[10px] font-medium flex items-center justify-center" title="Huyền (Thành viên)">
              HY
            </span>
          </div>
          <PaneHeaderControls ctx={dockHeader} />
        </div>
      </div>

      {/* Scrollable Chat Messages Feed — Calm 2-size typography, collapsible details, zero line noise */}
      <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-4 py-4 space-y-4 bg-pureWhite">
        {messages.map((m) => {
          if (m.isSystemEvent) {
            return (
              <div
                key={m.id}
                className="py-2 px-3 rounded-[8px] bg-moss/10 text-moss text-[12.5px] flex items-center gap-2"
              >
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span className="font-medium leading-snug">{m.text}</span>
              </div>
            );
          }

          const isAgent = m.sender === 'concierge';
          const isUser = m.sender === 'user';
          const badge = getInitials(m.name);
          const isTraceOpen = Boolean(expandedTraces[m.id]);

          return (
            <div key={m.id} className={`flex flex-col ${isUser ? 'items-end' : 'items-start'}`}>
              <div className="flex items-center gap-1.5 mb-1">
                {!isUser && (
                  <span className={`w-5 h-5 rounded-full text-[10px] font-semibold flex items-center justify-center ${badge.cls}`}>
                    {badge.code}
                  </span>
                )}
                <span className="text-[12.5px] font-semibold text-ink">
                  {isAgent ? '@TripMate' : m.name}
                </span>
                <span className="text-[12px] text-muted">{m.time}</span>
              </div>

              <div
                className={`max-w-[94%] px-3.5 py-2.5 rounded-[10px] text-[13.5px] leading-[1.55] ${
                  isUser
                    ? 'bg-surface text-ink'
                    : isAgent
                    ? 'bg-canvas text-ink'
                    : 'bg-canvas text-ink'
                }`}
              >
                <p>{renderMessageContent(m.text)}</p>

                {/* Collapsible Agent Activity Trace (hidden until clicked -> keeps chat clean) */}
                {isAgent && showAgentTrace && m.agentTrace && m.agentTrace.length > 0 && (
                  <div className="mt-2">
                    <button
                      type="button"
                      onClick={() => toggleTrace(m.id)}
                      className="inline-flex items-center gap-1 text-[12px] font-medium text-navy/80 hover:text-navy"
                    >
                      <ChevronRight className={`w-3.5 h-3.5 transition-transform ${isTraceOpen ? 'rotate-90' : ''}`} />
                      <span>Chi tiết xử lý ({m.agentTrace.length} bước)</span>
                    </button>
                    {isTraceOpen && (
                      <ul className="mt-1.5 space-y-1 text-[12.5px] text-graphite pl-1">
                        {m.agentTrace.map((trace, idx) => (
                          <li key={idx} className="flex items-start gap-1.5">
                            <Check className="w-3.5 h-3.5 text-moss shrink-0 mt-0.5" />
                            <span>{trace}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}

                {m.filterValidation && (
                  <div className="mt-2 flex flex-wrap gap-2 text-[12px] text-graphite">
                    <span>{m.filterValidation.location}</span>
                    <span>· {m.filterValidation.duration}</span>
                    <span>· {m.filterValidation.budget}</span>
                    <span className="text-moss font-medium">· {m.filterValidation.constraints.join(', ')}</span>
                  </div>
                )}

                {/* Compact collapsible flight options — click row to expand times/notes */}
                {m.flightOptions && m.flightOptions.length > 0 && (
                  <div className="mt-2.5 space-y-1">
                    {m.flightOptions.map((fl) => {
                      const optKey = `fl-${m.id}-${fl.id}`;
                      const isExpanded = Boolean(expandedChatOpts[optKey]);
                      return (
                        <div
                          key={fl.id}
                          onClick={() => toggleChatOpt(optKey)}
                          className="py-1.5 px-2.5 -mx-1 rounded-[8px] hover:bg-pureWhite/80 cursor-pointer transition-colors"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5 min-w-0 text-[13px] font-medium text-ink">
                              <Plane className="w-3.5 h-3.5 text-navy shrink-0" />
                              <span className="truncate">{fl.airline} · {fl.code}</span>
                            </div>
                            <div className="flex items-center gap-2 shrink-0">
                              <span className="text-[12.5px] font-medium text-moss">{fl.price}</span>
                              {onSelectFlightOption && (
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onSelectFlightOption(fl);
                                  }}
                                  className="h-7 px-2.5 rounded-[6px] bg-navy text-pureWhite text-[12px] font-medium hover:bg-navy/90"
                                >
                                  Chọn
                                </button>
                              )}
                            </div>
                          </div>
                          {isExpanded && (
                            <p className="text-[12px] text-muted mt-1 pl-5">
                              {fl.departTime} · {fl.returnTime} — {fl.note}
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}

                {/* Compact collapsible hotel options — click row to expand details */}
                {m.hotelOptions && m.hotelOptions.length > 0 && (
                  <div className="mt-2.5 space-y-1">
                    {m.hotelOptions.map((ht) => {
                      const optKey = `ht-${m.id}-${ht.id}`;
                      const isExpanded = Boolean(expandedChatOpts[optKey]);
                      return (
                        <div
                          key={ht.id}
                          onClick={() => toggleChatOpt(optKey)}
                          className="py-1.5 px-2.5 -mx-1 rounded-[8px] hover:bg-pureWhite/80 cursor-pointer transition-colors"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5 min-w-0 text-[13px] font-medium text-ink">
                              <Building2 className="w-3.5 h-3.5 text-moss shrink-0" />
                              <span className="truncate">{ht.name}</span>
                            </div>
                            <div className="flex items-center gap-2 shrink-0">
                              <span className="text-[12.5px] font-medium text-navy">{ht.perPersonEst}</span>
                              {onSelectHotelOption && (
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onSelectHotelOption(ht);
                                  }}
                                  className="h-7 px-2.5 rounded-[6px] bg-moss text-pureWhite text-[12px] font-medium hover:bg-moss/90"
                                >
                                  Chọn
                                </button>
                              )}
                            </div>
                          </div>
                          {isExpanded && (
                            <p className="text-[12px] text-muted mt-1 pl-5">
                              {ht.distance} · {ht.amenities.join(' · ')} — {ht.note}
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}

                {m.actionType === 'rain-swap' && onTriggerRainAdaptation && (
                  <button
                    type="button"
                    onClick={onTriggerRainAdaptation}
                    className="mt-2.5 w-full h-9 px-3 rounded-[8px] bg-terracotta hover:bg-terracotta/90 text-pureWhite text-[12.5px] font-medium flex items-center justify-center gap-1.5 transition-colors"
                  >
                    <CloudRain className="w-3.5 h-3.5" />
                    <span>Đổi sang Nhà Cổ Tấn Ký (có mái che)</span>
                  </button>
                )}

                {/* Compact collapsible proposal options inside chat */}
                {m.options && (
                  <div className="mt-2.5 space-y-1">
                    {m.options.map((opt) => {
                      const optKey = `opt-${m.id}-${opt.key}`;
                      const isExpanded = Boolean(expandedChatOpts[optKey]);
                      return (
                        <div
                          key={opt.key}
                          onClick={() => toggleChatOpt(optKey)}
                          className="py-1.5 px-2.5 -mx-1 rounded-[8px] hover:bg-pureWhite/80 cursor-pointer transition-colors"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-[13px] font-medium text-ink truncate">
                              {opt.key}. {opt.title}
                            </span>
                            <div className="flex items-center gap-2 shrink-0">
                              <span className="text-[12px] text-muted">{opt.estCost}</span>
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onApplyOption(opt);
                                }}
                                className={`h-7 px-2.5 rounded-[6px] text-[12px] font-medium transition-colors inline-flex items-center gap-1 ${
                                  activeRole === 'host'
                                    ? 'bg-navy text-pureWhite hover:bg-navy/90'
                                    : 'bg-surface text-muted cursor-not-allowed'
                                }`}
                              >
                                <span>{activeRole === 'host' ? 'Chốt' : 'Chỉ Host'}</span>
                                <ArrowRight className="w-3 h-3" />
                              </button>
                            </div>
                          </div>
                          {isExpanded && (
                            <p className="text-[12px] text-muted mt-1">
                              {opt.vibe}{opt.totalTripEst ? ` · ${opt.totalTripEst}` : ''} · {opt.votes?.length || 0}/3 phiếu
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          );
        })}

        {isConciergeTyping && (
          <div className="px-3 py-2.5 rounded-xl bg-pureWhite border border-[#dfd7c9] w-fit max-w-[92%] space-y-1">
            <div className="flex items-center gap-2">
              <span className="text-[12px] font-medium text-navy">@TripMate</span>
              <span className="text-[12px] text-graphite">{agentLiveStatus}</span>
              <span className="flex items-center gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-navy typing-dot"></span>
                <span className="w-1.5 h-1.5 rounded-full bg-navy typing-dot"></span>
                <span className="w-1.5 h-1.5 rounded-full bg-navy typing-dot"></span>
              </span>
            </div>
            <p className="text-[11px] text-muted">
              Chú thích trực tiếp: đang đọc lịch sử thảo luận, kiểm tra quãng đường và ràng buộc của từng thành viên.
            </p>
          </div>
        )}
        <div ref={chatEndRef} />
      </div>

      {/* Single Calm Scenario Control + Prompt Chips + Composer */}
      <div className="bg-pureWhite border-t border-ash shrink-0">
        {nextStep ? (
          <div className="px-3.5 py-2.5 bg-surface/65 border-b border-ash flex items-center justify-between gap-2">
            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between text-[12px] mb-1">
                <span className="font-medium text-ink truncate">
                  Tình huống {nextStep.stepIndex}/{DEMO_SCENARIO_STEPS.length} · {nextStep.label}
                </span>
                <span className="font-mono text-[11px] text-muted ml-2 shrink-0">{progressPct}%</span>
              </div>
              <div className="w-full h-1 bg-ash rounded-full overflow-hidden">
                <div
                  className="h-full bg-navy rounded-full transition-all duration-300"
                  style={{ width: `${Math.max(progressPct, 6)}%` }}
                />
              </div>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={onExecuteNextStep}
                className="h-8 px-3 rounded-lg bg-navy hover:bg-navy/90 text-pureWhite text-[12px] font-medium inline-flex items-center gap-1"
              >
                <span>Chạy bước tiếp</span>
                <Send className="w-3 h-3" />
              </button>
              <button
                type="button"
                onClick={onToggleAutoPlay}
                className={`h-8 px-2.5 rounded-lg text-[12px] font-medium inline-flex items-center gap-1 transition-colors ${
                  isAutoPlaying
                    ? 'bg-terracotta text-pureWhite'
                    : 'bg-pureWhite border border-[#dfd7c9] text-ink hover:bg-surface'
                }`}
                title="Tự động chạy tuần tự"
              >
                {isAutoPlaying ? <Pause className="w-3 h-3" /> : <Play className="w-3 h-3 text-navy" />}
                <span className="hidden sm:inline">{isAutoPlaying ? 'Dừng' : 'Tự chạy'}</span>
              </button>
              <button
                type="button"
                onClick={onResetDemo}
                className="h-8 w-8 rounded-lg bg-pureWhite border border-[#dfd7c9] text-graphite hover:text-ink hover:bg-surface inline-flex items-center justify-center transition-colors"
                title="Chạy lại kịch bản từ đầu"
              >
                <RotateCcw className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        ) : (
          <div className="px-3.5 py-2 bg-moss/10 border-b border-moss/25 flex items-center justify-between text-[12px] text-moss">
            <div className="flex items-center gap-1.5 font-medium">
              <CheckCircle2 className="w-4 h-4 shrink-0" />
              <span>Đã xong {DEMO_SCENARIO_STEPS.length}/{DEMO_SCENARIO_STEPS.length} tình huống mẫu</span>
            </div>
            <button type="button" onClick={onResetDemo} className="text-[12px] font-medium underline">
              Chạy lại
            </button>
          </div>
        )}

        {/* Quick Prompts — sleek single-line ghost row + live token pill */}
        <div className="px-3.5 pt-2 flex items-center justify-between gap-2">
          <div className="flex-1 min-w-0 flex items-center gap-1 overflow-x-auto no-scrollbar">
            <button
              type="button"
              onClick={insertAgentTag}
              className="px-2 py-1 rounded-[6px] text-navy bg-surface/80 hover:bg-surface text-[12px] font-medium inline-flex items-center gap-1 shrink-0"
            >
              <AtSign className="w-3 h-3" />
              <span>TripMate</span>
            </button>
            {onTestMissingFilter && (
              <button
                type="button"
                onClick={onTestMissingFilter}
                className="px-2 py-1 rounded-[6px] text-muted hover:text-ink hover:bg-canvas text-[12px] inline-flex items-center gap-1 shrink-0"
              >
                <Filter className="w-3 h-3" />
                <span>Thử thiếu thông tin</span>
              </button>
            )}
            {AGENT_PROMPT_CHIPS.map((chip, idx) => (
              <button
                key={idx}
                type="button"
                onClick={() => onSendPrompt(chip)}
                className="px-2 py-1 rounded-[6px] text-muted hover:text-ink hover:bg-canvas text-[12px] transition-colors shrink-0"
              >
                {chip.replace('@TripMate ', '')}
              </button>
            ))}
          </div>

          {typeof tokenBalance === 'number' && onOpenBilling && (
            <button
              type="button"
              onClick={onOpenBilling}
              title="Số dư Token sử dụng @TripMate · Bấm để nạp thêm"
              className={`px-2 py-0.5 rounded-full text-[11px] font-medium tabular-nums shrink-0 transition-colors ${
                tokenBalance < 10000
                  ? 'bg-terracotta/15 text-terracotta hover:bg-terracotta/25'
                  : 'bg-canvas text-muted hover:text-navy hover:bg-surface'
              }`}
            >
              {tokenBalance < 1000 ? `${tokenBalance} token` : `${Math.round(tokenBalance / 1000)}K token`}
            </button>
          )}
        </div>

        {/* Input Composer */}
        {activeRole === 'guest' ? (
          <div className="p-3 bg-canvas border-t border-ash flex items-center justify-between gap-2">
            <span className="text-[12px] text-muted">
              Đang <strong>xem qua</strong> · Xin vào nhóm để thảo luận &amp; bình chọn
            </span>
            {onRequestJoin && (
              <button
                type="button"
                onClick={onRequestJoin}
                className="h-8 px-3 rounded-lg bg-navy text-pureWhite text-[12px] font-medium shrink-0"
              >
                Xin tham gia
              </button>
            )}
          </div>
        ) : (
          <form onSubmit={onSendChat} className="p-3">
            <div className="relative flex items-center">
              <input
                type="text"
                value={inputMsg}
                onChange={(e) => setInputMsg(e.target.value)}
                placeholder={
                  nextStep
                    ? `Nhắn thảo luận hoặc nhấn Chạy bước tiếp (${nextStep.stepIndex}/${DEMO_SCENARIO_STEPS.length})...`
                    : 'Nhắn với nhóm hoặc gắn @TripMate...'
                }
                className="w-full h-10 pl-3.5 pr-11 rounded-xl bg-canvas border border-[#dfd7c9] text-[13px] text-ink placeholder:text-muted focus:outline-none focus:border-navy"
              />
              <button
                type="submit"
                className="absolute right-1.5 w-8 h-8 rounded-lg bg-navy text-pureWhite hover:bg-navy/90 transition-colors flex items-center justify-center"
                title="Gửi tin nhắn"
              >
                <Send className="w-3.5 h-3.5" />
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
};
