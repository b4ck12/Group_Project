import React, { useState, useEffect, useRef } from 'react';
import { Check, Heart, ImagePlus, KeyRound, MapPin, Plus, Quote, RotateCcw, Camera, Trash2, X } from 'lucide-react';
import { AppSettings, UserProfile } from '../../types';
import type { UserPostDto } from '../../types/index';
import { DEFAULT_APP_SETTINGS, DEFAULT_USER_PROFILE } from '../../data/mockData';
import { CustomSelect } from '../../components/CustomSelect';
import { LanguageToggle } from '../../i18n/index.tsx';
import { useTranslation } from '../../i18n/context.ts';
import { ApiError, tripApi } from '../../lib/apiClient';

interface ProfileSettingsViewProps {
  initialSection?: 'profile' | 'settings';
  currentUserId?: string;
  profile: UserProfile;
  settings: AppSettings;
  tripsCount: number;
  memoriesCount: number;
  onSaveProfile: (next: UserProfile) => void;
  onSaveSettings: (next: AppSettings) => void;
  onBackToRoom: () => void;
}

const INTEREST_PRESETS = [
  'Chụp ảnh',
  'Cà phê',
  'Leo núi',
  'Ẩm thực đường phố',
  'Biển đảo',
  'Cắm trại',
  'Bảo tàng',
  'Du lịch bụi',
];

const DIETARY_PRESETS = [
  'Không giới hạn',
  'Ăn chay trường',
  'Thuần chay',
  'Không ăn cay',
  'Kiêng hải sản',
  'Dị ứng đậu phộng / hạt',
  'Kiêng thịt bò',
  'Kiêng thịt heo',
  'Không sữa',
  'Không Gluten',
  'Ít dầu mỡ',
  'Ít đường / Eat clean',
  'Halal',
];

