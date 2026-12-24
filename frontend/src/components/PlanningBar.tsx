import React, { useState, useEffect } from 'react';
import { InvitePolicy, PlanningLaunchPayload, TripScope } from '../types';
import { CustomDatePicker } from './CustomDatePicker';
import { CustomSelect } from './CustomSelect';
import { useTranslation } from '../i18n/context.ts';

interface PlanningBarProps {
  selectedDestination?: string;
  selectedDuration?: string;
  selectedScope?: TripScope;
  onStartPlanning: (payload: PlanningLaunchPayload) => void;
  onRunFilterGuardDemo?: () => void;
}

const VIBES_VI = ['Linh hoạt · Chưa chốt', 'Di sản & Ẩm thực', 'Thiên nhiên & Nghỉ dưỡng', 'Biển đảo năng động', 'Khám phá địa phương'];
const VIBES_EN = ['Flexible · Undecided', 'Heritage & Food', 'Nature & Wellness', 'Beach & Island', 'Local Exploration'];

function computeDurationLabel(start: string, end: string, isEn: boolean): string {
  if (!start || !end) return '';
  const s = new Date(`${start}T00:00:00`);
  const e = new Date(`${end}T00:00:00`);
  if (Number.isNaN(s.getTime()) || Number.isNaN(e.getTime()) || e < s) return '';
  const days = Math.round((e.getTime() - s.getTime()) / 86400000) + 1;
  if (days <= 1) return isEn ? '1 day' : '1 ngày';
  return isEn ? `${days} days ${days - 1} nights` : `${days} ngày ${days - 1} đêm`;
}

