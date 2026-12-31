export type TripScope = 'VACATION' | 'DAY_HANGOUT';

export type DestinationRegion = 'vietnam' | 'asean' | 'world';

export interface Destination {
  id: string;
  name: string;
  province: string;
  country: string;
  region: DestinationRegion;
  coords: string;
  tag: string;
  tilt: string;
  image: string;
  srcset?: string;
  width?: number;
  height?: number;
  alt?: string;
  postmark: string;
  desc: string;
  suggestedDuration?: string;
  suggestedScope?: TripScope;
}

export interface Dish {
  name: string;
  price: string;
  note: string;
}

export interface TransitInfo {
  distance: string;
  duration: string;
  mode: string;
  haversineOk: boolean;
}

export interface BackupOption {
  placeRefId?: string;
  name: string;
  address: string;
  reason: string;
  lat: number;
  lng: number;
  image?: string;
  cost?: string;
  isIndoorBackup?: boolean;
}

export type StopStatus =
  | 'INITIAL_PROPOSED'
  | 'VOTING_OPEN'
  | 'SELECTED_AFTER_VOTE'
  | 'FINALIZED_LOCKED'
  | 'ONGOING_ACTIVE'
  | 'ADAPTED_ON_TRIP'
  | 'SKIPPED_ON_TRIP';

export interface StopCandidate {
  id: string;
  name: string;
  categoryTag: string;
  categoryColor: string;
  address: string;
  cost: string;
  image?: string;
  desc: string;
  lat: number;
  lng: number;
  matchedDesire?: { member: string; desire: string };
  votes: string[];
  dislikes?: string[];
  hearts: number;
  dishes?: Dish[];
  isIndoorBackup?: boolean;
}

export interface FlightSelection {
  fromCity: string;
  toAirport: string;
  departDate: string;
  returnDate: string;
  departFlight: string;
  returnFlight: string;
  estPrice: string;
}

export interface HotelSelection {
  name: string;
  area: string;
  distanceToCenter: string;
  checkIn: string;
  checkOut: string;
  pricePerNight: string;
  perPersonEst: string;
  amenities: string[];
}

export interface AgentFlightOption {
  id: string;
  airline: string;
  code: string;
  route: string;
  departTime: string;
  returnTime: string;
  price: string;
  note: string;
}

export interface AgentHotelOption {
  id: string;
  name: string;
  area: string;
  distance: string;
  pricePerNight: string;
  perPersonEst: string;
  note: string;
  amenities: string[];
}

export interface UserProfile {
  fullName: string;
  shortName: string;
  email: string;
  avatar?: string;
  coverUrl?: string;
  bio?: string;
  quote?: string;
  interests?: string[];
  photos?: string[];
  homeCity: string;
  emergencyContact: string;
  dietaryTags: string[];
  pacePreference: 'Nhẹ nhàng (đi bộ gần)' | 'Vừa phải' | 'Khám phá nhiều điểm';
  transportPreference: 'Đi bộ & Xe nhóm' | 'Xe máy thuê' | 'Phương tiện công cộng';
  defaultBudget: string;
}

export type InvitePolicy = 'FRIENDS_AUTO' | 'APPROVAL_REQUIRED' | 'OPEN_FRIENDS';
export type FriendRequestPolicy = 'MANUAL_CONFIRM' | 'AUTO_IN_ROOM' | 'NO_NEW_REQUESTS';
export type PlanTier = 'free' | 'vip' | 'team';
export type PaymentGatewayId = 'vietqr' | 'momo' | 'vnpay' | 'card';

export interface BillingTransaction {
  id: string;
  title: string;
  type: 'vip_plan' | 'token_pack' | 'pay_as_you_go';
  amountVnd: number;
  tokensAdded: number;
  gateway: PaymentGatewayId;
  status: 'success' | 'pending';
  createdAt: string;
}

export interface WalletState {
  planTier: PlanTier;
  tokenBalance: number;
  monthlyUsedTokens: number;
  payAsYouGoEnabled: boolean;
  payAsYouGoCapVnd: number;
  autoTopUpAmountVnd: number;
  preferredGateway: PaymentGatewayId;
  transactions: BillingTransaction[];
}

export interface AppSettings {
  showAgentTrace: boolean;
  showAllPlanDetails: boolean;
  weatherRainAlert: boolean;
  joinRequestAlert: boolean;
  defaultInvitePolicy: InvitePolicy;
  friendRequestPolicy: FriendRequestPolicy;
  currencyLabel: 'VND (đ)' | 'USD ($)';
  distanceUnit: 'km & phút đi bộ';
  defaultExportFormat: 'Tệp lịch (.ics)' | 'Tài liệu PDF';
}

export interface Stop {
  id: string;
  dayNumber?: number;
  name: string;
  slotTitle?: string;
  time: string;
  category: string;
  categoryTag: string;
  categoryColor: string;
  transportMode?: string;
  checkInTime?: string;
  checkOutTime?: string;
  amenities?: string[];
  address: string;
  cost: string;
  image?: string;
  desc: string;
  lat: number;
  lng: number;
  transitFromPrev?: TransitInfo | null;
  votesUp: number;
  votesDown: number;
  hearts: number;
  voters: string[];
  isHero?: boolean;
  isSwapped?: boolean;
  status?: StopStatus;
  replacedFromName?: string;
  adaptationReason?: string;
  backupOption?: BackupOption;
  backupPool?: BackupOption[];
  dishes?: Dish[];
  suggestedBy?: string;
  matchedDesire?: { member: string; desire: string };
  candidates?: StopCandidate[];
  selectedCandidateId?: string;
  isSlotConfirmed?: boolean;
  isFixedAnchor?: boolean;
  isHotelCheckout?: boolean;
  isLuggageDrop?: boolean;
  overviewRole?: 'outbound_flight' | 'return_flight' | 'hotel_booking';
  roomsCount?: number;
  nights?: number;
  priceUnknown?: boolean;
  priceUnit?: string;
  checkInOutIsDefault?: boolean;
  hotelPhone?: string;
  agentUpdateNote?: string;
}

