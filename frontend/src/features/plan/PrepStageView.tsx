import React from 'react';
import { Check, CheckCircle2, Clock, Compass } from 'lucide-react';
import type { Destination, MemberRole, TripScope } from '../../types';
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
  activeScope?: TripScope;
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
  prepBudgetMode?: 'per_person' | 'total';
  setPrepBudgetMode?: (mode: 'per_person' | 'total') => void;
  prepOriginCity?: string;
  setPrepOriginCity?: (v: string) => void;
  prepTransitMode?: '' | 'FLIGHT' | 'TRAIN' | 'INTERCITY_BUS' | 'NONE';
  setPrepTransitMode?: (v: '' | 'FLIGHT' | 'TRAIN' | 'INTERCITY_BUS' | 'NONE') => void;
  prepIsTransitPrebooked?: boolean;
  setPrepIsTransitPrebooked?: (v: boolean) => void;
  prepTheme: string;
  setPrepTheme: (v: string) => void;
  onBlurPrepSync?: () => void;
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
  activeRole: _activeRole,
  activeScope = 'VACATION',
  currentUser,
  onRequestJoin: _onRequestJoin,
  prepDest,
  setPrepDest,
  prepDays,
  setPrepDays,
  prepAvailableWindow,
  setPrepAvailableWindow,
  prepBudget,
  setPrepBudget,
  prepBudgetMode = 'per_person',
  setPrepBudgetMode,
  prepOriginCity = '',
  setPrepOriginCity,
  prepTransitMode = '',
  setPrepTransitMode,
  prepIsTransitPrebooked = false,
  setPrepIsTransitPrebooked,
  prepTheme,
  setPrepTheme,
  onBlurPrepSync,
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
  const isEn = locale === 'en';

  return (
    <div className={`h-full w-full min-h-0 min-w-0 bg-pureWhite flex flex-col overflow-hidden ${className}`}>
      <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0 min-w-0">
        <PaneHeaderTitleGroup
          ctx={dockHeader}
          title={<h3 className="text-[14px] font-semibold text-ink truncate">{t('room.prepTitle')}</h3>}
          badge={
            <span className="text-[12px] font-mono text-muted shrink-0">
              · {readyCount}/{totalReadyMembers} {isEn ? 'ready' : 'sẵn sàng'}
            </span>
          }
        />
        <PaneHeaderControls ctx={dockHeader} />
      </div>

      <div className="flex-1 min-h-0 min-w-0 overflow-y-auto overflow-x-hidden tm-scroll px-3.5 sm:px-5 py-4 bg-pureWhite space-y-5">
        <div className="space-y-3.5 min-w-0">
          <div className="min-w-0">
            <label className="text-[12px] font-medium text-ink block mb-1">
              {t('planningBar.destination')}
            </label>
            <input
              type="text"
              value={prepDest}
              onChange={(e) => setPrepDest(e.target.value)}
              onBlur={onBlurPrepSync}
              placeholder={t('chat.prepDestPlaceholder')}
              className="w-full min-w-0 h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
            />
          </div>

          <div className="grid grid-cols-1 xl:grid-cols-2 gap-3 min-w-0">
            <div className="min-w-0">
              <label className="text-[12px] font-medium text-ink block mb-1">
                {t('planningBar.duration')}
              </label>
              <input
                type="text"
                value={prepDays}
                onChange={(e) => setPrepDays(e.target.value)}
                onBlur={onBlurPrepSync}
                placeholder={isEn ? 'Flexible (e.g. 2 days 1 night)' : 'Linh hoạt (VD: 2 ngày 1 đêm)'}
                className="w-full min-w-0 h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center justify-between gap-1 mb-1">
                <label className="text-[12px] font-medium text-ink">
                  {isEn ? 'Estimated Budget' : 'Ngân sách dự kiến'}
                </label>
                {setPrepBudgetMode && (
                  <div className="inline-flex rounded-[6px] border border-[#dfd7c9] bg-canvas p-0.5 text-[11px]">
                    <button
                      type="button"
                      onClick={() => {
                        setPrepBudgetMode('per_person');
                        onBlurPrepSync?.();
                      }}
                      className={`px-1.5 py-0.5 rounded-[4px] font-medium transition-colors ${
                        prepBudgetMode === 'per_person'
                          ? 'bg-navy text-pureWhite'
                          : 'text-graphite hover:text-ink'
                      }`}
                    >
                      {isEn ? '/ person' : '/ người'}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setPrepBudgetMode('total');
                        onBlurPrepSync?.();
                      }}
                      className={`px-1.5 py-0.5 rounded-[4px] font-medium transition-colors ${
                        prepBudgetMode === 'total'
                          ? 'bg-navy text-pureWhite'
                          : 'text-graphite hover:text-ink'
                      }`}
                    >
                      {isEn ? 'Group total' : 'Tổng nhóm'}
                    </button>
                  </div>
                )}
              </div>
              <input
                type="text"
                value={prepBudget}
                onChange={(e) => setPrepBudget(e.target.value)}
                onBlur={onBlurPrepSync}
                placeholder={
                  prepBudgetMode === 'total'
                    ? isEn
                      ? 'e.g. 6 million VND (entire group)'
                      : 'VD: 6 triệu (cả nhóm)'
                    : isEn
                    ? 'e.g. 3 million VND / person'
                    : 'VD: 3 triệu / người'
                }
                className="w-full min-w-0 h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>
          </div>

          <div className="min-w-0">
            <label className="text-[12px] font-medium text-ink block mb-1">
              {isEn ? 'Available Dates' : 'Thời gian có thể sắp xếp để đi'}
            </label>
            <input
              type="text"
              value={prepAvailableWindow}
              onChange={(e) => setPrepAvailableWindow(e.target.value)}
              onBlur={onBlurPrepSync}
              placeholder={t('chat.prepWindowPlaceholder')}
              className="w-full min-w-0 h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
            />
          </div>

          {/* Intercity Origin & Transit fields for VACATION scope (Issue 19) */}
          {activeScope !== 'DAY_HANGOUT' && (setPrepOriginCity || setPrepTransitMode) && (
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-3 min-w-0">
              {setPrepOriginCity && (
                <div className="min-w-0">
                  <label className="text-[12px] font-medium text-ink block mb-1">
                    {isEn ? 'Origin City' : 'Điểm xuất phát'}
                  </label>
                  <input
                    type="text"
                    value={prepOriginCity}
                    onChange={(e) => setPrepOriginCity(e.target.value)}
                    onBlur={onBlurPrepSync}
                    placeholder={isEn ? 'e.g. Hanoi, Ho Chi Minh City...' : 'VD: Hà Nội, TP.HCM...'}
                    className="w-full min-w-0 h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                  />
                </div>
              )}
              {setPrepTransitMode && (
                <div className="min-w-0">
                  <label className="text-[12px] font-medium text-ink block mb-1">
                    {isEn ? 'Intercity Transport' : 'Di chuyển liên tỉnh'}
                  </label>
                  <select
                    value={prepTransitMode}
                    onChange={(e) => {
                      setPrepTransitMode(
                        e.target.value as '' | 'FLIGHT' | 'TRAIN' | 'INTERCITY_BUS' | 'NONE'
                      );
                      onBlurPrepSync?.();
                    }}
                    className="w-full min-w-0 h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                  >
                    <option value="">{isEn ? 'Not decided yet' : 'Chưa chọn'}</option>
                    <option value="FLIGHT">{isEn ? 'Flight' : 'Máy bay'}</option>
                    <option value="TRAIN">{isEn ? 'Train' : 'Tàu hỏa'}</option>
                    <option value="INTERCITY_BUS">{isEn ? 'Intercity Bus' : 'Xe khách'}</option>
                    <option value="NONE">{isEn ? 'Self-arranged / Local' : 'Tự túc'}</option>
                  </select>
                </div>
              )}
              {setPrepIsTransitPrebooked && (
                <label className="xl:col-span-2 inline-flex items-center gap-2 text-[12px] text-graphite cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={Boolean(prepIsTransitPrebooked)}
                    onChange={(e) => {
                      setPrepIsTransitPrebooked(e.target.checked);
                      onBlurPrepSync?.();
                    }}
                    className="rounded border-[#dfd7c9] text-navy focus:ring-navy"
                  />
                  <span>
                    {isEn
                      ? 'Intercity tickets already booked (budget excludes round-trip tickets)'
                      : 'Đã đặt vé di chuyển liên tỉnh trước (ngân sách không tính tiền vé)'}
                  </span>
                </label>
              )}
            </div>
          )}

          <div className="min-w-0">
            <label className="text-[12px] font-medium text-ink block mb-1.5">
              {t('planningBar.vibe')}
            </label>
            {(() => {
              const pacePresets = isEn
                ? ['Relaxed & Leisurely', 'Balanced Pace', 'Action-Packed Explorer', 'Food-Focused']
                : ['Nhẹ nhàng · Nghỉ dưỡng', 'Cân bằng', 'Khám phá nhiều điểm', 'Thiên về Ẩm thực'];
              const allKnownPresets = [
                'Nhẹ nhàng · Nghỉ dưỡng',
                'Cân bằng',
                'Khám phá nhiều điểm',
                'Thiên về Ẩm thực',
                'Relaxed & Leisurely',
                'Balanced Pace',
                'Action-Packed Explorer',
                'Food-Focused',
              ];
              const trimmedTheme = prepTheme.trim();
              const matchedPreset = allKnownPresets.find(
                (p) => trimmedTheme === p || trimmedTheme.startsWith(`${p} | `) || trimmedTheme.startsWith(`${p} · `)
              );
              const customNotes = matchedPreset
                ? trimmedTheme.slice(matchedPreset.length).replace(/^\s*[|·]\s*/, '').trim()
                : trimmedTheme;

              const handleSelectPreset = (preset: string) => {
                if (matchedPreset === preset) {
                  setPrepTheme(customNotes);
                } else {
                  setPrepTheme(customNotes ? `${preset} | ${customNotes}` : preset);
                }
                onBlurPrepSync?.();
              };

              return (
                <div className="flex flex-wrap gap-1.5 mb-2">
                  {pacePresets.map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => handleSelectPreset(preset)}
                      className={`px-2.5 py-1 rounded-[7px] text-[12px] font-medium border transition-colors ${
                        matchedPreset === preset
                          ? 'bg-navy text-pureWhite border-navy'
                          : 'bg-canvas border-[#dfd7c9] text-graphite hover:bg-surface'
                      }`}
                    >
                      {preset}
                    </button>
                  ))}
                </div>
              );
            })()}
            <input
              type="text"
              value={prepTheme}
              onChange={(e) => setPrepTheme(e.target.value)}
              onBlur={onBlurPrepSync}
              placeholder={t('chat.prepThemePlaceholder')}
              className="w-full min-w-0 h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
            />
          </div>

          <div className="pt-4 border-t border-ash space-y-2.5 min-w-0">
            <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
              <span className="text-[12px] font-medium text-ink">
                {isEn ? 'Group Readiness' : 'Trạng thái sẵn sàng của nhóm'}
              </span>
              <span className={`text-[12px] font-medium ${allMembersReady ? 'text-moss' : 'text-muted'}`}>
                {readyCount}/{totalReadyMembers} {isEn ? 'members ready' : 'thành viên đã sẵn sàng'}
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
                onClick={() => onToggleReady()}
                className={`h-10 rounded-[8px] text-[13px] font-medium flex items-center justify-center gap-1.5 border transition-colors ${
                  isCurrentUserReady
                    ? 'bg-moss/10 border-moss/40 text-moss hover:bg-moss/15'
                    : 'bg-pureWhite border-navy text-navy hover:bg-surface'
                }`}
              >
                <CheckCircle2 className="w-4 h-4" />
                <span>
                  {isCurrentUserReady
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
                disabled={!allMembersReady}
                onClick={onCallAgentAfterReady}
                className={`h-10 rounded-[8px] text-[13px] font-medium flex items-center justify-center gap-1.5 transition-colors ${
                  allMembersReady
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
