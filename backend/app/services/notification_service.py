import asyncio
from pydantic import BaseModel, Field
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
import logging
from typing import List, Optional, Union

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.event import Event, EventMember
from app.models.invitation import Invitation
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.user import User
from app.services.email_service import EmailService

logger = logging.getLogger(__name__)

class NotificationDispatchResult(BaseModel):

    sent: int = 0
    failed: int = 0
    skipped: int = 0 
    recipients: List[str] = Field(default_factory=list)

def _is_smtp_configured() -> bool:
    return bool(settings.SMTP_USER and settings.SMTP_PASSWORD)

def _format_date(dt: Optional[datetime]) -> str:
    if dt is None:
        return "Chưa xác định"
    return dt.strftime("%d/%m/%Y")

def _format_datetime(dt: Optional[datetime]) -> str:
    if dt is None:
        return "Không giới hạn"
    utc_dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt
    return utc_dt.strftime("%H:%M %d/%m/%Y (UTC)")

def _format_currency(amount: Optional[Union[float, Decimal]]) -> str:
    if amount is None:
        return "Theo thực tế"
    return f"{amount:,.0f} VNĐ"

def _build_html_card(title: str, body_html: str, cta_label: str, cta_url: str) -> str:
    safe_title = escape(title)
    safe_cta_label = escape(cta_label)
    safe_cta_url = escape(cta_url, quote=True)
    return (
        "<div style='font-family:Arial,sans-serif;max-width:600px;margin:0 auto;"
        "padding:24px;border:1px solid #e5e7eb;border-radius:12px;color:#111827;'>"
        f"<h2 style='margin-top:0;color:#2563eb;'>TripMate AI — {safe_title}</h2>"
        f"{body_html}"
        "<p style='margin:24px 0;'>"
        f"<a href='{safe_cta_url}' style='display:inline-block;padding:12px 20px;"
        "background:#2563eb;color:#ffffff;text-decoration:none;border-radius:8px;"
        f"font-weight:bold;'>{safe_cta_label}</a>"
        "</p>"
        "<p style='font-size:12px;color:#6b7280;margin-bottom:0;'>"
        "Email tự động từ hệ thống TripMate AI. Vui lòng không trả lời email này."
        "</p>"
        "</div>"
    )

async def _get_event_recipient_emails(
    db: AsyncSession,
    event_id: str,
    exclude_user_id: Optional[str] = None,
) -> List[str]:
    stmt = (
        select(User.email)
        .join(EventMember, EventMember.user_id == User.id)
        .where(EventMember.event_id == event_id)
    )
    if exclude_user_id:
        stmt = stmt.where(EventMember.user_id != exclude_user_id)

    res = await db.execute(stmt)
    emails: List[str] = []
    seen = set()
    for raw_email in res.scalars().all():
        if not raw_email:
            continue
        cleaned = raw_email.strip()
        lowered = cleaned.lower()
        if cleaned and lowered not in seen:
            seen.add(lowered)
            emails.append(cleaned)
    return emails

