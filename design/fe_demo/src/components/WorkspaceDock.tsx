import React, { useEffect, useRef, useState } from 'react';
import { Eye, EyeOff, Minimize2, RotateCcw, SplitSquareHorizontal } from 'lucide-react';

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

const lockTextSelection = () => {
  window.getSelection()?.removeAllRanges();
  document.body.style.userSelect = 'none';
};

const unlockTextSelection = () => {
  document.body.style.userSelect = '';
};

/** Quiet hover-only header controls — hidden cleanly until hovering the header */
export const PaneHeaderControls: React.FC<{
  ctx?: PaneHeaderContext;
  children?: React.ReactNode;
}> = ({ ctx, children }) => {
  if (!ctx) return <>{children}</>;
  return (
    <div data-no-drag="true" className="flex items-center gap-1 shrink-0">
      {children}
      <div
        className={`flex items-center gap-0.5 transition-opacity ${
          ctx.isFloating ? 'opacity-100' : 'opacity-75 group-hover/hdr:opacity-100 focus-within:opacity-100'
        }`}
      >
        {ctx.tabGroup.length > 1 && ctx.onUnstackTab && (
          <button
            type="button"
            onPointerDown={(e) => e.stopPropagation()}
            onClick={() => ctx.onUnstackTab?.(ctx.paneId)}
            className="w-6 h-6 rounded-[6px] text-muted hover:text-ink hover:bg-surface inline-flex items-center justify-center transition-colors"
            title="Tách thành cột riêng"
            aria-label={`Tách ${PANE_LABELS[ctx.paneId]}`}
          >
            <SplitSquareHorizontal className="w-3.5 h-3.5" />
          </button>
        )}
        {ctx.isFloating && (
          <button
            type="button"
            onPointerDown={(e) => e.stopPropagation()}
            onClick={ctx.onToggleFloat}
            className="w-6 h-6 rounded-[6px] text-muted hover:text-ink hover:bg-surface inline-flex items-center justify-center transition-colors"
            title="Ghim lại vào lưới"
            aria-label={`Ghim ${PANE_LABELS[ctx.paneId]}`}
          >
            <Minimize2 className="w-3.5 h-3.5" />
          </button>
        )}
        <button
          type="button"
          onPointerDown={(e) => e.stopPropagation()}
          onClick={ctx.onHide}
          className="w-6 h-6 rounded-[6px] text-muted hover:text-terracotta hover:bg-terracotta/10 inline-flex items-center justify-center transition-colors"
          title={`Ẩn ${PANE_LABELS[ctx.paneId]}`}
          aria-label={`Ẩn ${PANE_LABELS[ctx.paneId]}`}
        >
          <EyeOff className="w-3.5 h-3.5" />
        </button>
      </div>
    </div>
  );
};

