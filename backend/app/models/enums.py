import enum


class SystemRole(str, enum.Enum):
    USER = "USER"
    ADMIN = "ADMIN"

class EventType(str, enum.Enum):
    TRAVEL = "TRAVEL"
    DINING = "DINING"
    HANGOUT = "HANGOUT"
    ENTERTAINMENT = "ENTERTAINMENT"
    SIGHTSEEING = "SIGHTSEEING"
    CUSTOM = "CUSTOM"

class EventScope(str, enum.Enum):
    DAY_HANGOUT = "DAY_HANGOUT"
    VACATION = "VACATION"

class BudgetTier(str, enum.Enum):
    BUDGET = "BUDGET"
    MODERATE = "MODERATE"
    LUXURY = "LUXURY"

class TimeSlot(str, enum.Enum):
    MORNING = "MORNING"
    AFTERNOON = "AFTERNOON"
    EVENING = "EVENING"

class EventRole(str, enum.Enum):
    HOST = "HOST"
    OWNER = "HOST"
    MEMBER = "MEMBER"
    VIEWER = "VIEWER"

class PlanStatus(str, enum.Enum):
    INITIAL = "INITIAL"
    DRAFT = "DRAFT"
    VOTING = "VOTING"
    FINALIZED = "FINALIZED"
    CONFIRMED = "CONFIRMED"
    ONGOING = "ONGOING"
    COMPLETED = "COMPLETED"
    ARCHIVED = "ARCHIVED"

class StopStatus(str, enum.Enum):
    INITIAL_PROPOSED = "INITIAL_PROPOSED"        # AI mới đề xuất ở Phase 1, chưa mở vote
    VOTING_OPEN = "VOTING_OPEN"                  # Đang mở cho thành viên bấm vote/like
    SELECTED_AFTER_VOTE = "SELECTED_AFTER_VOTE"  # Đã được Host chốt sau vote hoặc auto-lock
    REJECTED_IN_VOTE = "REJECTED_IN_VOTE"        # Bị loại khi swap sang phương án dự phòng (TASK-305)
    FINALIZED_LOCKED = "FINALIZED_LOCKED"        # Đã chốt cứng trong bản Plan v2 FINALIZED (TASK-306)
    ONGOING_ACTIVE = "ONGOING_ACTIVE"            # Điểm dừng bình thường trên bản v3 đang đi thực tế
    ADAPTED_ON_TRIP = "ADAPTED_ON_TRIP"          # Điểm mới được thêm thế chỗ khi gặp sự cố (TASK-307)
    SKIPPED_ON_TRIP = "SKIPPED_ON_TRIP"          # Điểm cũ bị bỏ qua giữa chuyến khi adapt (TASK-307)
    COMPLETED = "COMPLETED"                      # Đã đi xong điểm dừng này trong thực tế

class TransportMode(str, enum.Enum):
    WALKING = "WALKING"
    MOTORBIKE = "MOTORBIKE"
    TAXI_GRAB = "TAXI_GRAB"
    CAR = "CAR"
    BUS = "BUS"
    TRAIN = "TRAIN"
    FLIGHT = "FLIGHT"
    BOAT = "BOAT"
    OTHER = "OTHER"

class AuthProvider(str, enum.Enum):
    LOCAL = "LOCAL"
    GOOGLE = "GOOGLE"
    FACEBOOK = "FACEBOOK"

class UserStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"

class StopCategory(str, enum.Enum):
    ATTRACTION = "ATTRACTION"
    RESTAURANT = "RESTAURANT"
    CAFE = "CAFE"
    HOTEL = "HOTEL"
    ENTERTAINMENT = "ENTERTAINMENT"
    TRANSPORT = "TRANSPORT"
    SHOPPING = "SHOPPING"
    OTHER = "OTHER"

class VoteValue(str, enum.Enum):
    UP = "UP"
    DOWN = "DOWN"
    NEUTRAL = "NEUTRAL"

class InvitationStatus(str, enum.Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    EXPIRED = "EXPIRED"

class InvitePolicy(str, enum.Enum):
    FRIENDS_AUTO = "FRIENDS_AUTO"
    INSTANT = "INSTANT"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"

class ChatRole(str, enum.Enum):
    USER = "USER"
    AI = "AI"
    SYSTEM = "SYSTEM"
    ASSISTANT = "AI"


class ChatMessageType(str, enum.Enum):
    CHAT = "CHAT"
    PREP_FORM = "PREP_FORM"
    AGENT_QA = "AGENT_QA"
    AGENT_TRIGGER = "AGENT_TRIGGER"
    SYSTEM = "SYSTEM"