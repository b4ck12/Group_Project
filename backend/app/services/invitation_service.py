from datetime import datetime, timedelta, timezone
import secrets
from typing import List, Optional
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import EventRole, InvitationStatus
from app.models.event import Event, EventMember
from app.models.invitation import Invitation
from app.models.user import User
from app.schemas.invitation import (
    EventMemberDetailResponse,
    InvitationAcceptResponse,
    InvitationCreate,
    InvitationResponse,
    InvitationUpdate,
)

def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

def _is_expired(invitation: Invitation, now: Optional[datetime] = None) -> bool:
    if invitation.status == InvitationStatus.EXPIRED:
        return True
    if invitation.expires_at is None:
        return False
    ref = now or datetime.now(timezone.utc)
    return _ensure_utc(invitation.expires_at) <= ref

def _build_member_detail(
    member: EventMember, user: Optional[User] = None
) -> EventMemberDetailResponse:
    return EventMemberDetailResponse(
        id=member.id,
        event_id=member.event_id,
        user_id=member.user_id,
        role=member.role,
        dietary_notes=member.dietary_notes,
        created_at=member.created_at,
        full_name=user.full_name if user else None,
        email=user.email if user else None,
        avatar_url=getattr(user, "avatar_url", None) if user else None,
    )

async def _get_user_by_id(db: AsyncSession, user_id:str) -> Optional[User]:
    res = await db.execute(select(User).where(User.id == user_id))
    return res.scalar_one_or_none()


async def _get_membership(
    db: AsyncSession, event_id: str, user_id: str
) -> Optional[EventMember]:
    res = await db.execute(
        select(EventMember).where(
            EventMember.event_id == event_id,
            EventMember.user_id == user_id,
        )
    )
    return res.scalar_one_or_none()

async def _count_hosts(db: AsyncSession, event_id: str) -> int:
    res = await db.execute(
        select(func.count(EventMember.id)).where(
            EventMember.event_id == event_id,
            EventMember.role == EventRole.HOST,
        )
    )
    return int(res.scalar_one() or 0)

async def _assert_invitation_active(db: AsyncSession, invitation: Invitation) -> None:
    if _is_expired(invitation):
        if invitation.status == InvitationStatus.PENDING:
            invitation.status = InvitationStatus.EXPIRED
            await db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invitation has expired.",
        )

async def _assert_recipient_matches(
    db: AsyncSession, invitation: Invitation, user_id: str
) -> User:
    user = await _get_user_by_id(db, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    if invitation.invited_user_id and invitation.invited_user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This invitation is addressed to another user.",
        )
    if invitation.email and user.email.lower() != invitation.email.lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This invitation email does not match your account.",
        )
    return user

async def _enroll_member(
    db: AsyncSession, event_id: str, user_id: str, role: EventRole
) -> EventMember:
    existing = await _get_membership(db, event_id, user_id)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User is already a member of this event.",
        )

    member = EventMember(
        id=str(uuid.uuid4()),
        event_id=event_id,
        user_id=user_id,
        role=role,
        created_at=datetime.now(timezone.utc),
    )
    db.add(member)
    return member

