import React, { useState, useRef, useEffect } from 'react';
import { History, Settings, Users, User, LogOut, LayoutGrid, Eye, EyeOff, Maximize2, Minimize2, RotateCcw, ChevronsUpDown, Check, Compass, ChevronDown } from 'lucide-react';
import { CURATED_DESTINATIONS } from '../data/mockData';
import { Destination, MemberRole, TripEvent, TripScope } from '../types';
import { TripMateLogo } from './TripMateLogo';
import { PaneId, PANE_LABELS, WorkspaceLayoutState } from './WorkspaceDock';
import { LanguageToggle } from '../i18n/index.tsx';
import { useTranslation } from '../i18n/context.ts';

export type AppTab =
  | 'landing'
  | 'trips'
  | 'room'
  | 'memories'
  | 'checklist'
  | 'friends'
  | 'admin'
  | 'profile'
  | 'settings';

interface NavbarProps {
  currentTab: AppTab;
  setCurrentTab: (tab: AppTab) => void;
  isLoggedIn: boolean;
  userEmail: string;
  userName?: string;
  userAvatar?: string;
  activeTripTitle?: string;
  trips?: TripEvent[];
  activeTripId?: string;
  onSwitchRoom?: (tripId: string) => void;
  onOpenAuth: (mode?: 'login' | 'signup') => void;
  onLogout: () => void;
  onEnterDemo: () => void;
  onQuickSelectDestination?: (dest: Destination) => void;
  activeRole?: MemberRole;
  onSwitchAccount?: (accountName: 'An' | 'Bảo' | 'Dương') => void;
  activeScope?: TripScope;
  hasSelectedRoom?: boolean;
  planVersionLabel?: string;
  tripsCount?: number;
  pendingRequestCount?: number;
  friendsCount?: number;
  pendingFriendRequestsCount?: number;
  checklistCount?: number;
  memoriesCount?: number;
  onOpenHistory?: () => void;
  onOpenInvite?: () => void;
  workspaceLayout?: WorkspaceLayoutState;
  onTogglePaneVisibility?: (id: PaneId) => void;
  onTogglePaneFloat?: (id: PaneId) => void;
  onApplyLayoutPreset?: (preset: 'default' | 'stacked' | 'focus') => void;
}

const ROLE_LABEL: Record<MemberRole, string> = {
  host: 'Trưởng nhóm',
  member: 'Thành viên',
  guest: 'Đang xem qua',
};

