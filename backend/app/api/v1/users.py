from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.event import EventMember
from app.models.friendship import Friendship
from app.models.user import User
from app.models.user_post import UserPost
from app.schemas.user import (
    PublicUserProfileResponse,
    UserPostCreate,
    UserPostResponse,
    UserProfileUpdate,
    UserResponse,
)
from app.services.user_service import UserService


router = APIRouter(prefix="/users", tags=["users"])


def _user_friend_code(uid: str) -> str:
    return f"TMU-{uid.replace('-', '')[:6].upper()}"


def _serialize_user_post(post: UserPost, author: Optional[User]) -> UserPostResponse:
    return UserPostResponse(
        id=post.id,
        user_id=post.user_id,
        author_name=author.full_name if author else "Thành viên",
        author_avatar=author.avatar_url if author else None,
        content=post.content,
        image_url=post.image_url,
        location=post.location,
        likes=[str(x) for x in (post.likes_json or [])],
        created_at=post.created_at,
    )


# Trả về thông tin chi tiết của user đã xác thực qua Bearer JWT.
@router.get("/me", response_model=UserResponse, summary="Lấy hồ sơ người dùng hiện tại")
async def get_profile(current_user: User = Depends(get_current_user)):
    return current_user


# Cập nhật họ tên, avatar_url, dietary_preferences, bio, quote, cover_url, interests, photos cho user hiện tại.
@router.patch("/me", response_model=UserResponse, summary="Cập nhật hồ sơ cá nhân")
async def update_profile(
    profile_in: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await UserService(db).update_profile(current_user, profile_in)


@router.get(
    "/{target_user_id}/profile",
    response_model=PublicUserProfileResponse,
    summary="Xem hồ sơ chi tiết (bio, quote, sở thích, ảnh, bài viết) của người dùng",
)
async def get_public_user_profile(
    target_user_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    target_user = (
        await db.execute(select(User).where(User.id == target_user_id))
    ).scalar_one_or_none()
    if target_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy người dùng.",
        )

    prefs = (
        target_user.dietary_preferences
        if isinstance(target_user.dietary_preferences, dict)
        else {}
    )
    posts_rows = (
        await db.execute(
            select(UserPost)
            .where(UserPost.user_id == target_user.id)
            .order_by(UserPost.created_at.desc())
        )
    ).scalars().all()

    friend_count = int(
        (
            await db.execute(
                select(func.count(Friendship.id)).where(
                    Friendship.status == "accepted",
                    or_(
                        Friendship.requester_id == target_user.id,
                        Friendship.addressee_id == target_user.id,
                    ),
                )
            )
        ).scalar()
        or 0
    )
    trips_count = int(
        (
            await db.execute(
                select(func.count(EventMember.id)).where(EventMember.user_id == target_user.id)
            )
        ).scalar()
        or 0
    )

    friendship_status = "self" if target_user.id == current_user.id else "none"
    if target_user.id != current_user.id:
        rel = (
            await db.execute(
                select(Friendship).where(
                    or_(
                        (Friendship.requester_id == current_user.id)
                        & (Friendship.addressee_id == target_user.id),
                        (Friendship.requester_id == target_user.id)
                        & (Friendship.addressee_id == current_user.id),
                    )
                )
            )
        ).scalar_one_or_none()
        if rel:
            if rel.status == "accepted":
                friendship_status = "accepted"
            elif rel.status == "pending":
                friendship_status = (
                    "pending_out" if rel.requester_id == current_user.id else "pending_in"
                )

    return PublicUserProfileResponse(
        id=target_user.id,
        friend_code=_user_friend_code(target_user.id),
        full_name=target_user.full_name,
        email=target_user.email,
        avatar_url=target_user.avatar_url,
        cover_url=prefs.get("cover_url"),
        bio=prefs.get("bio"),
        quote=prefs.get("quote"),
        interests=list(prefs.get("interests") or []),
        dietary_tags=list(prefs.get("tags") or []),
        photos=list(prefs.get("photos") or []),
        posts=[_serialize_user_post(p, target_user) for p in posts_rows],
        friendship_status=friendship_status,
        friend_count=friend_count,
        trips_count=trips_count,
    )


@router.post(
    "/me/posts",
    response_model=UserPostResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Đăng bài viết cá nhân lên trang hồ sơ",
)
async def create_my_post(
    payload: UserPostCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    post = UserPost(
        user_id=current_user.id,
        content=payload.content.strip(),
        image_url=payload.image_url,
        location=payload.location.strip() if payload.location else None,
        likes_json=[],
    )
    db.add(post)
    await db.commit()
    await db.refresh(post)
    return _serialize_user_post(post, current_user)


@router.delete(
    "/me/posts/{post_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Xóa bài viết cá nhân của mình",
)
async def delete_my_post(
    post_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    post = (
        await db.execute(
            select(UserPost).where(UserPost.id == post_id, UserPost.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài viết hoặc bạn không có quyền xóa.",
        )
    await db.delete(post)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/posts/{post_id}/like",
    response_model=UserPostResponse,
    summary="Thích hoặc bỏ thích bài viết cá nhân",
)
async def toggle_like_user_post(
    post_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    post = (await db.execute(select(UserPost).where(UserPost.id == post_id))).scalar_one_or_none()
    if post is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy bài viết.",
        )
    likes = [str(x) for x in (post.likes_json or [])]
    if current_user.id in likes:
        likes = [x for x in likes if x != current_user.id]
    else:
        likes.append(current_user.id)
    post.likes_json = likes
    await db.commit()
    await db.refresh(post)
    author = (await db.execute(select(User).where(User.id == post.user_id))).scalar_one_or_none()
    return _serialize_user_post(post, author)
