import { Button, Modal } from '../../../components/ui/index.ts';
import type { RecommendedDishItem } from '../../../types/plan.ts';

export interface DishRecommendationCardProps {
  open: boolean;
  stopName: string;
  address?: string | null;
  dishes: RecommendedDishItem[];
  onClose: () => void;
}

/**
 * DishRecommendationCard (TASK-409).
 * Displays in-venue dish recommendations matching group dietary preferences + Google Maps link.
 */
export function DishRecommendationCard({
  open,
  stopName,
  address,
  dishes,
  onClose,
}: DishRecommendationCardProps) {
  const mapsUrl = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(
    [stopName, address].filter(Boolean).join(', ')
  )}`;

  return (
    <Modal open={open} title={`Món gợi ý · ${stopName}`} onClose={onClose}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2 text-[13px] text-[#52606d]">
          {address && <span>{address}</span>}
          <a
            href={mapsUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-[#12305c] hover:underline"
          >
            Google Maps
          </a>
        </div>

        <div className="divide-y divide-[#e6dfd3] border-y border-[#e6dfd3]">
          {dishes.map((dish, idx) => (
            <div key={`${dish.dish_name}-${idx}`} className="py-3 flex items-start justify-between gap-3">
              <div className="space-y-1">
                <h5 className="text-[14px] font-medium text-[#182230]">{dish.dish_name}</h5>
                <div className="flex flex-wrap gap-1.5">
                  {dish.dietary_match && (
                    <span className="text-[11px] px-2 py-0.5 rounded-full bg-[#264e41]/10 text-[#264e41] font-medium">
                      Hợp khẩu vị nhóm
                    </span>
                  )}
                  {dish.tags.map((tag) => (
                    <span
                      key={tag}
                      className="text-[11px] px-2 py-0.5 rounded-full bg-[#f4efe6] text-[#52606d]"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              </div>
              <span className="text-[13px] font-semibold text-[#12305c] tabular-nums shrink-0">
                {Number(dish.estimated_price).toLocaleString('vi-VN')}đ
              </span>
            </div>
          ))}
        </div>

        <Button className="w-full" onClick={onClose}>
          Đã ghi nhận cho cả nhóm
        </Button>
      </div>
    </Modal>
  );
}