export const ProfileSettingsView: React.FC<ProfileSettingsViewProps> = ({
  initialSection = 'profile',
  currentUserId = '',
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
  const [profileSubTab, setProfileSubTab] = useState<'info' | 'photos' | 'posts'>('info');
  const [draftProfile, setDraftProfile] = useState<UserProfile>(profile);
  const [draftSettings, setDraftSettings] = useState<AppSettings>(settings);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const avatarInputRef = useRef<HTMLInputElement>(null);
  const coverInputRef = useRef<HTMLInputElement>(null);
  const albumInputRef = useRef<HTMLInputElement>(null);
  const postImgInputRef = useRef<HTMLInputElement>(null);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');
  const [pwStatus, setPwStatus] = useState<{ type: 'error' | 'success'; text: string } | null>(null);
  const [isChangingPw, setIsChangingPw] = useState(false);
  const [customDietaryInput, setCustomDietaryInput] = useState('');
  const [showCustomDietaryInput, setShowCustomDietaryInput] = useState(false);
  const [customInterestInput, setCustomInterestInput] = useState('');
  const [showCustomInterestInput, setShowCustomInterestInput] = useState(false);
  const [myPosts, setMyPosts] = useState<UserPostDto[]>([]);
  const [newPostContent, setNewPostContent] = useState('');
  const [newPostLocation, setNewPostLocation] = useState('');
  const [newPostImage, setNewPostImage] = useState<string | null>(null);
  const [isPostingStatus, setIsPostingStatus] = useState(false);

  useEffect(() => {
    if (!currentUserId) return;
    let cancelled = false;
    tripApi
      .getPublicUserProfile(currentUserId)
      .then((res) => {
        if (!cancelled) setMyPosts(res.posts || []);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [currentUserId]);

  const readImageDataUrl = (file: File, onReady: (dataUrl: string) => void) => {
    if (!['image/jpeg', 'image/png', 'image/webp', 'image/gif'].includes(file.type)) {
      setSavedNotice('Vui lòng chọn ảnh định dạng JPG, PNG, WebP hoặc GIF.');
      setTimeout(() => setSavedNotice(null), 3000);
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      setSavedNotice('Ảnh vượt quá 10MB.');
      setTimeout(() => setSavedNotice(null), 3000);
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') onReady(reader.result);
    };
    reader.readAsDataURL(file);
  };

  const toggleInterestTag = (tag: string) => {
    setDraftProfile((prev) => {
      const current = prev.interests || [];
      const exists = current.includes(tag);
      return {
        ...prev,
        interests: exists ? current.filter((t) => t !== tag) : [...current, tag],
      };
    });
  };

  const handlePublishPersonalPost = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newPostContent.trim()) return;
    setIsPostingStatus(true);
    try {
      const created = await tripApi.createUserPost({
        content: newPostContent.trim(),
        image_url: newPostImage || undefined,
        location: newPostLocation.trim() || undefined,
      });
      setMyPosts((prev) => [created, ...prev]);
      setNewPostContent('');
      setNewPostLocation('');
      setNewPostImage(null);
      setSavedNotice('Đã đăng bài viết cá nhân.');
      setTimeout(() => setSavedNotice(null), 2200);
    } catch (err) {
      setSavedNotice(err instanceof ApiError ? err.message : 'Không thể đăng bài viết.');
      setTimeout(() => setSavedNotice(null), 2600);
    } finally {
      setIsPostingStatus(false);
    }
  };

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

  const handleChangePassword = async () => {
    setPwStatus(null);
    if (!currentPassword || !newPassword || !confirmNewPassword) {
      setPwStatus({ type: 'error', text: 'Vui lòng nhập đầy đủ mật khẩu hiện tại và mật khẩu mới.' });
      return;
    }
    if (newPassword.length < 8) {
      setPwStatus({ type: 'error', text: 'Mật khẩu mới cần tối thiểu 8 ký tự.' });
      return;
    }
    if (newPassword !== confirmNewPassword) {
      setPwStatus({ type: 'error', text: 'Mật khẩu xác nhận chưa khớp.' });
      return;
    }
    setIsChangingPw(true);
    try {
      const res = await tripApi.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmNewPassword('');
      setPwStatus({
        type: 'success',
        text: res?.message || 'Đã cập nhật mật khẩu mới thành công.',
      });
    } catch (err) {
      setPwStatus({
        type: 'error',
        text: err instanceof ApiError ? err.message : 'Không thể đổi mật khẩu lúc này.',
      });
    } finally {
      setIsChangingPw(false);
    }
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
          {/* Open Identity Column with Cover + Avatar + Quote + Bio */}
          <aside className="lg:col-span-4 space-y-5">
            <div className="rounded-[12px] border border-[#dfd7c9] bg-pureWhite overflow-hidden">
              <div className="h-28 w-full bg-gradient-to-r from-[#12305c] via-[#1f487e] to-[#2e6295] relative">
                {draftProfile.coverUrl && (
                  <img
                    src={draftProfile.coverUrl}
                    alt="Ảnh bìa"
                    className="w-full h-full object-cover"
                  />
                )}
                <button
                  type="button"
                  onClick={() => coverInputRef.current?.click()}
                  className="absolute bottom-2 right-2 h-7 px-2.5 rounded-[7px] bg-pureWhite/90 hover:bg-pureWhite text-ink text-[11.5px] font-medium inline-flex items-center gap-1 border border-[#dfd7c9]"
                >
                  <Camera className="w-3 h-3" />
                  <span>Đổi ảnh bìa</span>
                </button>
                <input
                  ref={coverInputRef}
                  type="file"
                  accept="image/*"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (!f) return;
                    readImageDataUrl(f, (dataUrl) => {
                      const next = { ...draftProfile, coverUrl: dataUrl };
                      setDraftProfile(next);
                      onSaveProfile(next);
                    });
                  }}
                  className="hidden"
                />
              </div>

              <div className="px-5 pb-5">
                <div className="-mt-8 flex items-end gap-3.5 relative z-10">
                  <div className="relative shrink-0">
                    <div className="w-16 h-16 rounded-full bg-navy text-canvas text-lg font-semibold flex items-center justify-center overflow-hidden border-[3px] border-pureWhite">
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
                </div>

                <div className="mt-3 space-y-1.5">
                  <h3 className="text-[18px] font-semibold text-ink truncate">{draftProfile.fullName}</h3>
                  <p className="text-[13px] text-muted truncate">{draftProfile.email}</p>
                  {draftProfile.quote && (
                    <p className="text-[13px] italic text-navy pt-1 flex items-start gap-1.5">
                      <Quote className="w-3.5 h-3.5 mt-0.5 shrink-0 opacity-70" />
                      <span>“{draftProfile.quote}”</span>
                    </p>
                  )}
                  {draftProfile.bio && (
                    <p className="text-[13px] text-ink/90 leading-relaxed pt-0.5">{draftProfile.bio}</p>
                  )}
                </div>

                <dl className="grid grid-cols-3 gap-2 pt-4 mt-4 border-t border-ash text-center">
                  <div>
                    <dt className="text-[11.5px] text-muted">Chuyến đi</dt>
                    <dd className="text-[20px] font-semibold text-ink tracking-tight">{tripsCount}</dd>
                  </div>
                  <div>
                    <dt className="text-[11.5px] text-muted">Kỷ niệm</dt>
                    <dd className="text-[20px] font-semibold text-ink tracking-tight">{memoriesCount}</dd>
                  </div>
                  <div>
                    <dt className="text-[11.5px] text-muted">Bài viết</dt>
                    <dd className="text-[20px] font-semibold text-ink tracking-tight">{myPosts.length}</dd>
                  </div>
                </dl>
              </div>
            </div>
          </aside>

          {/* Right Column: Profile Sub-Tabs (Info | Photos | Personal Posts) */}
          <div className="lg:col-span-8 bg-pureWhite border border-[#dfd7c9] rounded-[12px] p-6 space-y-5">
            <div className="border-b border-ash flex items-center gap-6">
              {[
                { id: 'info', label: 'Thông tin & Sở thích' },
                { id: 'posts', label: `Bài viết cá nhân (${myPosts.length})` },
                { id: 'photos', label: `Ảnh cá nhân (${(draftProfile.photos || []).length})` },
              ].map((tItem) => (
                <button
                  key={tItem.id}
                  type="button"
                  onClick={() => setProfileSubTab(tItem.id as 'info' | 'photos' | 'posts')}
                  className={`pb-3 text-[13.5px] border-b-2 transition-colors ${
                    profileSubTab === tItem.id
                      ? 'border-navy text-ink font-semibold'
                      : 'border-transparent text-muted hover:text-ink font-medium'
                  }`}
                >
                  {tItem.label}
                </button>
              ))}
            </div>

            {profileSubTab === 'info' && (
            <form onSubmit={handleSaveProfileSubmit} className="space-y-4">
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
            </div>

            <div className="grid grid-cols-1 gap-4">
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Quote yêu thích</label>
                <input
                  type="text"
                  maxLength={220}
                  value={draftProfile.quote || ''}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, quote: e.target.value }))}
                  placeholder="VD: Đi để thấy thế giới rộng lớn và bản thân nhỏ bé..."
                  className="w-full h-10 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[13px] font-medium text-ink block mb-1.5">Bio / Giới thiệu bản thân</label>
                <textarea
                  rows={2}
                  maxLength={600}
                  value={draftProfile.bio || ''}
                  onChange={(e) => setDraftProfile((p) => ({ ...p, bio: e.target.value }))}
                  placeholder="Chia sẻ ngắn về bạn, phong cách du lịch hoặc điều bạn thích..."
                  className="w-full p-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy resize-none"
                />
              </div>
            </div>

            <div>
              <label className="text-[13px] font-medium text-ink block mb-2">Sở thích cá nhân</label>
              <div className="flex flex-wrap gap-2">
                {INTEREST_PRESETS.map((tag) => {
                  const active = (draftProfile.interests || []).includes(tag);
                  return (
                    <button
                      key={tag}
                      type="button"
                      onClick={() => toggleInterestTag(tag)}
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
                {(draftProfile.interests || [])
                  .filter((tag) => !INTEREST_PRESETS.includes(tag))
                  .map((tag) => (
                    <button
                      key={tag}
                      type="button"
                      onClick={() => toggleInterestTag(tag)}
                      title="Bấm để bỏ sở thích này"
                      className="h-9 px-3 rounded-[8px] text-[13px] font-medium border bg-navy text-canvas border-navy inline-flex items-center gap-1.5 transition-colors hover:bg-navy/90"
                    >
                      <span>{tag}</span>
                      <X className="w-3.5 h-3.5 opacity-80" />
                    </button>
                  ))}
                {!showCustomInterestInput ? (
                  <button
                    type="button"
                    onClick={() => setShowCustomInterestInput(true)}
                    className="h-9 px-3.5 rounded-[8px] text-[13px] font-medium border border-dashed border-[#c7beae] bg-pureWhite hover:bg-surface text-navy inline-flex items-center gap-1.5 transition-colors"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    <span>Thêm</span>
                  </button>
                ) : (
                  <div className="flex items-center gap-1.5">
                    <input
                      type="text"
                      autoFocus
                      value={customInterestInput}
                      onChange={(e) => setCustomInterestInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          const clean = customInterestInput.trim();
                          if (clean && !(draftProfile.interests || []).includes(clean)) {
                            setDraftProfile((p) => ({
                              ...p,
                              interests: [...(p.interests || []), clean],
                            }));
                          }
                          setCustomInterestInput('');
                          setShowCustomInterestInput(false);
                        } else if (e.key === 'Escape') {
                          setCustomInterestInput('');
                          setShowCustomInterestInput(false);
                        }
                      }}
                      placeholder="Nhập sở thích..."
                      className="h-9 w-44 px-3 rounded-[8px] bg-pureWhite border border-navy text-[13px] text-ink focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        const clean = customInterestInput.trim();
                        if (clean && !(draftProfile.interests || []).includes(clean)) {
                          setDraftProfile((p) => ({
                            ...p,
                            interests: [...(p.interests || []), clean],
                          }));
                        }
                        setCustomInterestInput('');
                        setShowCustomInterestInput(false);
                      }}
                      className="h-9 px-3 rounded-[8px] bg-navy text-canvas text-[12.5px] font-medium hover:bg-navy/90 transition-colors"
                    >
                      Thêm
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setCustomInterestInput('');
                        setShowCustomInterestInput(false);
                      }}
                      aria-label="Hủy"
                      className="h-9 w-9 rounded-[8px] hover:bg-surface text-muted hover:text-ink flex items-center justify-center"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                )}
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
                {draftProfile.dietaryTags
                  .filter((tag) => !DIETARY_PRESETS.includes(tag))
                  .map((tag) => (
                    <button
                      key={tag}
                      type="button"
                      onClick={() => toggleDietaryTag(tag)}
                      title="Bấm để bỏ lưu ý này"
                      className="h-9 px-3 rounded-[8px] text-[13px] font-medium border bg-navy text-canvas border-navy inline-flex items-center gap-1.5 transition-colors hover:bg-navy/90"
                    >
                      <span>{tag}</span>
                      <X className="w-3.5 h-3.5 opacity-80" />
                    </button>
                  ))}
                {!showCustomDietaryInput ? (
                  <button
                    type="button"
                    onClick={() => setShowCustomDietaryInput(true)}
                    className="h-9 px-3.5 rounded-[8px] text-[13px] font-medium border border-dashed border-[#c7beae] bg-pureWhite hover:bg-surface text-navy inline-flex items-center gap-1.5 transition-colors"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    <span>Thêm</span>
                  </button>
                ) : (
                  <div className="flex items-center gap-1.5">
                    <input
                      type="text"
                      autoFocus
                      value={customDietaryInput}
                      onChange={(e) => setCustomDietaryInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          const clean = customDietaryInput.trim();
                          if (clean && !draftProfile.dietaryTags.includes(clean)) {
                            setDraftProfile((p) => ({
                              ...p,
                              dietaryTags: [
                                ...p.dietaryTags.filter((t) => t !== 'Không giới hạn'),
                                clean,
                              ],
                            }));
                          }
                          setCustomDietaryInput('');
                          setShowCustomDietaryInput(false);
                        } else if (e.key === 'Escape') {
                          setCustomDietaryInput('');
                          setShowCustomDietaryInput(false);
                        }
                      }}
                      placeholder="Nhập lưu ý..."
                      className="h-9 w-48 px-3 rounded-[8px] bg-pureWhite border border-navy text-[13px] text-ink focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        const clean = customDietaryInput.trim();
                        if (clean && !draftProfile.dietaryTags.includes(clean)) {
                          setDraftProfile((p) => ({
                            ...p,
                            dietaryTags: [
                              ...p.dietaryTags.filter((t) => t !== 'Không giới hạn'),
                              clean,
                            ],
                          }));
                        }
                        setCustomDietaryInput('');
                        setShowCustomDietaryInput(false);
                      }}
                      className="h-9 px-3 rounded-[8px] bg-navy text-canvas text-[12.5px] font-medium hover:bg-navy/90 transition-colors"
                    >
                      Thêm
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setCustomDietaryInput('');
                        setShowCustomDietaryInput(false);
                      }}
                      aria-label="Hủy"
                      className="h-9 w-9 rounded-[8px] hover:bg-surface text-muted hover:text-ink flex items-center justify-center"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                )}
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
            )}

            {profileSubTab === 'posts' && (
              <div className="space-y-5">
                <form onSubmit={handlePublishPersonalPost} className="space-y-3 pb-4 border-b border-ash">
                  <textarea
                    rows={3}
                    value={newPostContent}
                    onChange={(e) => setNewPostContent(e.target.value)}
                    placeholder={`${draftProfile.shortName} ơi, bạn muốn chia sẻ khoảnh khắc hay suy nghĩ gì?`}
                    className="w-full p-3 rounded-[8px] bg-canvas border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy resize-none"
                  />
                  {newPostImage && (
                    <div className="relative inline-block">
                      <img
                        src={newPostImage}
                        alt="Ảnh đính kèm"
                        className="max-h-44 rounded-[8px] border border-[#dfd7c9] object-cover"
                      />
                      <button
                        type="button"
                        onClick={() => setNewPostImage(null)}
                        aria-label="Xóa ảnh"
                        className="absolute top-1.5 right-1.5 w-6 h-6 rounded-full bg-ink/70 text-pureWhite flex items-center justify-center"
                      >
                        <X className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  )}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => postImgInputRef.current?.click()}
                        className="h-9 px-3 rounded-[8px] border border-[#dfd7c9] bg-pureWhite hover:bg-surface text-ink text-[12.5px] font-medium inline-flex items-center gap-1.5"
                      >
                        <ImagePlus className="w-4 h-4 text-navy" />
                        <span>Thêm ảnh</span>
                      </button>
                      <input
                        ref={postImgInputRef}
                        type="file"
                        accept="image/*"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) readImageDataUrl(f, setNewPostImage);
                        }}
                        className="hidden"
                      />
                      <input
                        type="text"
                        value={newPostLocation}
                        onChange={(e) => setNewPostLocation(e.target.value)}
                        placeholder="Vị trí"
                        className="h-9 w-40 px-2.5 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[12.5px] text-ink focus:outline-none focus:border-navy"
                      />
                    </div>
                    <button
                      type="submit"
                      disabled={isPostingStatus || !newPostContent.trim()}
                      className="h-9 px-4 rounded-[8px] bg-navy text-canvas text-[13px] font-semibold hover:bg-navy/90 disabled:opacity-50"
                    >
                      {isPostingStatus ? 'Đang đăng...' : 'Đăng bài'}
                    </button>
                  </div>
                </form>

                {myPosts.length === 0 ? (
                  <p className="text-[13.5px] text-muted py-6 text-center">
                    Bạn chưa đăng bài viết cá nhân nào.
                  </p>
                ) : (
                  <div className="space-y-3">
                    {myPosts.map((post) => {
                      const liked = Boolean(currentUserId && post.likes.includes(currentUserId));
                      return (
                        <article
                          key={post.id}
                          className="rounded-[10px] border border-[#dfd7c9] bg-canvas/35 p-4 space-y-2.5"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div>
                              <span className="text-[13.5px] font-semibold text-ink">
                                {post.author_name}
                              </span>
                              <span className="text-[12px] text-muted ml-2">
                                {post.created_at ? post.created_at.slice(0, 10) : ''}
                              </span>
                            </div>
                            <button
                              type="button"
                              onClick={async () => {
                                await tripApi.deleteUserPost(post.id).catch(() => {});
                                setMyPosts((prev) => prev.filter((p) => p.id !== post.id));
                              }}
                              aria-label="Xóa bài viết"
                              className="p-1.5 rounded-[6px] text-muted hover:text-terracotta hover:bg-terracotta/10"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                          <p className="text-[13.5px] text-ink whitespace-pre-line">{post.content}</p>
                          {post.image_url && (
                            <img
                              src={post.image_url}
                              alt="Ảnh bài viết"
                              className="w-full max-h-72 object-cover rounded-[8px] border border-[#dfd7c9]"
                            />
                          )}
                          <div className="flex items-center justify-between pt-1">
                            <button
                              type="button"
                              onClick={async () => {
                                const updated = await tripApi
                                  .toggleLikeUserPost(post.id)
                                  .catch(() => null);
                                if (updated) {
                                  setMyPosts((prev) =>
                                    prev.map((p) => (p.id === post.id ? updated : p))
                                  );
                                }
                              }}
                              className={`inline-flex items-center gap-1.5 text-[12.5px] font-medium ${
                                liked ? 'text-[#e04838]' : 'text-muted hover:text-ink'
                              }`}
                            >
                              <Heart className={`w-4 h-4 ${liked ? 'fill-[#e04838]' : ''}`} />
                              <span>{post.likes.length > 0 ? post.likes.length : 'Thích'}</span>
                            </button>
                            {post.location && (
                              <span className="inline-flex items-center gap-1 text-[11.5px] text-muted">
                                <MapPin className="w-3 h-3" />
                                <span>{post.location}</span>
                              </span>
                            )}
                          </div>
                        </article>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {profileSubTab === 'photos' && (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <span className="text-[13px] text-muted">
                    Ảnh nổi bật hiển thị trên trang cá nhân của bạn.
                  </span>
                  <button
                    type="button"
                    onClick={() => albumInputRef.current?.click()}
                    className="h-9 px-3.5 rounded-[8px] bg-navy text-canvas text-[12.5px] font-medium inline-flex items-center gap-1.5 hover:bg-navy/90"
                  >
                    <ImagePlus className="w-4 h-4" />
                    <span>Thêm ảnh</span>
                  </button>
                  <input
                    ref={albumInputRef}
                    type="file"
                    accept="image/*"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (!f) return;
                      readImageDataUrl(f, (dataUrl) => {
                        const next = {
                          ...draftProfile,
                          photos: [dataUrl, ...(draftProfile.photos || [])],
                        };
                        setDraftProfile(next);
                        onSaveProfile(next);
                      });
                    }}
                    className="hidden"
                  />
                </div>

                {(draftProfile.photos || []).length === 0 ? (
                  <p className="text-[13.5px] text-muted py-8 text-center">
                    Chưa có ảnh cá nhân nào. Bấm &ldquo;Thêm ảnh&rdquo; để đăng khoảnh khắc của bạn.
                  </p>
                ) : (
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                    {(draftProfile.photos || []).map((src, idx) => (
                      <div key={`${src.slice(0, 24)}-${idx}`} className="relative group">
                        <img
                          src={src}
                          alt={`Ảnh cá nhân ${idx + 1}`}
                          className="w-full h-36 object-cover rounded-[8px] border border-[#dfd7c9]"
                        />
                        <button
                          type="button"
                          onClick={() => {
                            const next = {
                              ...draftProfile,
                              photos: (draftProfile.photos || []).filter((_, i) => i !== idx),
                            };
                            setDraftProfile(next);
                            onSaveProfile(next);
                          }}
                          aria-label="Xóa ảnh"
                          className="absolute top-1.5 right-1.5 w-6 h-6 rounded-full bg-ink/70 text-pureWhite flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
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
                <label className="text-[13px] font-medium text-ink block mb-1.5">Chế độ phòng mặc định</label>
                <CustomSelect
                  value={draftSettings.defaultInvitePolicy === 'OPEN_FRIENDS' ? 'OPEN_FRIENDS' : 'CLOSED'}
                  onChange={(val) =>
                    setDraftSettings((s) => ({
                      ...s,
                      defaultInvitePolicy:
                        val === 'OPEN_FRIENDS'
                          ? 'OPEN_FRIENDS'
                          : s.defaultInvitePolicy === 'FRIENDS_AUTO'
                            ? 'FRIENDS_AUTO'
                            : 'APPROVAL_REQUIRED',
                    }))
                  }
                  options={[
                    { value: 'CLOSED', label: 'Phòng kín · Cần duyệt khi vào' },
                    { value: 'OPEN_FRIENDS', label: 'Phòng mở · Vào ngay bằng mã / link' },
                  ]}
                  className="[&>button]:h-11"
                />
                {draftSettings.defaultInvitePolicy !== 'OPEN_FRIENDS' && (
                  <label className="mt-2.5 flex items-center justify-between gap-3 cursor-pointer">
                    <span className="text-[13px] text-ink">Bạn bè trong nhóm tự vào không cần xin</span>
                    <input
                      type="checkbox"
                      checked={draftSettings.defaultInvitePolicy === 'FRIENDS_AUTO'}
                      onChange={(e) =>
                        setDraftSettings((s) => ({
                          ...s,
                          defaultInvitePolicy: e.target.checked ? 'FRIENDS_AUTO' : 'APPROVAL_REQUIRED',
                        }))
                      }
                      className="h-4 w-4 accent-[#12305c]"
                    />
                  </label>
                )}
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

          <div className="pt-6 border-t border-ash space-y-4">
            <div className="flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-navy" />
              <h3 className="text-[16px] font-semibold text-ink">Bảo mật &amp; Đổi mật khẩu</h3>
            </div>
            <p className="text-[12.5px] text-muted">
              Đổi mật khẩu cho tài khoản đăng nhập bằng email. Tài khoản đăng nhập qua Google hoặc Facebook được quản lý trực tiếp bởi nhà cung cấp.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <label className="text-[12.5px] font-medium text-ink block mb-1.5">Mật khẩu hiện tại</label>
                <input
                  type="password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full h-10 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[12.5px] font-medium text-ink block mb-1.5">Mật khẩu mới</label>
                <input
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Tối thiểu 8 ký tự"
                  className="w-full h-10 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
              <div>
                <label className="text-[12.5px] font-medium text-ink block mb-1.5">Xác nhận mật khẩu mới</label>
                <input
                  type="password"
                  value={confirmNewPassword}
                  onChange={(e) => setConfirmNewPassword(e.target.value)}
                  placeholder="Nhập lại mật khẩu mới"
                  className="w-full h-10 px-3 rounded-[8px] bg-pureWhite border border-[#dfd7c9] text-[13.5px] text-ink focus:outline-none focus:border-navy"
                />
              </div>
            </div>
            {pwStatus && (
              <p
                role="status"
                className={`text-[12.5px] px-3 py-2 rounded-[8px] ${
                  pwStatus.type === 'error'
                    ? 'bg-[#fff5f2] border border-[#c45a3c]/30 text-[#9c3a21]'
                    : 'bg-olive/10 border border-olive/25 text-ink'
                }`}
              >
                {pwStatus.text}
              </p>
            )}
            <div className="flex justify-end">
              <button
                type="button"
                disabled={isChangingPw}
                onClick={handleChangePassword}
                className="h-9 px-4 rounded-[8px] border border-[#dfd7c9] bg-canvas hover:bg-surface text-[13px] font-semibold text-ink disabled:opacity-60 transition-colors"
              >
                {isChangingPw ? 'Đang cập nhật...' : 'Cập nhật mật khẩu'}
              </button>
            </div>
          </div>
        </form>
      )}
    </div>
  );
};
