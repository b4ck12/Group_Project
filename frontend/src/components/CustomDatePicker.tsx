import React, { useEffect, useRef, useState } from 'react';
import { Calendar, ChevronLeft, ChevronRight, X } from 'lucide-react';
import { useTranslation } from '../i18n/context.ts';

interface CustomDatePickerProps {
  mode: 'date' | 'month';
  value: string; // 'YYYY-MM-DD' or 'YYYY-MM' or ''
  onChange: (val: string) => void;
  placeholder?: string;
  ariaLabel?: string;
  className?: string;
  minDate?: string; // 'YYYY-MM-DD'
  align?: 'left' | 'right';
  size?: 'sm' | 'md';
  surface?: 'white' | 'canvas';
}

const MONTHS_VI = [
  'Tháng 1', 'Tháng 2', 'Tháng 3', 'Tháng 4',
  'Tháng 5', 'Tháng 6', 'Tháng 7', 'Tháng 8',
  'Tháng 9', 'Tháng 10', 'Tháng 11', 'Tháng 12',
];

const MONTHS_EN = [
  'January', 'February', 'March', 'April',
  'May', 'June', 'July', 'August',
  'September', 'October', 'November', 'December',
];

const MONTHS_EN_SHORT = [
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
  'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
];

const WEEKDAYS_VI = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];
const WEEKDAYS_EN = ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'];

const pad2 = (n: number) => String(n).padStart(2, '0');

