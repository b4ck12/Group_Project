import React from 'react';
import { CURATED_DESTINATIONS } from '../data/mockData';
import { Destination, TripScope } from '../types';

interface NavbarProps {
  currentTab: 'landing' | 'room' | 'checklist' | 'admin';
  setCurrentTab: (tab: 'landing' | 'room' | 'checklist' | 'admin') => void;
  isLoggedIn: boolean;
  userEmail: string;
  onOpenAuth: () => void;
  onLogout: () => void;
  onEnterDemo: () => void;
  onQuickSelectDestination?: (dest: Destination) => void;
  activeRole?: 'host' | 'member';
  onToggleRole?: () => void;
  activeScope?: TripScope;
  planVersionLabel?: string;
  onOpenHistory?: () => void;
  onOpenInvite?: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({
  currentTab,
  setCurrentTab,
  isLoggedIn,
  userEmail,
  onOpenAuth,
  onLogout,
  onEnterDemo,
  onQuickSelectDestination,
  activeRole = 'host',
  onToggleRole,
  activeScope = 'VACATION',
  planVersionLabel = 'v1 VOTING',
  onOpenHistory,
  onOpenInvite,
}) => {
  const [mobileMenuOpen, setMobileMenuOpen] = React.useState(false);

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
            <span className="mark" data-mark="stack" aria-hidden="true"></span>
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
                  onLogout();
                }}
                title="Đăng xuất khỏi phiên thử nghiệm"
              >
                {userEmail.split('@')[0]}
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

  return (
    <header className="tm-workspace-header sticky top-0 z-50 bg-pureWhite/95 backdrop-blur border-b border-ash px-3 sm:px-6 min-h-[60px] lg:h-[60px] py-2 lg:py-0 flex items-center">
      <div className="w-full flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex items-center gap-3">
          <button
            type="button"
            className="flex items-center gap-2 text-left bg-transparent"
            onClick={() => setCurrentTab('landing')}
            title="Quay lại trang giới thiệu"
          >
            <span className="mark" data-mark="stack" aria-hidden="true"></span>
            <div className="hidden sm:block">
              <span className="font-medium text-[15px] text-ink block leading-none tracking-tight">TripMate</span>
              <span className="text-[12px] text-muted">Lên lịch cùng nhóm</span>
            </div>
          </button>

          <nav className="flex items-center bg-surface p-1 rounded-lg border border-ash">
            <button
              type="button"
              onClick={() => setCurrentTab('room')}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-all ${
                currentTab === 'room' ? 'bg-navy text-white shadow-sm' : 'text-graphite hover:text-ink'
              }`}
            >
              Không Gian Nhóm
            </button>
            <button
              type="button"
              onClick={() => setCurrentTab('checklist')}
              className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-all ${
                currentTab === 'checklist' ? 'bg-navy text-white shadow-sm' : 'text-graphite hover:text-ink'
              }`}
            >
              Hành Trang (4)
            </button>
            <button
              type="button"
              onClick={() => setCurrentTab('admin')}
              className={`px-2.5 sm:px-3 py-1.5 rounded-md text-xs font-semibold transition-all inline-flex ${
                currentTab === 'admin' ? 'bg-navy text-white shadow-sm' : 'text-graphite hover:text-ink'
              }`}
            >
              <span className="sm:hidden">Chỉ Số</span>
              <span className="hidden sm:inline">Chỉ Số Vận Hành</span>
            </button>
          </nav>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          {onOpenHistory && (
            <button
              type="button"
              onClick={onOpenHistory}
              className="px-3 py-1.5 rounded-xl bg-surface border border-[#dfd7c9] text-[12px] font-medium text-ink hover:bg-ash/50 transition-colors"
              title="Xem lịch sử thay đổi lịch trình"
            >
              {planVersionLabel.includes('v3') || planVersionLabel.includes('mưa')
                ? 'Đã đổi khi mưa · Lịch sử'
                : planVersionLabel.includes('v2') || planVersionLabel.includes('chốt')
                ? 'Đã chốt · Lịch sử'
                : 'Lịch sử chỉnh sửa'}
            </button>
          )}

          {onToggleRole && (
            <button
              type="button"
              onClick={onToggleRole}
              className={`px-3 py-1.5 rounded-xl border text-[12px] font-medium transition-colors ${
                activeRole === 'host'
                  ? 'bg-surface border-[#dfd7c9] text-ink'
                  : 'bg-moss/10 border-moss/30 text-moss'
              }`}
              title="Đổi góc nhìn Trưởng nhóm hoặc Thành viên"
            >
              {activeRole === 'host' ? 'Trưởng nhóm (An)' : 'Thành viên (Minh)'}
            </button>
          )}

          {onOpenInvite && (
            <button
              type="button"
              onClick={onOpenInvite}
              className="px-3 py-1.5 rounded-md bg-pureWhite border border-ash text-xs font-semibold text-ink hover:border-navy/40 transition-colors"
            >
              Mời bạn
            </button>
          )}

          {isLoggedIn ? (
            <button
              type="button"
              onClick={onLogout}
              className="text-xs font-medium text-muted hover:text-terracotta px-2 py-1.5"
            >
              Đăng xuất
            </button>
          ) : (
            <button
              type="button"
              onClick={onOpenAuth}
              className="text-xs font-semibold text-navy bg-surface border border-ash px-3 py-1.5 rounded-md hover:border-navy/40"
            >
              Đăng nhập
            </button>
          )}
        </div>
      </div>
    </header>
  );
};
