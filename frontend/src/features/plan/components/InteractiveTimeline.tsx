import { useState } from 'react';
import { Card } from '../../../components/ui/index.ts';
import { useTranslation } from '../../../i18n/context.ts';
import type { EventScope } from '../../../types/event.ts';
import type { PlanStopResponse } from '../../../types/plan.ts';
import { StopVotingCard } from './StopVotingCard.tsx';

export interface FlightSummary {
  route: string;
  estPrice: string;
  details: string;
}

export interface HotelSummary {
  name: string;
  perPersonEst: string;
  details: string;
}

export interface InteractiveTimelineProps {
  tripTitle: string;
  scope: EventScope;
  activeDayTab: 'overview' | 'day1' | 'day2' | 'day3';
  onChangeDayTab: (tab: 'overview' | 'day1' | 'day2' | 'day3') => void;
  stops: PlanStopResponse[];
  flightInfo?: FlightSummary;
  hotelInfo?: HotelSummary;
  currentUser: string;
  isHost: boolean;
  showAllDetails: boolean;
  onToggleShowAllDetails: () => void;
  votedCandidateIds?: string[];
  onVoteCandidate: (stopId: string, candidateId: string) => void;
  onSuggestCandidate?: (stopId: string, feedback: string) => void;
  onConfirmStop?: (stopId: string) => void;
  onOpenBackupModal?: (stop: PlanStopResponse) => void;
  onOpenDishesModal?: (stop: PlanStopResponse) => void;
  onMoveStop?: (stopId: string, direction: 'up' | 'down') => void;
}

/**
 * InteractiveTimeline (TASK-314).
 * Matches fe_demo: clean Tổng Quan (clickable Flight/Hotel, no extra captions, no 2/6 counts),
 * and Ngày 1-3 tabs with StopVotingCard + reorder controls.
 */
