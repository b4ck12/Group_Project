import { useState, type FormEvent } from 'react';
import { Button, Modal } from '../../../components/ui/index.ts';
import type { EventScope } from '../../../types/event.ts';

export interface CreateRoomPayload {
  title: string;
  destination: string;
  scope: EventScope;
  startDate: string;
  endDate: string;
  budget: string;
  allowGuestPreview: boolean;
}

export interface CreateRoomModalProps {
  open: boolean;
  onClose: () => void;
  onCreate: (payload: CreateRoomPayload) => void;
}

/**
 * CreateRoomModal (TASK-212).
 * Supports Dual Scope (VACATION vs DAY_HANGOUT), dates, budget, and guest preview policy.
 */
export function CreateRoomModal({ open, onClose, onCreate }: CreateRoomModalProps) {
  const [title, setTitle] = useState('');
  const [destination, setDestination] = useState('Phố Cổ Hội An');
  const [scope, setScope] = useState<EventScope>('VACATION');
  const [startDate, setStartDate] = useState('2026-12-20');
  const [endDate, setEndDate] = useState('2026-12-22');
  const [budget, setBudget] = useState('4500000');
  const [allowGuestPreview, setAllowGuestPreview] = useState(true);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    onCreate({
      title: title.trim() || `${destination} · ${scope === 'DAY_HANGOUT' ? 'Trong ngày' : '3 ngày 2 đêm'}`,
      destination: destination.trim() || 'Phố Cổ Hội An',
      scope,
      startDate,
      endDate,
      budget,
      allowGuestPreview,
    });
    setTitle('');
    onClose();
  };

  return (
    <Modal open={open} title="Tạo phòng chuyến đi mới" onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-3.5">
        <div className="flex gap-2 p-1 rounded-[10px] bg-[#f4efe6] border border-[#dfd7c9]">
          {(['VACATION', 'DAY_HANGOUT'] as const).map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setScope(s)}
              className={`flex-1 py-2 rounded-[8px] text-[12.5px] font-medium transition-colors ${
                scope === s ? 'bg-[#12305c] text-[#ffffff]' : 'text-[#52606d] hover:text-[#182230]'
              }`}
            >
              {s === 'VACATION' ? 'Kỳ nghỉ nhiều ngày' : 'Dã ngoại trong ngày'}
            </button>
          ))}
        </div>

        <div>
          <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Tên chuyến đi</label>
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="VD: Hội An cuối tuần cùng nhóm"
            className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
          />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Điểm đến</label>
            <input
              type="text"
              value={destination}
              onChange={(e) => setDestination(e.target.value)}
              className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
            />
          </div>
          <div>
            <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Ngân sách / người (đ)</label>
            <input
              type="text"
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
              className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
            />
          </div>
          <div>
            <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Ngày đi</label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
            />
          </div>
          <div>
            <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Ngày về</label>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
            />
          </div>
        </div>

        <label className="flex items-center justify-between gap-2 text-[13px] text-[#182230] cursor-pointer">
          <span>Cho phép khách xem qua lịch trình trước khi duyệt</span>
          <input
            type="checkbox"
            checked={allowGuestPreview}
            onChange={(e) => setAllowGuestPreview(e.target.checked)}
            className="w-4 h-4 accent-[#12305c]"
          />
        </label>

        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            Hủy
          </Button>
          <Button type="submit">Tạo phòng &amp; Vào ngay</Button>
        </div>
      </form>
    </Modal>
  );
}
