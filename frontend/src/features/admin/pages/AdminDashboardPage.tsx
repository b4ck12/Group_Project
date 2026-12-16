import { Card, ProgressBar } from '../../../components/ui/index.ts';
import { useTranslation } from '../../../i18n/context.ts';

export interface AdminDashboardMetrics {
  activeRooms: number;
  totalTokensUsed: number;
  cacheHitRatePct: number;
  avgLatencyMs: number;
  roomLogs: {
    roomId: string;
    title: string;
    tokens: number;
    ttftMs: number;
    cacheHit: boolean;
  }[];
}

export interface AdminDashboardPageProps {
  metrics: AdminDashboardMetrics;
}

/**
 * AdminDashboardPage (TASK-410).
 * System monitoring for active rooms, LLM token telemetry, Redis L2 cache hit rate, and API latency.
 */
export function AdminDashboardPage({ metrics }: AdminDashboardPageProps) {
  const { t } = useTranslation();

  const kpis = [
    { label: t('admin.activeRooms'), value: String(metrics.activeRooms), tone: 'text-[#12305c]' },
    {
      label: t('admin.tokensUsed'),
      value: metrics.totalTokensUsed.toLocaleString('vi-VN'),
      tone: 'text-[#182230]',
    },
    {
      label: t('admin.cacheHitRate'),
      value: `${metrics.cacheHitRatePct}%`,
      tone: 'text-[#264e41]',
    },
    { label: t('admin.avgLatency'), value: `${metrics.avgLatencyMs} ms`, tone: 'text-[#186c8e]' },
  ];

  return (
    <div className="max-w-[1100px] w-full mx-auto px-4 sm:px-6 py-8 space-y-6">
      <h2 className="text-[24px] font-semibold text-[#182230]">{t('admin.title')}</h2>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {kpis.map((kpi) => (
          <Card key={kpi.label} tone="pure" className="p-4 space-y-1.5">
            <span className="text-[12px] text-[#52606d] block">{kpi.label}</span>
            <span className={`text-[24px] font-semibold tabular-nums block ${kpi.tone}`}>
              {kpi.value}
            </span>
          </Card>
        ))}
      </div>

      <Card tone="pure" className="p-4 space-y-3">
        <div className="flex items-center justify-between text-[13px]">
          <span className="font-semibold text-[#182230]">Hiệu suất Upstash Redis L2 Cache</span>
          <span className="font-semibold text-[#264e41] tabular-nums">{metrics.cacheHitRatePct}%</span>
        </div>
        <ProgressBar value={metrics.cacheHitRatePct} max={100} label="Cache Hit Rate" />
      </Card>

      <Card tone="pure" className="overflow-hidden">
        <div className="px-4 py-3 border-b border-[#e6dfd3] text-[13.5px] font-semibold text-[#182230]">
          Nhật ký phòng gần đây
        </div>
        <div className="divide-y divide-[#e6dfd3]">
          {metrics.roomLogs.map((row) => (
            <div
              key={row.roomId}
              className="px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-[13px]"
            >
              <span className="font-medium text-[#182230]">{row.title}</span>
              <div className="flex items-center gap-4 text-[12px] text-[#52606d] tabular-nums">
                <span>{row.tokens.toLocaleString('vi-VN')} tokens</span>
                <span>TTFT {row.ttftMs} ms</span>
                <span className={row.cacheHit ? 'text-[#264e41] font-medium' : 'text-[#bf5431]'}>
                  {row.cacheHit ? 'Cache Hit' : 'Live API'}
                </span>
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
