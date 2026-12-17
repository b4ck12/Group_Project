import { useRef, useState, type ChangeEvent, type FormEvent } from 'react';
import { Button, Card } from '../../../components/ui/index.ts';

const AVATAR_PRESETS = ['🧭', '🎒', '🏖️', '🍜', '📸', '🌿', '✈️', '🦊'];

export interface ProfileState {
  fullName: string;
  email: string;
  avatar?: string;
  homeCity: string;
  dietaryTags: string[];
  showAllPlanDetails: boolean;
  showAgentTrace: boolean;
}

export interface ProfilePageProps {
  profile: ProfileState;
  onSave: (next: ProfileState) => void;
}

/**
 * ProfilePage (TASK-113).
 * Includes Avatar editor (upload or emoji preset), showAllPlanDetails toggle, and zero VIP/payment tabs.
 */
export function ProfilePage({ profile, onSave }: ProfilePageProps) {
  const [draft, setDraft] = useState<ProfileState>(profile);
  const [saved, setSaved] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const handleUpload = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        const next = { ...draft, avatar: reader.result };
        setDraft(next);
        onSave(next);
      }
    };
    reader.readAsDataURL(file);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await fetch('/api/v1/users/me', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          full_name: draft.fullName,
          avatar_url: draft.avatar ?? null,
        }),
      });
    } catch {
      // Standalone mode
    }
    onSave(draft);
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  return (
    <div className="max-w-[960px] w-full mx-auto px-4 sm:px-6 py-8 space-y-6">
      <h2 className="text-[26px] font-semibold text-[#182230]">Hồ sơ &amp; Cài đặt cá nhân</h2>

      {saved && (
        <div className="px-4 py-2.5 rounded-[8px] bg-[#264e41]/10 border border-[#264e41]/30 text-[#264e41] text-[13px] font-medium">
          Đã lưu thay đổi hồ sơ &amp; cài đặt.
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <Card tone="pure" className="lg:col-span-4 p-5 space-y-4">
          <div className="flex items-center gap-3.5">
            <div className="w-16 h-16 rounded-full bg-[#12305c] text-[#ffffff] font-semibold text-[20px] flex items-center justify-center overflow-hidden border-2 border-[#dfd7c9] shrink-0">
              {draft.avatar ? (
                draft.avatar.startsWith('data:') || draft.avatar.startsWith('http') ? (
                  <img src={draft.avatar} alt={draft.fullName} className="w-full h-full object-cover" />
                ) : (
                  <span className="text-[28px]">{draft.avatar}</span>
                )
              ) : (
                draft.fullName.slice(0, 2).toUpperCase()
              )}
            </div>
            <div className="min-w-0">
              <h3 className="text-[16px] font-semibold text-[#182230] truncate">{draft.fullName}</h3>
              <p className="text-[13px] text-[#52606d] truncate">{draft.email}</p>
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between text-[12px]">
              <span className="text-[#52606d]">Chỉnh sửa Avatar</span>
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                className="font-medium text-[#12305c] hover:underline"
              >
                Tải ảnh lên
              </button>
              <input ref={fileRef} type="file" accept="image/*" onChange={handleUpload} className="hidden" />
            </div>
            <div className="flex flex-wrap gap-1.5">
              {AVATAR_PRESETS.map((em) => (
                <button
                  key={em}
                  type="button"
                  onClick={() => setDraft((d) => ({ ...d, avatar: em }))}
                  className={`w-9 h-9 rounded-full border text-[18px] flex items-center justify-center ${
                    draft.avatar === em ? 'border-[#12305c] bg-[#12305c]/10' : 'border-[#dfd7c9] hover:bg-[#f4efe6]'
                  }`}
                >
                  {em}
                </button>
              ))}
            </div>
          </div>
        </Card>

        <Card tone="pure" className="lg:col-span-8 p-5">
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Họ và tên</label>
                <input
                  type="text"
                  value={draft.fullName}
                  onChange={(e) => setDraft((d) => ({ ...d, fullName: e.target.value }))}
                  className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
                />
              </div>
              <div>
                <label className="text-[12px] font-medium text-[#3e4c59] block mb-1">Thành phố xuất phát</label>
                <input
                  type="text"
                  value={draft.homeCity}
                  onChange={(e) => setDraft((d) => ({ ...d, homeCity: e.target.value }))}
                  className="w-full h-10 px-3 rounded-[8px] bg-[#faf7f2] border border-[#dfd7c9] text-[13px]"
                />
              </div>
            </div>

            <div className="pt-2 border-t border-[#e6dfd3] space-y-2.5">
              <label className="flex items-center justify-between gap-3 cursor-pointer text-[13.5px] text-[#182230]">
                <span>Luôn mở hết chi tiết phương án (Macro Plan &amp; PlanStop)</span>
                <input
                  type="checkbox"
                  checked={draft.showAllPlanDetails}
                  onChange={(e) => setDraft((d) => ({ ...d, showAllPlanDetails: e.target.checked }))}
                  className="w-4 h-4 accent-[#12305c]"
                />
              </label>
              <label className="flex items-center justify-between gap-3 cursor-pointer text-[13.5px] text-[#182230]">
                <span>Hiển thị chi tiết xử lý của @TripMate trong Chat</span>
                <input
                  type="checkbox"
                  checked={draft.showAgentTrace}
                  onChange={(e) => setDraft((d) => ({ ...d, showAgentTrace: e.target.checked }))}
                  className="w-4 h-4 accent-[#12305c]"
                />
              </label>
            </div>

            <div className="flex justify-end">
              <Button type="submit">Lưu thay đổi</Button>
            </div>
          </form>
        </Card>
      </div>
    </div>
  );
}
