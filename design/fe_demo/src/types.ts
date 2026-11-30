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

export interface Stop {
  id: string;
  name: string;
  time: string;
  category: string;
  categoryTag: string;
  categoryColor: string;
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
  agentUpdateNote?: string;
}

export interface ProposalOption {
  key: string;
  title: string;
  tag: string;
  image?: string;
  stopsCount?: number;
  highlights?: string[];
  daysOverview?: { day: number; title: string; desc: string }[];
  estCost: string;
  totalTripEst?: string;
  vibe: string;
  votes?: string[];
}

export interface FilterValidation {
  location: string;
  duration: string;
  budget: string;
  constraints: string[];
}

export interface PlanVersionSnapshot {
  version: string;
  stageLabel: string;
  status: 'VOTING' | 'FINALIZED' | 'ONGOING';
  createdAt: string;
  note: string;
  day1Summary: { name: string; time: string; status: StopStatus }[];
  skippedNames?: string[];
  adaptedNames?: string[];
  rejectedCandidates?: string[];
}

export interface PlanningLaunchPayload {
  destination: string;
  duration: string;
  scope: TripScope;
  vibe: string;
}

export interface ChatMessage {
  id: number;
  sender: 'user' | 'concierge' | 'friend';
  name: string;
  time: string;
  text: string;
  avatarColor?: string;
  isSystemEvent?: boolean;
  filterValidation?: FilterValidation;
  options?: ProposalOption[];
  actionType?: 'rain-swap' | 'filter-retry';
  actionText?: string;
}

export interface ChecklistItem {
  id: number;
  text: string;
  category: string;
  assignedTo: string;
  done: boolean;
}