export const Navbar: React.FC<NavbarProps> = ({
  currentTab,
  setCurrentTab,
  isLoggedIn,
  userEmail,
  userName = 'An',
  userAvatar,
  activeTripTitle,
  trips = [],
  activeTripId,
  onSwitchRoom,
  onOpenAuth,
  onLogout,
  onEnterDemo,
  onQuickSelectDestination,
  activeRole = 'host',
  hasSelectedRoom = false,
  onSwitchAccount,
  tripsCount = 3,
  pendingRequestCount = 0,
  friendsCount = 0,
  pendingFriendRequestsCount = 0,
  checklistCount = 4,
  memoriesCount = 0,
  onOpenHistory,
  onOpenInvite,
  workspaceLayout,
  onTogglePaneVisibility,
  onTogglePaneFloat,
  onApplyLayoutPreset,
}) => {
  const { t } = useTranslation();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [layoutMenuOpen, setLayoutMenuOpen] = useState(false);
  const [roomSwitcherOpen, setRoomSwitcherOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const layoutMenuRef = useRef<HTMLDivElement>(null);
  const roomSwitcherRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setAccountMenuOpen(false);
      }
      if (layoutMenuRef.current && !layoutMenuRef.current.contains(e.target as Node)) {
        setLayoutMenuOpen(false);
      }
      if (roomSwitcherRef.current && !roomSwitcherRef.current.contains(e.target as Node)) {
        setRoomSwitcherOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, []);

  const renderAccountDropdown = () => (
    <div className="absolute right-0 mt-1.5 w-64 rounded-[12px] bg-pureWhite border border-[#dfd7c9] shadow-lg p-2 z-50 space-y-1 text-left">
      <div className="px-2.5 py-2 border-b border-ash">
        <p className="text-[13px] font-medium text-ink">{userName}</p>
        <p className="text-[11px] text-muted truncate">{userEmail}</p>
        {activeTripTitle && (
          <p className="text-[11px] text-navy font-medium mt-1">
            {activeTripTitle.split('·')[0].trim()}: {ROLE_LABEL[activeRole]}
          </p>
        )}
      </div>

      <button
        type="button"
        onClick={() => {
          setAccountMenuOpen(false);
          setCurrentTab('trips');
        }}
        style={{ border: 0, boxShadow: 'none' }}
        className={`w-full px-2.5 py-2 rounded-[8px] text-left text-[13px] flex items-center justify-between gap-2 ${
          currentTab === 'trips' ? 'bg-surface text-navy font-medium' : 'text-ink hover:bg-canvas'
        }`}
      >
        <span className="inline-flex items-center gap-2">
          <Compass className="w-3.5 h-3.5 text-navy" />
          <span>{t('nav.myTrips')} ({tripsCount})</span>
        </span>
      </button>

      <button
        type="button"
        onClick={() => {
          setAccountMenuOpen(false);
          setCurrentTab('profile');
        }}
        style={{ border: 0, boxShadow: 'none' }}
        className={`w-full px-2.5 py-2 rounded-[8px] text-left text-[13px] flex items-center gap-2 ${
          currentTab === 'profile' ? 'bg-surface text-navy font-medium' : 'text-ink hover:bg-canvas'
        }`}
      >
        <User className="w-3.5 h-3.5 text-navy" />
        <span>Hồ sơ cá nhân</span>
      </button>

      <button
        type="button"
        onClick={() => {
          setAccountMenuOpen(false);
          setCurrentTab('friends');
        }}
        style={{ border: 0, boxShadow: 'none' }}
        className={`w-full px-2.5 py-2 rounded-[8px] text-left text-[13px] flex items-center justify-between gap-2 ${
          currentTab === 'friends' ? 'bg-surface text-navy font-medium' : 'text-ink hover:bg-canvas'
        }`}
      >
        <span className="inline-flex items-center gap-2">
          <Users className="w-3.5 h-3.5 text-navy" />
          <span>Bạn bè ({friendsCount})</span>
        </span>
        {pendingFriendRequestsCount > 0 && (
          <span className="px-1.5 py-0.5 rounded-full bg-terracotta text-pureWhite text-[10px] font-semibold">
            {pendingFriendRequestsCount} lời mời
          </span>
        )}
      </button>

      <button
        type="button"
        onClick={() => {
          setAccountMenuOpen(false);
          setCurrentTab('settings');
        }}
        style={{ border: 0, boxShadow: 'none' }}
        className={`w-full px-2.5 py-2 rounded-[8px] text-left text-[13px] flex items-center gap-2 ${
          currentTab === 'settings' ? 'bg-surface text-navy font-medium' : 'text-ink hover:bg-canvas'
        }`}
      >
        <Settings className="w-3.5 h-3.5 text-navy" />
        <span>Cài đặt cá nhân</span>
      </button>

      {onSwitchAccount && (
        <div className="pt-1 mt-1 border-t border-ash">
          <span className="px-2.5 py-1 block text-[11px] text-muted">
            Đổi nhanh tài khoản kiểm thử:
          </span>
          {(['An', 'Bảo', 'Dương'] as const).map((acc) => (
            <button
              key={acc}
              type="button"
              onClick={() => {
                onSwitchAccount(acc);
                setAccountMenuOpen(false);
              }}
              style={{ border: 0, boxShadow: 'none' }}
              className={`w-full px-2.5 py-1.5 rounded-[8px] text-left text-[12px] flex items-center justify-between ${
                userName === acc ? 'bg-surface text-navy font-medium' : 'text-graphite hover:bg-canvas'
              }`}
            >
              <span>{acc}</span>
              <span className="text-[11px] text-muted">
                {acc === 'An' ? 'Trưởng nhóm Hội An' : acc === 'Bảo' ? 'Trưởng nhóm Đà Lạt' : 'Trưởng nhóm Phú Quốc'}
              </span>
            </button>
          ))}
        </div>
      )}

      <div className="pt-1 border-t border-ash">
        <button
          type="button"
          onClick={() => {
            setAccountMenuOpen(false);
            onLogout();
          }}
          style={{ border: 0, boxShadow: 'none' }}
          className="w-full px-2.5 py-2 rounded-[8px] text-left text-[13px] text-terracotta hover:bg-terracotta/10 flex items-center gap-2"
        >
          <LogOut className="w-3.5 h-3.5" />
          <span>Đăng xuất</span>
        </button>
      </div>
    </div>
  );

  if (currentTab === 'landing') {
    const vnList = CURATED_DESTINATIONS.filter((d) => d.region === 'vietnam').slice(0, 3);
    const aseanList = CURATED_DESTINATIONS.filter((d) => d.region === 'asean');
    const worldList = CURATED_DESTINATIONS.filter((d) => d.region === 'world').slice(0, 3);

    return (
      <header className={`nav nav--centre${mobileMenuOpen ? ' is-open' : ''}`}>
        <div className="wrap nav__bar">
          <a className="skip-link" href="#top">Chuyển tới nội dung</a>
          <a
            className="nav__logo"
            href="#top"
            onClick={(e) => {
              e.preventDefault();
              setCurrentTab('landing');
              window.scrollTo({ top: 0, behavior: 'smooth' });
            }}
          >
            <TripMateLogo size={24} />
            TripMate
          </a>

          <nav className="nav__links" aria-label="Điều hướng chính">
            <div className="nav__item">
              <a className="nav__link" href="#workspace" onClick={() => setMobileMenuOpen(false)}>{t('nav.workspace')}</a>
            </div>
            <div className="nav__item">
              <a className="nav__link" href="#destinations" onClick={() => setMobileMenuOpen(false)}>
                {t('nav.destinations')}{' '}
                <svg className="chev" viewBox="0 0 12 12" aria-hidden="true">
                  <path d="M3 4.5l3 3 3-3" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </a>
              <div className="nav__menu">
                <div className="wrap grid">
                  <div className="menu-col span-4">
                    <p className="t-label">Việt Nam</p>
                    {vnList.map((dest) => (
                      <a
                        key={dest.id}
                        href="#workspace"
                        onClick={() => {
                          setMobileMenuOpen(false);
                          onQuickSelectDestination?.(dest);
                        }}
                      >
                        {dest.name}
                        <span>{dest.suggestedDuration}, {dest.tag}</span>
                      </a>
                    ))}
                  </div>
                  <div className="menu-col span-4">
                    <p className="t-label">ASEAN</p>
                    {aseanList.map((dest) => (
                      <a
                        key={dest.id}
                        href="#workspace"
                        onClick={() => {
                          setMobileMenuOpen(false);
                          onQuickSelectDestination?.(dest);
                        }}
                      >
                        {dest.name}
                        <span>{dest.suggestedDuration}, {dest.country}</span>
                      </a>
                    ))}
                  </div>
                  <div className="menu-col span-4">
                    <p className="t-label">Thế giới</p>
                    {worldList.map((dest) => (
                      <a
                        key={dest.id}
                        href="#workspace"
                        onClick={() => {
                          setMobileMenuOpen(false);
                          onQuickSelectDestination?.(dest);
                        }}
                      >
                        {dest.name}
                        <span>{dest.suggestedDuration}, {dest.country}</span>
                      </a>
                    ))}
                  </div>
                </div>
              </div>
            </div>
            <div className="nav__item">
              <a className="nav__link" href="#features" onClick={() => setMobileMenuOpen(false)}>{t('nav.features')}</a>
            </div>
            <div className="nav__item">
              <a className="nav__link" href="#workflow" onClick={() => setMobileMenuOpen(false)}>{t('nav.workflow')}</a>
            </div>
          </nav>

          <div className="nav__actions">
            <LanguageToggle compact className="shrink-0" />
            {isLoggedIn ? (
              <>
                <div className="relative" ref={menuRef}>
                  <button
                    type="button"
                    onClick={() => setAccountMenuOpen((o) => !o)}
                    aria-label={`Tài khoản ${userName}`}
                    style={{ border: 0, background: 'transparent', boxShadow: 'none' }}
                    className="inline-flex items-center gap-2 h-9 px-1.5 text-[13.5px] font-medium text-ink hover:text-navy transition-colors"
                  >
                    <span className="relative w-7 h-7 rounded-full bg-navy text-canvas text-[11px] font-semibold flex items-center justify-center shrink-0">
                      {userAvatar ? (
                        userAvatar.startsWith('data:') || userAvatar.startsWith('http') || userAvatar.startsWith('assets/') ? (
                          <img src={userAvatar} alt={userName} className="w-full h-full rounded-full object-cover" />
                        ) : (
                          <span className="text-[13px] leading-none">{userAvatar}</span>
                        )
                      ) : (
                        userName.slice(0, 2).toUpperCase()
                      )}
                      {pendingFriendRequestsCount > 0 && (
                        <span className="absolute -top-1 -right-1 min-w-[14px] h-3.5 px-1 rounded-full bg-terracotta text-pureWhite text-[9px] font-semibold flex items-center justify-center ring-2 ring-pureWhite">
                          {pendingFriendRequestsCount}
                        </span>
                      )}
                    </span>
                    <span className="max-w-[110px] truncate">{userName}</span>
                    <ChevronDown className="w-3.5 h-3.5 text-muted" />
                  </button>
                  {accountMenuOpen && renderAccountDropdown()}
                </div>
                <button
                  type="button"
                  className="btn btn--primary"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    onEnterDemo();
                  }}
                >
                  {t('nav.createRoom')}
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  className="nav__link"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    onOpenAuth('login');
                  }}
                >
                  {t('nav.login')}
                </button>
                <button
                  type="button"
                  className="btn btn--primary"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    onOpenAuth('signup');
                  }}
                >
                  {t('auth.switchSignup')}
                </button>
              </>
            )}
          </div>

          <button
            className="nav__toggle"
            type="button"
            aria-label={mobileMenuOpen ? 'Đóng trình đơn' : 'Mở trình đơn'}
            aria-expanded={mobileMenuOpen}
            onClick={() => setMobileMenuOpen((prev) => !prev)}
          >
            <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
              {mobileMenuOpen ? (
                <path d="M4 4l10 10M14 4L4 14" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
              ) : (
                <path d="M2 5h14M2 13h14" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
              )}
            </svg>
          </button>
        </div>
      </header>
    );
  }

  const workspaceTabs: { id: AppTab; label: string; count?: number; alert?: boolean }[] = [
    { id: 'trips', label: 'Chuyến đi', count: tripsCount },
    { id: 'room', label: t('nav.room') },
    { id: 'memories', label: t('nav.memories'), count: memoriesCount },
    { id: 'checklist', label: t('nav.checklist'), count: checklistCount },
  ];

  return (
    <header className="tm-workspace-header sticky top-0 z-50 bg-pureWhite border-b border-[#dfd7c9] px-4 lg:px-6 min-h-[60px] lg:h-[60px] py-2 lg:py-0 flex items-center">
      <div className="w-full flex items-center justify-between gap-4">
        <div className="flex items-center gap-4 lg:gap-5 min-w-0">
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              className="flex items-center gap-2 text-left bg-transparent shrink-0"
              onClick={() => setCurrentTab('landing')}
              title="Quay lại trang giới thiệu"
            >
              <TripMateLogo size={24} />
              <span className="font-semibold text-[15px] text-ink tracking-tight">TripMate</span>
            </button>

            {trips.length > 0 && onSwitchRoom && (
              <div className="relative flex items-center gap-2" ref={roomSwitcherRef}>
                <span className="text-ash select-none hidden sm:inline">/</span>
                <button
                  type="button"
                  onClick={() => setRoomSwitcherOpen((o) => !o)}
                  aria-label="Chuyển nhanh phòng chuyến đi"
                  aria-expanded={roomSwitcherOpen}
                  className="h-8 px-2.5 rounded-[8px] hover:bg-canvas text-[13px] font-medium text-ink inline-flex items-center gap-1.5 max-w-[170px] transition-colors"
                >
                  <span className="truncate">
                    {(activeTripTitle || 'Chọn phòng').split('·')[0].trim()}
                  </span>
                  <ChevronsUpDown className="w-3.5 h-3.5 text-muted shrink-0" />
                </button>

                {roomSwitcherOpen && (
                  <div
                    role="menu"
                    aria-label="Danh sách phòng chuyển nhanh"
                    className="absolute left-2 top-full mt-1.5 w-72 rounded-[12px] bg-pureWhite border border-[#dfd7c9] shadow-lg p-1.5 z-50 space-y-0.5"
                  >
                    <p className="px-2.5 py-1.5 text-[11px] font-medium text-muted">
                      Chuyển phòng nhanh
                    </p>
                    {trips.map((trip) => {
                      const isCurrent = trip.id === activeTripId;
                      const roleInTrip =
                        trip.members.find((m) => m.name.startsWith(userName))?.role || 'guest';
                      return (
                        <button
                          key={trip.id}
                          type="button"
                          onClick={() => {
                            onSwitchRoom(trip.id);
                            setRoomSwitcherOpen(false);
                          }}
                          className={`w-full px-2.5 py-2 rounded-[8px] text-left flex items-center justify-between gap-2 transition-colors ${
                            isCurrent ? 'bg-surface text-ink' : 'hover:bg-canvas text-ink'
                          }`}
                        >
                          <div className="min-w-0">
                            <span className="block text-[13px] font-medium truncate">
                              {trip.title.split('·')[0].trim()}
                            </span>
                            <span className="block text-[11.5px] text-muted truncate">
                              {trip.duration} · {ROLE_LABEL[roleInTrip]}
                            </span>
                          </div>
                          {isCurrent && <Check className="w-4 h-4 text-navy shrink-0" />}
                        </button>
                      );
                    })}
                    <div className="pt-1 mt-1 border-t border-ash">
                      <button
                        type="button"
                        onClick={() => {
                          setRoomSwitcherOpen(false);
                          setCurrentTab('trips');
                        }}
                        className="w-full px-2.5 py-1.5 rounded-[7px] text-left text-[12px] font-medium text-navy hover:bg-canvas"
                      >
                        Xem tất cả chuyến đi ({trips.length})
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Left Flat Underline Navigation */}
          <nav aria-label="Điều hướng không gian làm việc" className="flex items-center gap-1 sm:gap-5 overflow-x-auto no-scrollbar">
            {workspaceTabs.map((tab) => {
              const isActive = currentTab === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setCurrentTab(tab.id)}
                  className={`relative h-[40px] lg:h-[60px] px-2 sm:px-0.5 text-[13px] transition-colors inline-flex items-center gap-1.5 whitespace-nowrap shrink-0 border-b-2 ${
                    isActive
                      ? 'border-navy text-ink font-semibold'
                      : 'border-transparent text-muted hover:text-ink font-medium'
                  }`}
                >
                  <span>{tab.label}</span>
                  {typeof tab.count === 'number' && tab.count > 0 && (
                    <span
                      className={`text-[11px] px-1.5 py-0.2 rounded-full tabular-nums ${
                        tab.alert
                          ? 'bg-terracotta text-pureWhite font-semibold'
                          : isActive
                          ? 'bg-surface text-navy font-semibold'
                          : 'bg-canvas text-muted'
                      }`}
                    >
                      {tab.count}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Right Controls — synced cleanly to flat editorial header style */}
        <div className="flex items-center gap-4 shrink-0">
          {currentTab === 'room' && workspaceLayout && onTogglePaneVisibility && (
            <div className="relative hidden lg:block" ref={layoutMenuRef}>
              <button
                type="button"
                onClick={() => setLayoutMenuOpen((o) => !o)}
                className="h-[40px] lg:h-[60px] px-1 text-[13px] font-medium text-muted hover:text-ink transition-colors inline-flex items-center gap-1.5"
                title="Tùy chỉnh bố cục, ẩn/hiện hoặc thả nổi các khung"
              >
                <LayoutGrid className="w-3.5 h-3.5" />
                <span>Bố cục</span>
              </button>

              {layoutMenuOpen && (
                <div className="absolute right-0 mt-1.5 w-72 rounded-[10px] bg-pureWhite border border-[#dfd7c9] shadow-lg z-50 p-2 space-y-2 overflow-hidden">
                  <div className="px-2.5 py-1">
                    <p className="text-[12px] font-semibold text-ink">Khung làm việc</p>
                  </div>

                  <div className="space-y-0.5">
                    {(['chat', 'timeline', 'map'] as PaneId[]).map((pid) => {
                      const isHidden = workspaceLayout.hiddenIds.includes(pid);
                      const isFloating = Boolean(workspaceLayout.floating[pid]);
                      return (
                        <div key={pid} className="px-2.5 py-1.5 rounded-[7px] hover:bg-canvas flex items-center justify-between gap-2 text-[13px]">
                          <span className={isHidden ? 'text-muted line-through' : 'text-ink font-medium'}>
                            {PANE_LABELS[pid]}
                          </span>
                          <div className="flex items-center gap-1">
                            {onTogglePaneFloat && !isHidden && (
                              <button
                                type="button"
                                onClick={() => onTogglePaneFloat(pid)}
                                className={`h-7 px-2 rounded-[6px] text-[11px] font-medium inline-flex items-center gap-1 transition-colors ${
                                  isFloating ? 'bg-navy text-canvas' : 'text-muted hover:text-ink hover:bg-surface'
                                }`}
                                title={isFloating ? 'Ghim lại' : 'Thả nổi lên trên'}
                              >
                                {isFloating ? <Minimize2 className="w-3 h-3" /> : <Maximize2 className="w-3 h-3" />}
                                <span>{isFloating ? 'Ghim' : 'Nổi'}</span>
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => onTogglePaneVisibility(pid)}
                              className="h-7 px-2 rounded-[6px] text-[11px] font-medium text-ink hover:bg-surface inline-flex items-center gap-1"
                            >
                              {isHidden ? <Eye className="w-3 h-3 text-navy" /> : <EyeOff className="w-3 h-3 text-muted" />}
                              <span>{isHidden ? 'Hiện' : 'Ẩn'}</span>
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>

                  {onApplyLayoutPreset && (
                    <div className="p-1.5 rounded-[8px] bg-canvas/70 space-y-0.5">
                      <button
                        type="button"
                        onClick={() => {
                          onApplyLayoutPreset('focus');
                          setLayoutMenuOpen(false);
                        }}
                        className="w-full px-2.5 py-1.5 rounded-[6px] text-left text-[12px] text-ink hover:bg-pureWhite transition-colors"
                      >
                        Tập trung Lịch trình (ẩn Bản đồ)
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          onApplyLayoutPreset('stacked');
                          setLayoutMenuOpen(false);
                        }}
                        className="w-full px-2.5 py-1.5 rounded-[6px] text-left text-[12px] text-ink hover:bg-pureWhite transition-colors"
                      >
                        Gộp Thảo luận + Bản đồ thành tab
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          onApplyLayoutPreset('default');
                          setLayoutMenuOpen(false);
                        }}
                        className="w-full px-2.5 py-1.5 rounded-[6px] text-left text-[12px] font-medium text-navy hover:bg-pureWhite inline-flex items-center gap-1.5 transition-colors"
                      >
                        <RotateCcw className="w-3 h-3" />
                        <span>Khôi phục 3 cột mặc định</span>
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          <LanguageToggle compact className="hidden sm:inline-flex shrink-0" />

          {currentTab === 'room' && onOpenHistory && (
            <button
              type="button"
              onClick={onOpenHistory}
              className="h-[40px] lg:h-[60px] px-1 text-[13px] font-medium text-muted hover:text-ink transition-colors inline-flex items-center gap-1.5"
              title="Lịch sử thay đổi lịch trình"
            >
              <History className="w-3.5 h-3.5" />
              <span className="hidden md:inline">{t('nav.history')}</span>
            </button>
          )}

          {currentTab === 'room' && onOpenInvite && (
            <button
              type="button"
              onClick={onOpenInvite}
              className="h-[40px] lg:h-[60px] px-1 text-[13px] font-medium text-muted hover:text-ink transition-colors inline-flex items-center gap-1.5"
              title="Quản lý phòng, thành viên & mời bạn"
            >
              <Users className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">{t('nav.manage')}</span>
              {activeRole === 'host' && pendingRequestCount > 0 && (
                <span className="px-1.5 py-0.2 rounded-full bg-terracotta text-pureWhite text-[10px] font-semibold">
                  {pendingRequestCount}
                </span>
              )}
            </button>
          )}

          {isLoggedIn ? (
            <div className="relative" ref={menuRef}>
              <button
                type="button"
                onClick={() => setAccountMenuOpen((o) => !o)}
                aria-label={`Tài khoản ${userName}`}
                title={`${userName} · Mở menu tài khoản`}
                className="relative w-9 h-9 rounded-full bg-navy text-canvas text-[12px] font-semibold flex items-center justify-center hover:bg-navy/90 transition-colors overflow-visible"
              >
                {userAvatar ? (
                  userAvatar.startsWith('data:') || userAvatar.startsWith('http') || userAvatar.startsWith('assets/') ? (
                    <img src={userAvatar} alt={userName} className="w-full h-full rounded-full object-cover" />
                  ) : (
                    <span className="text-[16px] leading-none">{userAvatar}</span>
                  )
                ) : (
                  userName.slice(0, 2).toUpperCase()
                )}
                {pendingFriendRequestsCount > 0 && (
                  <span className="absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full bg-terracotta text-pureWhite text-[10px] font-semibold flex items-center justify-center ring-2 ring-pureWhite">
                    {pendingFriendRequestsCount}
                  </span>
                )}
              </button>

              {accountMenuOpen && renderAccountDropdown()}
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => onOpenAuth('signup')}
                className="h-9 px-3.5 rounded-[8px] border border-[#dfd7c9] bg-pureWhite text-ink text-[13px] font-medium hover:bg-surface transition-colors"
              >
                Đăng ký
              </button>
              <button
                type="button"
                onClick={() => onOpenAuth('login')}
                className="h-9 px-4 rounded-[8px] bg-navy text-canvas text-[13px] font-medium hover:bg-navy/90 transition-colors"
              >
                Đăng nhập
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
};
