import type React from 'react';

export type PaneId = 'chat' | 'timeline' | 'map';

export interface FloatingRect {
  x: number;
  y: number;
  w: number;
  h: number;
  z: number;
}

export interface DockRow {
  id: string;
  height: number; // percentage 0..100 within column
  panes: PaneId[];
  activeTab: PaneId;
}

export interface DockColumn {
  id: string;
  width: number; // percentage 0..100 across workspace
  rows: DockRow[];
}

export interface WorkspaceLayoutState {
  columns: DockColumn[];
  hiddenIds: PaneId[];
  floating: Partial<Record<PaneId, FloatingRect>>;
  topZ: number;
}

export interface PaneHeaderContext {
  paneId: PaneId;
  tabGroup: { id: PaneId; label: string }[];
  activeTabId: PaneId;
  onSelectTab: (id: PaneId) => void;
  onStartDrag: (e: React.PointerEvent, id: PaneId) => void;
  isFloating: boolean;
  onToggleFloat: () => void;
  onHide: () => void;
  onUnstackTab?: (id: PaneId) => void;
}

export const PANE_LABELS: Record<PaneId, string> = {
  chat: 'Thảo luận',
  timeline: 'Lịch trình',
  map: 'Bản đồ',
};

export const createDefaultWorkspaceLayout = (): WorkspaceLayoutState => ({
  columns: [
    {
      id: 'col-chat',
      width: 32,
      rows: [{ id: 'row-chat', height: 100, panes: ['chat'], activeTab: 'chat' }],
    },
    {
      id: 'col-timeline',
      width: 42,
      rows: [{ id: 'row-timeline', height: 100, panes: ['timeline'], activeTab: 'timeline' }],
    },
    {
      id: 'col-map',
      width: 26,
      rows: [{ id: 'row-map', height: 100, panes: ['map'], activeTab: 'map' }],
    },
  ],
  hiddenIds: [],
  floating: {},
  topZ: 30,
});
