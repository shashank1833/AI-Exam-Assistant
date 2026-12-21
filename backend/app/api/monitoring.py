"""Computer-vision monitoring endpoints.

The browser captures webcam frames, posts downscaled JPEG (base64) frames,
and the server classifies them with OpenCV face detection. Events are
logged as *indicators* for examiner review, not as proof of cheating. Raw
frames are never stored by default.
"""
from __future__ import annotations

import base64
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user
from app.core.config import get_settings
from app.core.rate_limiter import RateLimit
from app.db.models import MonitoringEvent, User
from app.db.schemas import MonitoringEventCreate, MonitoringEventResponse
from app.services.attempt_service import (
    AttemptExpiredError,
    AttemptNotFoundError,
    AttemptNotActiveError,
    NoAccessToAttemptError,
    ensure_answerable,
    get_attempt,
    get_attempt_for_user,
)
from app.services.monitoring_service import (
    VisionError,
    event_logger,
    face_detector_factory,
    monitoring_service,
)

router = APIRouter(prefix="/monitoring", tags=["Monitoring"])

logger = logging.getLogger(__name__)


class FrameRequest(BaseModel):
    image_b64: str = Field(min_length=16)
    attempt_id: int | None = None


class FrameResponse(BaseModel):
    analyzed: bool
    face_detected: bool
    face_count: int
    confidence: float
    alert: str | None = None
    message: str = ""
    detector_backend: str = "haar"
    head_orientation: str = "forward"


def _b64_decode_frame(image_b64: str) -> "object":
    try:
        import cv2
        import numpy as np

        raw = base64.b64decode(image_b64)
        arr = np.frombuffer(raw, np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception:
        frame = None
    if frame is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid image payload.")
    return frame


CLIENT_REPORTABLE_EVENT_TYPES = {"WINDOW_FOCUS_LOST", "TAB_SWITCH", "FULLSCREEN_EXIT"}


@router.post(
    "/frames",
    response_model=FrameResponse,
    dependencies=[Depends(RateLimit(times=get_settings().RATE_LIMIT_FRAMES_PER_MINUTE, seconds=60, scope="monitoring:frames"))],
)
def analyze_frame(
    payload: FrameRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Analyze a webcam frame; logs FACE/MULTI/CAMERA events server-side."""
    try:
        if payload.attempt_id:
            attempt = get_attempt_for_user(db, current_user, payload.attempt_id)
        else:
            attempt = _current_active_attempt(db, current_user)
        if attempt is not None:
            ensure_answerable(attempt)
    except AttemptNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (NoAccessToAttemptError, AttemptNotActiveError, AttemptExpiredError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if attempt is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No active attempt to monitor. Start the exam first.",
        )

    frame = _b64_decode_frame(payload.image_b64)
    try:
        detector = face_detector_factory()
        detection = detector.detect(frame)
    except VisionError as exc:
        logger.warning("Face detection failed: %s", exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc

    alerts = monitoring_service.classify(detection)
    created = event_logger.log_events(db, attempt.id, alerts)
    if created:
        logger.info("Logged %s monitoring events for attempt %s", created, attempt.id)

    snapshot = monitoring_service.status_snapshot(detection)
    return FrameResponse(
        analyzed=snapshot["analyzed"],
        face_detected=snapshot["face_detected"],
        face_count=snapshot["face_count"],
        confidence=float(snapshot["confidence"]),
        alert=(alerts[-1].event_type if alerts else None),
        message="Face detected." if snapshot["face_detected"] else "No face detected.",
        detector_backend=snapshot.get("detector_backend", "haar"),
        head_orientation=snapshot.get("head_orientation", "forward"),
    )


@router.post(
    "/events",
    response_model=list[MonitoringEventResponse],
    dependencies=[Depends(RateLimit(times=30, seconds=60, scope="monitoring:events"))],
)
def report_events(
    events: list[MonitoringEventCreate],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Log unverified client-side events (e.g. WINDOW_FOCUS_LOST) against the active attempt."""
    attempt = _current_active_attempt(db, current_user)
    if attempt is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No active attempt available for monitoring events.",
        )
    try:
        ensure_answerable(attempt)
    except (AttemptNotActiveError, AttemptExpiredError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    stored: list[MonitoringEvent] = []
    for event in events:
        if event.event_type not in CLIENT_REPORTABLE_EVENT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported client event type: {event.event_type}",
            )
        meta = dict(event.metadata or {})
        meta["source"] = "client"
        meta["verified"] = False
        conf = max(0.0, min(1.0, float(event.confidence or 0.0)))
        row = MonitoringEvent(
            attempt_id=attempt.id,
            event_type=event.event_type,
            confidence=conf,
            timestamp=event.timestamp,
            event_metadata=meta,
        )
        db.add(row)
        stored.append(row)
    db.commit()
    for row in stored:
        db.refresh(row)
    logger.info("Candidate reported %s monitoring event(s) for attempt %s", len(stored), attempt.id)
    return [MonitoringEventResponse.model_validate(e) for e in stored]


@router.get("/attempts/{attempt_id}/events", response_model=list[MonitoringEventResponse], include_in_schema=False)
def list_events_legacy(
    attempt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return _list_events(attempt_id, db, current_user)


attempts_router = APIRouter(tags=["Monitoring"])


@attempts_router.get("/attempts/{attempt_id}/monitoring-events", response_model=list[MonitoringEventResponse])
def list_attempt_monitoring_events(
    attempt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List stored monitoring events for an attempt (owner or admin)."""
    return _list_events(attempt_id, db, current_user)


def _list_events(attempt_id: int, db: Session, current_user: User) -> list[MonitoringEventResponse]:
    try:
        attempt = get_attempt_for_user(db, current_user, attempt_id)
    except AttemptNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except NoAccessToAttemptError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    events = (
        db.query(MonitoringEvent)
        .filter(MonitoringEvent.attempt_id == attempt.id)
        .order_by(MonitoringEvent.timestamp.desc())
        .all()
    )
    return [MonitoringEventResponse.model_validate(e) for e in events]


def _current_active_attempt(db: Session, user: User):
    from sqlalchemy import select

    from app.db.models import Attempt

    stmt = (
        select(Attempt)
        .where(Attempt.user_id == user.id, Attempt.status == "in_progress")
        .order_by(Attempt.started_at.desc())
    )
    return db.execute(stmt).scalars().first()