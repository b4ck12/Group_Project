import React, { useState, useRef, useEffect } from 'react';
import { History, Settings, Users, User, LogOut } from 'lucide-react';
import { CURATED_DESTINATIONS } from '../data/mockData';
import { Destination, MemberRole, TripScope } from '../types';
import { TripMateLogo } from './TripMateLogo';

export type AppTab =
  | 'landing'
  | 'trips'
  | 'room'
  | 'memories'
  | 'checklist'
  | 'admin'
  | 'profile'
  | 'settings';

interface NavbarProps {
  currentTab: AppTab;
  setCurrentTab: (tab: AppTab) => void;
  isLoggedIn: boolean;
  userEmail: string;
  userName?: string;
  activeTripTitle?: string;
  onOpenAuth: () => void;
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
  checklistCount?: number;
  memoriesCount?: number;
  onOpenHistory?: () => void;
  onOpenInvite?: () => void;
}

const ROLE_LABEL: Record<MemberRole, string> = {
  host: 'Trưởng nhóm',
  member: 'Thành viên',
  viewer: 'Chỉ xem',
};

export const Navbar: React.FC<NavbarProps> = ({
  currentTab,
  setCurrentTab,
  isLoggedIn,
  userEmail,
  userName = 'An',
  activeTripTitle,
  onOpenAuth,
  onLogout,
  onEnterDemo,
  onQuickSelectDestination,
  activeRole = 'host',
  hasSelectedRoom = false,
  onSwitchAccount,
  tripsCount = 3,
  pendingRequestCount = 0,
  checklistCount = 4,
  memoriesCount = 0,
  onOpenHistory,
  onOpenInvite,
}) => {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setAccountMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutside);
    return () => document.removeEventListener('mousedown', handleOutside);
  }, []);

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
              <a className="nav__link" href="#workspace" onClick={() => setMobileMenuOpen(false)}>Không gian</a>
            </div>
            <div className="nav__item">
              <a className="nav__link" href="#destinations" onClick={() => setMobileMenuOpen(false)}>
                Điểm đến{' '}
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
              <a className="nav__link" href="#features" onClick={() => setMobileMenuOpen(false)}>Cơ chế</a>
            </div>
            <div className="nav__item">
              <a className="nav__link" href="#workflow" onClick={() => setMobileMenuOpen(false)}>Quy trình</a>
            </div>
          </nav>

          <div className="nav__actions">
            {isLoggedIn ? (
              <button
                type="button"
                className="nav__link"
                onClick={() => {
                  setMobileMenuOpen(false);
                  setCurrentTab('trips');
                }}
                title="Mở bảng chuyến đi của bạn"
              >
                Bảng chuyến đi
              </button>
            ) : (
              <button
                type="button"
                className="nav__link"
                onClick={() => {
                  setMobileMenuOpen(false);
                  onOpenAuth();
                }}
              >
                Đăng nhập
              </button>
            )}
            <button
              type="button"
              className="btn btn--primary"
              onClick={() => {
                setMobileMenuOpen(false);
                onEnterDemo();
              }}
            >
              Tạo phòng nhóm
            </button>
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

  const workspaceTabs: { id: AppTab; label: string; count?: number }[] = [
    { id: 'trips', label: 'Chuyến đi', count: tripsCount },
    { id: 'room', label: 'Không Gian Nhóm' },
    { id: 'memories', label: 'Nhật ký', count: memoriesCount },
    { id: 'checklist', label: 'Hành Trang', count: checklistCount },
    { id: 'admin', label: 'Quản lý' },
  ];

  return (
    <header className="tm-workspace-header sticky top-0 z-50 bg-pureWhite border-b border-[#dfd7c9] px-4 lg:px-6 min-h-[60px] lg:h-[60px] py-2 lg:py-0 flex items-center">
      <div className="w-full flex items-center justify-between gap-4">
        <div className="flex items-center gap-6 min-w-0">
          <button
            type="button"
            className="flex items-center gap-2 text-left bg-transparent shrink-0"
            onClick={() => setCurrentTab('landing')}
            title="Quay lại trang giới thiệu"
          >
            <TripMateLogo size={24} />
            <span className="font-semibold text-[15px] text-ink tracking-tight">TripMate</span>
          </button>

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
                        isActive ? 'bg-surface text-navy font-semibold' : 'bg-canvas text-muted'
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
          {currentTab === 'room' && hasSelectedRoom && onOpenHistory && (
            <button
              type="button"
              onClick={onOpenHistory}
              className="h-[40px] lg:h-[60px] px-1 text-[13px] font-medium text-muted hover:text-ink transition-colors inline-flex items-center gap-1.5"
              title="Lịch sử thay đổi lịch trình"
            >
              <History className="w-3.5 h-3.5" />
              <span className="hidden md:inline">Lịch sử</span>
            </button>
          )}

          {currentTab === 'room' && hasSelectedRoom && onOpenInvite && (
            <button
              type="button"
              onClick={onOpenInvite}
              className="h-[40px] lg:h-[60px] px-1 text-[13px] font-medium text-muted hover:text-ink transition-colors inline-flex items-center gap-1.5"
              title="Thành viên & phân quyền phòng"
            >
              <Users className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Thành viên</span>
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
                className="w-9 h-9 rounded-full bg-navy text-canvas text-[12px] font-semibold flex items-center justify-center hover:bg-navy/90 transition-colors"
              >
                {userName.slice(0, 2).toUpperCase()}
              </button>

              {accountMenuOpen && (
                <div className="absolute right-0 mt-1.5 w-64 rounded-[12px] bg-pureWhite border border-[#dfd7c9] shadow-lg p-2 z-50 space-y-1">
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
                      setCurrentTab('profile');
                    }}
                    className="w-full px-2.5 py-2 rounded-[8px] text-left text-[13px] text-ink hover:bg-canvas flex items-center gap-2"
                  >
                    <User className="w-3.5 h-3.5 text-navy" />
                    <span>Hồ sơ cá nhân</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setAccountMenuOpen(false);
                      setCurrentTab('settings');
                    }}
                    className="w-full px-2.5 py-2 rounded-[8px] text-left text-[13px] text-ink hover:bg-canvas flex items-center gap-2"
                  >
                    <Settings className="w-3.5 h-3.5 text-navy" />
                    <span>Cài đặt không gian</span>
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
                      className="w-full px-2.5 py-2 rounded-[8px] text-left text-[13px] text-terracotta hover:bg-terracotta/10 flex items-center gap-2"
                    >
                      <LogOut className="w-3.5 h-3.5" />
                      <span>Đăng xuất</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <button
              type="button"
              onClick={onOpenAuth}
              className="h-9 px-4 rounded-[8px] bg-navy text-canvas text-[13px] font-medium hover:bg-navy/90 transition-colors"
            >
              Đăng nhập
            </button>
          )}
        </div>
      </div>
    </header>
  );
};