export interface MacroDayThemeOption {
  id: string;
  themeTitle: string;
  mainMission: string;
  votes: string[];
  dislikes?: string[];
}

export interface ProposalDayPlan {
  day: number;
  title: string;
  desc: string;
  themeOptions?: MacroDayThemeOption[];
  selectedThemeId?: string;
}

export interface ProposalOption {
  key: string;
  title: string;
  tag: string;
  image?: string;
  stopsCount?: number;
  highlights?: string[];
  daysOverview?: ProposalDayPlan[];
  estCost: string;
  totalTripEst?: string;
  vibe: string;
  votes?: string[];
  dislikes?: string[];
}

export interface FilterValidation {
  location: string;
  duration: string;
  budget: string;
  constraints: string[];
}

export interface PlanHistoryCandidateVote {
  id: string;
  name: string;
  voters: string[];
  votesCount: number;
  isSelected: boolean;
  cost?: string;
  address?: string;
}

export interface PlanHistoryStopItem {
  id?: string;
  name: string;
  time: string;
  status: StopStatus;
  upVotes?: number;
  candidates?: PlanHistoryCandidateVote[];
}

export interface PlanVersionSnapshot {
  version: string;
  stageLabel: string;
  status: 'VOTING' | 'FINALIZED' | 'ONGOING';
  createdAt: string;
  note: string;
  day1Summary: PlanHistoryStopItem[];
  skippedNames?: string[];
  adaptedNames?: string[];
  rejectedCandidates?: string[];
}

export interface PlanningLaunchPayload {
  title?: string;
  destination: string;
  startDate?: string;
  endDate?: string;
  duration: string;
  scope: TripScope;
  vibe: string;
  invitePolicy?: InvitePolicy;
}

export interface ChatReplyRef {
  id: string;
  role?: string;
  authorName: string;
  preview: string;
}

export interface PrepState {
  dest: string;
  days: string;
  availableWindow: string;
  budget: string;
  budgetMode?: 'per_person' | 'total';
  groupSize?: number;
  originCity?: string;
  transitMode?: '' | 'FLIGHT' | 'TRAIN' | 'INTERCITY_BUS' | 'NONE';
  isTransitPrebooked?: boolean;
  outboundTimeWindow?: string;
  returnTimeWindow?: string;
  flightTripType?: '' | 'ROUND_TRIP' | 'ONE_WAY';
  preferredAirline?: string;
  roomsCount?: number;
  hotelPreference?: string;
  isHotelPrebooked?: boolean;
  theme: string;
}

export interface ChatMessage {
  id: number;
  remoteId?: string;
  clientMsgId?: string;
  sender: 'user' | 'concierge' | 'friend';
  name: string;
  time: string;
  text: string;
  replyTo?: ChatReplyRef;
  avatarColor?: string;
  isSystemEvent?: boolean;
  agentTrace?: string[];
  filterValidation?: FilterValidation;
  options?: ProposalOption[];
  flightOptions?: AgentFlightOption[];
  hotelOptions?: AgentHotelOption[];
  actionType?: 'rain-swap' | 'filter-retry';
  actionText?: string;
}

export interface ChecklistItem {
  id: number;
  remoteId?: string;
  text: string;
  category: string;
  assignedTo: string;
  done: boolean;
}

export type MemberRole = 'host' | 'member';

export interface FriendContact {
  id: string;
  name: string;
  note?: string;
  mutualCount?: number;
  status: 'accepted' | 'pending_incoming' | 'pending_outgoing';
  requestedAt?: string;
  online?: boolean;
}

export interface RoomMember {
  id: string;
  userId?: string;
  name: string;
  role: MemberRole;
  note?: string;
  joinedAt: string;
}

export interface JoinRequest {
  id: string;
  name: string;
  note: string;
  requestedAt: string;
  status: 'pending' | 'approved' | 'rejected';
}

export interface MemoryComment {
  id: string;
  author: string;
  text: string;
  time: string;
}

export interface TripMemoryPost {
  id: string;
  title?: string;
  locationArea?: string;
  rating?: number;
  author: string;
  stopName: string;
  dayLabel: string;
  caption: string;
  image: string;
  createdAt: string;
  likes: string[];
  comments: MemoryComment[];
}

export interface TripSatisfactionVote {
  id: string;
  member: string;
  rating: number;
  favoriteStop: string;
  review: string;
  time: string;
}

export interface TripEvent {
  id: string;
  inviteCode?: string;
  title: string;
  destination: string;
  startDate: string;
  endDate: string;
  duration: string;
  scope: TripScope;
  coverImage: string;
  status: 'PLANNING' | 'FINALIZED' | 'COMPLETED';
  invitePolicy: InvitePolicy;
  createdBy?: string | null;
  myRole?: MemberRole;
  memberCount?: number;
  members: RoomMember[];
  joinRequests: JoinRequest[];
  planStage: 'empty' | 'proposals' | 'detailed' | 'finalized';
  selectedProposalKey: string;
  planVersionLabel: string;
  isFinalLocked: boolean;
  flightInfo?: FlightSelection;
  hotelInfo?: HotelSelection;
  day1Stops: Stop[];
  day2Stops: Stop[];
  day3Stops: Stop[];
  messages: ChatMessage[];
  checklist: ChecklistItem[];
  memories: TripMemoryPost[];
  ratings: TripSatisfactionVote[];
}
