import { useState } from 'react';
import { Button, Card } from '../../../components/ui/index.ts';
import { useTranslation } from '../../../i18n/context.ts';

export interface MacroDayThemeOption {
  id: string;
  themeTitle: string;
  mainMission: string;
  votesCount: number;
  hasVoted?: boolean;
}

export interface MacroDayPlan {
  day: number;
  title: string;
  themeOptions: MacroDayThemeOption[];
}

export interface MacroDirectionOption {
  key: string;
  title: string;
  tag: string;
  estCost: string;
  vibe: string;
  image?: string;
  votesCount: number;
  hasVoted?: boolean;
  daysOverview: MacroDayPlan[];
}

export interface MacroRoadmapCardProps {
  proposals: MacroDirectionOption[];
  selectedKey: string;
  isHost: boolean;
  showAllDetails?: boolean;
  onToggleShowAllDetails?: () => void;
  onSelectProposal: (key: string) => void;
  onVoteProposal: (key: string) => void;
  onSuggestMacroOption?: (feedback: string) => void;
  onVoteDayTheme?: (proposalKey: string, day: number, themeId: string) => void;
  onSuggestDayTheme?: (proposalKey: string, day: number, feedback: string) => void;
  onConfirmMacroPlan: (proposal: MacroDirectionOption) => void;
}

/**
 * MacroRoadmapCard (TASK-407).
 * Separates Phần 1 (Hướng đi tổng thể) and Phần 2 (Chủ đề từng ngày),
 * omits A/B/C/D badges and Dislike buttons, supports two-way @TripMate feedback,
 * and places minimal Chốt Khung Chính button at bottom of scroll content.
 */