/** Entire 48px header title area is freely draggable without extra button clutter */
export const PaneHeaderTitleGroup: React.FC<{
  ctx?: PaneHeaderContext;
  title: React.ReactNode;
  badge?: React.ReactNode;
}> = ({ ctx, title, badge }) => {
  if (!ctx) {
    return (
      <div className="flex items-center gap-2 min-w-0">
        {title}
        {badge}
      </div>
    );
  }

  return (
    <div
      onPointerDown={(e) => ctx.onStartDrag(e, ctx.paneId)}
      className="flex-1 flex items-center gap-2 min-w-0 h-full cursor-grab active:cursor-grabbing select-none"
    >
      {ctx.tabGroup.length > 1 ? (
        <div className="flex items-center gap-3.5 h-full overflow-x-auto no-scrollbar">
          {ctx.tabGroup.map((tab) => {
            const isActive = tab.id === ctx.activeTabId;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => ctx.onSelectTab(tab.id)}
                className={`h-full inline-flex items-center text-[13px] border-b-2 transition-colors shrink-0 ${
                  isActive
                    ? 'border-navy text-ink font-semibold'
                    : 'border-transparent text-muted hover:text-ink font-medium'
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
      ) : (
        <div className="flex items-center gap-2 min-w-0">
          {title}
          {badge}
        </div>
      )}
    </div>
  );
};

const normalizeColumns = (cols: DockColumn[]): DockColumn[] => {
  const nonEmpty = cols
    .map((col) => {
      const validRows = col.rows.filter((r) => r.panes.length > 0);
      if (validRows.length === 0) return null;
      const totalH = validRows.reduce((acc, r) => acc + r.height, 0) || 100;
      return {
        ...col,
        rows: validRows.map((r) => ({ ...r, height: (r.height / totalH) * 100 })),
      };
    })
    .filter((c): c is DockColumn => Boolean(c));

  if (nonEmpty.length === 0) return [];
  const totalW = nonEmpty.reduce((acc, c) => acc + c.width, 0) || 100;
  return nonEmpty.map((c) => ({ ...c, width: (c.width / totalW) * 100 }));
};

const removePaneFromColumns = (cols: DockColumn[], paneId: PaneId): DockColumn[] => {
  const updated = cols.map((col) => ({
    ...col,
    rows: col.rows.map((row) => {
      const filtered = row.panes.filter((p) => p !== paneId);
      return {
        ...row,
        panes: filtered,
        activeTab: filtered.includes(row.activeTab) ? row.activeTab : filtered[0] || row.activeTab,
      };
    }),
  }));
  return normalizeColumns(updated);
};

type SnapBarPreset =
  | 'split-left'
  | 'split-right'
  | 'tri-left'
  | 'tri-mid'
  | 'tri-right'
  | 'dock-top'
  | 'dock-bottom';

type DropZoneMode = 'left' | 'right' | 'top' | 'bottom' | 'merge' | 'float' | SnapBarPreset;

interface ActiveDropTarget {
  targetColId?: string;
  targetRowId?: string;
  mode: DropZoneMode;
  previewRect?: { left: number; top: number; width: number; height: number };
  targetPaneLabel?: string;
}

interface WorkspaceDockProps {
  layout: WorkspaceLayoutState;
  onChangeLayout: React.Dispatch<React.SetStateAction<WorkspaceLayoutState>>;
  renderPane: (id: PaneId, headerCtx: PaneHeaderContext) => React.ReactNode;
}

export const WorkspaceDock: React.FC<WorkspaceDockProps> = ({
  layout,
  onChangeLayout,
  renderPane,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const [draggingPane, setDraggingPane] = useState<PaneId | null>(null);
  const [dragPointer, setDragPointer] = useState<{ x: number; y: number } | null>(null);
  const [dropTarget, setDropTarget] = useState<ActiveDropTarget | null>(null);

  const floatingIds = (Object.keys(layout.floating) as PaneId[]).filter(
    (id) => Boolean(layout.floating[id]) && !layout.hiddenIds.includes(id)
  );

  useEffect(() => {
    const t = window.setTimeout(() => {
      window.dispatchEvent(new Event('resize'));
    }, 60);
    return () => window.clearTimeout(t);
  }, [layout.columns, layout.hiddenIds.length, floatingIds.length]);

  // Safety cleanup in case unmount occurs mid-drag
  useEffect(() => () => unlockTextSelection(), []);

  const handleHide = (paneId: PaneId) => {
    onChangeLayout((prev) => {
      const nextFloating = { ...prev.floating };
      delete nextFloating[paneId];
      return {
        ...prev,
        columns: removePaneFromColumns(prev.columns, paneId),
        hiddenIds: prev.hiddenIds.includes(paneId) ? prev.hiddenIds : [...prev.hiddenIds, paneId],
        floating: nextFloating,
      };
    });
  };

  const handleRestorePane = (paneId: PaneId) => {
    onChangeLayout((prev) => {
      const nextHidden = prev.hiddenIds.filter((id) => id !== paneId);
      const alreadyDocked = prev.columns.some((c) => c.rows.some((r) => r.panes.includes(paneId)));
      const nextCols = alreadyDocked
        ? prev.columns
        : normalizeColumns([
            ...prev.columns,
            {
              id: `col-${paneId}-${Date.now()}`,
              width: 30,
              rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }],
            },
          ]);
      return { ...prev, columns: nextCols, hiddenIds: nextHidden };
    });
  };

  const handleToggleFloat = (paneId: PaneId) => {
    const rect = containerRef.current?.getBoundingClientRect();
    onChangeLayout((prev) => {
      if (prev.floating[paneId]) {
        const nextFloating = { ...prev.floating };
        delete nextFloating[paneId];
        const nextCols = normalizeColumns([
          ...prev.columns,
          {
            id: `col-${paneId}-${Date.now()}`,
            width: 30,
            rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }],
          },
        ]);
        return { ...prev, columns: nextCols, floating: nextFloating };
      }

      const w = Math.min(540, Math.max(360, (rect?.width || 1200) * 0.36));
      const h = Math.min(620, Math.max(360, (rect?.height || 740) * 0.72));
      const offsetCount = Object.keys(prev.floating).length;
      const x = Math.max(24, ((rect?.width || 1200) - w) / 2 + offsetCount * 28);
      const y = Math.max(24, 36 + offsetCount * 28);
      const nextZ = prev.topZ + 1;
      return {
        ...prev,
        columns: removePaneFromColumns(prev.columns, paneId),
        floating: { ...prev.floating, [paneId]: { x, y, w, h, z: nextZ } },
        topZ: nextZ,
      };
    });
  };

  const handleUnstackTab = (paneId: PaneId) => {
    onChangeLayout((prev) => {
      const cleaned = removePaneFromColumns(prev.columns, paneId);
      return {
        ...prev,
        columns: normalizeColumns([
          ...cleaned,
          {
            id: `col-${paneId}-${Date.now()}`,
            width: 30,
            rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }],
          },
        ]),
      };
    });
  };

  // Shared Snap / Drop Target Calculator (Windows 11 Snap Bar + Screen Edge + Cell Regions)
  const computeDropTarget = (clientX: number, clientY: number, paneId: PaneId): ActiveDropTarget => {
    const cRect = containerRef.current?.getBoundingClientRect();
    const cw = cRect?.width || 1200;
    const ch = cRect?.height || 700;
    const cl = cRect?.left || 0;
    const ct = cRect?.top || 0;

    // 1. Check Top Windows Snap Assist slots first!
    const snapSlots = Array.from(document.querySelectorAll('[data-snap-slot]')) as HTMLElement[];
    for (const slot of snapSlots) {
      const r = slot.getBoundingClientRect();
      if (clientX >= r.left && clientX <= r.right && clientY >= r.top && clientY <= r.bottom) {
        const preset = slot.dataset.snapSlot as SnapBarPreset;
        const previews: Record<SnapBarPreset, { left: number; top: number; width: number; height: number }> = {
          'split-left': { left: 8, top: 8, width: cw * 0.5 - 12, height: ch - 16 },
          'split-right': { left: cw * 0.5 + 4, top: 8, width: cw * 0.5 - 12, height: ch - 16 },
          'tri-left': { left: 8, top: 8, width: cw * 0.33 - 10, height: ch - 16 },
          'tri-mid': { left: cw * 0.33 + 4, top: 8, width: cw * 0.34 - 8, height: ch - 16 },
          'tri-right': { left: cw * 0.67 + 4, top: 8, width: cw * 0.33 - 12, height: ch - 16 },
          'dock-top': { left: 8, top: 8, width: cw - 16, height: ch * 0.5 - 12 },
          'dock-bottom': { left: 8, top: ch * 0.5 + 4, width: cw - 16, height: ch * 0.5 - 12 },
        };
        return { mode: preset, previewRect: previews[preset] };
      }
    }

    // 2. Check Outer Left/Right screen edges -> quick Windows half snap
    if (clientX - cl < 28) {
      return { mode: 'split-left', previewRect: { left: 8, top: 8, width: cw * 0.45 - 12, height: ch - 16 } };
    }
    if (cl + cw - clientX < 28) {
      return { mode: 'split-right', previewRect: { left: cw * 0.55 + 4, top: 8, width: cw * 0.45 - 12, height: ch - 16 } };
    }

    // 3. Check docked cells (Header merge, Left/Right split, Bottom stack, else Free Float preview)
    const cells = Array.from(document.querySelectorAll('[data-dock-cell="true"]')) as HTMLElement[];
    for (const cell of cells) {
      const r = cell.getBoundingClientRect();
      if (clientX >= r.left && clientX <= r.right && clientY >= r.top && clientY <= r.bottom) {
        const targetColId = cell.dataset.colId;
        const targetRowId = cell.dataset.rowId;
        const targetPaneLabel = cell.dataset.paneLabel;
        const relX = (clientX - r.left) / Math.max(r.width, 1);
        const relY = (clientY - r.top) / Math.max(r.height, 1);

        if (clientY - r.top < 50 && cell.dataset.activePane !== paneId) {
          return {
            targetColId,
            targetRowId,
            targetPaneLabel,
            mode: 'merge',
            previewRect: { left: r.left - cl + 6, top: r.top - ct + 6, width: r.width - 12, height: r.height - 12 },
          };
        }
        if (relX < 0.18) {
          return {
            targetColId,
            targetRowId,
            mode: 'left',
            previewRect: { left: r.left - cl + 6, top: r.top - ct + 6, width: r.width * 0.5 - 8, height: r.height - 12 },
          };
        }
        if (relX > 0.82) {
          return {
            targetColId,
            targetRowId,
            mode: 'right',
            previewRect: { left: r.left - cl + r.width * 0.5 + 2, top: r.top - ct + 6, width: r.width * 0.5 - 8, height: r.height - 12 },
          };
        }
        if (relY > 0.82) {
          return {
            targetColId,
            targetRowId,
            mode: 'bottom',
            previewRect: { left: r.left - cl + 6, top: r.top - ct + r.height * 0.5 + 2, width: r.width - 12, height: r.height * 0.5 - 8 },
          };
        }
      }
    }

    // 4. Anywhere else -> Floating overlay right under pointer
    const fw = 440;
    const fh = 500;
    return {
      mode: 'float',
      previewRect: {
        left: Math.max(12, Math.min(cw - fw - 12, clientX - cl - fw * 0.35)),
        top: Math.max(12, Math.min(ch - fh - 12, clientY - ct - 24)),
        width: fw,
        height: fh,
      },
    };
  };

  const applyDropResult = (finalTarget: ActiveDropTarget, clientX: number, clientY: number, paneId: PaneId) => {
    const cRect = containerRef.current?.getBoundingClientRect();
    const cw = cRect?.width || 1200;
    const ch = cRect?.height || 700;
    const cl = cRect?.left || 0;
    const ct = cRect?.top || 0;

    onChangeLayout((prev) => {
      const nextFloating = { ...prev.floating };
      delete nextFloating[paneId];
      const stripped = removePaneFromColumns(prev.columns, paneId);

      // Windows Snap Assist Presets
      if (finalTarget.mode === 'split-left' || finalTarget.mode === 'tri-left') {
        const newCol: DockColumn = {
          id: `col-${paneId}-${Date.now()}`,
          width: finalTarget.mode === 'split-left' ? 50 : 33,
          rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }],
        };
        return { ...prev, columns: normalizeColumns([newCol, ...stripped]), floating: nextFloating };
      }

      if (finalTarget.mode === 'split-right' || finalTarget.mode === 'tri-right') {
        const newCol: DockColumn = {
          id: `col-${paneId}-${Date.now()}`,
          width: finalTarget.mode === 'split-right' ? 50 : 33,
          rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }],
        };
        return { ...prev, columns: normalizeColumns([...stripped, newCol]), floating: nextFloating };
      }

      if (finalTarget.mode === 'tri-mid') {
        const newCol: DockColumn = {
          id: `col-${paneId}-${Date.now()}`,
          width: 34,
          rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }],
        };
        const mid = Math.ceil(stripped.length / 2);
        const inserted = [...stripped];
        inserted.splice(mid, 0, newCol);
        return { ...prev, columns: normalizeColumns(inserted), floating: nextFloating };
      }

      if (finalTarget.mode === 'dock-top' || finalTarget.mode === 'dock-bottom') {
        if (stripped.length === 0) {
          return {
            ...prev,
            columns: [{ id: `col-${paneId}-${Date.now()}`, width: 100, rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }] }],
            floating: nextFloating,
          };
        }
        const targetColId = stripped[0].id;
        const updatedCols = stripped.map((col) => {
          if (col.id !== targetColId) return col;
          const rowObj: DockRow = { id: `row-${paneId}-${Date.now()}`, height: 50, panes: [paneId], activeTab: paneId };
          return {
            ...col,
            rows: finalTarget.mode === 'dock-top' ? [rowObj, ...col.rows] : [...col.rows, rowObj],
          };
        });
        return { ...prev, columns: normalizeColumns(updatedCols), floating: nextFloating };
      }

      if (finalTarget.mode === 'float') {
        const w = 440;
        const h = 500;
        const x = Math.max(12, Math.min(cw - w - 12, clientX - cl - w * 0.35));
        const y = Math.max(12, Math.min(ch - h - 12, clientY - ct - 24));
        const nextZ = prev.topZ + 1;
        return {
          ...prev,
          columns: stripped,
          floating: { ...prev.floating, [paneId]: { x, y, w, h, z: nextZ } },
          topZ: nextZ,
        };
      }

      const { targetColId, targetRowId, mode } = finalTarget;
      if (!targetColId || !targetRowId) return prev;

      const targetColObj = prev.columns.find((c) => c.id === targetColId);
      const targetRowObj = targetColObj?.rows.find((r) => r.id === targetRowId);
      if (targetRowObj && targetRowObj.panes.length === 1 && targetRowObj.panes[0] === paneId) {
        return prev;
      }

      const targetIdx = stripped.findIndex((c) => c.id === targetColId);
      if (targetIdx === -1) return prev;

      if (mode === 'left' || mode === 'right') {
        const newCol: DockColumn = {
          id: `col-${paneId}-${Date.now()}`,
          width: 30,
          rows: [{ id: `row-${paneId}-${Date.now()}`, height: 100, panes: [paneId], activeTab: paneId }],
        };
        const inserted = [...stripped];
        inserted.splice(mode === 'left' ? targetIdx : targetIdx + 1, 0, newCol);
        return { ...prev, columns: normalizeColumns(inserted), floating: nextFloating };
      }

      if (mode === 'top' || mode === 'bottom') {
        const updatedCols = stripped.map((col) => {
          if (col.id !== targetColId) return col;
          const rIdx = col.rows.findIndex((r) => r.id === targetRowId);
          if (rIdx === -1) return col;
          const newRows = [...col.rows];
          newRows.splice(mode === 'top' ? rIdx : rIdx + 1, 0, {
            id: `row-${paneId}-${Date.now()}`,
            height: 50,
            panes: [paneId],
            activeTab: paneId,
          });
          return { ...col, rows: newRows };
        });
        return { ...prev, columns: normalizeColumns(updatedCols), floating: nextFloating };
      }

      // merge tab
      const mergedCols = stripped.map((col) => {
        if (col.id !== targetColId) return col;
        return {
          ...col,
          rows: col.rows.map((row) =>
            row.id === targetRowId
              ? {
                  ...row,
                  panes: row.panes.includes(paneId) ? row.panes : [...row.panes, paneId],
                  activeTab: paneId,
                }
              : row
          ),
        };
      });
      return { ...prev, columns: mergedCols, floating: nextFloating };
    });
  };

  // Dragging docked header -> lock text selection immediately, show Windows Snap Assist & Ghost preview!
  const startDockedDrag = (e: React.PointerEvent, paneId: PaneId) => {
    if (e.button !== 0) return;
    lockTextSelection();
    const startX = e.clientX;
    const startY = e.clientY;
    let moved = false;

    const onMove = (ev: PointerEvent) => {
      if (!moved && Math.hypot(ev.clientX - startX, ev.clientY - startY) < 8) return;
      if (!moved) {
        moved = true;
        window.getSelection()?.removeAllRanges();
      }
      setDraggingPane(paneId);
      setDragPointer({ x: ev.clientX, y: ev.clientY });
      setDropTarget(computeDropTarget(ev.clientX, ev.clientY, paneId));
    };

    const cleanup = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', cleanup);
      unlockTextSelection();
      setDraggingPane(null);
      setDragPointer(null);
      setDropTarget(null);
    };

    const onUp = (ev: PointerEvent) => {
      const wasMoved = moved;
      const finalTarget = wasMoved ? computeDropTarget(ev.clientX, ev.clientY, paneId) : null;
      cleanup();
      if (wasMoved && finalTarget) {
        applyDropResult(finalTarget, ev.clientX, ev.clientY, paneId);
      }
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', cleanup);
  };

  // Dragging floating pane header -> move freely + also allow snapping into Top Windows Snap Tray or pane edges!
  const startFloatingMove = (e: React.PointerEvent, paneId: PaneId) => {
    if (e.button !== 0) return;
    lockTextSelection();
    const fRect = layout.floating[paneId];
    if (!fRect) {
      unlockTextSelection();
      return;
    }
    const startX = e.clientX;
    const startY = e.clientY;
    const initX = fRect.x;
    const initY = fRect.y;
    let moved = false;

    onChangeLayout((prev) => {
      const cur = prev.floating[paneId];
      if (!cur || cur.z === prev.topZ) return prev;
      const nextZ = prev.topZ + 1;
      return {
        ...prev,
        floating: { ...prev.floating, [paneId]: { ...cur, z: nextZ } },
        topZ: nextZ,
      };
    });

    const onMove = (ev: PointerEvent) => {
      if (!moved && Math.hypot(ev.clientX - startX, ev.clientY - startY) < 4) return;
      moved = true;
      setDraggingPane(paneId);
      setDragPointer({ x: ev.clientX, y: ev.clientY });

      const box = containerRef.current?.getBoundingClientRect();
      const maxX = Math.max(12, (box?.width || 1200) - 120);
      const maxY = Math.max(12, (box?.height || 700) - 60);
      const nextX = Math.max(-60, Math.min(maxX, initX + (ev.clientX - startX)));
      const nextY = Math.max(0, Math.min(maxY, initY + (ev.clientY - startY)));
      onChangeLayout((prev) => {
        const cur = prev.floating[paneId];
        if (!cur) return prev;
        return { ...prev, floating: { ...prev.floating, [paneId]: { ...cur, x: nextX, y: nextY } } };
      });

      const snapTarget = computeDropTarget(ev.clientX, ev.clientY, paneId);
      setDropTarget(snapTarget.mode !== 'float' ? snapTarget : null);
    };

    const cleanup = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', cleanup);
      unlockTextSelection();
      setDraggingPane(null);
      setDragPointer(null);
      setDropTarget(null);
    };

    const onUp = (ev: PointerEvent) => {
      const snapTarget = moved ? computeDropTarget(ev.clientX, ev.clientY, paneId) : null;
      cleanup();
      if (snapTarget && snapTarget.mode !== 'float') {
        applyDropResult(snapTarget, ev.clientX, ev.clientY, paneId);
      }
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', cleanup);
  };

  const startColumnResize = (e: React.PointerEvent, colIdx: number) => {
    e.preventDefault();
    lockTextSelection();
    const containerW = containerRef.current?.getBoundingClientRect().width || 1200;
    const startX = e.clientX;
    const initCols = layout.columns;
    const leftInit = initCols[colIdx]?.width || 33;
    const rightInit = initCols[colIdx + 1]?.width || 33;
    const sumPair = leftInit + rightInit;

    const onMove = (ev: PointerEvent) => {
      const deltaPct = ((ev.clientX - startX) / containerW) * 100;
      const nextLeft = Math.max(16, Math.min(sumPair - 16, leftInit + deltaPct));
      const nextRight = sumPair - nextLeft;
      onChangeLayout((prev) => ({
        ...prev,
        columns: prev.columns.map((c, idx) =>
          idx === colIdx ? { ...c, width: nextLeft } : idx === colIdx + 1 ? { ...c, width: nextRight } : c
        ),
      }));
    };

    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      unlockTextSelection();
      window.dispatchEvent(new Event('resize'));
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };

  const startRowResize = (e: React.PointerEvent, colId: string, rowIdx: number) => {
    e.preventDefault();
    lockTextSelection();
    const colEl = (e.currentTarget as HTMLElement).parentElement;
    const colH = colEl?.getBoundingClientRect().height || 640;
    const startY = e.clientY;
    const targetCol = layout.columns.find((c) => c.id === colId);
    if (!targetCol) {
      unlockTextSelection();
      return;
    }
    const topInit = targetCol.rows[rowIdx]?.height || 50;
    const bottomInit = targetCol.rows[rowIdx + 1]?.height || 50;
    const sumPair = topInit + bottomInit;

    const onMove = (ev: PointerEvent) => {
      const deltaPct = ((ev.clientY - startY) / colH) * 100;
      const nextTop = Math.max(20, Math.min(sumPair - 20, topInit + deltaPct));
      const nextBottom = sumPair - nextTop;
      onChangeLayout((prev) => ({
        ...prev,
        columns: prev.columns.map((c) =>
          c.id !== colId
            ? c
            : {
                ...c,
                rows: c.rows.map((r, rI) =>
                  rI === rowIdx ? { ...r, height: nextTop } : rI === rowIdx + 1 ? { ...r, height: nextBottom } : r
                ),
              }
        ),
      }));
    };

    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      unlockTextSelection();
      window.dispatchEvent(new Event('resize'));
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };

  const startFloatingResize = (
    e: React.PointerEvent,
    paneId: PaneId,
    dir: 'left' | 'right' | 'bottom' | 'corner'
  ) => {
    e.preventDefault();
    e.stopPropagation();
    lockTextSelection();
    const fRect = layout.floating[paneId];
    if (!fRect) {
      unlockTextSelection();
      return;
    }
    const startX = e.clientX;
    const startY = e.clientY;
    const initX = fRect.x;
    const initW = fRect.w;
    const initH = fRect.h;

    const onMove = (ev: PointerEvent) => {
      const box = containerRef.current?.getBoundingClientRect();
      const dx = ev.clientX - startX;
      const dy = ev.clientY - startY;

      let nextX = initX;
      let nextW = initW;
      if (dir === 'right' || dir === 'corner') {
        nextW = Math.max(280, Math.min((box?.width || 1200) - initX - 8, initW + dx));
      } else if (dir === 'left') {
        const candW = Math.max(280, initW - dx);
        const appliedDx = initW - candW;
        nextX = Math.max(8, initX + appliedDx);
        nextW = candW;
      }

      const nextH =
        dir === 'bottom' || dir === 'corner'
          ? Math.max(240, Math.min((box?.height || 760) - fRect.y - 8, initH + dy))
          : initH;

      onChangeLayout((prev) => {
        const cur = prev.floating[paneId];
        if (!cur) return prev;
        return { ...prev, floating: { ...prev.floating, [paneId]: { ...cur, x: nextX, w: nextW, h: nextH } } };
      });
    };

    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      unlockTextSelection();
      window.dispatchEvent(new Event('resize'));
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };

  const allHiddenAndNoneFloating = layout.columns.length === 0 && floatingIds.length === 0;

  return (
    <div
      ref={containerRef}
      className="relative flex-1 min-h-0 w-full flex bg-pureWhite overflow-hidden select-none"
    >
      {/* DOCKED SPLIT COLUMNS */}
      {layout.columns.map((col, colIdx) => (
        <React.Fragment key={col.id}>
          {colIdx > 0 && (
            <div
              role="separator"
              aria-orientation="vertical"
              onPointerDown={(e) => startColumnResize(e, colIdx - 1)}
              className="w-[6px] -ml-[3px] -mr-[3px] z-20 cursor-col-resize relative group flex justify-center shrink-0"
              title="Kéo trái / phải để chỉnh kích cỡ cột"
            >
              <div className="w-[1px] h-full bg-[#dfd7c9] group-hover:w-[3px] group-hover:bg-navy/50 transition-all" />
            </div>
          )}

          <div
            style={{ width: `${col.width}%` }}
            className={`h-full min-w-[220px] flex flex-col min-h-0 ${draggingPane ? 'select-none' : 'select-text'}`}
          >
            {col.rows.map((row, rowIdx) => {
              const activeId = row.panes.includes(row.activeTab) ? row.activeTab : row.panes[0];

              const headerCtx: PaneHeaderContext = {
                paneId: activeId,
                tabGroup: row.panes.map((p) => ({ id: p, label: PANE_LABELS[p] })),
                activeTabId: activeId,
                onSelectTab: (tabId) =>
                  onChangeLayout((prev) => ({
                    ...prev,
                    columns: prev.columns.map((c) =>
                      c.id !== col.id
                        ? c
                        : {
                            ...c,
                            rows: c.rows.map((r) => (r.id === row.id ? { ...r, activeTab: tabId } : r)),
                          }
                    ),
                  })),
                onStartDrag: startDockedDrag,
                isFloating: false,
                onToggleFloat: () => handleToggleFloat(activeId),
                onHide: () => handleHide(activeId),
                onUnstackTab: row.panes.length > 1 ? handleUnstackTab : undefined,
              };

              return (
                <React.Fragment key={row.id}>
                  {rowIdx > 0 && (
                    <div
                      role="separator"
                      aria-orientation="horizontal"
                      onPointerDown={(e) => startRowResize(e, col.id, rowIdx - 1)}
                      className="h-[6px] -mt-[3px] -mb-[3px] z-20 cursor-row-resize relative group flex items-center shrink-0"
                      title="Kéo lên / xuống để chỉnh chiều cao"
                    >
                      <div className="h-[1px] w-full bg-[#dfd7c9] group-hover:h-[3px] group-hover:bg-navy/50 transition-all" />
                    </div>
                  )}

                  <div
                    data-dock-cell="true"
                    data-col-id={col.id}
                    data-row-id={row.id}
                    data-active-pane={activeId}
                    data-pane-label={PANE_LABELS[activeId]}
                    style={{ height: `${row.height}%` }}
                    className="relative w-full min-h-[160px] flex flex-col overflow-hidden group/hdr"
                  >
                    {renderPane(activeId, headerCtx)}
                  </div>
                </React.Fragment>
              );
            })}
          </div>
        </React.Fragment>
      ))}

      {/* EMPTY STATE WHEN ALL PANES HIDDEN */}
      {allHiddenAndNoneFloating && (
        <div className="flex-1 flex flex-col items-center justify-center gap-3 p-8 text-center bg-canvas">
          <p className="text-[15px] font-medium text-ink">Các khung đang ẩn</p>
          <div className="flex flex-wrap items-center gap-2">
            {(['chat', 'timeline', 'map'] as PaneId[]).map((id) => (
              <button
                key={id}
                type="button"
                onClick={() => handleRestorePane(id)}
                className="h-9 px-3.5 rounded-[8px] border border-[#dfd7c9] bg-pureWhite hover:bg-surface text-[13px] font-medium text-ink inline-flex items-center gap-1.5"
              >
                <Eye className="w-3.5 h-3.5 text-navy" />
                <span>Hiện {PANE_LABELS[id]}</span>
              </button>
            ))}
            <button
              type="button"
              onClick={() => onChangeLayout(createDefaultWorkspaceLayout())}
              className="h-9 px-3.5 rounded-[8px] bg-navy text-pureWhite text-[13px] font-medium inline-flex items-center gap-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Khôi phục 3 cột</span>
            </button>
          </div>
        </div>
      )}

      {/* WINDOWS-11 STYLE SNAP ASSIST BAR AT TOP (ONLY WHILE DRAGGING) */}
      {draggingPane && (
        <div
          data-snap-zone="true"
          className="fixed top-[66px] left-1/2 -translate-x-1/2 z-50 bg-pureWhite border border-[#dfd7c9] rounded-[12px] shadow-xl px-3 py-2 flex items-center gap-3 pointer-events-auto"
        >
          {/* 50 / 50 Split */}
          <div className="w-16 h-10 p-1 rounded-[7px] bg-canvas border border-ash grid grid-cols-2 gap-1" title="Chia đôi màn hình">
            <div
              data-snap-slot="split-left"
              className={`rounded-[4px] transition-colors ${
                dropTarget?.mode === 'split-left' ? 'bg-navy' : 'bg-surface hover:bg-navy/30'
              }`}
            />
            <div
              data-snap-slot="split-right"
              className={`rounded-[4px] transition-colors ${
                dropTarget?.mode === 'split-right' ? 'bg-navy' : 'bg-surface hover:bg-navy/30'
              }`}
            />
          </div>

          {/* 33 / 33 / 33 Split */}
          <div className="w-20 h-10 p-1 rounded-[7px] bg-canvas border border-ash grid grid-cols-3 gap-1" title="Chia 3 cột">
            <div
              data-snap-slot="tri-left"
              className={`rounded-[4px] transition-colors ${
                dropTarget?.mode === 'tri-left' ? 'bg-navy' : 'bg-surface hover:bg-navy/30'
              }`}
            />
            <div
              data-snap-slot="tri-mid"
              className={`rounded-[4px] transition-colors ${
                dropTarget?.mode === 'tri-mid' ? 'bg-navy' : 'bg-surface hover:bg-navy/30'
              }`}
            />
            <div
              data-snap-slot="tri-right"
              className={`rounded-[4px] transition-colors ${
                dropTarget?.mode === 'tri-right' ? 'bg-navy' : 'bg-surface hover:bg-navy/30'
              }`}
            />
          </div>

          {/* Top / Bottom Stack */}
          <div className="w-14 h-10 p-1 rounded-[7px] bg-canvas border border-ash grid grid-rows-2 gap-1" title="Xếp trên / dưới">
            <div
              data-snap-slot="dock-top"
              className={`rounded-[4px] transition-colors ${
                dropTarget?.mode === 'dock-top' ? 'bg-navy' : 'bg-surface hover:bg-navy/30'
              }`}
            />
            <div
              data-snap-slot="dock-bottom"
              className={`rounded-[4px] transition-colors ${
                dropTarget?.mode === 'dock-bottom' ? 'bg-navy' : 'bg-surface hover:bg-navy/30'
              }`}
            />
          </div>
        </div>
      )}

      {/* LIVE TRANSLUCENT WINDOWS SNAP PREVIEW GHOST OVER WORKSPACE */}
      {draggingPane && dropTarget?.previewRect && (
        <div
          style={{
            left: dropTarget.previewRect.left,
            top: dropTarget.previewRect.top,
            width: dropTarget.previewRect.width,
            height: dropTarget.previewRect.height,
          }}
          className={`absolute z-40 pointer-events-none rounded-[10px] transition-all duration-100 flex items-center justify-center ${
            dropTarget.mode === 'float'
              ? 'bg-navy/6 border-2 border-dashed border-navy/60'
              : 'bg-navy/12 border-2 border-navy shadow-inner'
          }`}
        >
          <span className="px-3 py-1 rounded-[7px] bg-navy text-pureWhite text-[12px] font-medium shadow">
            {dropTarget.mode === 'merge'
              ? `Gộp tab với ${dropTarget.targetPaneLabel || ''}`
              : dropTarget.mode === 'left' || dropTarget.mode === 'split-left' || dropTarget.mode === 'tri-left'
              ? 'Gắn bên trái'
              : dropTarget.mode === 'right' || dropTarget.mode === 'split-right' || dropTarget.mode === 'tri-right'
              ? 'Gắn bên phải'
              : dropTarget.mode === 'tri-mid'
              ? 'Đặt cột giữa'
              : dropTarget.mode === 'top' || dropTarget.mode === 'dock-top'
              ? 'Xếp nửa trên'
              : dropTarget.mode === 'bottom' || dropTarget.mode === 'dock-bottom'
              ? 'Xếp nửa dưới'
              : 'Thả nổi tại đây'}
          </span>
        </div>
      )}

      {/* FREEFORM FLOATING OVERLAP PANES */}
      {floatingIds.map((paneId) => {
        const rect = layout.floating[paneId]!;
        const headerCtx: PaneHeaderContext = {
          paneId,
          tabGroup: [{ id: paneId, label: PANE_LABELS[paneId] }],
          activeTabId: paneId,
          onSelectTab: () => {},
          onStartDrag: startFloatingMove,
          isFloating: true,
          onToggleFloat: () => handleToggleFloat(paneId),
          onHide: () => handleHide(paneId),
        };

        return (
          <div
            key={`float-${paneId}`}
            style={{
              left: rect.x,
              top: rect.y,
              width: rect.w,
              height: rect.h,
              zIndex: rect.z,
            }}
            onPointerDown={() => {
              onChangeLayout((prev) => {
                const cur = prev.floating[paneId];
                if (!cur || cur.z === prev.topZ) return prev;
                const nextZ = prev.topZ + 1;
                return {
                  ...prev,
                  floating: { ...prev.floating, [paneId]: { ...cur, z: nextZ } },
                  topZ: nextZ,
                };
              });
            }}
            className={`absolute bg-pureWhite rounded-[10px] border border-[#182230]/20 shadow-2xl flex flex-col overflow-hidden group/hdr ${
              draggingPane ? 'select-none' : 'select-text'
            }`}
          >
            {renderPane(paneId, headerCtx)}

            <div
              onPointerDown={(e) => startFloatingResize(e, paneId, 'left')}
              className="absolute top-12 bottom-3 left-0 w-1.5 cursor-ew-resize"
            />
            <div
              onPointerDown={(e) => startFloatingResize(e, paneId, 'right')}
              className="absolute top-12 bottom-3 right-0 w-1.5 cursor-ew-resize"
            />
            <div
              onPointerDown={(e) => startFloatingResize(e, paneId, 'bottom')}
              className="absolute bottom-0 left-3 right-3 h-1.5 cursor-ns-resize"
            />
            <div
              onPointerDown={(e) => startFloatingResize(e, paneId, 'corner')}
              className="absolute bottom-0 right-0 w-4 h-4 cursor-nwse-resize"
            />
          </div>
        );
      })}

      {/* QUIET RESTORE PILL ONLY WHEN PANES ARE HIDDEN */}
      {layout.hiddenIds.length > 0 && !allHiddenAndNoneFloating && (
        <div className="absolute bottom-3 left-1/2 -translate-x-1/2 z-40 bg-pureWhite border border-[#dfd7c9] rounded-full px-3.5 py-1.5 shadow-md flex items-center gap-2.5 text-[12px]">
          <span className="text-muted">Đang ẩn:</span>
          {layout.hiddenIds.map((id) => (
            <button
              key={id}
              type="button"
              onClick={() => handleRestorePane(id)}
              className="text-navy font-medium hover:underline inline-flex items-center gap-1"
            >
              <Eye className="w-3 h-3" />
              <span>{PANE_LABELS[id]}</span>
            </button>
          ))}
          <button
            type="button"
            onClick={() => onChangeLayout(createDefaultWorkspaceLayout())}
            className="pl-2 border-l border-ash text-ink font-medium hover:text-navy"
          >
            Khôi phục 3 cột
          </button>
        </div>
      )}

      {/* DRAG CURSOR INDICATOR */}
      {draggingPane && dragPointer && (
        <div
          style={{ left: dragPointer.x + 14, top: dragPointer.y + 14 }}
          className="fixed z-50 pointer-events-none px-2.5 py-1 rounded-[6px] bg-ink text-canvas text-[12px] font-medium shadow-lg"
        >
          {PANE_LABELS[draggingPane]}
        </div>
      )}
    </div>
  );
};
