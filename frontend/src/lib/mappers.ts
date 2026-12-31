import type {
  ChatMessage,
  MemberRole,
  Stop,
  TripEvent,
  UserProfile,
} from '../types';
import type {
  ChatMessageResponse,
  EventResponse,
  EventRole,
  PlanStopResponse,
  UserResponse,
} from '../types/index';

export function mapEventRoleToMemberRole(role?: EventRole | string): MemberRole {
  const upper = (role || '').toUpperCase();
  if (upper === 'HOST' || upper === 'OWNER') return 'host';
  return 'member';
}

export function mapUserDtoToProfile(dto: UserResponse, fallback: UserProfile): UserProfile {
  const fullName = dto.full_name || fallback.fullName;
  const cleanedName = fullName.replace(/\([^)]*\)/g, '').trim();
  const shortName =
    cleanedName.split(/\s+/).filter(Boolean).slice(-1)[0] || fallback.shortName;
  const prefs = dto.dietary_preferences || {};
  const dietaryRaw = prefs.tags;
  const dietaryTags = Array.isArray(dietaryRaw)
    ? dietaryRaw.map(String)
    : fallback.dietaryTags;
  const interestsRaw = dto.interests ?? prefs.interests;
  const photosRaw = dto.photos ?? prefs.photos;

  return {
    ...fallback,
    fullName,
    shortName,
    email: dto.email || fallback.email,
    avatar: dto.avatar_url || fallback.avatar,
    coverUrl: (dto.cover_url ?? (prefs.cover_url as string | undefined)) || fallback.coverUrl,
    bio: (dto.bio ?? (prefs.bio as string | undefined)) || '',
    quote: (dto.quote ?? (prefs.quote as string | undefined)) || '',
    interests: Array.isArray(interestsRaw) ? interestsRaw.map(String) : [],
    photos: Array.isArray(photosRaw) ? photosRaw.map(String) : [],
    dietaryTags,
  };
}

function stableHashId(raw: string): number {
  let hash = 0;
  for (let i = 0; i < raw.length; i += 1) {
    hash = (hash * 31 + raw.charCodeAt(i)) | 0;
  }
  return Math.abs(hash) || Date.now();
}