export function MacroRoadmapCard({
  proposals,
  selectedKey,
  isHost,
  showAllDetails = false,
  onToggleShowAllDetails,
  onSelectProposal,
  onVoteProposal,
  onSuggestMacroOption,
  onVoteDayTheme,
  onSuggestDayTheme,
  onConfirmMacroPlan,
}: MacroRoadmapCardProps) {
  const { t } = useTranslation();
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [macroFeedback, setMacroFeedback] = useState('');
  const [addingMacro, setAddingMacro] = useState(false);
  const [addingThemeDay, setAddingThemeDay] = useState<number | null>(null);
  const [themeFeedback, setThemeFeedback] = useState('');

  const activeProposal = proposals.find((p) => p.key === selectedKey) ?? proposals[0];

  return (
    <div className="space-y-3 bg-[#f4efe6] p-3.5 rounded-[12px]">
      <Card tone="pure" className="p-3 space-y-2">
        <div className="flex items-center justify-between gap-2 pb-1.5 border-b border-[#e6dfd3]">
          <span className="text-[12.5px] font-semibold text-[#182230]">
            <span className="text-[#12305c]">Phần 1</span> · Hướng đi tổng thể
          </span>
          {onToggleShowAllDetails && (
            <button
              type="button"
              onClick={onToggleShowAllDetails}
              className="text-[11.5px] font-medium text-[#12305c] hover:underline"
            >
              {showAllDetails ? t('plan.collapseDetails') : t('plan.showAllDetails')}
            </button>
          )}
        </div>

        <div className="space-y-1.5">
          {proposals.map((prop) => {
            const isSelected = prop.key === selectedKey;
            const isOpen = showAllDetails || expandedId === `macro-${prop.key}`;
            return (
              <div
                key={prop.key}
                onClick={() => {
                  onSelectProposal(prop.key);
                  setExpandedId((prev) => (prev === `macro-${prop.key}` ? null : `macro-${prop.key}`));
                }}
                className={`py-2 px-2.5 rounded-[8px] border cursor-pointer transition-colors ${
                  isSelected
                    ? 'bg-[#faf7f2] border-[#12305c]/40'
                    : 'bg-[#faf7f2]/60 border-transparent hover:bg-[#faf7f2] hover:border-[#dfd7c9]'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[13px] font-semibold text-[#182230] truncate">
                    {prop.title}
                  </span>
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onVoteProposal(prop.key);
                    }}
                    className={`h-7 px-2.5 rounded-[6px] text-[12px] font-medium shrink-0 ${
                      prop.hasVoted
                        ? 'bg-[#264e41]/15 text-[#264e41]'
                        : 'text-[#52606d] hover:text-[#182230] hover:bg-[#f4efe6]'
                    }`}
                  >
                    {t('plan.like')} {prop.votesCount > 0 ? prop.votesCount : ''}
                  </button>
                </div>

                {isOpen && (
                  <div className="mt-2 space-y-1.5 text-[12.5px] text-[#3e4c59]">
                    {prop.image && (
                      <div className="w-full rounded-[10px] overflow-hidden bg-[#f4efe6]">
                        <img
                          src={prop.image}
                          alt={prop.title}
                          className="w-full h-auto max-h-[420px] object-contain block"
                        />
                      </div>
                    )}
                    <div className="flex items-center justify-between text-[12px]">
                      <a
                        href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(prop.title)}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="font-medium text-[#12305c] hover:underline"
                      >
                        {t('plan.googleMaps')}
                      </a>
                      <span className="font-medium text-[#12305c]">{prop.estCost}</span>
                    </div>
                    <p>{prop.vibe}</p>
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {onSuggestMacroOption && (
          addingMacro ? (
            <div className="flex items-center gap-2 pt-1">
              <input
                type="text"
                value={macroFeedback}
                onChange={(e) => setMacroFeedback(e.target.value)}
                placeholder="Góp ý / đề xuất hướng đi khác cho @TripMate..."
                className="flex-1 h-9 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[12.5px]"
              />
              <Button
                size="sm"
                onClick={() => {
                  if (!macroFeedback.trim()) return;
                  onSuggestMacroOption(macroFeedback.trim());
                  setMacroFeedback('');
                  setAddingMacro(false);
                }}
              >
                Gửi
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setAddingMacro(false)}>
                Hủy
              </Button>
            </div>
          ) : (
            <Button size="sm" variant="secondary" onClick={() => setAddingMacro(true)}>
              + Góp ý / Đề xuất hướng đi
            </Button>
          )
        )}
      </Card>

      {activeProposal && (
        <Card tone="pure" className="p-3 space-y-2.5">
          <div className="pb-1.5 border-b border-[#e6dfd3]">
            <span className="text-[12.5px] font-semibold text-[#182230]">
              <span className="text-[#264e41]">Phần 2</span> · Chủ đề từng ngày
            </span>
          </div>

          {activeProposal.daysOverview.map((dayPlan) => (
            <Card key={dayPlan.day} tone="nested" className="p-2.5 space-y-1.5">
              <div className="text-[12px] font-semibold text-[#12305c]">Ngày {dayPlan.day}</div>
              {dayPlan.themeOptions.map((opt) => {
                const isOpen = showAllDetails || expandedId === opt.id;
                return (
                  <div
                    key={opt.id}
                    onClick={() => setExpandedId((prev) => (prev === opt.id ? null : opt.id))}
                    className="py-1.5 px-2.5 rounded-[8px] bg-[#ffffff] border border-[#e6dfd3] cursor-pointer"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[13px] font-medium text-[#182230] truncate">
                        {opt.themeTitle}
                      </span>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onVoteDayTheme?.(activeProposal.key, dayPlan.day, opt.id);
                        }}
                        className={`h-7 px-2.5 rounded-[6px] text-[12px] font-medium shrink-0 ${
                          opt.hasVoted
                            ? 'bg-[#264e41]/15 text-[#264e41]'
                            : 'text-[#52606d] hover:text-[#182230] hover:bg-[#f4efe6]'
                        }`}
                      >
                        {t('plan.like')} {opt.votesCount > 0 ? opt.votesCount : ''}
                      </button>
                    </div>
                    {isOpen && <p className="mt-1.5 text-[12.5px] text-[#3e4c59]">{opt.mainMission}</p>}
                  </div>
                );
              })}

              {onSuggestDayTheme && (
                addingThemeDay === dayPlan.day ? (
                  <div className="flex items-center gap-2 pt-1">
                    <input
                      type="text"
                      value={themeFeedback}
                      onChange={(e) => setThemeFeedback(e.target.value)}
                      placeholder={`Góp ý chủ đề Ngày ${dayPlan.day}...`}
                      className="flex-1 h-8 px-2.5 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] text-[12px]"
                    />
                    <Button
                      size="sm"
                      onClick={() => {
                        if (!themeFeedback.trim()) return;
                        onSuggestDayTheme(activeProposal.key, dayPlan.day, themeFeedback.trim());
                        setThemeFeedback('');
                        setAddingThemeDay(null);
                      }}
                    >
                      Gửi
                    </Button>
                  </div>
                ) : (
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => setAddingThemeDay(dayPlan.day)}
                  >
                    + Góp ý / Sửa chủ đề Ngày {dayPlan.day}
                  </Button>
                )
              )}
            </Card>
          ))}
        </Card>
      )}

      {activeProposal && (
        <div className="flex justify-end pt-1">
          <Button
            disabled={!isHost}
            onClick={() => onConfirmMacroPlan(activeProposal)}
          >
            {t('plan.confirmMacro')} →
          </Button>
        </div>
      )}
    </div>
  );
}
