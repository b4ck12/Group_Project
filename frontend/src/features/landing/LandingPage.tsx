import React, { useState } from 'react';
import { Compass, ThumbsUp, Navigation } from 'lucide-react';
import { CURATED_DESTINATIONS, SPOTLIGHT_PHOTO } from '../../data/mockData';
import { Destination, PlanningLaunchPayload, TripScope } from '../../types';
import { PlanningBar } from '../../components/PlanningBar';
import { useTranslation } from '../../i18n/context.ts';

interface LandingPageProps {
  onLaunchRoom: (payload: PlanningLaunchPayload) => void;
  onRunFilterGuardDemo: () => void;
}

type RegionFilter = 'featured' | 'vn-north' | 'vn-central' | 'asean' | 'world-east' | 'world-eu';

const TAB_SETS: { id: RegionFilter; label: string; ids: string[] }[] = [
  { id: 'featured', label: 'Nổi bật 3 vùng', ids: ['hoian', 'singapore', 'kyoto'] },
  { id: 'vn-north', label: 'Việt Nam (Bắc)', ids: ['halong', 'ninhbinh', 'taybac'] },
  { id: 'vn-central', label: 'Việt Nam (Trung)', ids: ['hoian', 'danang', 'hue'] },
  { id: 'asean', label: 'Đông Nam Á', ids: ['luangprabang', 'bali', 'chiangmai'] },
  { id: 'world-east', label: 'Châu Á & Địa Trung Hải', ids: ['kyoto', 'santorini', 'cappadocia'] },
  { id: 'world-eu', label: 'Châu Âu', ids: ['dolomites', 'positano', 'hallstatt'] },
];

export const LandingPage: React.FC<LandingPageProps> = ({
  onLaunchRoom,
  onRunFilterGuardDemo,
}) => {
  const { t } = useTranslation();
  const [regionFilter, setRegionFilter] = useState<RegionFilter>('featured');
  const [expandedDestId, setExpandedDestId] = useState<string | null>(null);
  const [barDest, setBarDest] = useState('Phố Cổ Hội An');
  const [barDuration, setBarDuration] = useState('3 ngày 2 đêm');
  const [barScope, setBarScope] = useState<TripScope>('VACATION');

  const activeSet = TAB_SETS.find((t) => t.id === regionFilter) || TAB_SETS[0];
  const visibleDestinations = activeSet.ids
    .map((id) => CURATED_DESTINATIONS.find((d) => d.id === id))
    .filter((d): d is Destination => Boolean(d));

  const handleSelectCard = (dest: Destination) => {
    setBarDest(dest.name);
    setBarDuration(dest.suggestedDuration || '3 ngày 2 đêm');
    setBarScope(dest.suggestedScope || 'VACATION');
    onLaunchRoom({
      destination: dest.name,
      duration: dest.suggestedDuration || '3 ngày 2 đêm',
      scope: dest.suggestedScope || 'VACATION',
      vibe: dest.tag,
    });
  };

  return (
    <main id="top">
      {/* HERO: Warm Linen canvas + Opaque Pure White 3-Pane Workspace Replica */}
      <section className="hero hero--centred" data-enter>
        <div className="wrap">
          <div className="hero-text">
            <div className="hero__c">
              <p className="hero-notice">
                <b>{t('landing.heroNoticeBold')}</b>{t('landing.heroNoticeRest')}
              </p>
              <h1>{t('landing.heroTitle')}</h1>
              <p className="hero__lead">
                {t('landing.heroSubtitle')}
              </p>
              <div className="btn-row">
                <button
                  type="button"
                  className="btn btn--primary"
                  onClick={() =>
                    onLaunchRoom({
                      destination: 'Phố Cổ Hội An',
                      duration: '3 ngày 2 đêm',
                      scope: 'VACATION',
                      vibe: 'Di sản & Ẩm thực',
                    })
                  }
                >
                  {t('landing.ctaStart')}
                </button>
                <a className="btn btn--secondary" href="#destinations">
                  {t('landing.ctaDestinations')}
                </a>
              </div>
            </div>

            <div className="hero__window tm-hero-stage" data-visual>
              <div className="ly-piece">
                <figure className="tm-real-shot tm-real-shot--hero">
                  <img
                    src="assets/img/workspace-hero-real.png"
                    width={1440}
                    height={860}
                    alt="Giao diện không gian lập lịch trình nhóm TripMate với khung chat, danh sách điểm dừng và bản đồ"
                    loading="eager"
                    decoding="async"
                  />
                </figure>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* SECTION 1: Workspace Launcher Split + Complete @TripMate Chat Preview */}
      <section id="workspace" className="section">
        <div className="wrap">
          <div className="grid grid--top">
            <div className="span-5 stack-5">
              <div className="section-head" style={{ marginBottom: 0 }}>
                <h2>Mở phòng lên lịch trình cho nhóm</h2>
                <p>
                  Chọn chuyến đi nhiều ngày hoặc đi chơi trong ngày để cả nhóm cùng bàn.
                </p>
              </div>
              <PlanningBar
                selectedDestination={barDest}
                selectedDuration={barDuration}
                selectedScope={barScope}
                onStartPlanning={onLaunchRoom}
                onRunFilterGuardDemo={onRunFilterGuardDemo}
              />
            </div>

            <div className="span-6 start-7">
              <figure className="tm-split-photo tm-split-photo--tall" data-visual>
                <img
                  src="assets/img/photo-f137548489.webp"
                  width={640}
                  height={420}
                  alt="Cả nhóm cùng thống nhất điểm đến và thời gian khởi hành"
                  loading="lazy"
                  decoding="async"
                />
              </figure>
            </div>
          </div>
        </div>
      </section>

      {/* SECTION 2: Warm Sand Ground — Vietnam + ASEAN + World Destinations */}
      <section id="destinations" className="section ground-surface">
        <div className="wrap">
          <div className="stack-5 tm-dest-head-wrap">
            <div className="section-head" style={{ marginBottom: 0 }}>
              <h2>Điểm đến du lịch Việt Nam, Đông Nam Á và Thế giới</h2>
              <p>
                Từ Hội An, Hạ Long đến Singapore, Bali, Kyoto và Dolomites. Chọn một điểm đến để mở lịch trình mẫu.
              </p>
            </div>

            <div className="tabs" role="tablist" aria-label="Lọc điểm đến theo khu vực">
              {TAB_SETS.map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  className="tab"
                  aria-selected={regionFilter === tab.id}
                  onClick={() => setRegionFilter(tab.id)}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          <div className="grid tm-dest-grid">
            {visibleDestinations.map((dest) => {
              const isExpanded = expandedDestId === dest.id;
              return (
                <article
                  key={dest.id}
                  className={`tile span-4 tm-dest-tile${isExpanded ? ' is-expanded' : ''}`}
                  onClick={() => setExpandedDestId((prev) => (prev === dest.id ? null : dest.id))}
                >
                  <div className="tile__media tm-dest-media">
                    <img
                      src={dest.image}
                      srcSet={dest.srcset}
                      sizes="(max-width: 639px) 88vw, (max-width: 1023px) 48vw, 410px"
                      width={dest.width}
                      height={dest.height}
                      alt={dest.alt || dest.name}
                      loading="lazy"
                      decoding="async"
                      data-source="stand-in"
                      data-subject="stand-in"
                    />
                    <div className="tm-dest-overlay">
                      <p>{dest.desc}</p>
                    </div>
                  </div>
                  <div className="tm-tile-meta">
                    <span>{dest.country}</span>
                    <span>{dest.suggestedDuration}</span>
                  </div>
                  <div className="tile__head">
                    <h3>{dest.name}</h3>
                  </div>
                  <div className="tm-tile-actions">
                    <button
                      type="button"
                      className="btn btn--secondary"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleSelectCard(dest);
                      }}
                    >
                      Mở lịch mẫu
                    </button>
                    <button
                      type="button"
                      className="tm-dest-info-btn"
                      onClick={(e) => {
                        e.stopPropagation();
                        setExpandedDestId((prev) => (prev === dest.id ? null : dest.id));
                      }}
                    >
                      {isExpanded ? 'Thu gọn' : 'Chi tiết'}
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        </div>
      </section>

      {/* SECTION 3: Core TripMate Features (3-column Feature Grid) */}
      <section id="features" className="section">
        <div className="wrap stack-5">
          <div className="section-head" style={{ marginBottom: 0 }}>
            <h2>Những tính năng TripMate làm cho cả nhóm</h2>
            <p>
              Từ lúc chưa biết đi đâu đến khi tối ưu quãng đường và giữ lại bản lịch cũ.
            </p>
          </div>

          <div className="grid">
            <article className="card card--open span-4">
              <figure className="tm-feature-photo" data-visual>
                <img
                  src="assets/img/photo-f196906146.webp"
                  width={600}
                  height={340}
                  alt="Nhóm bạn khám phá điểm đến phù hợp qua gợi ý của @TripMate"
                  loading="lazy"
                  decoding="async"
                />
              </figure>
              <span className="tm-visual-icon">
                <Compass className="w-4 h-4" />
              </span>
              <h3 className="t-card">Gợi ý điểm đến và ngày giờ cùng @TripMate</h3>
              <p>
                Chưa chốt được nơi đi? Nhập lịch rảnh, @TripMate đề xuất điểm đến và khung giờ hợp lý.
              </p>
              <ul className="checks">
                <li>Tự gợi ý khi ô nơi đi để trống</li>
                <li>Tra vé bay và lưu ý ngay trong chat</li>
              </ul>
            </article>

            <article className="card card--open span-4">
              <figure className="tm-feature-photo" data-visual>
                <img
                  src="assets/img/photo-f108162444.webp"
                  width={600}
                  height={340}
                  alt="Cả nhóm trao đổi hai chiều và thống nhất lịch trình nhanh chóng"
                  loading="lazy"
                  decoding="async"
                />
              </figure>
              <span className="tm-visual-icon">
                <ThumbsUp className="w-4 h-4" />
              </span>
              <h3 className="t-card">Xác nhận sẵn sàng và chọn điểm trên bảng lịch trình</h3>
              <p>
                Xác nhận sẵn sàng trước khi tìm, sau đó góp ý trực tiếp ngay trên bảng lịch trình.
              </p>
              <ul className="checks">
                <li>Chốt ý kiến ban đầu trước khi tìm</li>
                <li>Thích, không thích hoặc góp ý điểm mới</li>
              </ul>
            </article>

            <article className="card card--open span-4">
              <figure className="tm-feature-photo" data-visual>
                <img
                  src="assets/img/photo-f85839492.webp"
                  width={600}
                  height={340}
                  alt="Tối ưu khoảng cách di chuyển giữa các điểm dừng trên lộ trình"
                  loading="lazy"
                  decoding="async"
                />
              </figure>
              <span className="tm-visual-icon">
                <Navigation className="w-4 h-4" />
              </span>
              <h3 className="t-card">Tính khoảng cách lịch trình và lưu bản cũ</h3>
              <p>
                Sắp xếp các điểm gần nhau để đỡ mất thời gian di chuyển và dễ đối chiếu khi đổi lịch.
              </p>
              <ul className="checks">
                <li>Hiển thị cự ly và phút đi giữa các điểm</li>
                <li>Lưu đủ bản lịch cũ mỗi lần điều chỉnh</li>
              </ul>
            </article>
          </div>
        </div>
      </section>

      {/* SECTION 4: Living Weather Adaptation (Warm Sand Surface + liquid-hover) */}
      <section id="spotlight" className="section ground-surface">
        <div className="wrap grid fill grid--top">
          <div className="span-5 split-col">
            <div className="stack-5">
              <h2>Đổi điểm kịp lúc trên lịch trình khi trời mưa</h2>
              <p className="t-lead">
                Nếu mưa trùng giờ tham quan ngoài trời, @TripMate giữ bản lịch cũ và gợi ý điểm có mái che gần nhất.
              </p>
              <ul className="checks">
                <li>Lưu giữ nguyên bản lịch ban đầu của nhóm</li>
                <li>Tìm điểm thay thế có mái che trong bán kính gần</li>
                <li>Cập nhật tức thì lên bản đồ nhóm và tệp lịch cá nhân</li>
              </ul>
              <div className="btn-row">
                <button
                  type="button"
                  className="btn btn--secondary"
                  onClick={() =>
                    onLaunchRoom({
                      destination: 'Phố Cổ Hội An',
                      duration: '3 ngày 2 đêm',
                      scope: 'VACATION',
                      vibe: 'Di sản & Ẩm thực',
                    })
                  }
                >
                  Xem thử lịch trình Hội An
                </button>
              </div>
            </div>

            <dl className="hero-facts hero-facts--left split-col__end">
              <div>
                <dt>Đi bộ tới điểm mới</dt>
                <dd>300m</dd>
              </div>
              <div>
                <dt>Giờ báo mưa</dt>
                <dd>15:30</dd>
              </div>
              <div>
                <dt>Lịch ban đầu</dt>
                <dd>Vẫn lưu</dd>
              </div>
            </dl>
          </div>

          <div className="span-6 start-7">
            <figure
              className="tm-liquid-frame"
              data-moment="liquid-hover"
              data-moment-opts='{"strength": 0.7}'
            >
              <img
                src={SPOTLIGHT_PHOTO.src}
                srcSet={SPOTLIGHT_PHOTO.srcset}
                sizes="(max-width: 1023px) 92vw, 48vw"
                width={SPOTLIGHT_PHOTO.width}
                height={SPOTLIGHT_PHOTO.height}
                alt={SPOTLIGHT_PHOTO.alt}
                loading="lazy"
                decoding="async"
                data-source="stand-in"
                data-subject="stand-in"
              />
            </figure>
          </div>
        </div>
      </section>

      {/* SECTION 5: 3-Step Workflow + Export Visual */}
      <section id="workflow" className="section">
        <div className="wrap grid grid--top">
          <div className="span-5 stack-5">
            <div className="section-head" style={{ marginBottom: 0 }}>
              <h2>Ba bước gọn để chốt xong lịch trình</h2>
              <p>Từ lúc rủ nhau đến khi có lịch trình sẵn sàng mang theo.</p>
            </div>

            <ol className="tm-steps-list">
              <li className="tm-step-item">
                <span className="step-num">01</span>
                <h3 className="t-card">Mở phòng nhóm và chốt ý kiến ban đầu</h3>
                <p>Nhập nơi muốn đi hoặc để trống, thêm ngày rảnh rồi cả nhóm cùng bấm Sẵn sàng.</p>
              </li>
              <li className="tm-step-item">
                <span className="step-num">02</span>
                <h3 className="t-card">Chọn điểm dừng trên bảng lịch trình</h3>
                <p>Thích, không thích hoặc góp ý để @TripMate cân đối quãng đường hợp lý.</p>
              </li>
              <li className="tm-step-item">
                <span className="step-num">03</span>
                <h3 className="t-card">Khóa lịch cuối và tải về điện thoại</h3>
                <p>Đóng bản chính thức, tải tệp lịch cá nhân và giữ sẵn điểm dự phòng.</p>
              </li>
            </ol>
          </div>

          <div className="span-6 start-7">
            <figure className="tm-split-photo tm-split-photo--tall" data-visual>
              <img
                src="assets/img/photo-kyoto-kinkakuji.jpg"
                width={640}
                height={420}
                alt="Lịch trình hoàn chỉnh sẵn sàng tải về điện thoại trước giờ đi"
                loading="lazy"
                decoding="async"
              />
            </figure>
          </div>
        </div>
      </section>
    </main>
  );
};
