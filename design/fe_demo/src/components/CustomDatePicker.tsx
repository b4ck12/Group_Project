import React, { useEffect, useRef, useState } from 'react';
import { Calendar, ChevronLeft, ChevronRight, X } from 'lucide-react';

interface CustomDatePickerProps {
  mode: 'date' | 'month';
  value: string; // 'YYYY-MM-DD' or 'YYYY-MM'
  onChange: (val: string) => void;
  placeholder?: string;
  ariaLabel?: string;
  className?: string;
}

const MONTHS_VI = [
  'Tháng 1', 'Tháng 2', 'Tháng 3', 'Tháng 4',
  'Tháng 5', 'Tháng 6', 'Tháng 7', 'Tháng 8',
  'Tháng 9', 'Tháng 10', 'Tháng 11', 'Tháng 12',
];

const WEEKDAYS_VI = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];

const pad2 = (n: number) => String(n).padStart(2, '0');

export const CustomDatePicker: React.FC<CustomDatePickerProps> = ({
  mode,
  value,
  onChange,
  placeholder = mode === 'month' ? 'Chọn tháng...' : 'Chọn ngày...',
  ariaLabel,
  className = '',
}) => {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  const initialDate = value ? new Date(value.length === 7 ? `${value}-01` : value) : new Date(2026, 11, 1);
  const [viewYear, setViewYear] = useState<number>(
    Number.isNaN(initialDate.getTime()) ? 2026 : initialDate.getFullYear()
  );
  const [viewMonth, setViewMonth] = useState<number>(
    Number.isNaN(initialDate.getTime()) ? 11 : initialDate.getMonth()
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

  const formatDisplay = () => {
    if (!value) return '';
    const parts = value.split('-');
    if (mode === 'month' && parts.length >= 2) {
      return `Th${parts[1]}/${parts[0]}`;
    }
    if (parts.length === 3) {
      return `${parts[2]}/${parts[1]}/${parts[0]}`;
    }
    return value;
  };

  const renderDaysGrid = () => {
    const firstDay = new Date(viewYear, viewMonth, 1);
    const startWeekday = (firstDay.getDay() + 6) % 7; // Mon = 0 .. Sun = 6
    const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
    const cells: (number | null)[] = Array(startWeekday).fill(null);
    for (let d = 1; d <= daysInMonth; d++) cells.push(d);

    return (
      <div className="space-y-2">
        <div className="flex items-center justify-between px-1">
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
            className="w-7 h-7 rounded-[6px] hover:bg-surface text-ink inline-flex items-center justify-center"
          >
            <ChevronLeft className="w-4 h-4" />
          </button>
          <span className="text-[13px] font-semibold text-ink">
            {MONTHS_VI[viewMonth]} {viewYear}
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
            className="w-7 h-7 rounded-[6px] hover:bg-surface text-ink inline-flex items-center justify-center"
          >
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>

        <div className="grid grid-cols-7 gap-1 text-center text-[11px] font-medium text-muted">
          {WEEKDAYS_VI.map((w) => (
            <span key={w} className="py-1">{w}</span>
          ))}
        </div>

        <div className="grid grid-cols-7 gap-1">
          {cells.map((day, idx) => {
            if (!day) return <span key={`empty-${idx}`} />;
            const iso = `${viewYear}-${pad2(viewMonth + 1)}-${pad2(day)}`;
            const isSelected = value === iso;
            return (
              <button
                key={iso}
                type="button"
                onClick={() => {
                  onChange(iso);
                  setOpen(false);
                }}
                className={`h-8 rounded-[7px] text-[12px] font-medium transition-colors ${
                  isSelected
                    ? 'bg-navy text-canvas'
                    : 'text-ink hover:bg-surface'
                }`}
              >
                {day}
              </button>
            );
          })}
        </div>
      </div>
    );
  };

  const renderMonthsGrid = () => (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between px-1">
        <button
          type="button"
          onClick={() => setViewYear((y) => y - 1)}
          className="w-7 h-7 rounded-[6px] hover:bg-surface text-ink inline-flex items-center justify-center"
        >
          <ChevronLeft className="w-4 h-4" />
        </button>
        <span className="text-[13px] font-semibold text-ink">Năm {viewYear}</span>
        <button
          type="button"
          onClick={() => setViewYear((y) => y + 1)}
          className="w-7 h-7 rounded-[6px] hover:bg-surface text-ink inline-flex items-center justify-center"
        >
          <ChevronRight className="w-4 h-4" />
        </button>
      </div>
      <div className="grid grid-cols-3 gap-1.5">
        {MONTHS_VI.map((label, mIdx) => {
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

  return (
    <div ref={rootRef} className={`relative ${className}`}>
      <button
        type="button"
        aria-label={ariaLabel}
        onClick={() => setOpen((o) => !o)}
        className="w-full h-11 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] hover:border-navy/40 text-[13.5px] text-ink flex items-center justify-between gap-2 transition-colors focus:outline-none focus:border-navy"
      >
        <span className="inline-flex items-center gap-2 min-w-0 truncate">
          <Calendar className="w-4 h-4 text-muted shrink-0" />
          <span className={value ? 'text-ink truncate' : 'text-muted truncate'}>
            {formatDisplay() || placeholder}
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
            className="text-muted hover:text-ink p-0.5 rounded"
            title="Xóa chọn"
          >
            <X className="w-3.5 h-3.5" />
          </span>
        )}
      </button>

      {open && (
        <div className="absolute left-0 mt-1.5 w-64 p-3 rounded-[10px] bg-pureWhite border border-[#dfd7c9] shadow-lg z-50">
          {mode === 'date' ? renderDaysGrid() : renderMonthsGrid()}
        </div>
      )}
    </div>
  );
};