class NotificationService:
    def __init__(self, email_service: Optional[EmailService] = None) -> None:
        self.email_service = email_service or EmailService()

    async def _send_batch(
        self,
        recipients: List[str],
        subject: str,
        html_body: str,
    ) -> NotificationDispatchResult:
        clean_recipients: List[str] = []
        seen = set()
        for email in recipients:
            cleaned = (email or "").strip()
            lowered = cleaned.lower()
            if cleaned and lowered not in seen:
                seen.add(lowered)
                clean_recipients.append(cleaned)

        if not clean_recipients:
            return NotificationDispatchResult(skipped=1)

        results = await asyncio.gather(
            *(
                self.email_service.send_email(
                    to_email=email,
                    subject=subject,
                    html_body=html_body,
                )
                for email in clean_recipients
            ),
            return_exceptions=True,
        )
        
        sent = 0
        failed = 0
        for email, outcome in zip(clean_recipients, results):
            if isinstance(outcome, Exception):
                logger.error("Unexpected error sending email to %s: %s", email, outcome)
                failed += 1
            elif outcome:
                sent += 1
            else:
                failed += 1

        return NotificationDispatchResult(
            sent=sent,
            failed=failed,
            skipped=0,
            recipients=clean_recipients,
        )

    async def send_room_invitation_email(
        self,
        to_email: str,
        event_name: str,
        inviter_name: str,
        invite_link: str,
        role: str = "MEMBER",
        expires_at: Optional[datetime] = None,
    ) -> bool:
        safe_event = escape(event_name)
        safe_inviter = escape(inviter_name)
        safe_role = escape(role)
        safe_expires = escape(_format_datetime(expires_at))

        body_html = (
            f"<p><strong>{safe_inviter}</strong> đã mời bạn tham gia chuyến đi "
            f"<strong>{safe_event}</strong> trên TripMate AI.</p>"
            f"<p>Vai trò dự kiến: <strong>{safe_role}</strong><br/>"
            f"Hạn liên kết mời: <strong>{safe_expires}</strong></p>"
        )
        html_body = _build_html_card(
            title="Lời mời tham gia chuyến đi",
            body_html=body_html,
            cta_label="Tham gia phòng ngay",
            cta_url=invite_link,
        )
        return await self.email_service.send_email(
            to_email=to_email,
            subject=f"[TripMate AI] Lời mời tham gia phòng: {event_name}",
            html_body=html_body,
        )

    async def send_voting_opened_email(
        self,
        recipients: List[str],
        event_id: str,
        event_name: str,
        plan_title: str,
        stop_name: Optional[str] = None,
        day_number: Optional[int] = None,
    ) -> NotificationDispatchResult:
        room_url = f"{settings.FRONTEND_URL.rstrip('/')}/events/{event_id}"
        safe_event = escape(event_name)
        safe_plan = escape(plan_title)

        if stop_name:
            day_label = f" (Ngày {day_number})" if day_number else ""
            safe_stop = escape(stop_name)
            detail = (
                f"<p>Điểm dừng <strong>{safe_stop}{day_label}</strong> trong kế hoạch "
                f"<strong>{safe_plan}</strong> của phòng <strong>{safe_event}</strong> "
                "vừa được mở bình chọn.</p>"
            )
            subject = f"[TripMate AI] Mở bình chọn điểm dừng: {stop_name} — {event_name}"
        else:
            detail = (
                f"<p>Khung lịch trình cho kế hoạch <strong>{safe_plan}</strong> "
                f"của phòng <strong>{safe_event}</strong> đã được chốt và chuyển sang "
                "giai đoạn bình chọn điểm dừng.</p>"
            )
            subject = f"[TripMate AI] Đã mở bình chọn điểm dừng cho phòng: {event_name}"

        html_body = _build_html_card(
            title="Mở bình chọn điểm dừng",
            body_html=detail + "<p>Hãy vào phòng để chọn phương án bạn thích nhất!</p>",
            cta_label="Vào bình chọn ngay",
            cta_url=room_url,
        )
        return await self._send_batch(recipients=recipients, subject=subject, html_body=html_body)

    async def send_plan_finalized_email(
        self,
        recipients: List[str],
        event_id: str,
        event_name: str,
        plan_title: str,
        version_number: int,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        total_budget: Optional[Union[float, Decimal]] = None,
        stops_count: int = 0,
    ) -> NotificationDispatchResult:
        
        room_url = f"{settings.FRONTEND_URL.rstrip('/')}/events/{event_id}"
        safe_event = escape(event_name)
        safe_plan = escape(plan_title)
        date_range = f"{_format_date(start_date)} – {_format_date(end_date)}"
        budget_text = _format_currency(total_budget)

        body_html = (
            f"<p>Kế hoạch <strong>{safe_plan} (v{version_number})</strong> cho phòng "
            f"<strong>{safe_event}</strong> đã được Host chốt chính thức!</p>"
            "<ul>"
            f"<li>Thời gian: <strong>{escape(date_range)}</strong></li>"
            f"<li>Số điểm dừng đã chốt: <strong>{stops_count}</strong></li>"
            f"<li>Ngân sách dự kiến: <strong>{escape(budget_text)}</strong></li>"
            "</ul>"
            "<p>Bạn có thể vào phòng để xem chi tiết lịch trình hoặc xuất PDF / lịch (.ics).</p>"
        )
        html_body = _build_html_card(
            title="Lịch trình đã được chốt chính thức",
            body_html=body_html,
            cta_label="Xem lịch trình chính thức",
            cta_url=room_url,
        )
        return await self._send_batch(
            recipients=recipients,
            subject=f"[TripMate AI] Lịch trình chính thức đã chốt: {event_name}",
            html_body=html_body,
        )

    async def notify_room_invitation(
        self,
        db: AsyncSession,
        invitation_id: str,
    ) -> NotificationDispatchResult:
        stmt = (
            select(Invitation, Event, User)
            .join(Event, Invitation.event_id == Event.id)
            .outerjoin(User, Invitation.invited_by == User.id)
            .where(Invitation.id == invitation_id)
        )
        row = (await db.execute(stmt)).first()
        if row is None:
            return NotificationDispatchResult(skipped=1)

        invitation, event, inviter = row
        if not invitation.email:
            return NotificationDispatchResult(skipped=1)

        base_url = settings.FRONTEND_URL.rstrip("/")
        invite_link = (
            f"{base_url}/invite/{invitation.token}"
            if invitation.token
            else f"{base_url}/events/{event.id}"
        )
        inviter_name = inviter.full_name if inviter and inviter.full_name else "Host phòng"
        role_value = invitation.role.value if hasattr(invitation.role, "value") else str(invitation.role)

        ok = await self.send_room_invitation_email(
            to_email=invitation.email,
            event_name=event.name,
            inviter_name=inviter_name,
            invite_link=invite_link,
            role=role_value,
            expires_at=invitation.expires_at,
        )
        return NotificationDispatchResult(
            sent=1 if ok else 0,
            failed=0 if ok else 1,
            skipped=0,
            recipients=[invitation.email],
        )

    async def notify_voting_opened(
        self,
        db: AsyncSession,
        event_id: str,
        plan_id: str,
        stop_id: Optional[str] = None,
        exclude_user_id: Optional[str] = None,
    ) -> NotificationDispatchResult:
        event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
        plan = (
            await db.execute(select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id))
        ).scalar_one_or_none()
        if event is None or plan is None:
            return NotificationDispatchResult(skipped=1)

        stop_name: Optional[str] = None
        day_number: Optional[int] = None
        if stop_id:
            stop = (
                await db.execute(
                    select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
                )
            ).scalar_one_or_none()
            if stop is not None:
                stop_name = stop.place_name
                day_number = stop.day_number

        recipients = await _get_event_recipient_emails(
            db=db, event_id=event_id, exclude_user_id=exclude_user_id
        )
        return await self.send_voting_opened_email(
            recipients=recipients,
            event_id=event.id,
            event_name=event.name,
            plan_title=plan.title,
            stop_name=stop_name,
            day_number=day_number,
        )

    async def notify_plan_finalized(
        self,
        db: AsyncSession,
        event_id: str,
        plan_id: str,
    ) -> NotificationDispatchResult:
        event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
        plan = (
            await db.execute(select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id))
        ).scalar_one_or_none()
        if event is None or plan is None:
            return NotificationDispatchResult(skipped=1)
        stops_count_res = await db.execute(
            select(func.count(PlanStop.id)).where(PlanStop.plan_id == plan_id)
        )
        stops_count = int(stops_count_res.scalar_one() or 0)
        recipients = await _get_event_recipient_emails(db=db, event_id=event_id)

        return await self.send_plan_finalized_email(
            recipients=recipients,
            event_id=event.id,
            event_name=event.name,
            plan_title=plan.title,
            version_number=plan.version_number,
            start_date=event.start_date,
            end_date=event.end_date,
            total_budget=plan.total_budget if plan.total_budget is not None else event.total_budget,
            stops_count=stops_count,
        )

    @classmethod
    async def dispatch_room_invitation_in_background(cls, invitation_id: str) -> None:
        if not _is_smtp_configured():
            return
        try:
            async with AsyncSessionLocal() as db:
                await cls().notify_room_invitation(db=db, invitation_id=invitation_id)
        except Exception as exc:
            logger.exception(
                "Background invitation notification failed for %s: %s", invitation_id, exc
            )

    @classmethod
    async def dispatch_voting_opened_in_background(
        cls,
        event_id: str,
        plan_id: str,
        stop_id: Optional[str] = None,
        exclude_user_id: Optional[str] = None,
    ) -> None:
        if not _is_smtp_configured():
            return
        try:
            async with AsyncSessionLocal() as db:
                await cls().notify_voting_opened(
                    db=db,
                    event_id=event_id,
                    plan_id=plan_id,
                    stop_id=stop_id,
                    exclude_user_id=exclude_user_id,
                )
        except Exception as exc:
            logger.exception(
                "Background voting notification failed for event=%s plan=%s: %s",
                event_id,
                plan_id,
                exc,
            )

    @classmethod
    async def dispatch_plan_finalized_in_background(
        cls,
        event_id: str,
        plan_id: str,
    ) -> None:
        """BackgroundTask-safe wrapper to announce an officially finalized plan."""
        if not _is_smtp_configured():
            return
        try:
            async with AsyncSessionLocal() as db:
                await cls().notify_plan_finalized(db=db, event_id=event_id, plan_id=plan_id)
        except Exception as exc:
            logger.exception(
                "Background finalized plan notification failed for event=%s plan=%s: %s",
                event_id,
                plan_id,
                exc,
            )