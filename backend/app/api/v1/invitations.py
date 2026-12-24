from typing import List

from fastapi import APIRouter, Body, Depends, Response, status, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_current_user_id, get_event_membership, require_host
from app.core.database import get_db
from app.models.event import EventMember
from app.schemas.invitation import (
    EventMemberDetailResponse,
    InvitationAcceptRequest,
    InvitationAcceptResponse,
    InvitationCreate,
    InvitationResponse,
    InvitationUpdate,
    MemberRoleUpdate,
)
from app.services.invitation_service import InvitationService
from app.services.notification_service import NotificationService
from app.services.room_socket_manager import room_socket_manager

router = APIRouter(tags=["invitations"])

@router.post(
    "/events/{event_id}/invitations",
    response_model=InvitationResponse,
    status_code=status.HTTP_201_CREATED
)
async def create_invitation(
    event_id: str,
    background_tasks: BackgroundTasks,
    invitation: InvitationCreate = Body(default_factory=InvitationCreate),
    host_member: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db)    
):
    created = await InvitationService.create_invitation(
        db=db,
        event_id=event_id,
        invited_by=host_member.user_id,
        payload=invitation,
    )
    if created.email:
        background_tasks.add_task(
            NotificationService.dispatch_room_invitation_in_background,
            invitation_id=created.id,
        )
    return created


@router.get(
    "/invitations/me", 
    response_model=List[InvitationResponse]
)
async def list_my_invitations(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    return await InvitationService.list_my_invitations(db=db, user_id=user_id)


@router.post(
    "/invitations/accept", 
    response_model=InvitationAcceptResponse
)
async def accept_invitation_by_token(
    payload: InvitationAcceptRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await InvitationService.accept_by_token(
        db=db, token=payload.token, user_id=user_id
    )
    target_event_id = getattr(result, "event_id", None) or getattr(
        getattr(result, "invitation", None), "event_id", None
    )
    if target_event_id:
        await room_socket_manager.broadcast_event(
            target_event_id,
            "room:members_updated",
            {"action": "joined", "user_id": user_id},
            user_id=user_id,
        )
    return result


@router.patch(
    "/invitations/{invitation_id}", 
    response_model=InvitationResponse
)
async def update_invitation_status(
    invitation_id: str,
    payload: InvitationUpdate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    updated = await InvitationService.update_invitation_status(
        db=db, invitation_id=invitation_id, user_id=user_id, payload=payload
    )
    if updated.status == payload.status and payload.status.value == "ACCEPTED":
        await room_socket_manager.broadcast_event(
            updated.event_id,
            "room:members_updated",
            {"action": "joined", "user_id": user_id},
            user_id=user_id,
        )
    return updated

@router.get(
    "/events/{event_id}/members", 
    response_model=List[EventMemberDetailResponse]
)
async def list_event_members(
    event_id: str,
    _: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    return await InvitationService.list_event_members(db=db, event_id=event_id)


@router.patch(
    "/events/{event_id}/members/{member_id}/role",
    response_model=EventMemberDetailResponse,
)
async def update_member_role(
    event_id: str,
    member_id: str,
    payload: MemberRoleUpdate,
    _: EventMember = Depends(require_host),
    db: AsyncSession = Depends(get_db),
):
    updated = await InvitationService.update_member_role(
        db=db, event_id=event_id, member_id=member_id, new_role=payload.role
    )
    await room_socket_manager.broadcast_event(
        event_id, "room:members_updated", {"action": "role_updated", "member_id": member_id}
    )
    return updated


@router.delete(
    "/events/{event_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_event_member(
    event_id: str,
    member_id: str,
    _: EventMember = Depends(require_host), # "_:" run function but ignore its return value
    db: AsyncSession = Depends(get_db),
):
    """Remove a member from an event (Host only; guards creator and sole Host)."""
    await InvitationService.remove_member(db=db, event_id=event_id, member_id=member_id)
    await room_socket_manager.broadcast_event(
        event_id, "room:members_updated", {"action": "removed", "member_id": member_id}
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)