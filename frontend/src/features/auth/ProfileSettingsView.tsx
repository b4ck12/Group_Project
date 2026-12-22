import React, { useState, useEffect, useRef } from 'react';
import { Check, RotateCcw, Camera } from 'lucide-react';
import { AppSettings, UserProfile } from '../../types';
import { DEFAULT_APP_SETTINGS, DEFAULT_USER_PROFILE } from '../../data/mockData';
import { CustomSelect } from '../../components/CustomSelect';
import { LanguageToggle } from '../../i18n/index.tsx';
import { useTranslation } from '../../i18n/context.ts';
import { ApiError, tripApi } from '../../lib/apiClient';

const AVATAR_PRESETS = ['🧭', '🎒', '🏖️', '🍜', '📸', '🌿', '✈️', '🦊'];

interface ProfileSettingsViewProps {
  initialSection?: 'profile' | 'settings';
  profile: UserProfile;
  settings: AppSettings;
  tripsCount: number;
  memoriesCount: number;
  onSaveProfile: (next: UserProfile) => void;
  onSaveSettings: (next: AppSettings) => void;
  onBackToRoom: () => void;
}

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
  tripsCount,
  memoriesCount,
  onSaveProfile,
  onSaveSettings,
  onBackToRoom,
}) => {
  const { t, locale } = useTranslation();
  const [activeSection, setActiveSection] = useState<'profile' | 'settings'>(initialSection);
  const [draftProfile, setDraftProfile] = useState<UserProfile>(profile);
  const [draftSettings, setDraftSettings] = useState<AppSettings>(settings);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const avatarInputRef = useRef<HTMLInputElement>(null);

  const handleAvatarUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!['image/jpeg', 'image/png', 'image/webp', 'image/gif'].includes(file.type)) {
      setSavedNotice(
        locale === 'en'
          ? 'Please select a JPG, PNG, WebP, or GIF image.'
          : 'Vui lòng chọn ảnh định dạng JPG, PNG, WebP hoặc GIF.'
      );
      setTimeout(() => setSavedNotice(null), 3000);
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setSavedNotice(
        locale === 'en'
          ? 'Avatar image must be smaller than 10MB.'
          : 'Ảnh đại diện cần nhỏ hơn 10MB.'
      );
      setTimeout(() => setSavedNotice(null), 3000);
      return;
    }
    try {
      const uploaded = await tripApi.uploadImage(file);
      if (uploaded?.url) {
        const next = { ...draftProfile, avatar: uploaded.url };
        setDraftProfile(next);
        onSaveProfile(next);
        setSavedNotice(locale === 'en' ? 'Avatar uploaded & saved.' : 'Đã tải lên và lưu ảnh đại diện.');
        setTimeout(() => setSavedNotice(null), 2400);
        return;
      }
    } catch (err) {
      if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
        setSavedNotice(err.message);
        setTimeout(() => setSavedNotice(null), 3000);
        return;
      }
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        const next = { ...draftProfile, avatar: reader.result };
        setDraftProfile(next);
        onSaveProfile(next);
        setSavedNotice(locale === 'en' ? 'Avatar updated.' : 'Đã cập nhật ảnh đại diện.');
        setTimeout(() => setSavedNotice(null), 2400);
      }
    };
    reader.readAsDataURL(file);
  };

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
            {t('nav.settings')}
          </h2>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex flex-wrap items-center gap-1.5" role="tablist">
            {[
              { id: 'profile', label: t('nav.profile') },
              { id: 'settings', label: t('nav.settings') },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={activeSection === tab.id}
                onClick={() => setActiveSection(tab.id as 'profile' | 'settings')}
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
            {t('checklist.backToRoom')}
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
              <div className="relative shrink-0">
                <div className="w-16 h-16 rounded-full bg-navy text-canvas text-lg font-semibold flex items-center justify-center overflow-hidden border-2 border-[#dfd7c9]">
                  {draftProfile.avatar ? (
                    draftProfile.avatar.startsWith('data:') || draftProfile.avatar.startsWith('http') || draftProfile.avatar.startsWith('assets/') || draftProfile.avatar.startsWith('/') ? (
                      <img src={draftProfile.avatar} alt={draftProfile.fullName} referrerPolicy="no-referrer" className="w-full h-full object-cover" />
                    ) : (
                      <span className="text-[28px] leading-none">{draftProfile.avatar}</span>
                    )
                  ) : (
                    draftProfile.shortName.slice(0, 2).toUpperCase()
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => avatarInputRef.current?.click()}
                  title="Tải ảnh đại diện"
                  className="absolute -bottom-1 -right-1 w-7 h-7 rounded-full bg-pureWhite border border-[#dfd7c9] text-ink hover:bg-surface flex items-center justify-center shadow-sm"
                >
                  <Camera className="w-3.5 h-3.5" />
                </button>
                <input
                  ref={avatarInputRef}
                  type="file"
                  accept="image/*"
                  onChange={handleAvatarUpload}
                  className="hidden"
                />
              </div>
              <div className="min-w-0">
                <h3 className="text-[18px] font-medium text-ink truncate">{draftProfile.fullName}</h3>
                <p className="text-[14px] text-muted truncate">{draftProfile.email}</p>
              </div>
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[12px] font-medium text-muted">Chọn nhanh biểu tượng</span>
                {draftProfile.avatar && (
                  <button
                    type="button"
                    onClick={() => {
                      const next = { ...draftProfile, avatar: undefined };
                      setDraftProfile(next);
                      onSaveProfile(next);
                    }}
                    className="text-[11.5px] text-navy hover:underline"
                  >
                    Dùng chữ cái
                  </button>
                )}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {AVATAR_PRESETS.map((emoji) => (
                  <button
                    key={emoji}
                    type="button"
                    onClick={() => {
                      const next = { ...draftProfile, avatar: emoji };
                      setDraftProfile(next);
                      onSaveProfile(next);
                    }}
                    className={`w-9 h-9 rounded-full border text-[18px] flex items-center justify-center transition-colors ${
                      draftProfile.avatar === emoji
                        ? 'bg-navy/10 border-navy'
                        : 'bg-pureWhite border-[#dfd7c9] hover:bg-surface'
                    }`}
                  >
                    {emoji}
                  </button>
                ))}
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

              <div className="flex flex-wrap items-center justify-between gap-3 py-2 border-b border-ash">
                <div>
                  <span className="text-[14px] font-medium text-ink block">{t('settings.languageTitle')}</span>
                  <span className="text-[12px] text-muted">{t('settings.languageDesc')}</span>
                </div>
                <LanguageToggle />
              </div>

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
    </div>
  );
};
