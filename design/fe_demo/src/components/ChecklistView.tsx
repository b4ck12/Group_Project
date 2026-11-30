import React, { useState } from 'react';
import { Check, Plus } from 'lucide-react';
import { ChecklistItem } from '../types';
import { INITIAL_CHECKLIST } from '../data/mockData';

interface ChecklistViewProps {
  onGoToRoom: () => void;
  tripTitle?: string;
}

export const ChecklistView: React.FC<ChecklistViewProps> = ({
  onGoToRoom,
  tripTitle = 'Phố Cổ Hội An · 3 ngày 2 đêm',
}) => {
  const [items, setItems] = useState<ChecklistItem[]>(INITIAL_CHECKLIST);
  const [newTask, setNewTask] = useState('');

  const toggleItem = (id: number) => {
    setItems((prev) => prev.map((item) => (item.id === id ? { ...item, done: !item.done } : item)));
  };

  const handleAddItem = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTask.trim()) return;
    setItems((prev) => [
      ...prev,
      {
        id: Date.now(),
        text: newTask.trim(),
        category: 'Việc mới',
        assignedTo: 'Cả nhóm',
        done: false,
      },
    ]);
    setNewTask('');
  };

  const completedCount = items.filter((i) => i.done).length;
  const pct = Math.round((completedCount / items.length) * 100);

  return (
    <div className="max-w-4xl w-full mx-auto px-4 py-8">
      <div className="bg-pureWhite p-6 sm:p-7 rounded-2xl border border-[#dfd7c9]">
        <div className="flex flex-wrap items-center justify-between gap-4 pb-5 border-b border-ash">
          <div>
            <p className="text-[13px] font-medium text-muted">Hành trang chuẩn bị cùng nhóm</p>
            <h2 className="font-medium text-2xl text-ink tracking-tight mt-0.5">{tripTitle}</h2>
            <p className="text-[13px] text-graphite mt-1">
              Tổng hợp sẵn đồ mang theo, xe đón nhóm và các lưu ý món ăn kiêng cữ trước giờ đi.
            </p>
          </div>
          <button
            type="button"
            onClick={onGoToRoom}
            className="h-10 px-4 rounded-xl bg-navy hover:bg-navy/90 text-pureWhite font-medium text-[13px] transition-colors shrink-0"
          >
            Quay lại phòng nhóm
          </button>
        </div>

        <div className="my-6 p-4 rounded-xl bg-canvas border border-ash">
          <div className="flex items-center justify-between text-[13px] mb-2">
            <span className="font-medium text-ink">Tiến Độ Chuẩn Bị</span>
            <span className="font-mono text-moss font-medium">
              {completedCount}/{items.length} hoàn thành ({pct}%)
            </span>
          </div>
          <div className="w-full h-2 bg-ash rounded-full overflow-hidden">
            <div
              className="h-full bg-moss rounded-full transition-all duration-300"
              style={{ width: `${pct}%` }}
            ></div>
          </div>
        </div>

        <form onSubmit={handleAddItem} className="flex gap-2 mb-5">
          <input
            type="text"
            value={newTask}
            onChange={(e) => setNewTask(e.target.value)}
            placeholder="Thêm vật dụng hoặc việc cần chuẩn bị cho nhóm..."
            className="flex-1 h-10 px-3.5 text-[13px] rounded-xl border border-[#dfd7c9] bg-canvas text-ink placeholder:text-muted focus:outline-none focus:border-navy"
          />
          <button
            type="submit"
            className="h-10 px-4 rounded-xl bg-navy hover:bg-navy/90 text-pureWhite text-[13px] font-medium inline-flex items-center gap-1.5 transition-colors shrink-0"
          >
            <Plus className="w-4 h-4" />
            <span>Thêm mục</span>
          </button>
        </form>

        <div className="space-y-2.5">
          {items.map((item) => (
            <div
              key={item.id}
              onClick={() => toggleItem(item.id)}
              className={`p-3.5 rounded-xl border transition-colors cursor-pointer flex items-center justify-between gap-3 ${
                item.done
                  ? 'bg-canvas/70 border-ash text-muted line-through'
                  : 'bg-pureWhite border-[#dfd7c9] hover:border-navy/40 text-ink'
              }`}
            >
              <div className="flex items-center gap-3 min-w-0">
                <div
                  className={`w-5 h-5 rounded-md border flex items-center justify-center transition-colors shrink-0 ${
                    item.done ? 'bg-moss border-moss text-pureWhite' : 'border-[#cfc7b8] bg-canvas'
                  }`}
                >
                  {item.done && <Check className="w-3.5 h-3.5" />}
                </div>
                <span className="text-[13px] font-medium truncate">{item.text}</span>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <span className="px-2.5 py-0.5 rounded-full text-[12px] bg-canvas border border-ash text-graphite">
                  {item.category}
                </span>
                <span className="px-2.5 py-0.5 rounded-full text-[12px] font-medium bg-surface text-navy">
                  {item.assignedTo}
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
