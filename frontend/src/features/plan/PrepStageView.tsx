import React from 'react';
import { Check, CheckCircle2, Clock, Compass } from 'lucide-react';
import type { Destination, MemberRole } from '../../types';
import { PaneHeaderControls, PaneHeaderTitleGroup } from '../../components/WorkspaceDock';
import type { PaneHeaderContext } from '../../components/workspaceDockUtils';
import { useTranslation } from '../../i18n/context.ts';

export interface ReadyMemberChip {
  key: string;
  name: string;
  isReady: boolean;
  isSelf: boolean;
}

interface PrepStageViewProps {
  dockHeader?: PaneHeaderContext;
  className?: string;
  activeRole: MemberRole;
  currentUser: string;
  onRequestJoin?: () => void;
  prepDest: string;
  setPrepDest: (v: string) => void;
  prepDays: string;
  setPrepDays: (v: string) => void;
  prepAvailableWindow: string;
  setPrepAvailableWindow: (v: string) => void;
  prepBudget: string;
  setPrepBudget: (v: string) => void;
  prepTheme: string;
  setPrepTheme: (v: string) => void;
  readyMembers: Record<string, boolean>;
  readyMemberChips?: ReadyMemberChip[];
  readyCount: number;
  totalReadyMembers: number;
  allMembersReady: boolean;
  isCurrentUserReady: boolean;
  onToggleReady: (memberKey?: string) => void;
  onCallAgentAfterReady: () => void;
  suggestedDestinations: Destination[];
  onSelectSuggestedDestination?: (dest: Destination) => void;
}

