import React, { useState } from 'react';
import { KeyRound, Plus } from 'lucide-react';
import type { InvitePolicy, TripScope } from '../../types';
import { CustomDatePicker } from '../../components/CustomDatePicker';
import { CustomSelect } from '../../components/CustomSelect';
import { useTranslation } from '../../i18n/context.ts';

interface CreateRoomLobbyProps {
  existingTripsCount?: number;
  onBackToTrips?: () => void;
  onCreateTrip: (input: {
    title: string;
    destination: string;
    startDate: string;
    endDate: string;
    duration: string;
    budget?: string;
    scope: TripScope;
    vibe?: string;
    invitePolicy?: InvitePolicy;
    allowGuestPreview?: boolean;
  }) => Promise<void> | void;
  onJoinByCode: (code: string, note?: string) => Promise<void> | void;
}

const VIBES_VI = [
  'Linh hoạt · Chưa chốt',
  'Di sản & Ẩm thực',
  'Biển & Làng nghề',
  'Nghỉ dưỡng nhẹ nhàng',
  'Khám phá tự do',
];
const VIBES_EN = [
  'Flexible · Undecided',
  'Heritage & Food',
  'Beach & Craft Villages',
  'Relaxed Resort',
  'Free Exploration',
];

const DURATION_CHIPS_VI = ['Cuối tuần', '2 ngày 1 đêm', '3 ngày 2 đêm', 'Chưa chốt'];
const DURATION_CHIPS_EN = ['Weekend', '2 days 1 night', '3 days 2 nights', 'Flexible'];

function computeDurationLabel(start: string, end: string, isEn: boolean): string {
  if (!start || !end) return '';
  const s = new Date(`${start}T00:00:00`);
  const e = new Date(`${end}T00:00:00`);
  if (Number.isNaN(s.getTime()) || Number.isNaN(e.getTime()) || e < s) return '';
  const diffDays = Math.round((e.getTime() - s.getTime()) / 86400000) + 1;
  if (diffDays <= 1) return isEn ? '1 day' : '1 ngày';
  const nights = diffDays - 1;
  return isEn ? `${diffDays} days ${nights} nights` : `${diffDays} ngày ${nights} đêm`;
}

