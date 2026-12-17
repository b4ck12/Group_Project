import { useState, type ReactNode } from 'react';

export type MobilePane = 'chat' | 'timeline' | 'map';

export interface RoomDashboardPageProps {
  chatPane: ReactNode;
  timelinePane: ReactNode;
  mapPane: ReactNode;
}

/**
 * RoomDashboardPage (TASK-213).
 * Desktop: 3-pane split layout; Mobile (< 1024px): independent scrolling pane + persistent sticky bottom 3-tab bar.
 */
export function RoomDashboardPage({
  chatPane,
  timelinePane,
  mapPane,
}: RoomDashboardPageProps) {
  const [mobilePane, setMobilePane] = useState<MobilePane>('timeline');

  return (
    <div className="h-[calc(100dvh-60px)] overflow-hidden flex flex-col bg-[#faf7f2]">
      {/* Desktop 3-Pane Split Workspace */}
      <div className="hidden lg:grid lg:grid-cols-12 gap-3 p-3 flex-1 min-h-0">
        <div className="lg:col-span-3 min-h-0 h-full">{chatPane}</div>
        <div className="lg:col-span-5 min-h-0 h-full">{timelinePane}</div>
        <div className="lg:col-span-4 min-h-0 h-full">{mapPane}</div>
      </div>

      {/* Mobile Single-Pane View */}
      <div className="lg:hidden flex-1 min-h-0 overflow-hidden p-2">
        {mobilePane === 'chat' && chatPane}
        {mobilePane === 'timeline' && timelinePane}
        {mobilePane === 'map' && mapPane}
      </div>

      {/* Persistent Sticky Bottom 3-Tab Switcher (< 1024px) */}
      <nav
        aria-label="Chuyển bảng làm việc"
        className="lg:hidden shrink-0 border-t border-[#e6dfd3] bg-[#ffffff] px-2 py-1.5 flex items-center gap-1.5 z-30 shadow-[0_-2px_10px_rgba(24,34,48,0.06)]"
      >
        {(
          [
            { id: 'chat', label: '💬 Thảo luận' },
            { id: 'timeline', label: '📅 Lịch trình' },
            { id: 'map', label: '📍 Bản đồ' },
          ] as const
        ).map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setMobilePane(tab.id)}
            className={`flex-1 py-2 px-2 rounded-[10px] text-[12px] font-semibold transition-colors ${
              mobilePane === tab.id
                ? 'bg-[#12305c] text-[#ffffff]'
                : 'bg-[#f4efe6] text-[#3e4c59]'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </nav>
    </div>
  );
}