export const PrepStageView: React.FC<PrepStageViewProps> = ({
  dockHeader,
  className = '',
  activeRole,
  currentUser,
  onRequestJoin,
  prepDest,
  setPrepDest,
  prepDays,
  setPrepDays,
  prepAvailableWindow,
  setPrepAvailableWindow,
  prepBudget,
  setPrepBudget,
  prepTheme,
  setPrepTheme,
  readyMembers,
  readyMemberChips,
  readyCount,
  totalReadyMembers,
  allMembersReady,
  isCurrentUserReady,
  onToggleReady,
  onCallAgentAfterReady,
  suggestedDestinations,
  onSelectSuggestedDestination,
}) => {
  const { t, locale } = useTranslation();

  return (
    <div className={`h-full w-full min-h-0 bg-pureWhite flex flex-col overflow-hidden ${className}`}>
      <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
        <PaneHeaderTitleGroup
          ctx={dockHeader}
          title={<h3 className="text-[14px] font-semibold text-ink truncate">{t('room.prepTitle')}</h3>}
          badge={
            <span className="text-[12px] font-mono text-muted shrink-0">
              · {readyCount}/{totalReadyMembers} {locale === 'en' ? 'ready' : 'sẵn sàng'}
            </span>
          }
        />
        <PaneHeaderControls ctx={dockHeader} />
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-5 py-4 bg-pureWhite space-y-5">
        {activeRole === 'guest' && (
          <div className="pb-3 border-b border-ash flex flex-wrap items-center justify-between gap-2 text-[12px]">
            <span className="text-ink">
              {locale === 'en'
                ? 'You are previewing this trip · Request approval to vote.'
                : 'Bạn đang xem qua lịch trình · Cần được duyệt để cùng chọn điểm.'}
            </span>
            {onRequestJoin && (
              <button
                type="button"
                onClick={onRequestJoin}
                className="px-2.5 py-1 rounded-[7px] bg-navy text-pureWhite font-medium"
              >
                {locale === 'en' ? 'Request to join' : 'Xin vào nhóm'}
              </button>
            )}
          </div>
        )}

        <div className="space-y-3.5">
          <div>
            <label className="text-[12px] font-medium text-ink block mb-1">
              {t('planningBar.destination')}
            </label>
            <input
              type="text"
              value={prepDest}
              onChange={(e) => setPrepDest(e.target.value)}
              placeholder={t('chat.prepDestPlaceholder')}
              className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-[12px] font-medium text-ink block mb-1">
                {t('planningBar.duration')}
              </label>
              <input
                type="text"
                value={prepDays}
                onChange={(e) => setPrepDays(e.target.value)}
                placeholder={t('chat.prepDaysPlaceholder')}
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>
            <div>
              <label className="text-[12px] font-medium text-ink block mb-1">
                {locale === 'en' ? 'Estimated Budget' : 'Ngân sách dự kiến'}
              </label>
              <input
                type="text"
                value={prepBudget}
                onChange={(e) => setPrepBudget(e.target.value)}
                placeholder={t('chat.prepBudgetPlaceholder')}
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>
          </div>

          <div>
            <label className="text-[12px] font-medium text-ink block mb-1">
              {locale === 'en' ? 'Available Dates' : 'Thời gian có thể sắp xếp để đi'}
            </label>
            <input
              type="text"
              value={prepAvailableWindow}
              onChange={(e) => setPrepAvailableWindow(e.target.value)}
              placeholder={t('chat.prepWindowPlaceholder')}
              className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
            />
          </div>

          <div>
            <label className="text-[12px] font-medium text-ink block mb-1.5">
              {t('planningBar.vibe')}
            </label>
            <div className="flex flex-wrap gap-1.5 mb-2">
              {(locale === 'en'
                ? ['Heritage & Food', 'Beach & Craft Villages', 'Relaxed Resort', 'Free Exploration']
                : ['Di sản & Ẩm thực', 'Biển & Làng nghề', 'Nghỉ dưỡng nhẹ nhàng', 'Khám phá tự do']
              ).map((theme) => (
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
              placeholder={t('chat.prepThemePlaceholder')}
              className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
            />
          </div>

          <div className="pt-4 border-t border-ash space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[12px] font-medium text-ink">
                {locale === 'en' ? 'Group Readiness' : 'Trạng thái sẵn sàng của nhóm'}
              </span>
              <span className={`text-[12px] font-medium ${allMembersReady ? 'text-moss' : 'text-muted'}`}>
                {readyCount}/{totalReadyMembers} {locale === 'en' ? 'members ready' : 'thành viên đã sẵn sàng'}
              </span>
            </div>

            <div className="flex flex-wrap gap-1.5">
              {(readyMemberChips && readyMemberChips.length > 0
                ? readyMemberChips
                : Object.entries(readyMembers).map(([member, isReady]) => ({
                    key: member,
                    name: member,
                    isReady,
                    isSelf: member === currentUser,
                  }))
              ).map((chip) => (
                <span
                  key={chip.key}
                  className={`px-2.5 py-1 rounded-[7px] text-[12px] font-medium border flex items-center gap-1 ${
                    chip.isReady
                      ? 'bg-moss/10 border-moss/30 text-moss'
                      : 'bg-canvas border-[#dfd7c9] text-muted'
                  }`}
                >
                  {chip.isReady ? <Check className="w-3 h-3" /> : <Clock className="w-3 h-3" />}
                  <span>
                    {chip.isSelf
                      ? `${chip.name} (${locale === 'en' ? 'You' : 'Bạn'})`
                      : chip.name}
                  </span>
                  <span>
                    · {chip.isReady ? (locale === 'en' ? 'Ready' : 'Sẵn sàng') : locale === 'en' ? 'Waiting' : 'Đang đợi'}
                  </span>
                </span>
              ))}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1">
              <button
                type="button"
                disabled={activeRole === 'guest'}
                onClick={() => onToggleReady()}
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
                    ? locale === 'en'
                      ? 'Join room to confirm'
                      : 'Cần tham gia để xác nhận'
                    : isCurrentUserReady
                    ? locale === 'en'
                      ? 'Marked as Ready'
                      : 'Đã xác nhận sẵn sàng'
                    : locale === 'en'
                    ? 'Mark Ready'
                    : 'Xác nhận sẵn sàng'}
                </span>
              </button>

              <button
                type="button"
                disabled={!allMembersReady || activeRole === 'guest'}
                onClick={onCallAgentAfterReady}
                className={`h-10 rounded-[8px] text-[13px] font-medium flex items-center justify-center gap-1.5 transition-colors ${
                  allMembersReady && activeRole !== 'guest'
                    ? 'bg-navy hover:bg-navy/90 text-pureWhite cursor-pointer'
                    : 'bg-surface border border-ash text-muted cursor-not-allowed'
                }`}
              >
                <Compass className="w-4 h-4" />
                <span>
                  {allMembersReady
                    ? locale === 'en'
                      ? 'Ask @TripMate to draft plan'
                      : 'Gọi @TripMate tìm & tính ngày giờ'
                    : `${locale === 'en' ? 'Waiting' : 'Chờ chốt đủ'} (${readyCount}/${totalReadyMembers})`}
                </span>
              </button>
            </div>
          </div>
        </div>

        {suggestedDestinations.length > 0 && (
          <div className="pt-4 border-t border-ash">
            <p className="text-[12px] font-medium text-ink mb-2">
              {locale === 'en' ? 'Suggested destinations from @TripMate:' : 'Gợi ý điểm đến từ @TripMate:'}
            </p>
            <div className="divide-y divide-ash">
              {suggestedDestinations.map((dest) => (
                <div key={dest.id} className="py-3 flex items-start gap-3">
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
                        {locale === 'en' ? 'Select & Plan' : 'Chọn & Lên lịch'}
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
};
