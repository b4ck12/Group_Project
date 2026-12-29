import React, { useState } from 'react';
import { X, ArrowRight, History, Loader2, ThumbsUp, Check, ChevronDown, ChevronRight, Compass } from 'lucide-react';
import { PlanVersionSnapshot, ProposalOption, StopStatus } from '../../types';
import { useTranslation } from '../../i18n/context.ts';

interface PlanHistoryModalProps {
  versions: PlanVersionSnapshot[];
  macroProposals?: ProposalOption[];
  selectedProposalKey?: string;
  isLoading?: boolean;
  onClose: () => void;
}

const statusLabelMap: Record<StopStatus, { label: string; style: string }> = {
  INITIAL_PROPOSED: { label: 'Đề xuất ban đầu', style: 'bg-surface text-muted border-ash' },
  VOTING_OPEN: { label: 'Đang bình chọn', style: 'bg-surface text-ink border-[#dfd7c9]' },
  SELECTED_AFTER_VOTE: { label: 'Đã chọn (Bản 1)', style: 'bg-moss/10 text-moss border-moss/25' },
  FINALIZED_LOCKED: { label: 'Đã chốt (Bản 2)', style: 'bg-navy text-pureWhite border-navy' },
  ONGOING_ACTIVE: { label: 'Đang thực hiện', style: 'bg-surface text-navy border-[#dfd7c9]' },
  ADAPTED_ON_TRIP: { label: 'Điểm thay thế (Bản 3)', style: 'bg-moss text-pureWhite border-moss' },
  SKIPPED_ON_TRIP: { label: 'Đã thay thế / bỏ qua', style: 'bg-terracotta/10 text-terracotta border-terracotta/25 line-through' },
};

const planStatusLabelMap: Record<PlanVersionSnapshot['status'], string> = {
  VOTING: 'Đang chọn',
  FINALIZED: 'Đã chốt',
  ONGOING: 'Đang diễn ra',
};

