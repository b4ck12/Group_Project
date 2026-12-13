export interface ProgressBarProps {
  value: number;
  max?: number;
  label?: string;
  tone?: 'navy' | 'moss' | 'ochre';
  className?: string;
}

const TONE_BG = {
  navy: 'bg-[#12305c]',
  moss: 'bg-[#264e41]',
  ochre: 'bg-[#d99726]',
};

/**
 * Accessible ProgressBar for Quorum and scenario tracking (TASK-011).
 */
export function ProgressBar({
  value,
  max = 100,
  label,
  tone = 'moss',
  className = '',
}: ProgressBarProps) {
  const safeMax = max > 0 ? max : 100;
  const pct = Math.max(0, Math.min(100, Math.round((value / safeMax) * 100)));

  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuenow={pct}
      aria-valuemin={0}
      aria-valuemax={100}
      className={`w-full h-1.5 bg-[#e6dfd3] rounded-full overflow-hidden ${className}`}
    >
      <div
        className={`h-full rounded-full transition-all duration-300 ${TONE_BG[tone]}`}
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}
