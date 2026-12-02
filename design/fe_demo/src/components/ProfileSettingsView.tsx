import React, { useState, useEffect } from 'react';
import { Check, RotateCcw } from 'lucide-react';
import { AppSettings, UserProfile } from '../types';
import { DEFAULT_APP_SETTINGS, DEFAULT_USER_PROFILE } from '../data/mockData';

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
  const [activeSection, setActiveSection] = useState<'profile' | 'settings'>(initialSection);
  const [draftProfile, setDraftProfile] = useState<UserProfile>(profile);
  const [draftSettings, setDraftSettings] = useState<AppSettings>(settings);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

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
            Hồ sơ &amp; Cài đặt
          </h2>
          <p className="text-[15px] text-muted mt-1">
            Đồng bộ thông tin cho @TripMate gợi ý chính xác hơn.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <div className="flex items-center gap-1.5" role="tablist">
            <button
              type="button"
              onClick={() => setActiveSection('profile')}
              className={`h-9 px-4 rounded-[8px] text-[14px] font-medium border transition-colors ${
                activeSection === 'profile'
                  ? 'bg-ink text-canvas border-ink'
                  : 'bg-transparent border-[#182230]/15 text-muted hover:text-ink'
              }`}
            >
              Hồ sơ
            </button>
            <button
              type="button"
              onClick={() => setActiveSection('settings')}
              className={`h-9 px-4 rounded-[8px] text-[14px] font-medium border transition-colors ${
                activeSection === 'settings'
                  ? 'bg-ink text-canvas border-ink'
                  : 'bg-transparent border-[#182230]/15 text-muted hover:text-ink'
              }`}
            >
              Cài đặt
            </button>
          </div>
          <button
            type="button"
            onClick={onBackToRoom}
            className="h-9 px-4 rounded-[8px] border border-[#182230]/15 text-[14px] font-medium text-ink hover:bg-surface"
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

      {activeSection === 'profile' ? (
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

          {/* Clean Form */}
          <form
            onSubmit={handleSaveProfileSubmit}
            className="lg:col-span-8 bg-pureWhite p-6 rounded-[12px] border border-[#dfd7c9] space-y-4"
          >
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Họ và tên</label>
                <input
                  type="text"
                  value={draftProfile.fullName}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, fullName: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Tên hiển thị</label>
                <input
                  type="text"
                  value={draftProfile.shortName}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, shortName: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Email</label>
                <input
                  type="email"
                  value={draftProfile.email}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, email: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Điện thoại</label>
                <input
                  type="text"
                  value={draftProfile.emergencyContact}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, emergencyContact: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Xuất phát mặc định</label>
                <select
                  value={draftProfile.homeCity}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, homeCity: e.target.value }))}
                  className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink"
                >
                  <option value="Hà Nội">Hà Nội</option>
                  <option value="TP. Hồ Chí Minh">TP. Hồ Chí Minh</option>
                  <option value="Đà Nẵng">Đà Nẵng</option>
                  <option value="Cần Thơ">Cần Thơ</option>
                </select>
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Phương tiện ưu tiên</label>
                <select
                  value={draftProfile.transportPreference}
                  onChange={(e) =>
                    setDraftProfile((p) => ({
                      ...p,
                      transportPreference: e.target.value as UserProfile['transportPreference'],
                    }))
                  }
                  className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink"
                >
                  <option value="Đi bộ & Xe nhóm">Đi bộ &amp; Xe nhóm</option>
                  <option value="Xe máy thuê">Xe máy thuê</option>
                  <option value="Phương tiện công cộng">Phương tiện công cộng</option>
                </select>
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Nhịp độ lịch trình</label>
                <select
                  value={draftProfile.pacePreference}
                  onChange={(e) =>
                    setDraftProfile((p) => ({
                      ...p,
                      pacePreference: e.target.value as UserProfile['pacePreference'],
                    }))
                  }
                  className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink"
                >
                  <option value="Nhẹ nhàng (đi bộ gần)">Nhẹ nhàng (đi bộ gần)</option>
                  <option value="Vừa phải">Vừa phải</option>
                  <option value="Khám phá nhiều điểm">Khám phá nhiều điểm</option>
                </select>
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

            <div className="pt-4 border-t border-ash flex items-center justify-between gap-2">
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
      ) : (
        <form
          onSubmit={handleSaveSettingsSubmit}
          className="bg-pureWhite p-6 rounded-[12px] border border-[#dfd7c9] space-y-5"
        >
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className="space-y-4">
              <h3 className="text-[16px] font-medium text-ink pb-2 border-b border-ash">Trợ lý &amp; Thông báo</h3>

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
              <h3 className="text-[16px] font-medium text-ink pb-2 border-b border-ash">Quyền riêng tư &amp; Đơn vị</h3>

              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Link mời mặc định</label>
                <select
                  value={draftSettings.defaultInvitePolicy}
                  onChange={(e) =>
                    setDraftSettings((s) => ({
                      ...s,
                      defaultInvitePolicy: e.target.value as AppSettings['defaultInvitePolicy'],
                    }))
                  }
                  className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink"
                >
                  <option value="APPROVAL_REQUIRED">Phải được Trưởng nhóm duyệt</option>
                  <option value="VIEWER_ONLY">Mặc định Chỉ xem</option>
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-[13px] font-medium text-ink block mb-1.5">Tiền tệ</label>
                  <select
                    value={draftSettings.currencyLabel}
                    onChange={(e) =>
                      setDraftSettings((s) => ({
                        ...s,
                        currencyLabel: e.target.value as AppSettings['currencyLabel'],
                      }))
                    }
                    className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink"
                  >
                    <option value="VND (đ)">VND (đ)</option>
                    <option value="USD ($)">USD ($)</option>
                  </select>
                </div>

                <div>
                  <label className="text-[13px] font-medium text-ink block mb-1.5">Xuất lịch</label>
                  <select
                    value={draftSettings.defaultExportFormat}
                    onChange={(e) =>
                      setDraftSettings((s) => ({
                        ...s,
                        defaultExportFormat: e.target.value as AppSettings['defaultExportFormat'],
                      }))
                    }
                    className="w-full h-11 px-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[14px] text-ink"
                  >
                    <option value="Tệp lịch (.ics)">Tệp lịch (.ics)</option>
                    <option value="Tài liệu PDF">Tài liệu PDF</option>
                  </select>
                </div>
              </div>
            </div>
          </div>

          <div className="pt-4 border-t border-ash flex items-center justify-between gap-2">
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