export function formatIsoToLocalHHMM(raw?: string | null): string {
  if (!raw) return '';
  const trimmed = raw.trim();
  if (!trimmed) return '';
  if (!trimmed.includes('T') && /^\d{1,2}:\d{2}/.test(trimmed)) {
    return trimmed.slice(0, 5);
  }
  const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(trimmed);
  const normalized = trimmed.includes('T') && !hasTz ? `${trimmed}Z` : trimmed;
  const parsed = new Date(normalized);
  if (Number.isNaN(parsed.getTime())) {
    return trimmed.includes('T') ? trimmed.slice(11, 16) : trimmed.slice(0, 5);
  }
  return parsed.toLocaleTimeString('vi-VN', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

function formatTimeRange(start?: string | null, end?: string | null): string {
  const s = formatIsoToLocalHHMM(start);
  const e = formatIsoToLocalHHMM(end);
  return [s, e].filter(Boolean).join(' - ') || 'Chưa ấn định';
}

export function formatCostVnd(raw?: string | number | null): string {
  if (raw === null || raw === undefined || raw === '') return 'Miễn phí';
  const num = typeof raw === 'number' ? raw : Number(String(raw).replace(/,/g, '').trim());
  if (!Number.isFinite(num) || num <= 0) return 'Miễn phí';
  return `${Math.round(num).toLocaleString('vi-VN')}đ`;
}

const COMMERCIAL_PRICE_UNKNOWN_CATEGORIES = new Set(['HOTEL', 'RESTAURANT', 'CAFE']);

export interface StopCostFormatOptions {
  category?: string | null;
  overviewRole?: 'outbound_flight' | 'return_flight' | 'hotel_booking';
  isHotelCheckout?: boolean;
  isLuggageDrop?: boolean;
  priceUnknown?: boolean;
  priceUnit?: string;
  nights?: number;
  roomsCount?: number;
  groupSize?: number;
}

export function formatCategoryCostVnd(
  raw?: string | number | null,
  options: StopCostFormatOptions = {}
): string {
  const cat = (options.category || '').trim().toUpperCase();
  const num =
    raw === null || raw === undefined || raw === ''
      ? NaN
      : typeof raw === 'number'
        ? raw
        : Number(String(raw).replace(/,/g, '').trim());
  const hasPositive = Number.isFinite(num) && num > 0;

  if ((options.isHotelCheckout || options.isLuggageDrop) && !hasPositive) {
    return 'Đã gồm tiền phòng';
  }
  if (
    (options.overviewRole === 'outbound_flight' || options.overviewRole === 'return_flight') &&
    (!hasPositive || options.priceUnknown)
  ) {
    return 'Chưa có giá';
  }
  if (cat === 'TRANSPORT' && !hasPositive) {
    return '';
  }
  if (COMMERCIAL_PRICE_UNKNOWN_CATEGORIES.has(cat) && (!hasPositive || options.priceUnknown)) {
    return 'Chưa có giá';
  }
  if (!hasPositive) {
    return 'Miễn phí';
  }

  const base = `${Math.round(num).toLocaleString('vi-VN')}đ`;
  if (
    options.overviewRole === 'outbound_flight' ||
    options.overviewRole === 'return_flight' ||
    options.priceUnit === 'per_person'
  ) {
    return `${base}/người`;
  }
  if (options.overviewRole === 'hotel_booking' || (cat === 'HOTEL' && (options.nights || options.roomsCount))) {
    const parts: string[] = [];
    if (options.nights && options.nights >= 1) parts.push(`${options.nights} đêm`);
    if (options.roomsCount && options.roomsCount >= 1) parts.push(`${options.roomsCount} phòng`);
    return parts.length > 0 ? `${base} · ${parts.join(' · ')}` : base;
  }
  const pax = options.groupSize && options.groupSize > 1 ? options.groupSize : 1;
  if (pax > 1 && cat !== 'TRANSPORT') {
    return `${base} / nhóm`;
  }
  return base;
}

const TRANSPORT_MODE_LABELS_VI: Record<string, string> = {
  WALKING: 'Đi bộ',
  MOTORBIKE: 'Xe máy',
  TAXI_GRAB: 'Taxi / Grab',
  BUS: 'Xe buýt',
  TRAIN: 'Tàu hỏa',
  FLIGHT: 'Máy bay',
  CAR: 'Ô tô',
  INTERCITY_BUS: 'Xe khách',
  NONE: 'Tự túc',
  OTHER: 'Di chuyển',
};

export function formatTransportMode(mode?: string | null): string {
  if (!mode) return 'Đi bộ';
  const upper = mode.trim().toUpperCase();
  return TRANSPORT_MODE_LABELS_VI[upper] || mode;
}

export function deriveFallbackSlotTitle(
  category?: string | null,
  timeSlot?: string | null
): string {
  const cat = (category || '').trim().toUpperCase();
  const slot = (timeSlot || '').trim().toUpperCase();
  if (cat === 'HOTEL') return 'Nhận phòng & nghỉ ngơi';
  if (cat === 'RESTAURANT') {
    if (slot === 'MORNING') return 'Ăn sáng địa phương';
    if (slot === 'AFTERNOON') return 'Ăn trưa đặc sản';
    if (slot === 'EVENING') return 'Ăn tối cùng nhóm';
    return 'Ăn uống & thưởng thức';
  }
  if (cat === 'CAFE') return 'Cà phê & thư giãn';
  if (cat === 'ATTRACTION') return 'Tham quan & khám phá';
  if (cat === 'ENTERTAINMENT') return 'Vui chơi & giải trí';
  if (cat === 'SHOPPING') return 'Mua sắm đặc sản';
  if (cat === 'TRANSPORT') return 'Di chuyển chặng';
  return 'Hoạt động điểm dừng';
}

export function mapChatDtoToMessage(dto: ChatMessageResponse): ChatMessage {
  const isAi = dto.role === 'AI' || dto.role === 'SYSTEM';
  const meta = dto.metadata || {};
  const rawReply =
    meta.reply_to && typeof meta.reply_to === 'object'
      ? (meta.reply_to as Record<string, unknown>)
      : null;
  const replyTo =
    rawReply && typeof rawReply.id === 'string'
      ? {
          id: rawReply.id,
          role: typeof rawReply.role === 'string' ? rawReply.role : undefined,
          authorName: String(rawReply.author_name || rawReply.authorName || '@TripMate'),
          preview: String(rawReply.preview || ''),
        }
      : undefined;
  return {
    id: stableHashId(dto.id),
    remoteId: dto.id,
    clientMsgId:
      typeof meta.client_msg_id === 'string' ? meta.client_msg_id : undefined,
    sender: isAi ? 'concierge' : 'user',
    name: isAi ? '@TripMate' : String(meta.author_name || dto.user_id || 'Thành viên'),
    time: dto.created_at ? formatIsoToLocalHHMM(dto.created_at) || 'Vừa xong' : 'Vừa xong',
    text: dto.content,
    replyTo,
    isSystemEvent: dto.role === 'SYSTEM' || dto.message_type === 'SYSTEM' || Boolean(meta.isSystemEvent),
    agentTrace: Array.isArray(meta.agentTrace) ? (meta.agentTrace as string[]) : undefined,
    flightOptions: Array.isArray(meta.flightOptions)
      ? (meta.flightOptions as ChatMessage['flightOptions'])
      : undefined,
    hotelOptions: Array.isArray(meta.hotelOptions)
      ? (meta.hotelOptions as ChatMessage['hotelOptions'])
      : undefined,
    actionType:
      typeof meta.actionType === 'string'
        ? (meta.actionType as ChatMessage['actionType'])
        : undefined,
  };
}

export function mapStopDtoToStop(
  dto: PlanStopResponse,
  options?: { groupSize?: number }
): Stop {
  const category = dto.category || 'ATTRACTION';
  const photoUrl =
    typeof dto.metadata?.photo_url === 'string' ? dto.metadata.photo_url : undefined;
  const rawSlotTitle =
    typeof dto.metadata?.slot_title === 'string' ? dto.metadata.slot_title.trim() : '';
  const slotTitle = rawSlotTitle || deriveFallbackSlotTitle(category, dto.time_slot);
  const distKm = dto.transit_distance_km ?? 0;
  const status = (dto.stop_status as Stop['status']) || 'VOTING_OPEN';
  const isConfirmed =
    status === 'SELECTED_AFTER_VOTE' ||
    status === 'FINALIZED_LOCKED' ||
    status === 'ONGOING_ACTIVE' ||
    status === 'ADAPTED_ON_TRIP' ||
    Boolean(dto.is_finalized_stop);

  const checkInTime =
    typeof dto.metadata?.check_in_time === 'string' && dto.metadata.check_in_time.trim()
      ? dto.metadata.check_in_time.trim()
      : undefined;
  const checkOutTime =
    typeof dto.metadata?.check_out_time === 'string' && dto.metadata.check_out_time.trim()
      ? dto.metadata.check_out_time.trim()
      : undefined;
  const amenities = Array.isArray(dto.metadata?.amenities)
    ? (dto.metadata.amenities as unknown[])
        .map((a) => (typeof a === 'string' ? a.trim() : ''))
        .filter(Boolean)
        .slice(0, 8)
    : undefined;
  const rawOverviewRole =
    typeof dto.metadata?.overview_role === 'string' ? dto.metadata.overview_role.trim().toLowerCase() : '';
  const overviewRole: Stop['overviewRole'] =
    rawOverviewRole === 'outbound_flight' ||
    rawOverviewRole === 'return_flight' ||
    rawOverviewRole === 'hotel_booking'
      ? rawOverviewRole
      : undefined;
  const isFixedAnchor = Boolean(dto.metadata?.fixed_anchor);
  const isHotelCheckout = Boolean(dto.metadata?.is_hotel_checkout);
  const isLuggageDrop = Boolean(dto.metadata?.is_luggage_drop);
  const roomsCount =
    typeof dto.metadata?.rooms_count === 'number' && dto.metadata.rooms_count >= 1
      ? dto.metadata.rooms_count
      : undefined;
  const nights =
    typeof dto.metadata?.nights === 'number' && dto.metadata.nights >= 1
      ? dto.metadata.nights
      : undefined;
  const priceUnknown = Boolean(dto.metadata?.price_unknown);
  const priceUnit =
    typeof dto.metadata?.price_unit === 'string' && dto.metadata.price_unit.trim()
      ? dto.metadata.price_unit.trim()
      : undefined;
  const checkInOutIsDefault =
    typeof dto.metadata?.check_in_out_is_default === 'boolean'
      ? dto.metadata.check_in_out_is_default
      : undefined;
  const hotelPhone =
    typeof dto.metadata?.phone === 'string' && dto.metadata.phone.trim()
      ? dto.metadata.phone.trim()
      : undefined;

  const groupSize = options?.groupSize && options.groupSize > 1 ? options.groupSize : 1;
  const hotelCandMetaMap =
    dto.metadata?.hotel_candidates_meta && typeof dto.metadata.hotel_candidates_meta === 'object'
      ? (dto.metadata.hotel_candidates_meta as Record<string, Record<string, unknown>>)
      : undefined;

  const formattedStopCost = formatCategoryCostVnd(dto.estimated_cost, {
    category,
    overviewRole,
    isHotelCheckout,
    isLuggageDrop,
    priceUnknown,
    priceUnit,
    nights,
    roomsCount,
    groupSize,
  });

  return {
    id: dto.id,
    dayNumber: dto.day_number,
    time: formatTimeRange(dto.start_time, dto.end_time),
    name: dto.place_name,
    slotTitle,
    category,
    categoryTag: category,
    categoryColor: 'bg-navy text-pureWhite',
    transportMode: dto.transport_mode || undefined,
    checkInTime,
    checkOutTime,
    amenities,
    address: dto.address || '',
    lat: typeof dto.lat === 'number' && Number.isFinite(dto.lat) ? dto.lat : 0,
    lng: typeof dto.lng === 'number' && Number.isFinite(dto.lng) ? dto.lng : 0,
    cost: formattedStopCost,
    desc: dto.note || dto.change_reason || '',
    status,
    isSlotConfirmed: isConfirmed,
    isFixedAnchor,
    isHotelCheckout,
    isLuggageDrop,
    overviewRole,
    roomsCount,
    nights,
    priceUnknown,
    priceUnit,
    checkInOutIsDefault,
    hotelPhone,
    selectedCandidateId: dto.selected_candidate_id || undefined,
    votesUp: dto.up_votes || 0,
    votesDown: dto.down_votes || 0,
    hearts: 0,
    voters: [],
    transitFromPrev:
      distKm > 0
        ? {
            distance: `${Number(distKm.toFixed(2))} km`,
            duration: `${dto.transit_duration_minutes || Math.round(distKm * 12)} phút`,
            mode: formatTransportMode(dto.transport_mode),
            haversineOk: distKm <= 2.5,
          }
        : null,
    image: photoUrl,
    dishes: dto.recommended_dishes?.map((d) => ({
      name: d.dish_name,
      price: formatCostVnd(d.estimated_price),
      note: d.tags?.join(' · ') || '',
    })),
    candidates: dto.candidate_options?.map((c) => {
      const cCat = (c.category || category).toUpperCase();
      const candMeta =
        hotelCandMetaMap?.[c.candidate_id] ||
        (c.place_ref_id ? hotelCandMetaMap?.[c.place_ref_id] : undefined);
      const cPriceUnknown = Boolean(candMeta?.price_unknown);
      const cNights =
        typeof candMeta?.nights === 'number' && candMeta.nights >= 1
          ? candMeta.nights
          : nights;
      const cRooms =
        typeof candMeta?.rooms_count === 'number' && candMeta.rooms_count >= 1
          ? candMeta.rooms_count
          : roomsCount;
      const cCost = formatCategoryCostVnd(c.estimated_cost, {
        category: cCat,
        overviewRole,
        priceUnknown: cPriceUnknown,
        priceUnit,
        nights: cNights,
        roomsCount: cRooms,
        groupSize,
      });
      return {
        id: c.candidate_id,
        name: c.place_name,
        categoryTag: c.category || category,
        categoryColor: 'bg-navy text-pureWhite',
        address: c.address || dto.address || '',
        cost: cCost,
        image: c.image_url || photoUrl,
        desc: c.description || '',
        lat:
          typeof c.lat === 'number' && Number.isFinite(c.lat)
            ? c.lat
            : typeof dto.lat === 'number' && Number.isFinite(dto.lat)
              ? dto.lat
              : 0,
        lng:
          typeof c.lng === 'number' && Number.isFinite(c.lng)
            ? c.lng
            : typeof dto.lng === 'number' && Number.isFinite(dto.lng)
              ? dto.lng
              : 0,
        votes: Array.isArray(c.votes) ? c.votes.map(String) : [],
        hearts: Array.isArray(c.votes) ? c.votes.length : 0,
      };
    }),
    backupPool: dto.backup_options?.map((b) => {
      const matchedCandidate = dto.candidate_options?.find(
        (c) =>
          (b.place_ref_id && c.place_ref_id === b.place_ref_id) ||
          c.place_name.trim().toLowerCase() === b.place_name.trim().toLowerCase()
      );
      const rawAddress = (b.address || matchedCandidate?.address || '').trim();
      const rawLat =
        typeof b.lat === 'number' && Number.isFinite(b.lat) && b.lat !== 0
          ? b.lat
          : typeof matchedCandidate?.lat === 'number' &&
              Number.isFinite(matchedCandidate.lat) &&
              matchedCandidate.lat !== 0
            ? matchedCandidate.lat
            : 0;
      const rawLng =
        typeof b.lng === 'number' && Number.isFinite(b.lng) && b.lng !== 0
          ? b.lng
          : typeof matchedCandidate?.lng === 'number' &&
              Number.isFinite(matchedCandidate.lng) &&
              matchedCandidate.lng !== 0
            ? matchedCandidate.lng
            : 0;
      return {
        placeRefId: b.place_ref_id || undefined,
        name: b.place_name,
        address: rawAddress,
        reason:
          typeof b.distance_km === 'number' && b.distance_km > 0
            ? `Phương án dự phòng · Cách điểm gốc ~${b.distance_km} km`
            : 'Phương án dự phòng gần khu vực này',
        lat: rawLat,
        lng: rawLng,
        cost: formatCategoryCostVnd(b.estimated_cost, {
          category: b.category || category,
          groupSize,
        }),
      };
    }),
  };
}

export function mapEventDtoToTripEvent(raw: EventResponse | TripEvent): TripEvent {
  // If already shaped as frontend TripEvent (e.g. from MSW or local cache), return directly
  if ('title' in raw && 'day1Stops' in raw && Array.isArray(raw.members)) {
    return raw;
  }

  const dto = raw as EventResponse;
  const destination = dto.destination || dto.location || '';
  const start = dto.start_date ? dto.start_date.slice(0, 10) : '';
  const end = dto.end_date ? dto.end_date.slice(0, 10) : '';
  let computedDuration = '';
  if (start && end) {
    const diffDays = Math.max(
      1,
      Math.round((new Date(end).getTime() - new Date(start).getTime()) / 86400_000) + 1
    );
    computedDuration = diffDays > 1 ? `${diffDays} ngày ${diffDays - 1} đêm` : '1 ngày';
  } else if (dto.scope === 'DAY_HANGOUT') {
    computedDuration = '1 ngày';
  }
  const mappedPolicy =
    dto.invite_policy === 'FRIENDS_AUTO'
      ? 'FRIENDS_AUTO'
      : dto.invite_policy === 'INSTANT' || dto.invite_policy === 'OPEN_FRIENDS'
        ? 'OPEN_FRIENDS'
        : 'APPROVAL_REQUIRED';

  return {
    id: dto.id,
    inviteCode: dto.invite_code || undefined,
    title: dto.name,
    destination,
    startDate: start,
    endDate: end,
    duration: computedDuration,
    scope: dto.scope || 'VACATION',
    coverImage: '/assets/img/trip-default-cover.jpg',
    status: dto.final_locked ? 'FINALIZED' : 'PLANNING',
    invitePolicy: mappedPolicy,
    createdBy: dto.created_by || null,
    myRole: dto.my_role ? mapEventRoleToMemberRole(dto.my_role) : undefined,
    memberCount: typeof dto.member_count === 'number' ? dto.member_count : undefined,
    members: [],
    joinRequests: [],
    planStage: dto.final_locked ? 'finalized' : dto.macro_locked ? 'detailed' : 'empty',
    selectedProposalKey: 'A',
    planVersionLabel: dto.final_locked ? 'Bản 2 · Đã khóa' : 'Bản 1',
    isFinalLocked: Boolean(dto.final_locked),
    day1Stops: [],
    day2Stops: [],
    day3Stops: [],
    messages: [],
    checklist: [],
    memories: [],
    ratings: [],
  };
}
