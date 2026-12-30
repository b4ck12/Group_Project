import React, { useRef, useEffect, useState } from 'react';
import {
  Send,
  CheckCircle2,
  AtSign,
  CloudRain,
  Check,
  ChevronRight,
  Crown,
  Smile,
  ClipboardList,
  Reply,
  UserPlus,
  X
} from 'lucide-react';
import { ChatMessage, ChatReplyRef, MemberRole, RoomMember } from '../../types';
import { PaneHeaderControls, PaneHeaderTitleGroup } from '../../components/WorkspaceDock';
import type { PaneHeaderContext } from '../../components/workspaceDockUtils';
import { useTranslation } from '../../i18n/context.ts';

interface ChatPanelProps {
  messages: ChatMessage[];
  inputMsg: string;
  setInputMsg: (v: string) => void;
  isConciergeTyping: boolean;
  agentLiveStatus?: string;
  showAgentTrace?: boolean;
  onSendChat: (e: React.FormEvent) => void;
  activeRole?: MemberRole;
  currentUser?: string;
  userAvatar?: string;
  members?: RoomMember[];
  onlineUserIds?: string[];
  typingUsers?: string[];
  onTyping?: () => void;
  replyingTo?: ChatReplyRef | null;
  onSelectReply?: (reply: ChatReplyRef) => void;
  onClearReply?: () => void;
  onRequestJoin?: () => void;
  onOpenInvite?: () => void;
  pendingRequestCount?: number;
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

const AVATAR_PALETTES = [
  'bg-[#f1dcd5] text-[#7c341f]',
  'bg-[#d8e8dc] text-[#1d4b37]',
  'bg-[#d9e6f0] text-[#1b3f63]',
  'bg-[#efe4cf] text-[#6d4c17]',
];

const getInitials = (name: string) => {
  const parts = (name || '').trim().split(/\s+/).filter(Boolean);
  const code =
    parts.length >= 2
      ? `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase()
      : (parts[0] || 'TM').slice(0, 2).toUpperCase();
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) hash = (hash * 31 + name.charCodeAt(i)) | 0;
  const cls = AVATAR_PALETTES[Math.abs(hash) % AVATAR_PALETTES.length];
  return { code, cls };
};

export const ChatPanel: React.FC<ChatPanelProps> = ({
  messages,
  inputMsg,
  setInputMsg,
  isConciergeTyping,
  agentLiveStatus = 'Đang đọc ngữ cảnh nhóm & lọc phương án phù hợp...',
  showAgentTrace = true,
  onSendChat,
  activeRole = 'host',
  currentUser = 'Thành viên',
  userAvatar,
  members = [],
  onlineUserIds = [],
  typingUsers = [],
  onTyping,
  replyingTo = null,
  onSelectReply,
  onClearReply,
  onRequestJoin: _onRequestJoin,
  onOpenInvite,
  pendingRequestCount = 0,
  onTriggerRainAdaptation,
  prepState,
  onSubmitTripPrep,
  dockHeader,
  className = ''
}) => {
  const { t } = useTranslation();
  const chatEndRef = useRef<HTMLDivElement>(null);
  const [expandedTraces, setExpandedTraces] = useState<Record<number, boolean>>({});
  const [showEmojiPicker, setShowEmojiPicker] = useState(false);
  const [showPrepForm, setShowPrepForm] = useState(false);
  const [prepDest, setPrepDest] = useState(prepState?.dest || '');
  const [prepDays, setPrepDays] = useState(prepState?.days || '');
  const [prepWindow, setPrepWindow] = useState(prepState?.availableWindow || '');
  const [prepBudget, setPrepBudget] = useState(prepState?.budget || '');
  const [prepTheme, setPrepTheme] = useState(prepState?.theme || '');
  const [mentionQuery, setMentionQuery] = useState<string | null>(null);
  const [mentionIndex, setMentionIndex] = useState(0);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    const nextHeight = Math.min(140, Math.max(40, el.scrollHeight));
    el.style.height = `${nextHeight}px`;
  }, [inputMsg]);

  const mentionCandidates = React.useMemo(() => {
    const base: { id: string; tag: string; label: string; sub: string; isAi?: boolean }[] = [
      { id: 'ai', tag: '@TripMate', label: '@TripMate', sub: 'Trợ lý AI lập lịch trình', isAi: true },
      { id: 'all', tag: '@mọi người', label: '@mọi người', sub: 'Thông báo tới cả phòng' },
    ];
    members.forEach((m) => {
      const cleanName = m.name.replace(/\s*\((?:Trưởng nhóm|Trưởng phòng)\)\s*/gi, '').trim();
      if (!cleanName) return;
      base.push({
        id: m.id,
        tag: `@${cleanName}`,
        label: `@${cleanName}`,
        sub: m.role === 'host' ? 'Trưởng nhóm' : 'Thành viên',
      });
    });
    if (mentionQuery === null) return [];
    const q = mentionQuery.toLowerCase();
    return base.filter(
      (c) => c.tag.toLowerCase().includes(q) || c.sub.toLowerCase().includes(q)
    );
  }, [members, mentionQuery]);

  const detectMentionQuery = (val: string) => {
    const match = val.match(/(?:^|\s)@([^\s@]*)$/);
    if (match) {
      setMentionQuery(match[1]);
      setMentionIndex(0);
    } else {
      setMentionQuery(null);
    }
  };

  const applyMention = (tag: string) => {
    const replaced = inputMsg.replace(/(?:^|\s)@([^\s@]*)$/, (full) => {
      const leadingSpace = full.startsWith(' ') ? ' ' : '';
      return `${leadingSpace}${tag} `;
    });
    setInputMsg(replaced);
    setMentionQuery(null);
    inputRef.current?.focus();
  };

  const toggleTrace = (id: number) =>
    setExpandedTraces((prev) => ({ ...prev, [id]: !prev[id] }));

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [messages, isConciergeTyping]);

  const insertAgentTag = () => {
    if (!inputMsg.includes('@TripMate')) {
      setInputMsg(`@TripMate ${inputMsg}`);
    }
    setMentionQuery(null);
    inputRef.current?.focus();
  };

  const renderInlineMarkdown = (text: string, keyPrefix: string): React.ReactNode[] => {
    const tokenRegex =
      /(`[^`\n]+`|\*\*[^*\n]+?\*\*|\*[^*\n]+?\*|\[[^\]]+\]\(https?:\/\/[^\s)]+\)|@TripMate|@agent|@mọi người|@everyone)/gi;
    const nodes: React.ReactNode[] = [];
    let lastIndex = 0;
    let match: RegExpExecArray | null;
    let partIdx = 0;

    while ((match = tokenRegex.exec(text)) !== null) {
      if (match.index > lastIndex) {
        nodes.push(text.slice(lastIndex, match.index));
      }
      const token = match[0];
      const low = token.toLowerCase();
      const k = `${keyPrefix}-${partIdx++}`;

      if (token.startsWith('`') && token.endsWith('`')) {
        nodes.push(
          <code
            key={k}
            className="px-1.5 py-0.5 rounded bg-ink/[0.08] text-navy font-mono text-[12px]"
          >
            {token.slice(1, -1)}
          </code>
        );
      } else if (token.startsWith('**') && token.endsWith('**')) {
        nodes.push(
          <strong key={k} className="font-semibold text-ink">
            {renderInlineMarkdown(token.slice(2, -2), `${k}-b`)}
          </strong>
        );
      } else if (token.startsWith('*') && token.endsWith('*') && token.length > 2) {
        nodes.push(
          <em key={k} className="italic">
            {renderInlineMarkdown(token.slice(1, -1), `${k}-i`)}
          </em>
        );
      } else if (token.startsWith('[')) {
        const linkMatch = token.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
        if (linkMatch) {
          nodes.push(
            <a
              key={k}
              href={linkMatch[2]}
              target="_blank"
              rel="noopener noreferrer"
              className="text-navy underline underline-offset-2 hover:text-terracotta break-all"
            >
              {linkMatch[1]}
            </a>
          );
        } else {
          nodes.push(token);
        }
      } else if (low === '@tripmate' || low === '@agent') {
        nodes.push(
          <span
            key={k}
            className="inline-flex items-center px-1.5 py-0.5 rounded bg-navy/10 text-navy font-medium text-[12px] mx-0.5"
          >
            @TripMate
          </span>
        );
      } else if (low === '@mọi người' || low === '@everyone') {
        nodes.push(
          <span
            key={k}
            className="inline-flex items-center px-1.5 py-0.5 rounded bg-ochre/20 text-ink font-medium text-[12px] mx-0.5"
          >
            {token}
          </span>
        );
      } else {
        nodes.push(token);
      }

      lastIndex = tokenRegex.lastIndex;
    }

    if (lastIndex < text.length) {
      nodes.push(text.slice(lastIndex));
    }
    return nodes;
  };

  const renderMessageContent = (text: string) => {
    const rawLines = (text || '').replace(/\r\n/g, '\n').split('\n');
    const blocks: React.ReactNode[] = [];
    let i = 0;

    const isTableSeparator = (line: string) =>
      /^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$/.test(line);
    const parseTableCells = (line: string) =>
      line
        .trim()
        .replace(/^\|/, '')
        .replace(/\|$/, '')
        .split('|')
        .map((cell) => cell.trim());

    while (i < rawLines.length) {
      const line = rawLines[i];
      if (!line.trim()) {
        i += 1;
        continue;
      }

      // GFM Pipe Table
      if (
        line.includes('|') &&
        i + 1 < rawLines.length &&
        isTableSeparator(rawLines[i + 1])
      ) {
        const headers = parseTableCells(line);
        i += 2;
        const rows: string[][] = [];
        while (i < rawLines.length && rawLines[i].includes('|') && rawLines[i].trim()) {
          rows.push(parseTableCells(rawLines[i]));
          i += 1;
        }
        blocks.push(
          <div key={`tbl-${i}`} className="my-1.5 overflow-x-auto rounded-[8px] border border-ash/90 bg-pureWhite">
            <table className="w-full text-left border-collapse text-[12.5px]">
              <thead>
                <tr className="bg-surface/80 border-b border-ash">
                  {headers.map((h, hIdx) => (
                    <th key={hIdx} className="px-2.5 py-1.5 font-semibold text-ink whitespace-nowrap">
                      {renderInlineMarkdown(h, `th-${i}-${hIdx}`)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, rIdx) => (
                  <tr key={rIdx} className="border-b last:border-b-0 border-ash/60">
                    {headers.map((_, cIdx) => (
                      <td key={cIdx} className="px-2.5 py-1.5 text-ink align-top">
                        {renderInlineMarkdown(row[cIdx] ?? '', `td-${i}-${rIdx}-${cIdx}`)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
        continue;
      }

      // Headings (#, ##, ###)
      const headingMatch = line.match(/^\s*(#{1,3})\s+(.+)$/);
      if (headingMatch) {
        blocks.push(
          <p key={`h-${i}`} className="font-semibold text-ink text-[13.5px] mt-1.5 first:mt-0">
            {renderInlineMarkdown(headingMatch[2], `h-${i}`)}
          </p>
        );
        i += 1;
        continue;
      }

      // Unordered bullet list (- , * , • )
      if (/^\s*[-*•]\s+/.test(line)) {
        const items: string[] = [];
        while (i < rawLines.length && /^\s*[-*•]\s+/.test(rawLines[i])) {
          items.push(rawLines[i].replace(/^\s*[-*•]\s+/, ''));
          i += 1;
        }
        blocks.push(
          <ul key={`ul-${i}`} className="list-disc pl-5 space-y-1 my-1">
            {items.map((item, idx) => (
              <li key={idx} className="leading-[1.5]">
                {renderInlineMarkdown(item, `ul-${i}-${idx}`)}
              </li>
            ))}
          </ul>
        );
        continue;
      }

      // Ordered list (1. , 2. )
      if (/^\s*\d+\.\s+/.test(line)) {
        const items: string[] = [];
        while (i < rawLines.length && /^\s*\d+\.\s+/.test(rawLines[i])) {
          items.push(rawLines[i].replace(/^\s*\d+\.\s+/, ''));
          i += 1;
        }
        blocks.push(
          <ol key={`ol-${i}`} className="list-decimal pl-5 space-y-1 my-1">
            {items.map((item, idx) => (
              <li key={idx} className="leading-[1.5]">
                {renderInlineMarkdown(item, `ol-${i}-${idx}`)}
              </li>
            ))}
          </ol>
        );
        continue;
      }

      // Paragraph lines (preserve single line breaks cleanly)
      const paraLines: string[] = [];
      while (
        i < rawLines.length &&
        rawLines[i].trim() &&
        !/^\s*[-*•]\s+/.test(rawLines[i]) &&
        !/^\s*\d+\.\s+/.test(rawLines[i]) &&
        !/^\s*#{1,3}\s+/.test(rawLines[i]) &&
        !(
          rawLines[i].includes('|') &&
          i + 1 < rawLines.length &&
          isTableSeparator(rawLines[i + 1])
        )
      ) {
        paraLines.push(rawLines[i]);
        i += 1;
      }
      blocks.push(
        <p key={`p-${i}`} className="whitespace-pre-wrap break-words leading-[1.55]">
          {paraLines.map((pLine, pIdx) => (
            <React.Fragment key={pIdx}>
              {pIdx > 0 && <br />}
              {renderInlineMarkdown(pLine, `p-${i}-${pIdx}`)}
            </React.Fragment>
          ))}
        </p>
      );
    }

    return <div className="space-y-1.5">{blocks}</div>;
  };

  return (
    <div
      className={`h-full w-full min-h-0 bg-pureWhite flex flex-col overflow-hidden ${className}`}
    >
      {/* Unified 48px Pane Header */}
      <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
        <PaneHeaderTitleGroup
          ctx={dockHeader}
          title={<h3 className="text-[14px] font-semibold text-ink truncate">{t('chat.title')}</h3>}
          badge={
            <span className="text-[12px] text-muted shrink-0">
              · {Math.max(1, members.length)} {t('chat.people')}
            </span>
          }
        />

        <div className="flex items-center gap-2 shrink-0">
          {onOpenInvite && (
            <button
              type="button"
              data-no-drag="true"
              onPointerDown={(e) => e.stopPropagation()}
              onClick={onOpenInvite}
              aria-label="Mời bạn bè tham gia phòng"
              title="Mời bạn bè tham gia & quản lý thành viên phòng"
              className="relative w-7 h-7 rounded-full hover:bg-canvas text-navy flex items-center justify-center transition-colors shrink-0"
            >
              <UserPlus className="w-4 h-4 shrink-0" />
              {pendingRequestCount > 0 && (
                <span className="absolute -top-0.5 -right-0.5 min-w-[15px] h-[15px] px-1 rounded-full bg-terracotta text-pureWhite text-[9.5px] font-bold inline-flex items-center justify-center tabular-nums">
                  {pendingRequestCount > 99 ? '99+' : pendingRequestCount}
                </span>
              )}
            </button>
          )}
          <div className="hidden sm:flex -space-x-1.5 shrink-0 pt-1">
            {(members.length > 0
              ? members.slice(0, 4)
              : [{ id: 'self', name: currentUser, role: activeRole, note: '', joinedAt: '' }]
            ).map((mem) => {
              const ini = getInitials(mem.name);
              return (
                <span
                  key={mem.id}
                  className={`relative w-6 h-6 rounded-full ${ini.cls} border-2 border-pureWhite text-[10px] font-medium flex items-center justify-center`}
                  title={mem.name}
                >
                  {mem.role === 'host' && (
                    <Crown className="w-3 h-3 text-ochre fill-ochre absolute -top-2 left-1/2 -translate-x-1/2 drop-shadow-xs" />
                  )}
                  {mem.userId && onlineUserIds.includes(mem.userId) && (
                    <span className="w-2 h-2 rounded-full bg-olive border border-pureWhite absolute -bottom-0.5 -right-0.5" />
                  )}
                  {ini.code}
                </span>
              );
            })}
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
          const displayName = isAgent
            ? '@TripMate'
            : m.name.replace(/\s*\((?:Trưởng nhóm|Trưởng phòng)\)\s*/gi, '').trim();
          const isUser =
            m.sender === 'user' &&
            Boolean(currentUser && displayName.toLowerCase().includes(currentUser.toLowerCase()));
          const senderMember = members.find(
            (mem) =>
              mem.name.toLowerCase() === displayName.toLowerCase() ||
              displayName.toLowerCase().includes(mem.name.toLowerCase())
          );
          const isHostMsg =
            !isAgent &&
            (senderMember?.role === 'host' ||
              m.name.includes('Trưởng nhóm') ||
              m.name.includes('Trưởng phòng') ||
              (isUser && activeRole === 'host'));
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
                    userAvatar.startsWith('data:') ||
                    userAvatar.startsWith('http') ||
                    userAvatar.startsWith('/') ||
                    userAvatar.startsWith('assets/') ? (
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
            <div key={m.id} className={`group/msg flex flex-col ${isUser ? 'items-end' : 'items-start'}`}>
              <div className="flex items-center gap-1.5 mb-1">
                {!isUser && renderAvatar()}
                <span className="text-[12.5px] font-semibold text-ink">
                  {displayName}
                </span>
                <span className="text-[12px] text-muted">{m.time}</span>
                {onSelectReply && (
                  <button
                    type="button"
                    onClick={() => {
                      onSelectReply({
                        id: m.remoteId || String(m.id),
                        role: isAgent ? 'AI' : 'USER',
                        authorName: displayName,
                        preview: m.text.replace(/[*`#]/g, '').replace(/\s+/g, ' ').trim().slice(0, 140),
                      });
                      inputRef.current?.focus();
                    }}
                    title="Trả lời tin nhắn này"
                    aria-label={`Trả lời ${displayName}`}
                    className="opacity-70 group-hover/msg:opacity-100 inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[11px] text-muted hover:text-navy hover:bg-surface transition-all"
                  >
                    <Reply className="w-3 h-3" />
                    <span>Trả lời</span>
                  </button>
                )}
                {isUser && renderAvatar()}
              </div>

              {isSticker ? (
                <div className="px-3.5 py-2 rounded-[12px] bg-surface/80 border border-[#dfd7c9] text-[15px] font-medium text-ink">
                  {stickerContent}
                </div>
              ) : (
              <div
                className={`min-w-0 max-w-[94%] break-words px-3.5 py-2.5 rounded-[10px] text-[13.5px] leading-[1.55] ${
                  isUser
                    ? 'bg-surface text-ink'
                    : isAgent
                    ? 'bg-canvas text-ink'
                    : 'bg-canvas text-ink'
                }`}
              >
                {m.replyTo && (
                  <div className="mb-2 px-2.5 py-1.5 rounded-[7px] bg-pureWhite/80 border-l-2 border-navy text-[12px] text-graphite">
                    <span className="font-semibold text-navy block leading-tight">
                      Trả lời {m.replyTo.authorName}
                    </span>
                    <span className="line-clamp-2 text-muted">
                      {m.replyTo.preview}
                    </span>
                  </div>
                )}
                {renderMessageContent(m.text)}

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

      {/* Input Composer & Prep Appendix */}
      <div className="bg-pureWhite border-t border-ash shrink-0">

        {/* Emoji & Sticker Popover + Input Composer */}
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
                    placeholder={t('chat.prepDestPlaceholder')}
                    className="h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                  <input
                    type="text"
                    value={prepDays}
                    onChange={(e) => setPrepDays(e.target.value)}
                    placeholder={t('chat.prepDaysPlaceholder')}
                    className="h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                  <input
                    type="text"
                    value={prepWindow}
                    onChange={(e) => setPrepWindow(e.target.value)}
                    placeholder={t('chat.prepWindowPlaceholder')}
                    className="h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                  <input
                    type="text"
                    value={prepBudget}
                    onChange={(e) => setPrepBudget(e.target.value)}
                    placeholder={t('chat.prepBudgetPlaceholder')}
                    className="h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                </div>

                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={prepTheme}
                    onChange={(e) => setPrepTheme(e.target.value)}
                    placeholder={t('chat.prepThemePlaceholder')}
                    className="flex-1 h-9 px-2.5 rounded-lg bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                  />
                  <button
                    type="submit"
                    className="h-9 px-3 rounded-lg bg-navy text-pureWhite text-[12px] font-medium hover:bg-navy/90 shrink-0"
                  >
                    {t('chat.prepSubmit')}
                  </button>
                </div>
              </form>
            )}

            {showEmojiPicker && (
              <div className="mx-3 mt-2 p-2.5 rounded-xl bg-canvas border border-[#dfd7c9] shadow-sm">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[12px] font-medium text-ink px-1">{t('chat.emojiTitle')}</span>
                  <button
                    type="button"
                    onClick={() => setShowEmojiPicker(false)}
                    className="text-[11.5px] text-muted hover:text-ink px-1.5"
                  >
                    {t('chat.close')}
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

            {typingUsers.length > 0 && (
              <div className="px-3.5 pt-2 text-[11.5px] text-muted italic flex items-center gap-1.5">
                <span className="inline-block w-1.5 h-1.5 rounded-full bg-navy animate-pulse" />
                <span>{typingUsers.join(', ')} đang nhập...</span>
              </div>
            )}

            {replyingTo && (
              <div className="mx-3 mt-2 px-3 py-2 rounded-xl bg-canvas border border-[#dfd7c9] flex items-start justify-between gap-2 text-[12px]">
                <div className="min-w-0 border-l-2 border-navy pl-2">
                  <span className="font-semibold text-navy block leading-tight">
                    Đang trả lời {replyingTo.authorName}
                    {replyingTo.role === 'AI' ? ' (sẽ gọi @TripMate AI)' : ''}
                  </span>
                  <span className="text-muted line-clamp-1">{replyingTo.preview}</span>
                </div>
                {onClearReply && (
                  <button
                    type="button"
                    onClick={onClearReply}
                    aria-label="Hủy trả lời"
                    className="p-1 rounded-md text-muted hover:text-ink hover:bg-surface shrink-0"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            )}

            {mentionQuery !== null && mentionCandidates.length > 0 && (
              <div
                role="listbox"
                aria-label="Gợi ý gắn thẻ"
                className="mx-3 mt-2 rounded-xl bg-pureWhite border border-[#dfd7c9] shadow-lg py-1 max-h-48 overflow-y-auto tm-scroll z-30"
              >
                {mentionCandidates.map((cand, idx) => (
                  <button
                    key={cand.id}
                    type="button"
                    role="option"
                    aria-selected={idx === mentionIndex}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      applyMention(cand.tag);
                    }}
                    className={`w-full px-3 py-2 text-left flex items-center justify-between gap-2 transition-colors ${
                      idx === mentionIndex ? 'bg-surface text-navy' : 'hover:bg-canvas text-ink'
                    }`}
                  >
                    <span className="inline-flex items-center gap-2 min-w-0">
                      <span
                        className={`w-6 h-6 rounded-full text-[11px] font-semibold flex items-center justify-center shrink-0 ${
                          cand.isAi ? 'bg-navy text-canvas' : 'bg-surface text-navy'
                        }`}
                      >
                        {cand.isAi ? 'AI' : '@'}
                      </span>
                      <span className="text-[13px] font-semibold truncate">{cand.label}</span>
                    </span>
                    <span className="text-[11.5px] text-muted shrink-0">{cand.sub}</span>
                  </button>
                ))}
              </div>
            )}

            <form onSubmit={onSendChat} className="p-3">
              <div className="flex items-end gap-1.5 min-w-0">
                {onSubmitTripPrep && (
                  <button
                    type="button"
                    onClick={() => {
                      setShowEmojiPicker(false);
                      setShowPrepForm((v) => !v);
                    }}
                    title={t('chat.prepButton')}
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
                  title={t('chat.emojiTitle')}
                  className={`h-10 w-9 rounded-xl border text-graphite hover:text-ink inline-flex items-center justify-center shrink-0 transition-colors ${
                    showEmojiPicker ? 'bg-surface border-navy text-navy' : 'bg-canvas border-[#dfd7c9]'
                  }`}
                >
                  <Smile className="w-4 h-4" />
                </button>
                <div className="relative flex-1 min-w-0 flex items-end">
                  <textarea
                    ref={inputRef}
                    rows={1}
                    value={inputMsg}
                    onChange={(e) => {
                      const val = e.target.value;
                      setInputMsg(val);
                      detectMentionQuery(val);
                      if (val.trim()) onTyping?.();
                    }}
                    onKeyDown={(e) => {
                      if (mentionQuery !== null && mentionCandidates.length > 0) {
                        if (e.key === 'ArrowDown') {
                          e.preventDefault();
                          setMentionIndex((i) => (i + 1) % mentionCandidates.length);
                          return;
                        }
                        if (e.key === 'ArrowUp') {
                          e.preventDefault();
                          setMentionIndex((i) => (i - 1 + mentionCandidates.length) % mentionCandidates.length);
                          return;
                        }
                        if (e.key === 'Tab' || e.key === 'Enter') {
                          e.preventDefault();
                          applyMention(mentionCandidates[mentionIndex]?.tag || '@TripMate');
                          return;
                        }
                        if (e.key === 'Escape') {
                          setMentionQuery(null);
                          return;
                        }
                      }
                      if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                        e.preventDefault();
                        e.currentTarget.form?.requestSubmit();
                      }
                    }}
                    placeholder={t('chat.placeholder')}
                    className="w-full min-h-[40px] max-h-[140px] py-2.5 pl-3.5 pr-11 rounded-xl bg-canvas border border-[#dfd7c9] text-[13px] leading-[1.4] text-ink placeholder:text-muted focus:outline-none focus:border-navy resize-none overflow-y-auto tm-scroll"
                  />
                  <button
                    type="submit"
                    className="absolute right-1.5 bottom-1.5 w-8 h-8 rounded-lg bg-navy text-pureWhite hover:bg-navy/90 transition-colors flex items-center justify-center"
                    title="Gửi tin nhắn (Enter để gửi, Shift+Enter xuống dòng)"
                  >
                    <Send className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </form>
          </div>
      </div>
    </div>
  );
};
