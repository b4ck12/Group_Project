import React, { useState, useEffect } from 'react';
import { Check, CreditCard, Plus, RotateCcw } from 'lucide-react';
import { AppSettings, PaymentGatewayId, UserProfile, WalletState } from '../types';
import { DEFAULT_APP_SETTINGS, DEFAULT_USER_PROFILE } from '../data/mockData';
import { CustomSelect } from './CustomSelect';

interface ProfileSettingsViewProps {
  initialSection?: 'profile' | 'settings' | 'payment' | 'history';
  profile: UserProfile;
  settings: AppSettings;
  wallet: WalletState;
  tripsCount: number;
  memoriesCount: number;
  onSaveProfile: (next: UserProfile) => void;
  onSaveSettings: (next: AppSettings) => void;
  onSelectPaymentMethod: (gw: PaymentGatewayId) => void;
  onOpenBilling: () => void;
  onBackToRoom: () => void;
}

const PAYMENT_METHOD_LIST: { id: PaymentGatewayId; label: string; detail: string }[] = [
  { id: 'card', label: 'Thẻ Visa •••• 4242', detail: 'Hết hạn 08/29 · Nguyễn Minh An' },
  { id: 'vietqr', label: 'Chuyển khoản ngân hàng (VietQR)', detail: 'MB Bank · Miễn phí giao dịch 24/7' },
  { id: 'momo', label: 'Ví điện tử MoMo', detail: 'Tài khoản liên kết 0912 ••• 678' },
  { id: 'vnpay', label: 'VNPay QR', detail: 'Thanh toán qua hơn 40 ngân hàng nội địa' },
];

const METHOD_SHORT: Record<PaymentGatewayId, string> = {
  card: 'Visa •••• 4242',
  vietqr: 'Chuyển khoản VietQR',
  momo: 'Ví MoMo',
  vnpay: 'VNPay QR',
};

const DIETARY_PRESETS = [
  'Không giới hạn',
  'Ăn chay trường',
  'Không ăn cay',
  'Kiêng hải sản',
  'Ít dầu mỡ',
];

