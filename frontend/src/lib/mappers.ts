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

function formatTimeRange(start?: string | null, end?: string | null): string {
  const fmt = (val?: string | null) => {
    if (!val) return '';
    if (val.includes('T')) return val.slice(11, 16);
    return val.slice(0, 5);
  };
  return [fmt(start), fmt(end)].filter(Boolean).join(' - ') || '09:00';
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
    time: dto.created_at ? dto.created_at.slice(11, 16) : 'Vừa xong',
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

export function mapStopDtoToStop(dto: PlanStopResponse): Stop {
  const category = dto.category || 'ATTRACTION';
  const photoUrl =
    typeof dto.metadata?.photo_url === 'string' ? dto.metadata.photo_url : undefined;
  const distKm = dto.transit_distance_km ?? 0;

  return {
    id: dto.id,
    time: formatTimeRange(dto.start_time, dto.end_time),
    name: dto.place_name,
    category,
    categoryTag: category,
    categoryColor: 'bg-navy text-pureWhite',
    address: dto.address || '',
    lat: dto.lat ?? 15.8801,
    lng: dto.lng ?? 108.338,
    cost: dto.estimated_cost ? `${dto.estimated_cost}đ` : 'Miễn phí',
    desc: dto.note || dto.change_reason || '',
    status: (dto.stop_status as Stop['status']) || 'VOTING_OPEN',
    votesUp: dto.up_votes || 0,
    votesDown: dto.down_votes || 0,
    hearts: 0,
    voters: [],
    transitFromPrev:
      distKm > 0
        ? {
            distance: `${distKm} km`,
            duration: `${dto.transit_duration_minutes || Math.round(distKm * 12)} phút`,
            mode: dto.transport_mode || 'WALKING',
            haversineOk: distKm <= 2.5,
          }
        : null,
    image: photoUrl,
    dishes: dto.recommended_dishes?.map((d) => ({
      name: d.dish_name,
      price: d.estimated_price || '',
      note: d.tags?.join(' · ') || '',
    })),
    candidates: dto.candidate_options?.map((c) => ({
      id: c.candidate_id,
      name: c.place_name,
      categoryTag: c.category || category,
      categoryColor: 'bg-navy text-pureWhite',
      address: c.address || dto.address || '',
      cost: c.estimated_cost ? `${c.estimated_cost}đ` : 'Miễn phí',
      image: c.image_url || photoUrl,
      desc: c.description || '',
      lat: c.lat ?? dto.lat ?? 15.8801,
      lng: c.lng ?? dto.lng ?? 108.338,
      votes: [],
      hearts: 0,
    })),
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