class InvitationService:

    @staticmethod
    async def create_invitation(
        db: AsyncSession,
        event_id: str,
        invited_by: str,
        payload: InvitationCreate,
    ) -> Invitation:
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        if event_res.scalar_one_or_none() is None: 
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event not found",
            )

        normalized_email = payload.email.strip().lower() if payload.email else None
        resolved_user_id = payload.invited_user_id

        if resolved_user_id:
            target_user = await _get_user_by_id(db, resolved_user_id)
            if target_user is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Invited user not found.",
                )
            if normalized_email is None:
                normalized_email = target_user.email.lower()
        elif normalized_email:
            email_res = await db.execute(
                select(User).where(func.lower(User.email) == normalized_email)
            )
            matched_user = email_res.scalar_one_or_none()
            if matched_user is not None:
                resolved_user_id = matched_user.id

        if resolved_user_id:
            existing_member = await _get_membership(db, event_id, resolved_user_id)
            if existing_member is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="User is already a member of this event.",
                )

        now = datetime.now(timezone.utc)
        invitation = Invitation(
            id=str(uuid.uuid4()),
            event_id=event_id,
            invited_by=invited_by,
            email=normalized_email,
            invited_user_id=resolved_user_id,
            token=secrets.token_urlsafe(24),
            role=payload.role,
            status=InvitationStatus.PENDING,
            created_at=now,
            expires_at=now + timedelta(hours=payload.expires_in_hours),
        )
        db.add(invitation)
        await db.commit()
        await db.refresh(invitation)
        return invitation

    @staticmethod
    async def list_my_invitations(
        db: AsyncSession, user_id: str
    ) -> List[Invitation]:
        user = await _get_user_by_id(db, user_id)
        conditions = [Invitation.invited_user_id == user_id]
        if user and user.email:
            conditions.append(func.lower(Invitation.email) == user.email.lower())

        res = await db.execute(
            select(Invitation)
            .where(or_(*conditions))
            .order_by(Invitation.created_at.desc())
        )
        return list(res.scalars().all())

    @staticmethod
    async def accept_by_token(
        db: AsyncSession, token: str, user_id: str
    ) -> InvitationAcceptResponse:
        res = await db.execute(select(Invitation).where(Invitation.token == token))
        invitation = res.scalar_one_or_none()
        if invitation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invitation link not found.",
            )

        if invitation.status == InvitationStatus.DECLINED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invitation has been declined.",
            )
        await _assert_invitation_active(db, invitation)

        is_targeted = bool(invitation.email or invitation.invited_user_id)
        if is_targeted and invitation.status == InvitationStatus.ACCEPTED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invitation has already been accepted.",
            )

        user = await _assert_recipient_matches(db, invitation, user_id)
        member = await _enroll_member(
            db=db,
            event_id=invitation.event_id,
            user_id=user_id,
            role=invitation.role,
        )

        # Shareable open links stay PENDING so multiple friends can join until expiry/revocation;
        # targeted invitations transition to ACCEPTED after single-recipient acceptance.

        if is_targeted:
            invitation.status = InvitationStatus.ACCEPTED
            if invitation.invited_user_id is None:
                invitation.invited_user_id = user_id

        await db.commit()
        await db.refresh(invitation)
        await db.refresh(member)

        return InvitationAcceptResponse(
            invitation=InvitationResponse.model_validate(invitation),
            member=_build_member_detail(member, user),
        )

    @staticmethod
    async def update_invitation_status(
        db: AsyncSession,
        invitation_id: str,
        user_id: str,
        payload: InvitationUpdate
    ) -> Invitation:
        if payload.status not in (InvitationStatus.ACCEPTED, InvitationStatus.DECLINED):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invitation status can only transition to ACCEPTED or DECLINED.",
            )

        res = await db.execute(select(Invitation).where(Invitation.id == invitation_id))
        invitation = res.scalar_one_or_none()
        if invitation is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invitation not found.",
            )

        if invitation.status != InvitationStatus.PENDING:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invitation has already been processed ({invitation.status.value}).",
            )
        await _assert_invitation_active(db, invitation)
        await _assert_recipient_matches(db, invitation, user_id)

        if payload.status == InvitationStatus.ACCEPTED:
            await _enroll_member(
                db=db,
                event_id=invitation.event_id,
                user_id=user_id,
                role=invitation.role,
            )
            if invitation.invited_user_id is None and invitation.email is not None:
                invitation.invited_user_id = user_id

        invitation.status = payload.status
        await db.commit()
        await db.refresh(invitation)
        return invitation

    @staticmethod
    async def list_event_members(
        db: AsyncSession, event_id: str
    ) -> List[EventMemberDetailResponse]:
        res = await db.execute(
            select(EventMember, User)
            .outerjoin(User, EventMember.user_id == User.id)
            .where(EventMember.event_id == event_id)
            .order_by(EventMember.created_at.asc())
        )
        return [_build_member_detail(member, user) for member, user in res.all()]

    @staticmethod
    async def update_member_role(
        db: AsyncSession,
        event_id: str,
        member_id: str,
        new_role: EventRole,
    ) -> EventMemberDetailResponse:
        res = await db.execute(
            select(EventMember).where(
                EventMember.id == member_id,
                EventMember.event_id == event_id,
            )
        )
        member = res.scalar_one_or_none()
        if member is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event member not found.",
            )

        if member.role == EventRole.HOST and new_role != EventRole.HOST:
            host_count = await _count_hosts(db, event_id)
            if host_count <= 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot demote the only HOST of the event.",
                )

        member.role = new_role
        await db.commit()
        await db.refresh(member)
        user = await _get_user_by_id(db, member.user_id)
        return _build_member_detail(member, user)
    
    @staticmethod
    async def remove_member(
        db: AsyncSession,
        event_id: str,
        member_id: str,
    ) -> None:
        res = await db.execute(
            select(EventMember).where(
                EventMember.id == member_id,
                EventMember.event_id == event_id,
            )
        )
        member = res.scalar_one_or_none()
        if member is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event member not found.",
            )

        event_res = await db.execute(select(Event).where(Event.id == event_id))
        event = event_res.scalar_one_or_none()
        if event is not None and member.user_id == event.created_by:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot remove the event creator from the room.",
            )

        if member.role == EventRole.HOST:
            host_count = await _count_hosts(db, event_id)
            if host_count <= 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cannot remove the only HOST of the event.",
                )

        await db.delete(member)
        await db.commit()