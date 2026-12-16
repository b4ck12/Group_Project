import { useState, type FormEvent } from 'react';
import { Button, Card } from '../../../components/ui/index.ts';
import { useTranslation } from '../../../i18n/context.ts';
import type { ChatMessageResponse } from '../../../types/chat.ts';

export interface PrepFormPayload {
  destination: string;
  duration: string;
  availableWindow: string;
  budget: string;
  theme: string;
}

export interface RoomChatPageProps {
  messages: ChatMessageResponse[];
  hostUserId?: string;
  currentUserId?: string;
  isStreaming?: boolean;
  streamingText?: string;
  onSendMessage: (content: string, type?: 'CHAT' | 'PREP_FORM' | 'AGENT_QA') => void;
  onSubmitPrepForm?: (payload: PrepFormPayload) => void;
}

const EMOJI_LIST = ['😄', '😍', '👍', '❤️', '🙏', '🔥', '🎉', '😋', '🍜', '☕', '🏖️', '🌧️', '📸', '🚗', '🧳', '✨'];

/**
 * Realtime Room Chat & Token Streaming UI (TASK-406).
 * Features: Host Crown icon on avatar, Emoji picker, collapsible Prep Form appendix,
 * zero prompt chips / stickers / selection cards inside chat.
 */
export function RoomChatPage({
  messages,
  hostUserId = 'usr_001',
  currentUserId = 'usr_001',
  isStreaming = false,
  streamingText = '',
  onSendMessage,
  onSubmitPrepForm,
}: RoomChatPageProps) {
  const { t } = useTranslation();
  const [input, setInput] = useState('');
  const [showEmoji, setShowEmoji] = useState(false);
  const [showPrep, setShowPrep] = useState(false);
  const [prepDest, setPrepDest] = useState('Phố Cổ Hội An');
  const [prepDays, setPrepDays] = useState('3 ngày 2 đêm');
  const [prepWindow, setPrepWindow] = useState('');
  const [prepBudget, setPrepBudget] = useState('~4.5tr/ng');
  const [prepTheme, setPrepTheme] = useState('Vừa sức · Ăn chay không cay');

  const handleChatSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!input.trim()) return;
    const text = input.trim();
    const msgType = text.includes('@TripMate') ? 'AGENT_QA' : 'CHAT';
    onSendMessage(text, msgType);
    setInput('');
  };

  const handlePrepSubmit = (e: FormEvent) => {
    e.preventDefault();
    onSubmitPrepForm?.({
      destination: prepDest,
      duration: prepDays,
      availableWindow: prepWindow,
      budget: prepBudget,
      theme: prepTheme,
    });
    onSendMessage(
      `@TripMate Chuẩn bị chuyến đi: ${prepDest} (${prepDays}${prepWindow ? `, rảnh ${prepWindow}` : ''}, ngân sách ${prepBudget}, sở thích: ${prepTheme}).`,
      'PREP_FORM'
    );
    setShowPrep(false);
  };

  return (
    <Card tone="pure" className="h-full flex flex-col overflow-hidden">
      <div className="h-[48px] px-4 border-b border-[#e6dfd3] flex items-center justify-between shrink-0">
        <h3 className="text-[14px] font-semibold text-[#182230]">{t('chat.title')}</h3>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto px-4 py-4 space-y-3.5">
        {messages.map((m) => {
          const isMe = m.user_id === currentUserId && m.role === 'USER';
          const isHost = m.role === 'USER' && m.user_id === hostUserId;
          const isAi = m.role === 'AI';

          return (
            <div key={m.id} className={`flex flex-col ${isMe ? 'items-end' : 'items-start'}`}>
              <div className="flex items-center gap-1.5 mb-1">
                {!isMe && (
                  <span className="relative inline-flex mt-0.5">
                    {isHost && (
                      <span
                        title="Trưởng nhóm"
                        className="absolute -top-2.5 left-1/2 -translate-x-1/2 text-[11px] leading-none"
                      >
                        👑
                      </span>
                    )}
                    <span className="w-5 h-5 rounded-full bg-[#f4efe6] border border-[#dfd7c9] text-[#12305c] text-[10px] font-semibold flex items-center justify-center">
                      {isAi ? 'TM' : 'TV'}
                    </span>
                  </span>
                )}
                <span className="text-[12px] font-semibold text-[#182230]">
                  {isAi ? '@TripMate' : isMe ? 'Bạn' : 'Thành viên'}
                </span>
              </div>

              <div
                className={`max-w-[92%] px-3.5 py-2.5 rounded-[10px] text-[13.5px] leading-relaxed ${
                  isMe ? 'bg-[#f4efe6] text-[#182230]' : 'bg-[#faf7f2] text-[#182230]'
                }`}
              >
                {m.content}
              </div>
            </div>
          );
        })}

        {isStreaming && (
          <div className="px-3.5 py-2.5 rounded-[10px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px] text-[#182230]">
            <span className="font-semibold text-[#12305c] mr-1.5">@TripMate</span>
            <span>{streamingText || 'Đang xử lý...'}</span>
          </div>
        )}
      </div>

      <div className="border-t border-[#e6dfd3] bg-[#ffffff] shrink-0">
        {showPrep && (
          <form
            onSubmit={handlePrepSubmit}
            className="mx-3 mt-2 p-3 rounded-[12px] bg-[#faf7f2] border border-[#dfd7c9] space-y-2"
          >
            <div className="flex items-center justify-between">
              <span className="text-[12.5px] font-semibold text-[#182230]">
                {t('chat.prepButton')}
              </span>
              <button
                type="button"
                onClick={() => setShowPrep(false)}
                className="text-[12px] text-[#52606d] hover:text-[#182230]"
              >
                ✕
              </button>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <input
                type="text"
                value={prepDest}
                onChange={(e) => setPrepDest(e.target.value)}
                placeholder="Điểm đến"
                className="h-9 px-2.5 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] text-[12.5px]"
              />
              <input
                type="text"
                value={prepDays}
                onChange={(e) => setPrepDays(e.target.value)}
                placeholder="Thời lượng"
                className="h-9 px-2.5 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] text-[12.5px]"
              />
              <input
                type="text"
                value={prepWindow}
                onChange={(e) => setPrepWindow(e.target.value)}
                placeholder="Thời gian rảnh"
                className="h-9 px-2.5 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] text-[12.5px]"
              />
              <input
                type="text"
                value={prepBudget}
                onChange={(e) => setPrepBudget(e.target.value)}
                placeholder="Ngân sách / người"
                className="h-9 px-2.5 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] text-[12.5px]"
              />
            </div>
            <div className="flex items-center gap-2">
              <input
                type="text"
                value={prepTheme}
                onChange={(e) => setPrepTheme(e.target.value)}
                placeholder="Sở thích & lưu ý"
                className="flex-1 h-9 px-2.5 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] text-[12.5px]"
              />
              <Button type="submit" size="sm">
                {t('chat.prepSubmit')}
              </Button>
            </div>
          </form>
        )}

        {showEmoji && (
          <div className="mx-3 mt-2 p-2.5 rounded-[12px] bg-[#faf7f2] border border-[#dfd7c9]">
            <div className="grid grid-cols-8 gap-1">
              {EMOJI_LIST.map((em) => (
                <button
                  key={em}
                  type="button"
                  onClick={() => setInput((prev) => `${prev}${em}`)}
                  className="h-8 rounded-[6px] hover:bg-[#f4efe6] text-[18px] flex items-center justify-center"
                >
                  {em}
                </button>
              ))}
            </div>
          </div>
        )}

        <form onSubmit={handleChatSubmit} className="p-3 flex items-center gap-1.5">
          <button
            type="button"
            title={t('chat.prepButton')}
            onClick={() => {
              setShowEmoji(false);
              setShowPrep((v) => !v);
            }}
            className="h-10 w-9 rounded-[10px] border border-[#dfd7c9] bg-[#faf7f2] text-[#12305c] hover:bg-[#f4efe6] flex items-center justify-center shrink-0"
          >
            📋
          </button>
          <button
            type="button"
            title="Gắn @TripMate"
            onClick={() => {
              if (!input.includes('@TripMate')) setInput(`@TripMate ${input}`);
            }}
            className="h-10 w-9 rounded-[10px] bg-[#f4efe6] text-[#12305c] font-semibold text-[13px] flex items-center justify-center shrink-0"
          >
            @
          </button>
          <button
            type="button"
            title={t('chat.emojiTitle')}
            onClick={() => {
              setShowPrep(false);
              setShowEmoji((v) => !v);
            }}
            className="h-10 w-9 rounded-[10px] border border-[#dfd7c9] bg-[#faf7f2] hover:bg-[#f4efe6] flex items-center justify-center shrink-0"
          >
            😊
          </button>
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={t('chat.placeholder')}
            className="flex-1 h-10 px-3 rounded-[10px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px] text-[#182230] focus:outline-none focus:border-[#12305c]"
          />
          <Button type="submit" size="md">
            Gửi
          </Button>
        </form>
      </div>
    </Card>
  );
}
