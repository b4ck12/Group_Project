"""
Friends Network API Router (TASK-216).
CRUD bạn bè, gửi/chấp nhận/từ chối lời mời kết bạn, tìm kiếm & lọc trạng thái.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_user_id
from app.core.database import get_db
from app.core.sanitization import escape_like
from app.models.friendship import Friendship
from app.models.user import User
from app.schemas.friendship import FriendRequestCreate, FriendResponse
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(prefix="/friends", tags=["friends"])


def _user_friend_code(uid: str) -> str:
    return f"TMU-{uid.replace('-', '')[:6].upper()}"


@router.get(
    "/search",
    summary="Tìm kiếm người dùng theo tên, email hoặc mã kết bạn (như FB/game)",
)
async def search_users_for_friends(
    q: str = Query(..., min_length=1, max_length=100),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    raw = q.strip()
    low = raw.lower()
    clean_code = low.replace("tmu-", "").replace("-", "")
    escaped_raw = escape_like(raw)
    escaped_code = escape_like(clean_code)

    users = (
        (
            await db.execute(
                select(User)
                .where(
                    User.id != user_id,
                    or_(
                        User.full_name.ilike(f"%{escaped_raw}%", escape="\\"),
                        User.email.ilike(f"%{escaped_raw}%", escape="\\"),
                        User.id.ilike(f"{escaped_code}%", escape="\\"),
                    ),
                )
                .limit(12)
            )
        )
        .scalars()
        .all()
    )

    if not users:
        return []

    target_ids = [u.id for u in users]
    existing_rows = (
        (
            await db.execute(
                select(Friendship).where(
                    or_(
                        and_(
                            Friendship.requester_id == user_id,
                            Friendship.addressee_id.in_(target_ids),
                        ),
                        and_(
                            Friendship.addressee_id == user_id,
                            Friendship.requester_id.in_(target_ids),
                        ),
                    )
                )
            )
        )
        .scalars()
        .all()
    )

    rel_by_other: Dict[str, str] = {}
    for row in existing_rows:
        other = row.addressee_id if row.requester_id == user_id else row.requester_id
        if not other:
            continue
        if row.status == "accepted":
            rel_by_other[other] = "accepted"
        elif row.status == "pending":
            rel_by_other[other] = "pending_out" if row.requester_id == user_id else "pending_in"

    return [
        {
            "id": u.id,
            "friend_code": _user_friend_code(u.id),
            "full_name": u.full_name,
            "email": u.email,
            "avatar_url": u.avatar_url,
            "bio": (
                (u.dietary_preferences or {}).get("bio")
                if isinstance(u.dietary_preferences, dict)
                else None
            ),
            "quote": (
                (u.dietary_preferences or {}).get("quote")
                if isinstance(u.dietary_preferences, dict)
                else None
            ),
            "interests": (
                list((u.dietary_preferences or {}).get("interests") or [])
                if isinstance(u.dietary_preferences, dict)
                else []
            ),
            "friendship_status": rel_by_other.get(u.id, "none"),
        }
        for u in users
    ]


def _serialize_friendship(
    row: Friendship,
    current_user_id: str,
    users_by_id: Dict[str, User],
) -> FriendResponse:
    is_requester = row.requester_id == current_user_id
    other_id = row.addressee_id if is_requester else row.requester_id
    other_user = users_by_id.get(other_id) if other_id else None

    if row.status == "accepted":
        ui_status = "accepted"
    elif row.status == "rejected":
        ui_status = "rejected"
    else:
        ui_status = "pending_out" if is_requester else "pending_in"

    return FriendResponse(
        id=row.id,
        name=(other_user.full_name if other_user else row.target_name) or "Bạn bè",
        email=(other_user.email if other_user else row.target_email) or "",
        avatar=other_user.avatar_url if other_user else None,
        status=ui_status,
        created_at=row.created_at,
    )


@router.get(
    "",
    response_model=List[FriendResponse],
    summary="Danh sách bạn bè và lời mời kết bạn",
)
async def list_friends(
    q: Optional[str] = Query(None, description="Tìm theo tên hoặc email"),
    status_filter: Optional[str] = Query(
        None,
        alias="status",
        description="Lọc theo trạng thái: accepted | pending_in | pending_out | rejected",
    ),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Friendship)
        .where(or_(Friendship.requester_id == user_id, Friendship.addressee_id == user_id))
        .order_by(Friendship.created_at.desc())
    )
    rows = (await db.execute(stmt)).scalars().all()

    other_ids = {
        row.addressee_id if row.requester_id == user_id else row.requester_id
        for row in rows
        if (row.addressee_id if row.requester_id == user_id else row.requester_id)
    }
    users_by_id: Dict[str, User] = {}
    if other_ids:
        u_rows = (await db.execute(select(User).where(User.id.in_(other_ids)))).scalars().all()
        users_by_id = {u.id: u for u in u_rows}

    query_low = q.strip().lower() if q and q.strip() else None
    wanted_status = (
        status_filter.strip().lower() if status_filter and status_filter.strip() else None
    )

    result: List[FriendResponse] = []
    for row in rows:
        item = _serialize_friendship(row, user_id, users_by_id)
        if wanted_status:
            if item.status != wanted_status:
                continue
        elif item.status == "rejected":
            # Mặc định ẩn các lời mời đã bị từ chối khỏi danh sách bạn bè hoạt động
            continue

        if query_low and query_low not in item.name.lower() and query_low not in item.email.lower():
            continue
        result.append(item)
    return result


@router.post(
    "/requests",
    response_model=FriendResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Gửi lời mời kết bạn",
)
async def create_friend_request(
    payload: FriendRequestCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    raw_target = (payload.email or payload.target or payload.name or "").strip()
    if not raw_target:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Vui lòng nhập email hoặc tên bạn bè.",
        )

    target_user: Optional[User] = None
    low_target = raw_target.lower()
    if low_target.startswith("tmu-"):
        prefix = escape_like(low_target.replace("tmu-", "").replace("-", ""))
        target_user = (
            await db.execute(select(User).where(User.id.ilike(f"{prefix}%", escape="\\")).limit(1))
        ).scalar_one_or_none()
    elif "@" in raw_target:
        target_user = (
            await db.execute(select(User).where(User.email == low_target))
        ).scalar_one_or_none()
    else:
        escaped_target = escape_like(raw_target)
        target_user = (
            await db.execute(
                select(User)
                .where(
                    or_(
                        User.id == raw_target,
                        User.full_name.ilike(f"%{escaped_target}%", escape="\\"),
                    )
                )
                .limit(1)
            )
        ).scalar_one_or_none()

    if target_user and target_user.id == user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể tự kết bạn với chính mình.",
        )

    users_by_id: Dict[str, User] = {target_user.id: target_user} if target_user else {}

    if target_user:
        # Kiểm tra trùng 2 chiều (A->B hoặc B->A)
        existing = (
            await db.execute(
                select(Friendship).where(
                    or_(
                        and_(
                            Friendship.requester_id == user_id,
                            Friendship.addressee_id == target_user.id,
                        ),
                        and_(
                            Friendship.requester_id == target_user.id,
                            Friendship.addressee_id == user_id,
                        ),
                    )
                )
            )
        ).scalar_one_or_none()

        if existing:
            if existing.status == "accepted":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Hai bạn đã là bạn bè.",
                )
            if existing.status == "pending":
                if existing.requester_id == user_id:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Đã gửi lời mời kết bạn trước đó.",
                    )
                # Đối phương đang gửi lời mời cho mình -> tự động chấp nhận luôn
                existing.status = "accepted"
                existing.updated_at = datetime.now(timezone.utc)
                await db.commit()
                await db.refresh(existing)
                return _serialize_friendship(existing, user_id, users_by_id)

            # Trước đó bị rejected -> cho phép gửi lại lời mời mới (bắt buộc chờ xác nhận)
            existing.requester_id = user_id
            existing.addressee_id = target_user.id
            existing.target_name = target_user.full_name
            existing.target_email = target_user.email
            existing.status = "pending"
            existing.updated_at = datetime.now(timezone.utc)
            await db.commit()
            await db.refresh(existing)
            return _serialize_friendship(existing, user_id, users_by_id)

    friendship = Friendship(
        requester_id=user_id,
        addressee_id=target_user.id if target_user else None,
        target_name=(
            target_user.full_name if target_user else (payload.name or raw_target.split("@")[0])
        ),
        target_email=(
            target_user.email if target_user else (raw_target if "@" in raw_target else None)
        ),
        status="pending" if target_user else "accepted",
    )
    db.add(friendship)
    await db.commit()
    await db.refresh(friendship)

    if target_user:
        await room_socket_manager.push_to_users(
            [user_id, target_user.id],
            "user:friends_updated",
            {"action": "requested", "friendship_id": friendship.id},
        )

    return _serialize_friendship(friendship, user_id, users_by_id)


@router.post(
    "/requests/{friendship_id}/accept",
    response_model=FriendResponse,
    summary="Chấp nhận lời mời kết bạn (chỉ người nhận)",
)
async def accept_friend_request(
    friendship_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    friendship = (
        await db.execute(select(Friendship).where(Friendship.id == friendship_id))
    ).scalar_one_or_none()
    if not friendship:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy lời mời kết bạn.",
        )

    if friendship.addressee_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ người nhận lời mời mới có quyền chấp nhận.",
        )

    if friendship.status == "rejected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Lời mời kết bạn đã bị từ chối trước đó.",
        )

    friendship.status = "accepted"
    friendship.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(friendship)

    other_user = (
        (
            await db.execute(select(User).where(User.id == friendship.requester_id))
        ).scalar_one_or_none()
        if friendship.requester_id
        else None
    )
    users_by_id = {other_user.id: other_user} if other_user else {}
    await room_socket_manager.push_to_users(
        [user_id, friendship.requester_id or ""],
        "user:friends_updated",
        {"action": "accepted", "friendship_id": friendship.id},
    )
    return _serialize_friendship(friendship, user_id, users_by_id)


@router.post(
    "/requests/{friendship_id}/reject",
    response_model=FriendResponse,
    summary="Từ chối lời mời kết bạn (chỉ người nhận)",
)
async def reject_friend_request(
    friendship_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    friendship = (
        await db.execute(select(Friendship).where(Friendship.id == friendship_id))
    ).scalar_one_or_none()
    if not friendship:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy lời mời kết bạn.",
        )

    if friendship.addressee_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ người nhận lời mời mới có quyền từ chối.",
        )

    if friendship.status == "accepted":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Không thể từ chối liên kết đã là bạn bè. Hãy dùng chức năng gỡ bạn bè.",
        )

    friendship.status = "rejected"
    friendship.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(friendship)

    other_user = (
        (
            await db.execute(select(User).where(User.id == friendship.requester_id))
        ).scalar_one_or_none()
        if friendship.requester_id
        else None
    )
    users_by_id = {other_user.id: other_user} if other_user else {}
    await room_socket_manager.push_to_users(
        [user_id, friendship.requester_id or ""],
        "user:friends_updated",
        {"action": "rejected", "friendship_id": friendship.id},
    )
    return _serialize_friendship(friendship, user_id, users_by_id)


@router.delete(
    "/{friendship_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Hủy lời mời hoặc gỡ bạn bè",
)
async def delete_friend(
    friendship_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    friendship = (
        await db.execute(select(Friendship).where(Friendship.id == friendship_id))
    ).scalar_one_or_none()
    if not friendship:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bạn bè.",
        )
    if friendship.requester_id != user_id and friendship.addressee_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn không có quyền xóa liên kết bạn bè này.",
        )

    other_uid = (
        friendship.addressee_id if friendship.requester_id == user_id else friendship.requester_id
    )
    await db.delete(friendship)
    await db.commit()
    await room_socket_manager.push_to_users(
        [user_id, other_uid or ""],
        "user:friends_updated",
        {"action": "deleted", "friendship_id": friendship_id},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