export const PlanningBar: React.FC<PlanningBarProps> = ({
  selectedDestination = 'Phố Cổ Hội An',
  selectedDuration = '',
  selectedScope = 'VACATION',
  onStartPlanning,
  onRunFilterGuardDemo,
}) => {
  const { t, locale } = useTranslation();
  const isEn = locale === 'en';

  const [tripName, setTripName] = useState('');
  const [dest, setDest] = useState(selectedDestination);
  const [scope, setScope] = useState<TripScope>(selectedScope);
  const [duration, setDuration] = useState(selectedDuration);
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [vibe, setVibe] = useState('');
  const [invitePolicy, setInvitePolicy] = useState<InvitePolicy>('APPROVAL_REQUIRED');
  const allowGuestPreview = false;
  const [filterAlert, setFilterAlert] = useState<string | null>(null);

  useEffect(() => {
    setDest(selectedDestination);
  }, [selectedDestination]);

  useEffect(() => {
    setScope(selectedScope);
    if (selectedDuration) setDuration(selectedDuration);
  }, [selectedScope, selectedDuration]);

  const handleScopeChange = (nextScope: TripScope) => {
    setScope(nextScope);
    setFilterAlert(null);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!dest.trim() && !tripName.trim()) {
      setFilterAlert(t('planningBar.missingDestAlert'));
      return;
    }
    setFilterAlert(null);
    const resolvedDuration = duration.trim() || (isEn ? 'Flexible' : 'Linh hoạt');
    const resolvedDest = dest.trim() || (isEn ? 'Undecided' : 'Chưa chốt điểm đến');
    const resolvedTitle = tripName.trim() || `${resolvedDest} · ${resolvedDuration}`;
    onStartPlanning({
      title: resolvedTitle,
      destination: resolvedDest,
      startDate,
      endDate,
      duration: resolvedDuration,
      scope,
      vibe: vibe || (isEn ? 'Flexible' : 'Linh hoạt'),
      invitePolicy,
      allowGuestPreview,
    });
  };

  const vibeList = isEn ? VIBES_EN : VIBES_VI;

  return (
    <form
      className="form stack-4"
      onSubmit={handleSubmit}
      noValidate
      style={{ display: 'flex', flexDirection: 'column', gap: '12px', width: '100%' }}
    >
      <div className="tabs" role="tablist" aria-label="Phạm vi lập kế hoạch">
        <button
          type="button"
          role="tab"
          aria-selected={scope === 'VACATION'}
          className="tab"
          onClick={() => handleScopeChange('VACATION')}
        >
          {t('landing.scopeVacation')}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={scope === 'DAY_HANGOUT'}
          className="tab"
          onClick={() => handleScopeChange('DAY_HANGOUT')}
        >
          {t('landing.scopeDayHangout')}
        </button>
      </div>

      <div className="field">
        <label htmlFor="tm-trip-name-input">
          {isEn ? 'Trip Room Name' : 'Tên phòng chuyến đi'}
        </label>
        <input
          id="tm-trip-name-input"
          type="text"
          value={tripName}
          onChange={(e) => setTripName(e.target.value)}
          placeholder={isEn ? 'e.g., Hoi An Year-End Squad' : 'VD: Hội An Cuối Năm · Nhóm 6 Người'}
        />
      </div>

      <div className="field">
        <label htmlFor="tm-dest-input">{t('planningBar.destination')}</label>
        <input
          id="tm-dest-input"
          type="text"
          value={dest}
          onChange={(e) => {
            setDest(e.target.value);
            if (filterAlert) setFilterAlert(null);
          }}
          placeholder={t('planningBar.destPlaceholder')}
        />
      </div>

      <div className="tm-modal-scope" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
        <div className="field">
          <label>{isEn ? 'Start date (optional)' : 'Ngày đi (tuỳ chọn)'}</label>
          <CustomDatePicker
            mode="date"
            size="sm"
            value={startDate}
            onChange={(val) => {
              setStartDate(val);
              if (val && endDate && endDate < val) {
                setEndDate('');
              } else if (val && endDate) {
                const calc = computeDurationLabel(val, endDate, isEn);
                if (calc) setDuration(calc);
              }
            }}
            placeholder={isEn ? 'Flexible' : 'Chưa chốt'}
            ariaLabel={isEn ? 'Start date' : 'Ngày đi'}
          />
        </div>
        <div className="field">
          <label>{isEn ? 'End date (optional)' : 'Ngày về (tuỳ chọn)'}</label>
          <CustomDatePicker
            mode="date"
            size="sm"
            align="right"
            minDate={startDate || undefined}
            value={endDate}
            onChange={(val) => {
              setEndDate(val);
              if (startDate && val) {
                const calc = computeDurationLabel(startDate, val, isEn);
                if (calc) setDuration(calc);
              }
            }}
            placeholder={isEn ? 'Flexible' : 'Chưa chốt'}
            ariaLabel={isEn ? 'End date' : 'Ngày về'}
          />
        </div>
      </div>

      <div className="tm-modal-scope" style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px' }}>
        <div className="field">
          <label htmlFor="tm-duration-input">{t('planningBar.duration')}</label>
          <input
            id="tm-duration-input"
            type="text"
            value={duration}
            onChange={(e) => setDuration(e.target.value)}
            placeholder={isEn ? 'Flexible · e.g., 3 days 2 nights' : 'Chưa chốt · VD: 3 ngày 2 đêm'}
            style={{ height: '40px' }}
          />
        </div>

        <div className="field">
          <label>{t('planningBar.vibe')}</label>
          <CustomSelect
            value={vibe || vibeList[0]}
            onChange={(val) => setVibe(val === vibeList[0] ? '' : val)}
            options={vibeList.map((v) => ({ value: v, label: v }))}
            ariaLabel={t('planningBar.vibe')}
          />
        </div>
      </div>

      <div className="field tm-modal-scope">
        <label>{isEn ? 'Room Join Policy' : 'Cài đặt tham gia phòng'}</label>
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
          options={[
            {
              value: 'CLOSED',
              label: isEn ? 'Closed Room · Approval required' : 'Phòng kín · Cần duyệt khi vào',
            },
            {
              value: 'OPEN_FRIENDS',
              label: isEn ? 'Open Room · Public code/link' : 'Phòng mở · Vào ngay bằng mã / link',
            },
          ]}
          ariaLabel={isEn ? 'Room Join Policy' : 'Cài đặt tham gia phòng'}
        />
      </div>

      {invitePolicy !== 'OPEN_FRIENDS' && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '12px',
            fontSize: '13px',
            color: 'var(--ink)',
          }}
        >
          <span>
            {isEn ? 'Allow friends in group to join freely' : 'Bạn bè trong nhóm tự vào (không cần xin)'}
          </span>
          <button
            type="button"
            role="switch"
            aria-checked={invitePolicy === 'FRIENDS_AUTO'}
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

      {filterAlert && (
        <div
          role="alert"
          style={{
            padding: '10px 12px',
            borderRadius: 'var(--r-sm)',
            border: '1px solid #bf5431',
            background: '#fff5f2',
            color: '#7c2d12',
            fontSize: '14px',
          }}
        >
          {filterAlert}
        </div>
      )}

      <div className="btn-row">
        <button type="submit" className="btn btn--primary">
          {t('planningBar.createBtn')}
        </button>
        <button
          type="button"
          className="btn btn--secondary"
          onClick={() => {
            setDest('');
            setFilterAlert(t('planningBar.missingDestAlert'));
            onRunFilterGuardDemo?.();
          }}
        >
          {t('planningBar.testFilterBtn')}
        </button>
      </div>
    </form>
  );
};
