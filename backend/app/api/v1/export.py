from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.dependencies import get_event_membership
from app.core.database import get_db
from app.models.event import EventMember
from app.schemas.export import ExportPdfSnapshotRequest
from app.services.calendar_service import CalendarService
from app.services.export_service import ExportService

router = APIRouter(tags=["export"])


@router.get(
    "/events/{event_id}/export/pdf",
    responses={
        200: {
            "description": "Download formatted itinerary as a PDF document.",
            "content": {"application/pdf": {}},
        }
    },
)
async def export_event_pdf(
    event_id: str,
    plan_id: Optional[str] = Query(
        default=None,
        description="Optional plan ID/version to export; defaults to finalized or active plan.",
    ),
    require_stops: bool = Query(
        default=False,
        description="If true, return 404 when the selected DB plan has no active stops yet.",
    ),
    _: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    if require_stops:
        pdf_bytes, filename = await ExportService.generate_event_pdf(
            db=db,
            event_id=event_id,
            plan_id=plan_id,
            require_stops=True,
        )
    else:
        pdf_bytes, filename = await ExportService.generate_event_pdf(
            db=db,
            event_id=event_id,
            plan_id=plan_id,
        )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@router.post(
    "/events/{event_id}/export/pdf",
    responses={
        200: {
            "description": "Render and download formatted PDF from current itinerary snapshot.",
            "content": {"application/pdf": {}},
        }
    },
)
async def export_event_pdf_from_snapshot(
    event_id: str,
    payload: ExportPdfSnapshotRequest,
    _: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    pdf_bytes, filename = await ExportService.generate_event_pdf_from_snapshot(
        db=db,
        event_id=event_id,
        snapshot=payload,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@router.get(
    "/events/{event_id}/export/calendar",
    responses={
        200: {
            "description": "Download itinerary events as an RFC 5545 .ics calendar file.",
            "content": {"text/calendar": {}},
        }
    },
)
async def export_event_calendar(
    event_id: str,
    plan_id: Optional[str] = Query(
        default=None,
        description="Optional plan ID/version to export; defaults to finalized or active plan.",
    ),
    _: EventMember = Depends(get_event_membership),
    db: AsyncSession = Depends(get_db),
):
    ics_bytes, filename = await CalendarService.generate_event_calendar(
        db=db,
        event_id=event_id,
        plan_id=plan_id,
    )
    return Response(
        content=ics_bytes,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )
