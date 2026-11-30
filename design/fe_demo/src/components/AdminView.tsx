import React from 'react';

interface AdminViewProps {
  planStage?: string;
  planVersionLabel?: string;
  isRainAdapted?: boolean;
  tripTitle?: string;
}

export const AdminView: React.FC<AdminViewProps> = ({
  planStage = 'VOTING',
  planVersionLabel = 'v1 VOTING',
  isRainAdapted = false,
  tripTitle = 'Phố Cổ Hội An · 3 ngày 2 đêm',
}) => {
  return (
    <div className="max-w-5xl w-full mx-auto px-4 py-8">
      <div className="bg-pureWhite p-6 sm:p-7 rounded-2xl border border-[#dfd7c9]">
        <div className="pb-5 border-b border-ash flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-[13px] font-medium text-muted">Theo dõi phòng nhóm · {tripTitle}</p>
            <h2 className="font-medium text-2xl text-ink tracking-tight mt-0.5">Bảng Điều Khiển Quản Trị &amp; Hiệu Năng</h2>
            <p className="text-[13px] text-graphite mt-1">
              Theo dõi trạng thái bình chọn, khoảng cách di chuyển giữa các điểm và ngân sách dự kiến của phòng hiện tại.
            </p>
          </div>
          <span className="px-3 py-1.5 rounded-full bg-surface border border-[#dfd7c9] text-ink text-[12px] font-mono font-medium">
            {planVersionLabel} · {planStage}
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5 my-6">
          <div className="p-4 rounded-xl bg-canvas border border-ash">
            <span className="text-[12px] font-medium text-muted">Cụm đi bộ trung tâm</span>
            <div className="text-2xl font-medium text-ink mt-1 font-mono">&le; 2.5km</div>
            <span className="text-[12px] text-moss">Gom cụm điểm gần nhau</span>
          </div>

          <div className="p-4 rounded-xl bg-canvas border border-ash">
            <span className="text-[12px] font-medium text-muted">Tỉ lệ cache tuyến đường</span>
            <div className="text-2xl font-medium text-moss mt-1 font-mono">89.4%</div>
            <span className="text-[12px] text-muted">Giảm truy vấn bản đồ lặp</span>
          </div>

          <div className="p-4 rounded-xl bg-canvas border border-ash">
            <span className="text-[12px] font-medium text-muted">Độ trễ đồng bộ phòng</span>
            <div className="text-2xl font-medium text-navy mt-1 font-mono">142ms</div>
            <span className="text-[12px] text-moss">Phản hồi bình chọn tức thì</span>
          </div>

          <div className="p-4 rounded-xl bg-canvas border border-ash">
            <span className="text-[12px] font-medium text-muted">Chi phí ăn chơi dự kiến</span>
            <div className="text-2xl font-medium text-terracotta mt-1 font-mono">3.2tr / ng</div>
            <span className="text-[12px] text-muted">~5.6tr gồm xe &amp; phòng nghỉ</span>
          </div>
        </div>

        <div className="mt-6 border border-ash rounded-xl p-4 bg-canvas">
          <h3 className="text-[15px] font-medium text-ink mb-3">Nhật ký sự kiện gần nhất</h3>
          <div className="space-y-2 text-[13px]">
            <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl bg-pureWhite border border-ash">
              <span className="text-navy font-medium">Kiểm tra đầu vào</span>
              <span className="text-graphite">Đủ điểm đến (Hội An), thời lượng (3N2Đ), kiêng cay &amp; chay</span>
              <span className="px-2.5 py-0.5 rounded-full bg-moss/10 text-moss text-[12px] font-medium">Đạt 4/4</span>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl bg-pureWhite border border-ash">
              <span className="text-navy font-medium">Đồng thuận 2 vòng</span>
              <span className="text-graphite">Chốt hướng chính (3/3 đồng thuận) → Khóa bản cuối v2</span>
              <span className="px-2.5 py-0.5 rounded-full bg-surface text-ink text-[12px] font-medium">Quorum 100%</span>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 p-3 rounded-xl bg-pureWhite border border-ash">
              <span className="text-moss font-medium">Thích ứng thời tiết</span>
              <span className="text-graphite">
                {isRainAdapted
                  ? 'Đã nhân bản v2 → v3 khi mưa dông 15:30: bỏ qua Faifo, chèn Nhà Cổ Tấn Ký (300m)'
                  : 'Sẵn sàng phương án Nhà Cổ Tấn Ký (trong nhà · cách 300m) cho khung chiều'}
              </span>
              <span className="text-[12px] font-mono text-muted">94ms</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