export const ProfileSettingsView: React.FC<ProfileSettingsViewProps> = ({
  initialSection = 'profile',
  profile,
  settings,
  wallet,
  tripsCount,
  memoriesCount,
  onSaveProfile,
  onSaveSettings,
  onSelectPaymentMethod,
  onOpenBilling,
  onBackToRoom,
}) => {
  const [activeSection, setActiveSection] = useState<'profile' | 'settings' | 'payment' | 'history'>(initialSection);
  const [draftProfile, setDraftProfile] = useState<UserProfile>(profile);
  const [draftSettings, setDraftSettings] = useState<AppSettings>(settings);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [showAddCard, setShowAddCard] = useState(false);
  const [newCardNumber, setNewCardNumber] = useState('');
  const [newCardExp, setNewCardExp] = useState('');
  const [extraCards, setExtraCards] = useState<{ last4: string; exp: string }[]>([]);

  useEffect(() => {
    setActiveSection(initialSection);
  }, [initialSection]);

  useEffect(() => {
    setDraftProfile(profile);
  }, [profile]);

  useEffect(() => {
    setDraftSettings(settings);
  }, [settings]);

  const toggleDietaryTag = (tag: string) => {
    setDraftProfile((prev) => {
      const exists = prev.dietaryTags.includes(tag);
      const nextTags = exists
        ? prev.dietaryTags.filter((t) => t !== tag)
        : [...prev.dietaryTags, tag];
      return {
        ...prev,
        dietaryTags: nextTags.length > 0 ? nextTags : ['Không giới hạn'],
      };
    });
  };

  const handleSaveProfileSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSaveProfile(draftProfile);
    setSavedNotice('Đã lưu hồ sơ.');
    setTimeout(() => setSavedNotice(null), 2400);
  };

  const handleSaveSettingsSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSaveSettings(draftSettings);
    setSavedNotice('Đã lưu cài đặt.');
    setTimeout(() => setSavedNotice(null), 2400);
  };

  const handleResetDefaults = () => {
    if (activeSection === 'profile') {
      setDraftProfile(DEFAULT_USER_PROFILE);
      onSaveProfile(DEFAULT_USER_PROFILE);
      setSavedNotice('Đã khôi phục hồ sơ.');
    } else {
      setDraftSettings(DEFAULT_APP_SETTINGS);
      onSaveSettings(DEFAULT_APP_SETTINGS);
      setSavedNotice('Đã khôi phục cài đặt.');
    }
    setTimeout(() => setSavedNotice(null), 2400);
  };

  return (
    <div className="max-w-[1280px] w-full mx-auto px-5 sm:px-8 lg:px-20 py-10 space-y-7">
      {/* Editorial Header directly on Warm Linen */}
      <div className="flex flex-wrap items-end justify-between gap-4 pb-6 border-b border-[#dfd7c9]">
        <div>
          <h2 className="text-[28px] lg:text-[34px] font-semibold text-ink tracking-[-0.025em] leading-tight">
            Cài đặt cá nhân
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex flex-wrap items-center gap-1.5" role="tablist">
            {[
              { id: 'profile', label: 'Hồ sơ' },
              { id: 'settings', label: 'Tùy chỉnh' },
              { id: 'payment', label: 'Phương thức thanh toán' },
              { id: 'history', label: 'Lịch sử giao dịch' },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={activeSection === tab.id}
                onClick={() => setActiveSection(tab.id as 'profile' | 'settings' | 'payment' | 'history')}
                className={`h-9 px-3.5 rounded-[8px] text-[13.5px] font-medium border transition-colors ${
                  activeSection === tab.id
                    ? 'bg-ink text-canvas border-ink'
                    : 'bg-transparent border-[#182230]/15 text-muted hover:text-ink'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={onBackToRoom}
            className="h-9 px-4 rounded-[8px] border border-[#182230]/15 text-[13.5px] font-medium text-ink hover:bg-surface"
          >
            Quay lại
          </button>
        </div>
      </div>

      {savedNotice && (
        <div className="p-3 rounded-[8px] bg-moss/10 border border-moss/30 text-moss text-[14px] font-medium flex items-center gap-2">
          <Check className="w-4 h-4 shrink-0" />
          <span>{savedNotice}</span>
        </div>
      )}

      {activeSection === 'profile' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
          {/* Open Identity Column */}
          <aside className="lg:col-span-4 space-y-5">
            <div className="flex items-center gap-3.5">
              <div className="w-14 h-14 rounded-full bg-navy text-canvas text-lg font-semibold flex items-center justify-center shrink-0">
                {draftProfile.shortName.slice(0, 2).toUpperCase()}
              </div>
              <div className="min-w-0">
                <h3 className="text-[18px] font-medium text-ink truncate">{draftProfile.fullName}</h3>
                <p className="text-[14px] text-muted truncate">{draftProfile.email}</p>
              </div>
            </div>

            <dl className="grid grid-cols-2 gap-4 pt-4 border-t border-[#dfd7c9]">
              <div>
                <dt className="text-[13px] text-muted">Chuyến đi</dt>
                <dd className="text-[28px] font-semibold text-ink tracking-tight">{tripsCount}</dd>
              </div>
              <div>
                <dt className="text-[13px] text-muted">Kỷ niệm</dt>
                <dd className="text-[28px] font-semibold text-ink tracking-tight">{memoriesCount}</dd>
              </div>
            </dl>
          </aside>

          {/* Outer framed form card directly on canvas — zero inner nested cards */}
          <form
            onSubmit={handleSaveProfileSubmit}
            className="lg:col-span-8 bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-6 space-y-4"
          >
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Họ và tên</label>
                <input
                  type="text"
                  value={draftProfile.fullName}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, fullName: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Tên hiển thị</label>
                <input
                  type="text"
                  value={draftProfile.shortName}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, shortName: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Email</label>
                <input
                  type="email"
                  value={draftProfile.email}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, email: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Điện thoại</label>
                <input
                  type="text"
                  value={draftProfile.emergencyContact}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, emergencyContact: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Xuất phát mặc định</label>
                <CustomSelect
                  value={draftProfile.homeCity}
                  onChange={(val) => setDraftProfile((p) => ({ ...p, homeCity: val }))}
                  options={[
                    { value: 'Hà Nội', label: 'Hà Nội' },
                    { value: 'TP. Hồ Chí Minh', label: 'TP. Hồ Chí Minh' },
                    { value: 'Đà Nẵng', label: 'Đà Nẵng' },
                    { value: 'Cần Thơ', label: 'Cần Thơ' },
                  ]}
                  className="[&>button]:h-11"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Phương tiện ưu tiên</label>
                <CustomSelect
                  value={draftProfile.transportPreference}
                  onChange={(val) =>
                    setDraftProfile((p) => ({
                      ...p,
                      transportPreference: val as UserProfile['transportPreference'],
                    }))
                  }
                  options={[
                    { value: 'Đi bộ & Xe nhóm', label: 'Đi bộ & Xe nhóm' },
                    { value: 'Xe máy thuê', label: 'Xe máy thuê' },
                    { value: 'Phương tiện công cộng', label: 'Phương tiện công cộng' },
                  ]}
                  className="[&>button]:h-11"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Nhịp độ lịch trình</label>
                <CustomSelect
                  value={draftProfile.pacePreference}
                  onChange={(val) =>
                    setDraftProfile((p) => ({
                      ...p,
                      pacePreference: val as UserProfile['pacePreference'],
                    }))
                  }
                  options={[
                    { value: 'Nhẹ nhàng (đi bộ gần)', label: 'Nhẹ nhàng (đi bộ gần)' },
                    { value: 'Vừa phải', label: 'Vừa phải' },
                    { value: 'Khám phá nhiều điểm', label: 'Khám phá nhiều điểm' },
                  ]}
                  className="[&>button]:h-11"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Ngân sách mỗi chuyến</label>
                <input
                  type="text"
                  value={draftProfile.defaultBudget}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, defaultBudget: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
            </div>

            <div>
              <label className="text-[13px] font-medium text-ink block mb-2">Lưu ý ăn uống</label>
              <div className="flex flex-wrap gap-2">
                {DIETARY_PRESETS.map((tag) => {
                  const active = draftProfile.dietaryTags.includes(tag);
                  return (
                    <button
                      key={tag}
                      type="button"
                      onClick={() => toggleDietaryTag(tag)}
                      className={`h-9 px-3.5 rounded-[8px] text-[13px] font-medium border transition-colors ${
                        active
                          ? 'bg-navy text-canvas border-navy'
                          : 'bg-canvas border-[#dfd7c9] text-graphite hover:text-ink'
                      }`}
                    >
                      {tag}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="pt-4 flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={handleResetDefaults}
                className="h-10 px-4 rounded-[8px] border border-[#dfd7c9] text-[13px] font-medium text-muted hover:text-ink inline-flex items-center gap-1.5"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Mặc định</span>
              </button>
              <button
                type="submit"
                className="h-10 px-5 rounded-[8px] bg-navy text-canvas text-[14px] font-medium hover:bg-navy/90"
              >
                Lưu hồ sơ
              </button>
            </div>
          </form>
        </div>
      )}

      {activeSection === 'settings' && (
        <form
          onSubmit={handleSaveSettingsSubmit}
          className="bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-6 space-y-6"
        >
          <div className="grid grid-cols-1 md:grid-cols-2 gap-10">
            <div className="space-y-4">
              <h3 className="text-[16px] font-semibold text-ink">Trợ lý &amp; Thông báo</h3>

              <label className="flex items-start justify-between gap-3 cursor-pointer">
                <span className="text-[14px] text-ink">Hiện chú thích nhật ký tác vụ của @TripMate</span>
                <input
                  type="checkbox"
                  checked={draftSettings.showAgentTrace}
                  onChange={(e) => setDraftSettings((s) => ({ ...s, showAgentTrace: e.target.checked }))}
                  className="mt-1 h-4 w-4 accent-[#12305c]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 cursor-pointer">
                <span className="text-[14px] text-ink">
                  Luôn mở hết chi tiết phương án (Macro Plan &amp; PlanStop)
                </span>
                <input
                  type="checkbox"
                  checked={draftSettings.showAllPlanDetails}
                  onChange={(e) =>
                    setDraftSettings((s) => ({ ...s, showAllPlanDetails: e.target.checked }))
                  }
                  className="mt-1 h-4 w-4 accent-[#12305c]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 cursor-pointer">
                <span className="text-[14px] text-ink">Cảnh báo mưa &amp; gợi ý đổi điểm mái che</span>
                <input
                  type="checkbox"
                  checked={draftSettings.weatherRainAlert}
                  onChange={(e) => setDraftSettings((s) => ({ ...s, weatherRainAlert: e.target.checked }))}
                  className="mt-1 h-4 w-4 accent-[#12305c]"
                />
              </label>

              <label className="flex items-start justify-between gap-3 cursor-pointer">
                <span className="text-[14px] text-ink">Báo khi có người xin vào nhóm</span>
                <input
                  type="checkbox"
                  checked={draftSettings.joinRequestAlert}
                  onChange={(e) => setDraftSettings((s) => ({ ...s, joinRequestAlert: e.target.checked }))}
                  className="mt-1 h-4 w-4 accent-[#12305c]"
                />
              </label>
            </div>

            <div className="space-y-4">
              <h3 className="text-[16px] font-semibold text-ink">Quyền riêng tư &amp; Đơn vị</h3>

              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Link mời mặc định</label>
                <CustomSelect
                  value={draftSettings.defaultInvitePolicy}
                  onChange={(val) =>
                    setDraftSettings((s) => ({
                      ...s,
                      defaultInvitePolicy: val as AppSettings['defaultInvitePolicy'],
                    }))
                  }
                  options={[
                    { value: 'OPEN_FRIENDS', label: 'Phòng mở · Bạn bè tự vào' },
                    { value: 'APPROVAL_REQUIRED', label: 'Phòng kín · Cần duyệt khi vào' },
                  ]}
                  className="[&>button]:h-11"
                />
              </div>

              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Chế độ kết bạn</label>
                <CustomSelect
                  value={draftSettings.friendRequestPolicy}
                  onChange={(val) =>
                    setDraftSettings((s) => ({
                      ...s,
                      friendRequestPolicy: val as AppSettings['friendRequestPolicy'],
                    }))
                  }
                  options={[
                    { value: 'MANUAL_CONFIRM', label: 'Cần bạn xác nhận lời mời' },
                    { value: 'AUTO_IN_ROOM', label: 'Tự động kết bạn khi chung phòng' },
                    { value: 'NO_NEW_REQUESTS', label: 'Tạm tắt nhận lời mời kết bạn' },
                  ]}
                  className="[&>button]:h-11"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-[13px] font-medium text-ink block mb-1.5">Tiền tệ</label>
                  <CustomSelect
                    value={draftSettings.currencyLabel}
                    onChange={(val) =>
                      setDraftSettings((s) => ({
                        ...s,
                        currencyLabel: val as AppSettings['currencyLabel'],
                      }))
                    }
                    options={[
                      { value: 'VND (đ)', label: 'VND (đ)' },
                      { value: 'USD ($)', label: 'USD ($)' },
                    ]}
                    className="[&>button]:h-11"
                  />
                </div>

                <div>
                  <label className="text-[13px] font-medium text-ink block mb-1.5">Xuất lịch</label>
                  <CustomSelect
                    value={draftSettings.defaultExportFormat}
                    onChange={(val) =>
                      setDraftSettings((s) => ({
                        ...s,
                        defaultExportFormat: val as AppSettings['defaultExportFormat'],
                      }))
                    }
                    options={[
                      { value: 'Tệp lịch (.ics)', label: 'Tệp lịch (.ics)' },
                      { value: 'Tài liệu PDF', label: 'Tài liệu PDF' },
                    ]}
                    className="[&>button]:h-11"
                  />
                </div>
              </div>
            </div>
          </div>

          <div className="pt-4 flex items-center justify-between gap-2">
            <button
              type="button"
              onClick={handleResetDefaults}
              className="h-10 px-4 rounded-[8px] border border-[#dfd7c9] text-[13px] font-medium text-muted hover:text-ink inline-flex items-center gap-1.5"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Mặc định</span>
            </button>
            <button
              type="submit"
              className="h-10 px-5 rounded-[8px] bg-navy text-canvas text-[14px] font-medium hover:bg-navy/90"
            >
              Lưu cài đặt
            </button>
          </div>
        </form>
      )}

      {activeSection === 'payment' && (
        <div className="max-w-3xl bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-6 space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-[16px] font-semibold text-ink inline-flex items-center gap-2">
                <CreditCard className="w-4 h-4 text-navy" />
                <span>Phương thức thanh toán đã lưu</span>
              </h3>
              <p className="text-[12.5px] text-muted mt-0.5">
                Dùng cho gia hạn gói VIP, mua thêm Token và tự động nạp Pay-as-you-go.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowAddCard((v) => !v)}
              className="h-9 px-3.5 rounded-[8px] bg-surface hover:bg-ash/60 text-ink text-[13px] font-medium inline-flex items-center gap-1.5 transition-colors"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Thêm thẻ mới</span>
            </button>
          </div>

          {showAddCard && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                const digits = newCardNumber.replace(/\D/g, '');
                if (digits.length < 4) return;
                setExtraCards((prev) => [
                  ...prev,
                  { last4: digits.slice(-4), exp: newCardExp.trim() || '12/30' },
                ]);
                onSelectPaymentMethod('card');
                setNewCardNumber('');
                setNewCardExp('');
                setShowAddCard(false);
                setSavedNotice('Đã lưu thẻ thanh toán mới.');
                setTimeout(() => setSavedNotice(null), 2400);
              }}
              className="flex flex-wrap items-center gap-2.5 pb-4 border-b border-ash"
            >
              <input
                type="text"
                value={newCardNumber}
                onChange={(e) => setNewCardNumber(e.target.value)}
                placeholder="Số thẻ (VD: 5412 7512 3412 8899)"
                className="flex-1 min-w-[210px] h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] font-mono text-ink focus:outline-none focus:border-navy"
              />
              <input
                type="text"
                value={newCardExp}
                onChange={(e) => setNewCardExp(e.target.value)}
                placeholder="MM/YY"
                className="w-24 h-10 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13px] font-mono text-ink focus:outline-none focus:border-navy"
              />
              <button
                type="submit"
                className="h-10 px-4 rounded-[8px] bg-navy text-pureWhite text-[13px] font-medium"
              >
                Lưu thẻ
              </button>
            </form>
          )}

          <div role="radiogroup" aria-label="Phương thức thanh toán mặc định" className="space-y-1.5">
            {PAYMENT_METHOD_LIST.map((pm) => {
              const selected = wallet.preferredGateway === pm.id;
              return (
                <button
                  key={pm.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  onClick={() => {
                    onSelectPaymentMethod(pm.id);
                    setSavedNotice(`Đã chọn ${pm.label} làm phương thức mặc định.`);
                    setTimeout(() => setSavedNotice(null), 2200);
                  }}
                  className={`w-full text-left px-3.5 py-3 -mx-3.5 rounded-[10px] flex items-center justify-between gap-3 transition-colors ${
                    selected ? 'bg-navy/[0.06]' : 'hover:bg-canvas'
                  }`}
                >
                  <span className="flex items-start gap-3 min-w-0">
                    <span
                      className={`mt-0.5 w-4 h-4 rounded-full border-2 flex items-center justify-center shrink-0 ${
                        selected ? 'border-navy' : 'border-graphite/35'
                      }`}
                    >
                      {selected && <span className="w-2 h-2 rounded-full bg-navy" />}
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[14px] font-semibold text-ink">{pm.label}</span>
                      <span className="block text-[12.5px] text-muted mt-0.5">{pm.detail}</span>
                    </span>
                  </span>
                  {selected && (
                    <span className="px-2.5 py-0.5 rounded-full bg-navy/10 text-navy text-[11.5px] font-semibold shrink-0">
                      Mặc định
                    </span>
                  )}
                </button>
              );
            })}

            {extraCards.map((c, i) => (
              <div
                key={`${c.last4}-${i}`}
                className="px-3.5 py-3 -mx-3.5 rounded-[10px] hover:bg-canvas flex items-center justify-between gap-3"
              >
                <div className="pl-7">
                  <span className="block text-[14px] font-semibold text-ink">Thẻ •••• {c.last4}</span>
                  <span className="block text-[12.5px] text-muted">Hết hạn {c.exp}</span>
                </div>
                <span className="text-[12px] text-muted">Đã liên kết</span>
              </div>
            ))}
          </div>

          <div className="pt-2 flex items-center justify-end">
            <button
              type="button"
              onClick={onOpenBilling}
              className="h-9 px-4 rounded-[8px] bg-navy text-pureWhite text-[13px] font-medium"
            >
              Mở Gói VIP &amp; Nạp Token
            </button>
          </div>
        </div>
      )}

      {activeSection === 'history' && (
        <div className="max-w-4xl bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-ash">
            <div>
              <h3 className="text-[16px] font-semibold text-ink">Lịch sử giao dịch</h3>
              <p className="text-[12.5px] text-muted mt-0.5 tabular-nums">
                Số dư hiện tại: <strong className="text-ink">{wallet.tokenBalance.toLocaleString('vi-VN')} token</strong> · Đã dùng tháng này: {wallet.monthlyUsedTokens.toLocaleString('vi-VN')} token
              </p>
            </div>
            <button
              type="button"
              onClick={onOpenBilling}
              className="h-9 px-4 rounded-[8px] bg-navy text-pureWhite text-[13px] font-medium"
            >
              Mua thêm Token
            </button>
          </div>

          <div className="space-y-1">
            {wallet.transactions.map((tx) => (
              <div
                key={tx.id}
                className="px-3 py-3 -mx-3 rounded-[8px] hover:bg-canvas/75 transition-colors flex flex-wrap items-center justify-between gap-3"
              >
                <div className="min-w-0">
                  <span className="text-[14px] font-medium text-ink block truncate">{tx.title}</span>
                  <span className="text-[12.5px] text-muted">
                    {tx.createdAt} · {METHOD_SHORT[tx.gateway]}
                  </span>
                </div>
                <div className="text-right shrink-0">
                  <span className="text-[13.5px] font-semibold text-moss block tabular-nums">
                    +{tx.tokensAdded.toLocaleString('vi-VN')} token
                  </span>
                  <span className="text-[12.5px] text-muted tabular-nums">
                    {tx.amountVnd === 0 ? 'Miễn phí' : `${tx.amountVnd.toLocaleString('vi-VN')}đ`}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
