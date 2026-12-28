import React, { useState } from 'react';
import { Check, Plus, Trash2 } from 'lucide-react';
import { ChecklistItem } from '../../types';
import { useTranslation } from '../../i18n/context.ts';

interface ChecklistViewProps {
  onGoToRoom: () => void;
  tripTitle?: string;
  items?: ChecklistItem[];
  onChangeItems?: (items: ChecklistItem[]) => void;
}

export const ChecklistView: React.FC<ChecklistViewProps> = ({
  onGoToRoom,
  tripTitle = 'Chuyến đi của nhóm',
  items: externalItems,
  onChangeItems,
}) => {
  const { t, locale } = useTranslation();
  const isEn = locale === 'en';
  const [localItems, setLocalItems] = useState<ChecklistItem[]>([]);
  const items = externalItems ?? localItems;
  const setItems = (updater: ChecklistItem[] | ((prev: ChecklistItem[]) => ChecklistItem[])) => {
    const next = typeof updater === 'function' ? updater(items) : updater;
    if (onChangeItems) onChangeItems(next);
    else setLocalItems(next);
  };
  const [newTask, setNewTask] = useState('');

  const toggleItem = (id: number) => {
    setItems((prev) => prev.map((item) => (item.id === id ? { ...item, done: !item.done } : item)));
  };

  const deleteItem = (id: number) => {
    setItems((prev) => prev.filter((item) => item.id !== id));
  };

  const handleAddItem = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTask.trim()) return;
    setItems((prev) => [
      ...prev,
      {
        id: Date.now(),
        text: newTask.trim(),
        category: isEn ? 'General' : 'Chung',
        assignedTo: isEn ? 'Group' : 'Cả nhóm',
        done: false,
      },
    ]);
    setNewTask('');
  };

  const completedCount = items.filter((i) => i.done).length;
  const pct = items.length > 0 ? Math.round((completedCount / items.length) * 100) : 0;

  return (
    <div className="max-w-[1280px] w-full mx-auto px-5 sm:px-8 lg:px-20 py-10 space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 pb-6 border-b border-[#dfd7c9]">
        <div>
          <h2 className="text-[28px] lg:text-[34px] font-semibold text-ink tracking-[-0.025em] leading-tight">
            {t('checklist.title')} · {tripTitle}
          </h2>
          <p className="text-[15px] text-muted mt-1">
            {isEn ? 'Preparation Progress:' : 'Tiến Độ Chuẩn Bị:'}{' '}
            <strong className="text-moss font-medium">{completedCount}/{items.length} ({pct}%)</strong>
          </p>
        </div>
        <button
          type="button"
          onClick={onGoToRoom}
          className="h-10 px-4 rounded-[8px] border border-[#182230]/15 text-[14px] font-medium text-ink hover:bg-surface shrink-0"
        >
          {t('checklist.backToRoom')}
        </button>
      </div>

      <div className="w-full h-1.5 bg-ash rounded-full overflow-hidden">
        <div
          className="h-full bg-moss rounded-full transition-all duration-300"
          style={{ width: `${pct}%` }}
        />
      </div>

      <form onSubmit={handleAddItem} className="flex gap-2.5">
        <input
          type="text"
          value={newTask}
          onChange={(e) => setNewTask(e.target.value)}
          placeholder={t('checklist.addPlaceholder')}
          className="flex-1 h-11 px-3.5 text-[14px] rounded-[8px] border border-[#dfd7c9] bg-pureWhite text-ink placeholder:text-muted focus:outline-none focus:border-navy"
        />
        <button
          type="submit"
          className="h-11 px-5 rounded-[8px] bg-navy hover:bg-navy/90 text-canvas text-[14px] font-medium inline-flex items-center gap-1.5 transition-colors shrink-0"
        >
          <Plus className="w-4 h-4" />
          <span>{t('checklist.addButton')}</span>
        </button>
      </form>

      <div className="space-y-1">
        {items.length === 0 && (
          <div className="rounded-[10px] border border-dashed border-[#dfd7c9] bg-pureWhite/70 px-4 py-6 text-center text-[13.5px] text-muted">
            {isEn
              ? 'No checklist items yet. Add shared packing or booking tasks above.'
              : 'Chưa có mục chuẩn bị nào cho chuyến đi này. Thêm đồ dùng hoặc đầu việc chung ở ô phía trên nhé!'}
          </div>
        )}
        {items.map((item) => (
          <div
            key={item.id}
            onClick={() => toggleItem(item.id)}
            className={`px-4 py-3 rounded-[10px] transition-colors cursor-pointer flex items-center justify-between gap-3 ${
              item.done ? 'text-muted line-through hover:bg-pureWhite/60' : 'hover:bg-pureWhite text-ink'
            }`}
          >
            <div className="flex items-center gap-3 min-w-0">
              <div
                className={`w-5 h-5 rounded-[6px] border flex items-center justify-center transition-colors shrink-0 ${
                  item.done ? 'bg-moss border-moss text-pureWhite' : 'border-[#cfc7b8] bg-canvas'
                }`}
              >
                {item.done && <Check className="w-3.5 h-3.5" />}
              </div>
              <span className="text-[14px] font-medium truncate">{item.text}</span>
            </div>
            <div className="flex items-center gap-3 text-[13px] text-muted shrink-0">
              <span>{item.category}</span>
              <span className="font-medium text-navy">{item.assignedTo}</span>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  deleteItem(item.id);
                }}
                aria-label={isEn ? 'Delete item' : 'Xóa mục'}
                className="p-1 rounded hover:bg-terracotta/10 text-muted hover:text-terracotta transition-colors"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