export const PlanHistoryModal: React.FC<PlanHistoryModalProps> = ({
  versions,
  macroProposals = [],
  selectedProposalKey,
  isLoading = false,
  onClose,
}) => {
  const { t } = useTranslation();
  const [showAllVotes, setShowAllVotes] = useState(true);
  const [collapsedVoteRows, setCollapsedVoteRows] = useState<Record<string, boolean>>({});

  const hasAnyVoteData =
    versions.some((ver) =>
      ver.day1Summary.some(
        (item) => (item.candidates && item.candidates.length > 0) || (item.upVotes ?? 0) > 0
      )
    ) || macroProposals.some((p) => (p.votes?.length || 0) > 0);

  const visibleMacroProposals = macroProposals.filter(
    (p) => (p.votes && p.votes.length > 0) || macroProposals.length > 1
  );

  const toggleRowVotes = (rowKey: string, defaultOpen: boolean) => {
    setCollapsedVoteRows((prev) => {
      const currentOpen = prev[rowKey] === undefined ? defaultOpen : !prev[rowKey];
      return { ...prev, [rowKey]: currentOpen };
    });
  };

  return (
    <div className="tm-modal-scope fixed inset-0 z-50 bg-ink/35 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-pureWhite border border-[#dfd7c9] rounded-2xl max-w-4xl w-full max-h-[88vh] flex flex-col overflow-hidden">
        <div className="px-6 py-4 bg-pureWhite border-b border-ash flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 min-w-0">
            <History className="w-4 h-4 text-navy shrink-0" />
            <h3 className="text-base font-semibold text-ink leading-tight truncate">
              {t('modals.historyTitle')}
            </h3>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {hasAnyVoteData && (
              <button
                type="button"
                onClick={() => {
                  setShowAllVotes((v) => !v);
                  setCollapsedVoteRows({});
                }}
                className="h-7 px-2.5 rounded-[7px] border border-[#dfd7c9] bg-canvas hover:bg-surface text-[12px] font-medium text-navy inline-flex items-center gap-1.5 transition-colors"
              >
                <ThumbsUp className="w-3 h-3" />
                <span>{showAllVotes ? 'Thu gọn chi tiết vote' : 'Hiện chi tiết đã vote'}</span>
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg hover:bg-surface transition-colors text-graphite"
              aria-label="Đóng hộp thoại lịch sử"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        <div className="overflow-y-auto tm-scroll divide-y divide-[#dfd7c9] bg-pureWhite">
          {!isLoading && visibleMacroProposals.length > 0 && (
            <div className="px-6 py-4 bg-canvas/50 space-y-2.5">
              <div className="flex items-center gap-2 text-[13px] font-semibold text-navy">
                <Compass className="w-4 h-4 shrink-0" />
                <span>Kết quả bình chọn Hướng đi tổng thể (Phần 1)</span>
              </div>
              <div className="space-y-1.5">
                {visibleMacroProposals.map((prop) => {
                  const voters = prop.votes || [];
                  const isChosen = selectedProposalKey === prop.key;
                  return (
                    <div
                      key={prop.key}
                      className={`px-3 py-2 rounded-[9px] border text-[12.5px] flex flex-wrap items-center justify-between gap-2 ${
                        isChosen
                          ? 'bg-moss/8 border-moss/30 text-ink'
                          : 'bg-pureWhite border-ash text-graphite'
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        {isChosen ? (
                          <Check className="w-3.5 h-3.5 text-moss shrink-0" />
                        ) : (
                          <span className="w-3.5 text-center text-muted shrink-0">·</span>
                        )}
                        <span className={isChosen ? 'font-semibold text-ink' : 'font-medium'}>
                          {prop.title}
                        </span>
                        {isChosen && (
                          <span className="px-1.5 py-0.5 rounded bg-moss/15 text-moss text-[10.5px] font-medium">
                            Hướng đã chọn
                          </span>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5 text-[11.5px] shrink-0">
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-surface text-navy font-medium">
                          <ThumbsUp className="w-3 h-3" />
                          <span>{voters.length}</span>
                        </span>
                        {voters.length > 0 && (
                          <span className="text-muted max-w-[220px] truncate" title={voters.join(', ')}>
                            {voters.join(', ')}
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {isLoading ? (
            <div className="px-6 py-12 flex flex-col items-center justify-center gap-2 text-muted text-[13px]">
              <Loader2 className="w-5 h-5 animate-spin text-navy" />
              <span>Đang tải nhật ký phiên bản lịch trình...</span>
            </div>
          ) : versions.length === 0 ? (
            <div className="px-6 py-12 text-center space-y-1.5">
              <p className="text-[14px] font-medium text-ink">Chưa có nhật ký lịch trình nào</p>
              <p className="text-[12.5px] text-muted">
                Khi nhóm tạo lịch trình, bình chọn điểm dừng, chốt bản cuối hoặc thay thế điểm dừng, lịch sử từng phiên bản sẽ tự động lưu tại đây.
              </p>
            </div>
          ) : (
            versions.map((ver, idx) => {
              const skippedOrRejected = Array.from(
                new Set([
                  ...(ver.rejectedCandidates || []),
                  ...(ver.skippedNames || []),
                ])
              ).filter(Boolean);

              return (
                <div key={`${ver.version}-${idx}`} className="px-6 py-5 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <span
                        className={`px-2.5 py-0.5 rounded-[6px] text-[12px] font-mono font-medium ${
                          ver.status === 'ONGOING'
                            ? 'bg-terracotta/15 text-terracotta'
                            : ver.status === 'FINALIZED'
                            ? 'bg-navy text-pureWhite'
                            : 'bg-moss/15 text-moss'
                        }`}
                      >
                        Lịch trình {ver.version} · {planStatusLabelMap[ver.status]}
                      </span>
                      <h4 className="text-[14px] font-medium text-ink">{ver.stageLabel}</h4>
                    </div>
                    <span className="text-[12px] font-mono text-muted">
                      {ver.createdAt}
                    </span>
                  </div>

                  <p className="text-[13px] text-graphite">{ver.note}</p>

                  {ver.day1Summary.length > 0 ? (
                    <div className="border-t border-ash divide-y divide-ash">
                      {ver.day1Summary.map((item, sIdx) => {
                        const badge = statusLabelMap[item.status] || statusLabelMap.INITIAL_PROPOSED;
                        const candidates = item.candidates || [];
                        const totalVotes = candidates.reduce((acc, c) => acc + c.votesCount, 0);
                        const hasVoteBreakdown = candidates.length > 0;
                        const rowKey = `${ver.version}-${idx}-${item.id || sIdx}`;
                        // Auto-expand on v1 (or whenever user keeps "Hiện chi tiết đã vote" active and stop has candidates)
                        const defaultOpen = showAllVotes && (ver.status === 'VOTING' || totalVotes > 0);
                        const isVotesOpen =
                          collapsedVoteRows[rowKey] === undefined
                            ? defaultOpen
                            : !collapsedVoteRows[rowKey];

                        const sortedCandidates = [...candidates].sort((a, b) => {
                          if (a.isSelected !== b.isSelected) return a.isSelected ? -1 : 1;
                          return b.votesCount - a.votesCount;
                        });

                        return (
                          <div
                            key={rowKey}
                            className={`py-2.5 text-[13px] space-y-2 ${
                              item.status === 'SKIPPED_ON_TRIP' ? 'opacity-70' : ''
                            }`}
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex items-center gap-3 min-w-0 flex-1">
                                <span className="font-mono text-[11px] text-muted shrink-0 min-w-[7rem]">
                                  {item.time || '--:--'}
                                </span>
                                <span
                                  className={`font-medium truncate ${
                                    item.status === 'SKIPPED_ON_TRIP'
                                      ? 'line-through text-terracotta'
                                      : 'text-ink'
                                  }`}
                                >
                                  {item.name}
                                </span>
                              </div>
                              <div className="flex items-center gap-2 shrink-0">
                                {hasVoteBreakdown ? (
                                  <button
                                    type="button"
                                    onClick={() => toggleRowVotes(rowKey, defaultOpen)}
                                    className="px-2 py-0.5 rounded-[6px] border border-navy/20 bg-navy/5 hover:bg-navy/10 text-navy text-[11px] font-medium inline-flex items-center gap-1 transition-colors"
                                    title="Xem các phương án & phiếu bình chọn tại trạm này"
                                  >
                                    {isVotesOpen ? (
                                      <ChevronDown className="w-3 h-3" />
                                    ) : (
                                      <ChevronRight className="w-3 h-3" />
                                    )}
                                    <ThumbsUp className="w-3 h-3" />
                                    <span>
                                      {totalVotes > 0
                                        ? `${totalVotes} phiếu · ${candidates.length} PA`
                                        : `${candidates.length} PA bình chọn`}
                                    </span>
                                  </button>
                                ) : (item.upVotes ?? 0) > 0 ? (
                                  <span className="px-2 py-0.5 rounded-[6px] bg-surface text-navy text-[11px] font-medium inline-flex items-center gap-1">
                                    <ThumbsUp className="w-3 h-3" />
                                    <span>{item.upVotes} phiếu</span>
                                  </span>
                                ) : null}
                                <span
                                  className={`px-2 py-0.5 rounded-[6px] border text-[11px] font-medium whitespace-nowrap ${badge.style}`}
                                >
                                  {badge.label}
                                </span>
                              </div>
                            </div>

                            {hasVoteBreakdown && isVotesOpen && (
                              <div className="sm:ml-[7.75rem] rounded-[9px] bg-canvas/70 border border-ash px-3 py-2 space-y-1.5">
                                <p className="text-[11px] font-semibold uppercase tracking-wide text-muted">
                                  Các phương án đã bình chọn ({sortedCandidates.length})
                                </p>
                                <div className="divide-y divide-ash/70">
                                  {sortedCandidates.map((cand) => (
                                    <div
                                      key={cand.id}
                                      className="py-1.5 first:pt-0.5 last:pb-0.5 flex flex-wrap items-center justify-between gap-2 text-[12px]"
                                    >
                                      <div className="flex items-center gap-1.5 min-w-0">
                                        {cand.isSelected ? (
                                          <Check className="w-3.5 h-3.5 text-moss shrink-0" />
                                        ) : (
                                          <span className="w-3.5 text-center text-muted shrink-0">·</span>
                                        )}
                                        <span
                                          className={
                                            cand.isSelected
                                              ? 'font-semibold text-ink'
                                              : 'text-graphite'
                                          }
                                        >
                                          {cand.name}
                                        </span>
                                        {cand.cost && (
                                          <span className="text-[11px] font-mono text-muted shrink-0">
                                            · {cand.cost}
                                          </span>
                                        )}
                                        {cand.isSelected ? (
                                          <span className="px-1.5 py-0.2 rounded bg-moss/15 text-moss text-[10.5px] font-medium shrink-0">
                                            Đã chọn
                                          </span>
                                        ) : (
                                          <span className="text-[10.5px] text-muted shrink-0">
                                            (không chốt)
                                          </span>
                                        )}
                                      </div>

                                      <div className="flex items-center gap-1.5 text-[11.5px] shrink-0">
                                        <span
                                          className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full font-medium ${
                                            cand.votesCount > 0
                                              ? 'bg-navy/10 text-navy'
                                              : 'bg-surface text-muted'
                                          }`}
                                        >
                                          <ThumbsUp className="w-2.5 h-2.5" />
                                          <span>{cand.votesCount}</span>
                                        </span>
                                        {cand.voters.length > 0 && (
                                          <span
                                            className="text-muted max-w-[200px] truncate"
                                            title={cand.voters.join(', ')}
                                          >
                                            {cand.voters.join(', ')}
                                          </span>
                                        )}
                                      </div>
                                    </div>
                                  ))}
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="text-[12.5px] text-muted italic pt-1 border-t border-ash">
                      Phiên bản này chưa có điểm dừng cụ thể.
                    </p>
                  )}

                  {skippedOrRejected.length > 0 && (
                    <div className="pt-2 border-t border-ash">
                      <p className="text-[12px] font-medium text-muted mb-1">
                        Điểm đã thay thế / không chốt ({skippedOrRejected.length})
                      </p>
                      <ul className="text-[12px] text-graphite space-y-0.5 list-disc pl-4">
                        {skippedOrRejected.map((r, rIdx) => (
                          <li key={rIdx}>{r}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {idx < versions.length - 1 && (
                    <div className="flex items-center text-[11px] font-mono text-muted pt-1">
                      <ArrowRight className="w-3 h-3 mr-1 rotate-90" /> Bản kế tiếp (vẫn giữ bản này)
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
};