export function InteractiveTimeline({
  tripTitle,
  scope,
  activeDayTab,
  onChangeDayTab,
  stops,
  flightInfo,
  hotelInfo,
  currentUser,
  isHost,
  showAllDetails,
  onToggleShowAllDetails,
  votedCandidateIds,
  onVoteCandidate,
  onSuggestCandidate,
  onConfirmStop,
  onOpenBackupModal,
  onOpenDishesModal,
  onMoveStop,
}: InteractiveTimelineProps) {
  const { t } = useTranslation();
  const [flightOpen, setFlightOpen] = useState(false);
  const [hotelOpen, setHotelOpen] = useState(false);

  const dayTabs: { id: 'overview' | 'day1' | 'day2' | 'day3'; label: string }[] =
    scope === 'DAY_HANGOUT'
      ? [
          { id: 'overview', label: 'Tổng Quan' },
          { id: 'day1', label: 'Ngày 1' },
        ]
      : [
          { id: 'overview', label: 'Tổng Quan' },
          { id: 'day1', label: 'Ngày 1' },
          { id: 'day2', label: 'Ngày 2' },
          { id: 'day3', label: 'Ngày 3' },
        ];

  return (
    <div className="flex-1 min-h-0 flex flex-col bg-[#f4efe6]">
      <div className="h-[40px] px-3.5 border-b border-[#e6dfd3] bg-[#faf7f2] flex items-center gap-4 shrink-0 overflow-x-auto">
        {dayTabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => onChangeDayTab(tab.id)}
            className={`h-full text-[13px] border-b-2 transition-colors shrink-0 ${
              activeDayTab === tab.id
                ? 'border-[#12305c] text-[#182230] font-semibold'
                : 'border-transparent text-[#52606d] hover:text-[#182230] font-medium'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {activeDayTab === 'overview' ? (
        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-4 py-4 space-y-3">
          <Card tone="pure" className="p-3.5 flex items-center justify-between gap-2">
            <h3 className="text-[15px] font-semibold text-[#182230]">{tripTitle}</h3>
            <span className="text-[12px] font-medium text-[#12305c] shrink-0">~3.2tr ăn chơi / ng</span>
          </Card>

          {flightInfo && (
            <Card
              tone="pure"
              onClick={() => setFlightOpen((v) => !v)}
              className="px-3.5 py-3 cursor-pointer hover:bg-[#faf7f2] transition-colors"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px] font-semibold text-[#182230] truncate">
                  ✈️ {flightInfo.route}
                </span>
                <span className="text-[12px] font-medium text-[#264e41] shrink-0">
                  {flightInfo.estPrice}
                </span>
              </div>
              {flightOpen && (
                <p className="text-[12px] text-[#52606d] mt-1.5">{flightInfo.details}</p>
              )}
            </Card>
          )}

          {hotelInfo && (
            <Card
              tone="pure"
              onClick={() => setHotelOpen((v) => !v)}
              className="px-3.5 py-3 cursor-pointer hover:bg-[#faf7f2] transition-colors"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-[13px] font-semibold text-[#182230] truncate">
                  🏨 {hotelInfo.name}
                </span>
                <span className="text-[12px] font-medium text-[#12305c] shrink-0">
                  {hotelInfo.perPersonEst}
                </span>
              </div>
              {hotelOpen && (
                <p className="text-[12px] text-[#52606d] mt-1.5">{hotelInfo.details}</p>
              )}
            </Card>
          )}

          <div className="space-y-2 pt-1">
            <Card
              tone="pure"
              onClick={() => onChangeDayTab('day1')}
              className="px-3.5 py-3 cursor-pointer hover:bg-[#faf7f2]"
            >
              <span className="text-[13.5px] font-semibold text-[#182230]">
                Ngày 1 · Di sản &amp; Phố Đèn Lồng
              </span>
            </Card>
            {scope !== 'DAY_HANGOUT' && (
              <>
                <Card
                  tone="pure"
                  onClick={() => onChangeDayTab('day2')}
                  className="px-3.5 py-3 cursor-pointer hover:bg-[#faf7f2]"
                >
                  <span className="text-[13.5px] font-semibold text-[#182230]">
                    Ngày 2 · Rừng Dừa, Trà Quế &amp; Biển An Bàng
                  </span>
                </Card>
                <Card
                  tone="pure"
                  onClick={() => onChangeDayTab('day3')}
                  className="px-3.5 py-3 cursor-pointer hover:bg-[#faf7f2]"
                >
                  <span className="text-[13.5px] font-semibold text-[#182230]">
                    Ngày 3 · Làng Gốm Thanh Hà &amp; Trở Về
                  </span>
                </Card>
              </>
            )}
          </div>
        </div>
      ) : (
        <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-3.5 py-3 space-y-2.5">
          <div className="flex items-center justify-end">
            <button
              type="button"
              onClick={onToggleShowAllDetails}
              className="text-[11.5px] font-medium text-[#12305c] hover:underline"
            >
              {showAllDetails ? t('plan.collapseDetails') : t('plan.showAllDetails')}
            </button>
          </div>

          {stops.map((stop, idx) => (
            <div key={stop.id} className="space-y-1">
              <StopVotingCard
                stop={stop}
                orderNumber={idx + 1}
                currentUser={currentUser}
                isHost={isHost}
                showAllDetails={showAllDetails}
                votedCandidateIds={votedCandidateIds}
                onVoteCandidate={onVoteCandidate}
                onSuggestCandidate={onSuggestCandidate}
                onConfirmStop={onConfirmStop}
                onOpenBackupModal={onOpenBackupModal}
                onOpenDishesModal={onOpenDishesModal}
              />
              {onMoveStop && isHost && (
                <div className="flex justify-end gap-1 px-1">
                  <button
                    type="button"
                    disabled={idx === 0}
                    onClick={() => onMoveStop(stop.id, 'up')}
                    className="text-[11px] px-2 py-0.5 rounded bg-[#ffffff] border border-[#dfd7c9] text-[#52606d] disabled:opacity-40"
                  >
                    ↑ Lên
                  </button>
                  <button
                    type="button"
                    disabled={idx === stops.length - 1}
                    onClick={() => onMoveStop(stop.id, 'down')}
                    className="text-[11px] px-2 py-0.5 rounded bg-[#ffffff] border border-[#dfd7c9] text-[#52606d] disabled:opacity-40"
                  >
                    ↓ Xuống
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
