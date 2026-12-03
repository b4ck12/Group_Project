import React, { useRef, useEffect, useState } from 'react';
import {
  Send,
  CheckCircle2,
  AtSign,
  Play,
  Pause,
  RotateCcw,
  CloudRain,
  Check,
  ChevronRight,
  Crown,
  Smile,
  ClipboardList,
  X
} from 'lucide-react';
import { ChatMessage, MemberRole } from '../types';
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
  currentStepIndex: number;
  nextStep: DemoStep | null;
  onExecuteNextStep: () => void;
  onResetDemo: () => void;
  isAutoPlaying: boolean;
  onToggleAutoPlay: () => void;
  activeRole?: MemberRole;
  currentUser?: string;
  userAvatar?: string;
  onRequestJoin?: () => void;
  onTriggerRainAdaptation?: () => void;
  prepState?: {
    dest: string;
    days: string;
    budget: string;
    theme: string;
    availableWindow?: string;
    note?: string;
  };
  onSubmitTripPrep?: (input: {
    destination: string;
    duration: string;
    availableWindow?: string;
    budget: string;
    theme: string;
    note?: string;
  }) => void;
  dockHeader?: PaneHeaderContext;
  className?: string;
}

const CHAT_EMOJIS = ['😄', '😍', '👍', '❤️', '🙏', '🔥', '🎉', '😋', '🍜', '☕', '🏖️', '🌧️', '📸', '🚗', '🧳', '✨'];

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
  currentStepIndex,
  nextStep,
  onExecuteNextStep,
  onResetDemo,
  isAutoPlaying,
  onToggleAutoPlay,
  activeRole = 'host',
  currentUser = 'An',
  userAvatar,
  onRequestJoin,
  onTriggerRainAdaptation,
  prepState,
  onSubmitTripPrep,
  dockHeader,
  className = ''
}) => {
  const chatEndRef = useRef<HTMLDivElement>(null);
  const [expandedTraces, setExpandedTraces] = useState<Record<number, boolean>>({});
  const [showEmojiPicker, setShowEmojiPicker] = useState(false);
  const [showPrepForm, setShowPrepForm] = useState(false);
  const [prepDest, setPrepDest] = useState(prepState?.dest || 'Phố Cổ Hội An');
  const [prepDays, setPrepDays] = useState(prepState?.days || '3 ngày 2 đêm');
  const [prepWindow, setPrepWindow] = useState(prepState?.availableWindow || '');
  const [prepBudget, setPrepBudget] = useState(prepState?.budget || '~4.5tr/ng');
  const [prepTheme, setPrepTheme] = useState(prepState?.theme || 'Vừa sức · Ăn chay không cay');

  const toggleTrace = (id: number) =>
    setExpandedTraces((prev) => ({ ...prev, [id]: !prev[id] }));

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
          <div className="hidden sm:flex -space-x-1.5 shrink-0 pt-1">
            <span className="relative w-6 h-6 rounded-full bg-[#f1dcd5] text-[#7c341f] border-2 border-pureWhite text-[10px] font-medium flex items-center justify-center" title="An">
              <Crown className="w-3 h-3 text-ochre fill-ochre absolute -top-2 left-1/2 -translate-x-1/2 drop-shadow-xs" />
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
          const isHostMsg = m.name.includes('Trưởng nhóm') || m.name.includes('Trưởng phòng') || (!isAgent && (m.name === 'An' || (isUser && activeRole === 'host')));
          const displayName = isAgent
            ? '@TripMate'
            : m.name.replace(/\s*\((?:Trưởng nhóm|Trưởng phòng)\)\s*/gi, '').trim();
          const badge = getInitials(displayName);
          const isTraceOpen = Boolean(expandedTraces[m.id]);
          const isSticker = m.text.startsWith('[STICKER]');
          const stickerContent = isSticker ? m.text.replace('[STICKER]', '').trim() : '';

          const renderAvatar = () => {
            const useCustomAvatar = isUser && userAvatar;
            return (
              <span className="relative inline-flex shrink-0 mt-0.5">
                {isHostMsg && (
                  <Crown
                    className="w-3 h-3 text-ochre fill-ochre absolute -top-2 left-1/2 -translate-x-1/2"
                    aria-label="Trưởng nhóm"
                  />
                )}
                <span className={`w-5 h-5 rounded-full text-[10px] font-semibold flex items-center justify-center overflow-hidden ${badge.cls}`}>
                  {useCustomAvatar ? (
                    userAvatar.startsWith('data:') || userAvatar.startsWith('http') || userAvatar.startsWith('assets/') ? (
                      <img src={userAvatar} alt={displayName} className="w-full h-full object-cover" />
                    ) : (
                      <span className="text-[12px] leading-none">{userAvatar}</span>
                    )
                  ) : isUser ? (
                    currentUser.slice(0, 2).toUpperCase()
                  ) : (
                    badge.code
                  )}
                </span>
              </span>
            );
          };

          return (
            <div key={m.id} className={`flex flex-col ${isUser ? 'items-end' : 'items-start'}`}>
              <div className="flex items-center gap-1.5 mb-1">
                {!isUser && renderAvatar()}
                <span className="text-[12.5px] font-semibold text-ink">
                  {displayName}
                </span>
                <span className="text-[12px] text-muted">{m.time}</span>
                {isUser && renderAvatar()}
              </div>

              {isSticker ? (
                <div className="px-3.5 py-2 rounded-[12px] bg-surface/80 border border-[#dfd7c9] text-[15px] font-medium text-ink">
                  {stickerContent}
                </div>
              ) : (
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
              </div>
              )}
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

        {/* Emoji & Sticker Popover + Input Composer */}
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
          <div className="relative">
            {showPrepForm && onSubmitTripPrep && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  onSubmitTripPrep({
                    destination: prepDest,
                    duration: prepDays,
                    availableWindow: prepWindow,
                    budget: prepBudget,
                    theme: prepTheme,
                  });
                  setShowPrepForm(false);
                }}
                className="mx-3 mt-2 p-3 rounded-xl bg-canvas border border-[#dfd7c9] shadow-sm space-y-2.5"
              >
                <div className="flex items-center justify-between">
                  <span className="text-[12.5px] font-semibold text-ink inline-flex items-center gap-1.5">
                    <ClipboardList className="w-3.5 h-3.5 text-navy" />
                    <span>Phụ lục · Chuẩn bị chuyến đi</span>
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowPrepForm(false)}
                    className="p-1 rounded-md text-muted hover:text-ink hover:bg-surface"
                    aria-label="Đóng biểu mẫu chuẩn bị"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={prepDest}
                    onChange={(e) => setPrepDest(e.target.value)}
                    placeholder="Điểm đến (VD: Hội An, Đà Lạt)"
                    className="h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                  <input
                    type="text"
                    value={prepDays}
                    onChange={(e) => setPrepDays(e.target.value)}
                    placeholder="Thời lượng (VD: 3 ngày 2 đêm)"
                    className="h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                  <input
                    type="text"
                    value={prepWindow}
                    onChange={(e) => setPrepWindow(e.target.value)}
                    placeholder="Thời gian rảnh (VD: Cuối tuần 12–14/12)"
                    className="h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                  <input
                    type="text"
                    value={prepBudget}
                    onChange={(e) => setPrepBudget(e.target.value)}
                    placeholder="Ngân sách / người (VD: ~4.5tr/ng)"
                    className="h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                </div>

                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={prepTheme}
                    onChange={(e) => setPrepTheme(e.target.value)}
                    placeholder="Sở thích & lưu ý (VD: ăn chay, đi nhẹ nhàng...)"
                    className="flex-1 h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                  <button
                    type="submit"
                    className="h-9 px-3 rounded-lg bg-navy text-pureWhite text-[12px] font-medium hover:bg-navy/90 shrink-0"
                  >
                    Gửi vào chat
                  </button>
                </div>
              </form>
            )}

            {showEmojiPicker && (
              <div className="mx-3 mt-2 p-2.5 rounded-xl bg-canvas border border-[#dfd7c9] shadow-sm">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[12px] font-medium text-ink px-1">Biểu tượng cảm xúc</span>
                  <button
                    type="button"
                    onClick={() => setShowEmojiPicker(false)}
                    className="text-[11.5px] text-muted hover:text-ink px-1.5"
                  >
                    Đóng
                  </button>
                </div>

                <div className="grid grid-cols-8 gap-1">
                  {CHAT_EMOJIS.map((em) => (
                    <button
                      key={em}
                      type="button"
                      onClick={() => setInputMsg(`${inputMsg}${em}`)}
                      className="h-8 rounded-lg hover:bg-surface text-[18px] flex items-center justify-center transition-colors"
                    >
                      {em}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <form onSubmit={onSendChat} className="p-3">
              <div className="flex items-center gap-1.5">
                {onSubmitTripPrep && (
                  <button
                    type="button"
                    onClick={() => {
                      setShowEmojiPicker(false);
                      setShowPrepForm((v) => !v);
                    }}
                    title="Phụ lục: Chuẩn bị chuyến đi"
                    className={`h-10 w-9 rounded-xl border inline-flex items-center justify-center shrink-0 transition-colors ${
                      showPrepForm
                        ? 'bg-navy text-pureWhite border-navy'
                        : 'bg-canvas border-[#dfd7c9] text-navy hover:bg-surface'
                    }`}
                  >
                    <ClipboardList className="w-4 h-4" />
                  </button>
                )}
                <button
                  type="button"
                  onClick={insertAgentTag}
                  title="Gắn @TripMate"
                  className="h-10 w-9 rounded-xl bg-surface hover:bg-ash/70 text-navy text-[12px] font-medium inline-flex items-center justify-center shrink-0"
                >
                  <AtSign className="w-4 h-4" />
                </button>
                <button
                  type="button"
                  onClick={() => setShowEmojiPicker((p) => !p)}
                  title="Biểu tượng cảm xúc"
                  className={`h-10 w-9 rounded-xl border text-graphite hover:text-ink inline-flex items-center justify-center shrink-0 transition-colors ${
                    showEmojiPicker ? 'bg-surface border-navy text-navy' : 'bg-canvas border-[#dfd7c9]'
                  }`}
                >
                  <Smile className="w-4 h-4" />
                </button>
                <div className="relative flex-1 flex items-center">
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
              </div>
            </form>
          </div>
        )}
      </div>
    </div>
  );
};