export const CustomDatePicker: React.FC<CustomDatePickerProps> = ({
  mode,
  value,
  onChange,
  placeholder,
  ariaLabel,
  className = '',
  minDate,
  align = 'left',
  size = 'md',
  surface = 'white',
}) => {
  const { locale } = useTranslation();
  const isEn = locale === 'en';
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  const now = new Date();
  const todayIso = `${now.getFullYear()}-${pad2(now.getMonth() + 1)}-${pad2(now.getDate())}`;

  const parsedValue = value
    ? new Date(value.length === 7 ? `${value}-01T00:00:00` : `${value}T00:00:00`)
    : minDate
    ? new Date(`${minDate}T00:00:00`)
    : now;

  const [viewYear, setViewYear] = useState<number>(
    Number.isNaN(parsedValue.getTime()) ? now.getFullYear() : parsedValue.getFullYear()
  );
  const [viewMonth, setViewMonth] = useState<number>(
    Number.isNaN(parsedValue.getTime()) ? now.getMonth() : parsedValue.getMonth()
  );

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, []);

  const resolvedPlaceholder =
    placeholder ||
    (mode === 'month'
      ? isEn
        ? 'Any month'
        : 'Chọn tháng...'
      : isEn
      ? 'Flexible date'
      : 'Chưa chốt ngày');

  const formatDisplay = () => {
    if (!value) return '';
    const parts = value.split('-');
    if (mode === 'month' && parts.length >= 2) {
      const mIdx = Number(parts[1]) - 1;
      return isEn
        ? `${MONTHS_EN_SHORT[mIdx] || parts[1]} ${parts[0]}`
        : `Th${parts[1]}/${parts[0]}`;
    }
    if (parts.length === 3) {
      return `${parts[2]}/${parts[1]}/${parts[0]}`;
    }
    return value;
  };

  const months = isEn ? MONTHS_EN : MONTHS_VI;
  const weekdays = isEn ? WEEKDAYS_EN : WEEKDAYS_VI;

  const renderDaysGrid = () => {
    const firstDay = new Date(viewYear, viewMonth, 1);
    const startWeekday = (firstDay.getDay() + 6) % 7;
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    const cells: (number | null)[] = Array(startWeekday).fill(null);
    for (let d = 1; d <= daysInMonth; d++) cells.push(d);

    return (
      <div className="space-y-2.5">
        <div className="flex items-center justify-between px-0.5">
          <button
            type="button"
            onClick={() => {
              if (viewMonth === 0) {
                setViewYear((y) => y - 1);
                setViewMonth(11);
              } else {
                setViewMonth((m) => m - 1);
              }
            }}
            className="w-7 h-7 rounded-[7px] hover:bg-surface text-ink inline-flex items-center justify-center transition-colors"
            aria-label={isEn ? 'Previous month' : 'Tháng trước'}
          >
            <ChevronLeft className="w-4 h-4" />
          </button>
          <span className="text-[13px] font-semibold text-ink tracking-tight">
            {months[viewMonth]} {viewYear}
          </span>
          <button
            type="button"
            onClick={() => {
              if (viewMonth === 11) {
                setViewYear((y) => y + 1);
                setViewMonth(0);
              } else {
                setViewMonth((m) => m + 1);
              }
            }}
            className="w-7 h-7 rounded-[7px] hover:bg-surface text-ink inline-flex items-center justify-center transition-colors"
            aria-label={isEn ? 'Next month' : 'Tháng sau'}
          >
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>

        <div className="grid grid-cols-7 gap-1 text-center text-[11px] font-medium text-muted">
          {weekdays.map((w) => (
            <span key={w} className="py-1">{w}</span>
          ))}
        </div>

        <div className="grid grid-cols-7 gap-1">
          {cells.map((day, idx) => {
            if (!day) return <span key={`empty-${idx}`} />;
            const iso = `${viewYear}-${pad2(viewMonth + 1)}-${pad2(day)}`;
            const isSelected = value === iso;
            const isToday = iso === todayIso;
            const isBeforeMin = Boolean(minDate && iso < minDate);
            return (
              <button
                key={iso}
                type="button"
                disabled={isBeforeMin}
                onClick={() => {
                  onChange(iso);
                  setOpen(false);
                }}
                className={`h-8 rounded-[7px] text-[12px] font-medium transition-colors ${
                  isSelected
                    ? 'bg-navy text-canvas font-semibold'
                    : isBeforeMin
                    ? 'text-muted/35 cursor-not-allowed'
                    : isToday
                    ? 'border border-navy/40 text-navy hover:bg-surface'
                    : 'text-ink hover:bg-surface'
                }`}
              >
                {day}
              </button>
            );
          })}
        </div>

        <div className="pt-2 border-t border-ash/70 flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => {
              onChange('');
              setOpen(false);
            }}
            className="px-2 py-1 rounded-[6px] text-[11.5px] font-medium text-muted hover:text-ink hover:bg-canvas transition-colors"
          >
            {isEn ? 'Flexible' : 'Chưa chốt'}
          </button>
          <button
            type="button"
            onClick={() => {
              if (!minDate || todayIso >= minDate) {
                onChange(todayIso);
                setViewYear(now.getFullYear());
                setViewMonth(now.getMonth());
                setOpen(false);
              }
            }}
            className="px-2 py-1 rounded-[6px] text-[11.5px] font-medium text-navy hover:bg-canvas transition-colors"
          >
            {isEn ? 'Today' : 'Hôm nay'}
          </button>
        </div>
      </div>
    );
  };

  const renderMonthsGrid = () => (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between px-0.5">
        <button
          type="button"
          onClick={() => setViewYear((y) => y - 1)}
          className="w-7 h-7 rounded-[7px] hover:bg-surface text-ink inline-flex items-center justify-center transition-colors"
        >
          <ChevronLeft className="w-4 h-4" />
        </button>
        <span className="text-[13px] font-semibold text-ink">
          {isEn ? viewYear : `Năm ${viewYear}`}
        </span>
        <button
          type="button"
          onClick={() => setViewYear((y) => y + 1)}
          className="w-7 h-7 rounded-[7px] hover:bg-surface text-ink inline-flex items-center justify-center transition-colors"
        >
          <ChevronRight className="w-4 h-4" />
        </button>
      </div>
      <div className="grid grid-cols-3 gap-1.5">
        {(isEn ? MONTHS_EN_SHORT : MONTHS_VI).map((label, mIdx) => {
          const ym = `${viewYear}-${pad2(mIdx + 1)}`;
          const isSelected = value === ym;
          return (
            <button
              key={ym}
              type="button"
              onClick={() => {
                onChange(ym);
                setOpen(false);
              }}
              className={`py-2 px-1 rounded-[7px] text-[12px] font-medium transition-colors ${
                isSelected ? 'bg-navy text-canvas' : 'text-ink hover:bg-surface'
              }`}
            >
              {label}
            </button>
          );
        })}
      </div>
    </div>
  );

  const heightCls = size === 'sm' ? 'h-10 text-[13px]' : 'h-11 text-[13.5px]';
  const bgCls = surface === 'canvas' ? 'bg-canvas' : 'bg-pureWhite';

  return (
    <div ref={rootRef} className={`relative ${className}`}>
      <button
        type="button"
        aria-label={ariaLabel}
        onClick={() => setOpen((o) => !o)}
        className={`w-full ${heightCls} px-3 rounded-[8px] ${bgCls} border border-[#dfd7c9] hover:border-navy/40 text-ink flex items-center justify-between gap-2 transition-colors focus:outline-none focus:border-navy`}
      >
        <span className="inline-flex items-center gap-2 min-w-0">
          <Calendar className="w-3.5 h-3.5 text-muted shrink-0" />
          <span className={`whitespace-nowrap truncate ${value ? 'text-ink font-medium' : 'text-muted'}`}>
            {formatDisplay() || resolvedPlaceholder}
          </span>
        </span>
        {value && (
          <span
            role="button"
            tabIndex={-1}
            onClick={(e) => {
              e.stopPropagation();
              onChange('');
              setOpen(false);
            }}
            className="text-muted hover:text-ink p-0.5 rounded shrink-0"
            title={isEn ? 'Clear date' : 'Xóa ngày'}
          >
            <X className="w-3.5 h-3.5" />
          </span>
        )}
      </button>

      {open && (
        <div
          className={`absolute ${
            align === 'right' ? 'right-0' : 'left-0'
          } mt-1.5 w-[272px] p-3.5 rounded-[12px] bg-pureWhite border border-[#dfd7c9] shadow-lg z-50`}
        >
          {mode === 'date' ? renderDaysGrid() : renderMonthsGrid()}
        </div>
      )}
    </div>
  );
};