export const CreateRoomLobby: React.FC<CreateRoomLobbyProps> = ({
  existingTripsCount = 0,
  onBackToTrips,
  onCreateTrip,
  onJoinByCode,
}) => {
  const { locale } = useTranslation();
  const isEn = locale === 'en';

  const [mode, setMode] = useState<'create' | 'join'>('create');
  const [scope, setScope] = useState<TripScope>('VACATION');
  const [title, setTitle] = useState('');
  const [destination, setDestination] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [duration, setDuration] = useState('');
  const [budget, setBudget] = useState('');
  const [vibe, setVibe] = useState('');
  const [invitePolicy, setInvitePolicy] = useState<InvitePolicy>('APPROVAL_REQUIRED');
  const allowGuestPreview = false;
  const [submitting, setSubmitting] = useState(false);

  const [joinCode, setJoinCode] = useState('');
  const [joinNote, setJoinNote] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const handleStartDateChange = (next: string) => {
    setStartDate(next);
    if (next && endDate && endDate < next) {
      setEndDate('');
    } else if (next && endDate) {
      const calc = computeDurationLabel(next, endDate, isEn);
      if (calc) setDuration(calc);
    }
  };

  const handleEndDateChange = (next: string) => {
    setEndDate(next);
    if (startDate && next) {
      const calc = computeDurationLabel(startDate, next, isEn);
      if (calc) setDuration(calc);
    }
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanDest = destination.trim();
    const cleanTitle = title.trim();
    if (!cleanTitle && !cleanDest) {
      setErrorMsg(
        isEn
          ? 'Enter a room name or destination to create your trip room.'
          : 'Nhập tên phòng hoặc điểm đến để tạo phòng chuyến đi.'
      );
      return;
    }
    setErrorMsg('');
    setSubmitting(true);
    const resolvedDuration = duration.trim() || (isEn ? 'Flexible' : 'Linh hoạt');
    try {
      await onCreateTrip({
        title: cleanTitle || (cleanDest ? `${cleanDest} · ${resolvedDuration}` : isEn ? 'New Trip Room' : 'Chuyến đi mới'),
        destination: cleanDest || (isEn ? 'Undecided' : 'Chưa chốt điểm đến'),
        startDate,
        endDate,
        duration: resolvedDuration,
        budget: budget.trim() || undefined,
        scope,
        vibe: vibe || undefined,
        invitePolicy,
        allowGuestPreview,
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleJoinSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!joinCode.trim()) {
      setErrorMsg(isEn ? 'Enter an invite code to join.' : 'Nhập mã mời để tham gia phòng.');
      return;
    }
    setErrorMsg('');
    setSubmitting(true);
    try {
      await onJoinByCode(joinCode.trim(), joinNote.trim() || undefined);
    } finally {
      setSubmitting(false);
    }
  };

  const vibeList = isEn ? VIBES_EN : VIBES_VI;
  const durationChips = isEn ? DURATION_CHIPS_EN : DURATION_CHIPS_VI;
  const policyOptions = [
    {
      value: 'CLOSED',
      label: isEn ? 'Closed Room · Approval required' : 'Phòng kín · Cần duyệt khi vào',
    },
    {
      value: 'OPEN_FRIENDS',
      label: isEn ? 'Open Room · Public code/link' : 'Phòng mở · Vào ngay bằng mã / link',
    },
  ];

  return (
    <div className="flex-1 min-h-0 overflow-y-auto tm-scroll px-4 py-8 sm:py-12 flex items-start justify-center bg-canvas">
      <div className="w-full max-w-[560px] bg-pureWhite border border-[#dfd7c9] rounded-[16px] p-6 sm:p-8 space-y-6">
        <div className="space-y-1">
          <h1 className="text-[20px] font-semibold text-ink tracking-tight">
            {mode === 'create'
              ? isEn
                ? 'Set up your Trip Room'
                : 'Tạo phòng chuyến đi mới'
              : isEn
              ? 'Join an existing room'
              : 'Tham gia phòng bằng mã mời'}
          </h1>
          <p className="text-[13px] text-muted">
            {mode === 'create'
              ? isEn
                ? 'Leave dates or duration blank if your group is still deciding.'
                : 'Có thể để trống ngày đi hoặc thời lượng nếu cả nhóm chưa chốt.'
              : isEn
              ? 'Enter the invite code shared by your trip host.'
              : 'Nhập mã mời do Trưởng nhóm chia sẻ để vào phòng.'}
          </p>
        </div>

        <div className="flex items-center gap-5 border-b border-ash">
          <button
            type="button"
            onClick={() => {
              setMode('create');
              setErrorMsg('');
            }}
            className={`pb-2.5 text-[13px] border-b-2 transition-colors inline-flex items-center gap-1.5 ${
              mode === 'create'
                ? 'border-navy text-ink font-semibold'
                : 'border-transparent text-muted hover:text-ink font-medium'
            }`}
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{isEn ? 'Create Room' : 'Tạo phòng mới'}</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setMode('join');
              setErrorMsg('');
            }}
            className={`pb-2.5 text-[13px] border-b-2 transition-colors inline-flex items-center gap-1.5 ${
              mode === 'join'
                ? 'border-navy text-ink font-semibold'
                : 'border-transparent text-muted hover:text-ink font-medium'
            }`}
          >
            <KeyRound className="w-3.5 h-3.5" />
            <span>{isEn ? 'Join by Code' : 'Tham gia bằng mã'}</span>
          </button>
        </div>

        {mode === 'create' ? (
          <form onSubmit={handleCreateSubmit} className="space-y-4">
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setScope('VACATION')}
                className={`h-9 rounded-[8px] text-[13px] font-medium border transition-colors ${
                  scope === 'VACATION'
                    ? 'bg-navy text-canvas border-navy'
                    : 'bg-canvas text-ink border-[#dfd7c9] hover:bg-surface'
                }`}
              >
                {isEn ? 'Multi-day Vacation' : 'Kỳ nghỉ nhiều ngày'}
              </button>
              <button
                type="button"
                onClick={() => setScope('DAY_HANGOUT')}
                className={`h-9 rounded-[8px] text-[13px] font-medium border transition-colors ${
                  scope === 'DAY_HANGOUT'
                    ? 'bg-navy text-canvas border-navy'
                    : 'bg-canvas text-ink border-[#dfd7c9] hover:bg-surface'
                }`}
              >
                {isEn ? 'Day Hangout' : 'Dã ngoại trong ngày'}
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-[12px] font-medium text-ink mb-1">
                  {isEn ? 'Room Name' : 'Tên phòng chuyến đi'}
                </label>
                <input
                  type="text"
                  value={title}
                  onChange={(e) => {
                    setTitle(e.target.value);
                    if (errorMsg) setErrorMsg('');
                  }}
                  placeholder={isEn ? 'e.g., Hoi An Squad' : 'VD: Hội An cuối năm'}
                  className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                />
              </div>

              <div>
                <label className="block text-[12px] font-medium text-ink mb-1">
                  {isEn ? 'Destination (optional)' : 'Điểm đến (tuỳ chọn)'}
                </label>
                <input
                  type="text"
                  value={destination}
                  onChange={(e) => {
                    setDestination(e.target.value);
                    if (errorMsg) setErrorMsg('');
                  }}
                  placeholder={isEn ? 'Flexible or e.g., Da Lat' : 'Chưa chốt hoặc VD: Đà Lạt'}
                  className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-[12px] font-medium text-ink mb-1">
                  {isEn ? 'Start date (optional)' : 'Ngày đi (tuỳ chọn)'}
                </label>
                <CustomDatePicker
                  mode="date"
                  size="sm"
                  surface="canvas"
                  value={startDate}
                  onChange={handleStartDateChange}
                  placeholder={isEn ? 'Flexible' : 'Chưa chốt ngày'}
                  ariaLabel={isEn ? 'Start date' : 'Ngày đi'}
                />
              </div>
              <div>
                <label className="block text-[12px] font-medium text-ink mb-1">
                  {isEn ? 'End date (optional)' : 'Ngày về (tuỳ chọn)'}
                </label>
                <CustomDatePicker
                  mode="date"
                  size="sm"
                  surface="canvas"
                  align="right"
                  minDate={startDate || undefined}
                  value={endDate}
                  onChange={handleEndDateChange}
                  placeholder={isEn ? 'Flexible' : 'Chưa chốt ngày'}
                  ariaLabel={isEn ? 'End date' : 'Ngày về'}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <label className="block text-[12px] font-medium text-ink">
                  {isEn ? 'Duration (optional)' : 'Thời lượng dự kiến (tuỳ chọn)'}
                </label>
                <input
                  type="text"
                  value={duration}
                  onChange={(e) => setDuration(e.target.value)}
                  placeholder={
                    isEn
                      ? 'Flexible · e.g., 3 days 2 nights...'
                      : 'Chưa chốt · VD: 3 ngày 2 đêm...'
                  }
                  className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                />
              </div>

              <div className="space-y-1.5">
                <label className="block text-[12px] font-medium text-ink">
                  {isEn ? 'Estimated Budget (optional)' : 'Ngân sách dự kiến (tuỳ chọn)'}
                </label>
                <input
                  type="text"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  placeholder={
                    isEn ? 'e.g., ~$180/person or Flexible' : 'VD: ~4.5tr/ng hoặc Linh hoạt'
                  }
                  className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
            </div>

            <div className="flex flex-wrap gap-1.5 -mt-1">
              {durationChips.map((chip) => {
                const active = duration === chip;
                return (
                  <button
                    key={chip}
                    type="button"
                    onClick={() => setDuration(active ? '' : chip)}
                    className={`px-2.5 py-1 rounded-[7px] text-[11.5px] font-medium border transition-colors ${
                      active
                        ? 'bg-navy text-canvas border-navy'
                        : 'bg-canvas border-[#dfd7c9] text-muted hover:text-ink hover:bg-surface'
                    }`}
                  >
                    {chip}
                  </button>
                );
              })}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-[12px] font-medium text-ink mb-1">
                  {isEn ? 'Pace & Vibe' : 'Phong cách'}
                </label>
                <CustomSelect
                  value={vibe || vibeList[0]}
                  onChange={(val) => setVibe(val === vibeList[0] ? '' : val)}
                  options={vibeList.map((v) => ({ value: v, label: v }))}
                  ariaLabel={isEn ? 'Pace & Vibe' : 'Phong cách'}
                />
              </div>

              <div>
                <label className="block text-[12px] font-medium text-ink mb-1">
                  {isEn ? 'Room Access Policy' : 'Chế độ vào phòng'}
                </label>
                <CustomSelect
                  value={invitePolicy === 'OPEN_FRIENDS' ? 'OPEN_FRIENDS' : 'CLOSED'}
                  onChange={(val) =>
                    setInvitePolicy(
                      val === 'OPEN_FRIENDS'
                        ? 'OPEN_FRIENDS'
                        : invitePolicy === 'FRIENDS_AUTO'
                          ? 'FRIENDS_AUTO'
                          : 'APPROVAL_REQUIRED'
                    )
                  }
                  options={policyOptions}
                  ariaLabel={isEn ? 'Room Access Policy' : 'Chế độ vào phòng'}
                />
              </div>
            </div>

            {invitePolicy !== 'OPEN_FRIENDS' && (
              <div className="flex items-center justify-between gap-3 pt-1">
                <span className="text-[13px] text-ink">
                  {isEn
                    ? 'Allow friends in group to join freely (no approval needed)'
                    : 'Bạn bè trong nhóm tự vào (không cần xin phép)'}
                </span>
                <button
                  type="button"
                  role="switch"
                  aria-checked={invitePolicy === 'FRIENDS_AUTO'}
                  aria-label={isEn ? 'Allow friends in group to join freely' : 'Bạn bè trong nhóm tự vào'}
                  onClick={() =>
                    setInvitePolicy(
                      invitePolicy === 'FRIENDS_AUTO' ? 'APPROVAL_REQUIRED' : 'FRIENDS_AUTO'
                    )
                  }
                  className={`w-11 h-6 rounded-full p-0.5 transition-colors shrink-0 ${
                    invitePolicy === 'FRIENDS_AUTO' ? 'bg-navy' : 'bg-[#d6cfc2]'
                  }`}
                >
                  <span
                    className={`block w-5 h-5 rounded-full bg-pureWhite transition-transform ${
                      invitePolicy === 'FRIENDS_AUTO' ? 'translate-x-5' : 'translate-x-0'
                    }`}
                  />
                </button>
              </div>
            )}

            {errorMsg && <p className="text-[12px] text-terracotta font-medium">{errorMsg}</p>}

            <button
              type="submit"
              disabled={submitting}
              className="w-full h-11 rounded-[8px] bg-navy text-canvas hover:bg-navy/90 text-[13.5px] font-semibold transition-colors disabled:opacity-60"
            >
              {submitting
                ? isEn
                  ? 'Creating room...'
                  : 'Đang tạo phòng...'
                : isEn
                ? 'Create Room & Enter'
                : 'Tạo phòng & Vào ngay'}
            </button>
          </form>
        ) : (
          <form onSubmit={handleJoinSubmit} className="space-y-4">
            <div>
              <label className="block text-[12px] font-medium text-ink mb-1">
                {isEn ? 'Invite Code' : 'Mã mời'}
              </label>
              <input
                type="text"
                value={joinCode}
                onChange={(e) => {
                  setJoinCode(e.target.value.toUpperCase());
                  if (errorMsg) setErrorMsg('');
                }}
                placeholder="VD: TM-84K29A"
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13.5px] font-mono tracking-wider text-ink focus:outline-none focus:border-navy"
              />
            </div>

            <div>
              <label className="block text-[12px] font-medium text-ink mb-1">
                {isEn ? 'Message to host (optional)' : 'Lời nhắn cho Trưởng nhóm (tuỳ chọn)'}
              </label>
              <input
                type="text"
                value={joinNote}
                onChange={(e) => setJoinNote(e.target.value)}
                placeholder={isEn ? 'Hi, let me join the planning!' : 'Chào nhóm, cho mình vào chốt lịch với nhé!'}
                className="w-full h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] text-ink focus:outline-none focus:border-navy"
              />
            </div>

            {errorMsg && <p className="text-[12px] text-terracotta font-medium">{errorMsg}</p>}

            <button
              type="submit"
              disabled={submitting}
              className="w-full h-11 rounded-[8px] bg-navy text-canvas hover:bg-navy/90 text-[13.5px] font-semibold transition-colors disabled:opacity-60"
            >
              {submitting
                ? isEn
                  ? 'Joining...'
                  : 'Đang gửi...'
                : isEn
                ? 'Join Trip Room'
                : 'Tham gia phòng'}
            </button>
          </form>
        )}

        {existingTripsCount > 0 && onBackToTrips && (
          <div className="pt-2 text-center">
            <button
              type="button"
              onClick={onBackToTrips}
              className="text-[12.5px] font-medium text-muted hover:text-navy transition-colors"
            >
              {isEn
                ? `← Back to My Trips (${existingTripsCount})`
                : `← Quay lại bảng chuyến đi (${existingTripsCount})`}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
