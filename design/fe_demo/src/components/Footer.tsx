import React from 'react';

interface FooterProps {
  onEnterDemo: () => void;
  variant?: 'landing' | 'compact';
}

export const Footer: React.FC<FooterProps> = ({ onEnterDemo, variant = 'landing' }) => {
  if (variant === 'compact') {
    return (
      <footer className="bg-pureWhite border-t border-ash px-6 py-4 text-xs text-muted flex flex-wrap items-center justify-between gap-3">
        <span>TripMate — Lập lịch trình nhóm đồng thuận</span>
        <div className="flex items-center gap-4">
          <a href="privacy.html" className="hover:text-ink underline">Bảo mật</a>
          <a href="terms.html" className="hover:text-ink underline">Điều khoản</a>
          <a href="credits.html" className="hover:text-ink underline">Nguồn ảnh Wikimedia Commons</a>
        </div>
      </footer>
    );
  }

  return (
    <footer className="footer closing ground-surface">
      <div className="wrap">
        <div className="closing__cta close--type">
          <div className="section-head" style={{ marginBottom: 0 }}>
            <h2 id="close-h">Chốt lịch trình nhóm trước giờ khởi hành</h2>
            <p className="t-lead">
              Cả nhóm luôn nhìn thấy cùng một lịch trình từ lúc lên ý tưởng đến khi lên đường.
            </p>
          </div>
          <div className="btn-row">
            <button type="button" className="btn btn--primary" onClick={onEnterDemo}>
              Tạo phòng nhóm
            </button>
          </div>
        </div>

        <div className="closing__links">
          <div className="grid">
            <div className="span-4 stack-4">
              <p className="footer__lede">Không gian bàn bạc và chốt lịch du lịch cho nhóm bạn.</p>
            </div>
            <div className="span-2 start-6 footer__col">
              <h3>Khám phá</h3>
              <ul>
                <li><a href="#workspace">Tạo phòng nhóm</a></li>
                <li><a href="#destinations">Thư viện điểm đến</a></li>
                <li><a href="#features">Thống nhất từng điểm</a></li>
              </ul>
            </div>
            <div className="span-2 footer__col">
              <h3>Phạm vi</h3>
              <ul>
                <li><a href="#workspace" onClick={onEnterDemo}>Kỳ nghỉ 3N2Đ</a></li>
                <li><a href="#spotlight">Thích ứng mưa 15:30</a></li>
                <li><a href="#destinations">Việt Nam &amp; Thế giới</a></li>
              </ul>
            </div>
            <div className="span-3 footer__col">
              <h3>Thông tin</h3>
              <ul>
                <li><a href="privacy.html">Chính sách bảo mật</a></li>
                <li><a href="terms.html">Điều khoản sử dụng</a></li>
                <li><a href="credits.html">Bản quyền nhiếp ảnh mở</a></li>
              </ul>
            </div>
          </div>

          <div className="footer__legal">
            <span>&copy; 2026 TripMate</span>
            <span className="flex items-center gap-4">
              <a href="privacy.html">Bảo mật</a>
              <a href="terms.html">Điều khoản</a>
            </span>
            <a className="credits" href="credits.html">
              Photographs via Wikimedia Commons
            </a>
          </div>
        </div>
      </div>
    </footer>
  );
};
