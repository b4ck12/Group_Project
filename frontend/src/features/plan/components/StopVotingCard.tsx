import { useState } from 'react';
import { Button, Card } from '../../../components/ui/index.ts';
import type { CandidateOption } from '../../../types/consensus.ts';
import type { PlanStopResponse } from '../../../types/plan.ts';

export interface StopVotingCardProps {
  stop: PlanStopResponse;
  orderNumber: number;
  currentUser: string;
  isHost: boolean;
  showAllDetails?: boolean;
  votedCandidateIds?: string[];
  onVoteCandidate: (stopId: string, candidateId: string) => void;
  onSuggestCandidate?: (stopId: string, feedback: string) => void;
  onConfirmStop?: (stopId: string) => void;
  onOpenBackupModal?: (stop: PlanStopResponse) => void;
  onOpenDishesModal?: (stop: PlanStopResponse) => void;
}

function getGoogleMapsUrl(name: string, address?: string | null): string {
  const query = [name, address].filter(Boolean).join(', ');
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`;
}

/**
 * StopVotingCard (TASK-315).
 * Positive-only Likes (no Dislike), full-aspect images, Google Maps links,
 * showAllDetails support, and 2-way @TripMate feedback.
 */
export function StopVotingCard({
  stop,
  orderNumber,
  isHost,
  showAllDetails = false,
  votedCandidateIds = [],
  onVoteCandidate,
  onSuggestCandidate,
  onConfirmStop,
  onOpenBackupModal,
  onOpenDishesModal,
}: StopVotingCardProps) {
  const [expandedStop, setExpandedStop] = useState(false);
  const [expandedCandId, setExpandedCandId] = useState<string | null>(null);
  const [suggestOpen, setSuggestOpen] = useState(false);
  const [suggestText, setSuggestText] = useState('');

  const candidates: CandidateOption[] = stop.candidate_options ?? [];
  const isConfirmed = stop.is_finalized_stop || stop.stop_status === 'SELECTED_AFTER_VOTE';
  const isSkipped = stop.stop_status === 'SKIPPED_ON_TRIP';
  const isAdapted = stop.stop_status === 'ADAPTED_ON_TRIP';
  const isOpen = showAllDetails || !isConfirmed || expandedStop;

  return (
    <Card
      tone={isAdapted ? 'sand' : 'pure'}
      className={`p-3.5 space-y-2.5 ${isSkipped ? 'opacity-70' : ''}`}
    >
      <div
        onClick={() => setExpandedStop((v) => !v)}
        className="flex items-center justify-between gap-3 cursor-pointer"
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="w-5 h-5 rounded-full bg-[#12305c] text-[#ffffff] text-[11px] font-semibold flex items-center justify-center shrink-0">
            {orderNumber}
          </span>
          <h4
            className={`text-[13.5px] font-semibold truncate ${
              isSkipped ? 'line-through text-[#bf5431]' : 'text-[#182230]'
            }`}
          >
            {stop.place_name}
          </h4>
        </div>
        {stop.estimated_cost !== null && stop.estimated_cost !== undefined && (
          <span className="text-[12px] font-medium text-[#52606d] tabular-nums shrink-0">
            {Number(stop.estimated_cost).toLocaleString('vi-VN')}đ
          </span>
        )}
      </div>

      {isOpen && (
        <div className="space-y-2.5 pt-1">
          {(isConfirmed || isAdapted || candidates.length === 0) && stop.note && (
            <p className="text-[13px] text-[#3e4c59] leading-relaxed">{stop.note}</p>
          )}

          {isConfirmed && stop.address && (
            <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-[#264e41]">
              <span>Đã chốt · {stop.address}</span>
              <a
                href={getGoogleMapsUrl(stop.place_name, stop.address)}
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium text-[#12305c] hover:underline"
              >
                Google Maps
              </a>
            </div>
          )}

          {!isConfirmed && !isSkipped && candidates.length > 0 && (
            <div className="space-y-1.5">
              {candidates.map((cand) => {
                const isCandOpen = showAllDetails || expandedCandId === cand.candidate_id;
                const hasVoted = votedCandidateIds.includes(cand.candidate_id);
                return (
                  <div
                    key={cand.candidate_id}
                    onClick={() =>
                      setExpandedCandId((cur) =>
                        cur === cand.candidate_id ? null : cand.candidate_id
                      )
                    }
                    className={`py-2 px-3 rounded-[9px] border transition-colors cursor-pointer ${
                      isCandOpen
                        ? 'bg-[#faf7f2] border-[#dfd7c9]'
                        : 'bg-[#faf7f2]/60 border-transparent hover:bg-[#f4efe6] hover:border-[#dfd7c9]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[13px] font-medium text-[#182230] truncate">
                        {cand.place_name}
                      </span>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onVoteCandidate(stop.id, cand.candidate_id);
                        }}
                        className={`h-7 px-2.5 rounded-[6px] text-[12px] font-medium transition-colors shrink-0 ${
                          hasVoted
                            ? 'bg-[#264e41]/15 text-[#264e41]'
                            : 'text-[#52606d] hover:text-[#182230] hover:bg-[#f4efe6]'
                        }`}
                      >
                        {hasVoted ? 'Đã thích' : 'Thích'}
                      </button>
                    </div>

                    {isCandOpen && (
                      <div className="mt-2.5 space-y-2 text-[12.5px] text-[#3e4c59]">
                        {cand.image_url && (
                          <div className="w-full rounded-[10px] overflow-hidden bg-[#f4efe6]">
                            <img
                              src={cand.image_url}
                              alt={cand.place_name}
                              className="w-full h-auto max-h-[420px] object-contain block"
                            />
                          </div>
                        )}
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2 min-w-0">
                            {cand.address && <span className="text-[#52606d]">{cand.address}</span>}
                            <a
                              href={getGoogleMapsUrl(cand.place_name, cand.address)}
                              target="_blank"
                              rel="noopener noreferrer"
                              onClick={(e) => e.stopPropagation()}
                              className="font-medium text-[#12305c] hover:underline"
                            >
                              Google Maps
                            </a>
                          </div>
                          <span className="font-medium text-[#12305c] tabular-nums">
                            {cand.estimated_cost.toLocaleString('vi-VN')}đ
                          </span>
                        </div>
                        {cand.description && <p className="leading-relaxed">{cand.description}</p>}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {!isConfirmed && !isSkipped && onSuggestCandidate && (
            suggestOpen ? (
              <div className="flex items-center gap-2 pt-1">
                <input
                  type="text"
                  value={suggestText}
                  onChange={(e) => setSuggestText(e.target.value)}
                  placeholder="Đề xuất quán khác cho @TripMate..."
                  className="flex-1 h-9 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[12.5px] text-[#182230] focus:outline-none focus:border-[#12305c]"
                />
                <Button
                  size="sm"
                  onClick={() => {
                    if (!suggestText.trim()) return;
                    onSuggestCandidate(stop.id, suggestText.trim());
                    setSuggestText('');
                    setSuggestOpen(false);
                  }}
                >
                  Gửi
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setSuggestOpen(false)}>
                  Hủy
                </Button>
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <Button size="sm" variant="secondary" onClick={() => setSuggestOpen(true)}>
                  + Đề xuất khác
                </Button>
                {onConfirmStop && (
                  <Button
                    size="sm"
                    disabled={!isHost}
                    onClick={() => onConfirmStop(stop.id)}
                  >
                    {isHost ? 'Chốt điểm này' : 'Chỉ Host chốt'}
                  </Button>
                )}
              </div>
            )
          )}

          <div className="flex flex-wrap items-center gap-2 pt-1">
            {onOpenBackupModal && stop.backup_options && stop.backup_options.length > 0 && !isSkipped && (
              <Button size="sm" variant="secondary" onClick={() => onOpenBackupModal(stop)}>
                Rổ dự phòng
              </Button>
            )}
            {onOpenDishesModal && stop.recommended_dishes && stop.recommended_dishes.length > 0 && (
              <Button size="sm" variant="secondary" onClick={() => onOpenDishesModal(stop)}>
                Thực đơn quán
              </Button>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}
