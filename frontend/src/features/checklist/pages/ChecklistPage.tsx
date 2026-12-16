import { useState, type FormEvent } from 'react';
import { Button, Card, ProgressBar } from '../../../components/ui/index.ts';
import { useTranslation } from '../../../i18n/context.ts';

export interface ChecklistItem {
  id: string;
  label: string;
  category: string;
  is_checked: boolean;
}

export interface ChecklistPageProps {
  tripTitle: string;
  items: ChecklistItem[];
  onToggleItem: (id: string) => void;
  onAddItem: (label: string, category: string) => void;
  onDeleteItem: (id: string) => void;
}

/**
 * Packing Checklist UI Screen (TASK-317 / TASK-318).
 */
export function ChecklistPage({
  tripTitle,
  items,
  onToggleItem,
  onAddItem,
  onDeleteItem,
}: ChecklistPageProps) {
  const { t } = useTranslation();
  const [label, setLabel] = useState('');
  const [category, setCategory] = useState('Cá nhân');

  const doneCount = items.filter((item) => item.is_checked).length;

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!label.trim()) return;
    onAddItem(label.trim(), category);
    setLabel('');
  };

  return (
    <div className="max-w-[780px] w-full mx-auto px-4 sm:px-6 py-8 space-y-5">
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-[24px] font-semibold text-[#182230]">{t('checklist.title')}</h2>
          <span className="text-[13px] font-medium text-[#264e41] tabular-nums">
            {doneCount}/{items.length} hoàn thành
          </span>
        </div>
        <p className="text-[13px] text-[#52606d]">{tripTitle}</p>
        <ProgressBar value={doneCount} max={Math.max(items.length, 1)} label="Tiến độ hành lý" />
      </div>

      <Card tone="pure" className="p-4">
        <form onSubmit={handleSubmit} className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder={t('checklist.addPlaceholder')}
            className="flex-1 min-w-[200px] h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px] text-[#182230] focus:outline-none focus:border-[#12305c]"
          />
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            aria-label="Phân loại"
            className="h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px] text-[#182230]"
          >
            <option value="Cá nhân">Cá nhân</option>
            <option value="Giấy tờ">Giấy tờ</option>
            <option value="Thuốc & Y tế">Thuốc &amp; Y tế</option>
            <option value="Chung nhóm">Chung nhóm</option>
          </select>
          <Button type="submit">{t('checklist.addButton')}</Button>
        </form>
      </Card>

      <Card tone="pure" className="divide-y divide-[#e6dfd3]">
        {items.map((item) => (
          <div key={item.id} className="px-4 py-3 flex items-center justify-between gap-3">
            <label className="flex items-center gap-3 cursor-pointer min-w-0 flex-1">
              <input
                type="checkbox"
                checked={item.is_checked}
                onChange={() => onToggleItem(item.id)}
                className="w-4 h-4 accent-[#264e41]"
              />
              <span
                className={`text-[13.5px] truncate ${
                  item.is_checked ? 'line-through text-[#52606d]' : 'text-[#182230] font-medium'
                }`}
              >
                {item.label}
              </span>
              <span className="text-[11.5px] px-2 py-0.5 rounded-full bg-[#f4efe6] text-[#52606d] shrink-0">
                {item.category}
              </span>
            </label>
            <Button size="sm" variant="ghost" onClick={() => onDeleteItem(item.id)}>
              Xóa
            </Button>
          </div>
        ))}
      </Card>
    </div>
  );
}
