import React, { useState, useEffect } from 'react';
import { PlanningLaunchPayload, TripScope } from '../types';
import { useTranslation } from '../i18n/context.ts';

interface PlanningBarProps {
  selectedDestination?: string;
  selectedDuration?: string;
  selectedScope?: TripScope;
  onStartPlanning: (payload: PlanningLaunchPayload) => void;
  onRunFilterGuardDemo?: () => void;
}

const DURATIONS_VACATION = ['2 ngày 1 đêm', '3 ngày 2 đêm', '4 ngày 3 đêm', '5 ngày 4 đêm'];
const DURATIONS_HANGOUT = ['Buổi chiều & tối (4 giờ)', '1 ngày (Dã ngoại)'];
const VIBES = ['Di sản & Ẩm thực', 'Thiên nhiên & Nghỉ dưỡng', 'Biển đảo năng động', 'Khám phá địa phương'];

export const PlanningBar: React.FC<PlanningBarProps> = ({
  selectedDestination = 'Phố Cổ Hội An',
  selectedDuration = '3 ngày 2 đêm',
  selectedScope = 'VACATION',
  onStartPlanning,
  onRunFilterGuardDemo,
}) => {
  const { t } = useTranslation();
  const [dest, setDest] = useState(selectedDestination);
  const [scope, setScope] = useState<TripScope>(selectedScope);
  const [duration, setDuration] = useState(selectedDuration);
  const [vibe, setVibe] = useState('Di sản & Ẩm thực');
  const [filterAlert, setFilterAlert] = useState<string | null>(null);

  useEffect(() => {
    setDest(selectedDestination);
  }, [selectedDestination]);

  useEffect(() => {
    setScope(selectedScope);
    if (selectedScope === 'DAY_HANGOUT' && !DURATIONS_HANGOUT.includes(selectedDuration)) {
      setDuration('1 ngày (Dã ngoại)');
    } else if (selectedScope === 'VACATION' && DURATIONS_VACATION.includes(selectedDuration)) {
      setDuration(selectedDuration);
    }
  }, [selectedScope, selectedDuration]);

  const handleScopeChange = (nextScope: TripScope) => {
    setScope(nextScope);
    setDuration(nextScope === 'DAY_HANGOUT' ? '1 ngày (Dã ngoại)' : '3 ngày 2 đêm');
    setFilterAlert(null);
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!dest.trim()) {
      setFilterAlert(t('planningBar.missingDestAlert'));
      return;
    }
    setFilterAlert(null);
    onStartPlanning({
      destination: dest.trim(),
      duration,
      scope,
      vibe,
    });
  };

  return (
    <form className="form stack-4" onSubmit={handleSubmit} noValidate>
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

      <div className="field">
        <label htmlFor="tm-duration-select">{t('planningBar.duration')}</label>
        <select
          id="tm-duration-select"
          value={duration}
          onChange={(e) => setDuration(e.target.value)}
          style={{
            height: '44px',
            padding: '0 12px',
            borderRadius: 'var(--r-sm)',
            border: '1px solid var(--line-strong)',
            background: 'var(--bg)',
            color: 'var(--ink)',
            font: 'inherit',
          }}
        >
          {(scope === 'DAY_HANGOUT' ? DURATIONS_HANGOUT : DURATIONS_VACATION).map((d) => (
            <option key={d} value={d}>{d}</option>
          ))}
        </select>
      </div>

      <div className="field">
        <label htmlFor="tm-vibe-select">{t('planningBar.vibe')}</label>
        <select
          id="tm-vibe-select"
          value={vibe}
          onChange={(e) => setVibe(e.target.value)}
          style={{
            height: '44px',
            padding: '0 12px',
            borderRadius: 'var(--r-sm)',
            border: '1px solid var(--line-strong)',
            background: 'var(--bg)',
            color: 'var(--ink)',
            font: 'inherit',
          }}
        >
          {VIBES.map((v) => (
            <option key={v} value={v}>{v}</option>
          ))}
        </select>
      </div>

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
