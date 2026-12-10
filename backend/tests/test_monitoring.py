"""Computer-vision monitoring tests.

Unit tests exercise event classification with synthetic detection results;
the API test posts a synthetic (black) frame through the full pipeline.
"""
import numpy as np
import pytest

from app.services.monitoring_service import (
    DetectionResult,
    MonitoringEventLogger,
    MonitoringService,
    VisionError,
)


def _service(no_face_grace=0.0, multi_face_grace=0.0, cooldown=0.0):
    return MonitoringService(
        no_face_grace=no_face_grace, multi_face_grace=multi_face_grace, event_cooldown=cooldown
    )


def test_face_present_produces_no_alerts():
    service = _service()
    result = DetectionResult(face_count=1, face_present=True, confidence=0.9, frame_analyzed=True)
    assert service.classify(result) == []


def test_missing_face_emits_after_grace():
    service = _service(no_face_grace=0.0)
    result = DetectionResult(face_count=0, face_present=False, confidence=0.0, frame_analyzed=True)
    assert service.classify(result) == []  # grace begins
    alerts = service.classify(result)
    assert len(alerts) == 1
    assert alerts[0].event_type == "FACE_NOT_DETECTED"


def test_multiple_faces_emits_with_metadata():
    service = _service(multi_face_grace=0.0)
    result = DetectionResult(face_count=2, face_present=True, confidence=0.91, frame_analyzed=True)
    service.classify(result)  # grace begins
    alerts = service.classify(result)
    assert len(alerts) == 1
    assert alerts[0].event_type == "MULTIPLE_FACES"
    assert alerts[0].metadata["face_count"] == 2
    assert alerts[0].confidence == pytest.approx(0.91)


def test_event_cooldown_dedupes():
    service = _service(no_face_grace=0.0, cooldown=3600.0)
    missing = DetectionResult(face_count=0, face_present=False, confidence=0.0, frame_analyzed=True)
    service.classify(missing)
    service.classify(missing)  # first emission
    assert service.classify(missing) == []  # suppressed by cooldown
    assert service.classify(missing) == []


def test_faces_restore_resets_grace():
    service = _service(no_face_grace=0.0)
    missing = DetectionResult(face_count=0, face_present=False, confidence=0.0, frame_analyzed=True)
    present = DetectionResult(face_count=1, face_present=True, confidence=0.9, frame_analyzed=True)
    service.classify(missing)
    service.classify(present)
    # grace state must reset; two consecutive missing frames again emit
    assert service.classify(missing) == []
    assert len(service.classify(missing)) == 1


def test_suspicious_movement_on_large_displacement():
    service = MonitoringService(movement_threshold_px=50, event_cooldown=0.0)
    box_a = DetectionResult(face_count=1, face_present=True, detected_boxes=[(10, 10, 100, 100)], confidence=0.9, frame_analyzed=True)
    box_b = DetectionResult(face_count=1, face_present=True, detected_boxes=[(400, 300, 100, 100)], confidence=0.9, frame_analyzed=True)
    service.classify(box_a)
    alerts = service.classify(box_b)
    assert any(a.event_type == "SUSPICIOUS_MOVEMENT" for a in alerts)


def test_camera_interruption_when_no_frame():
    service = _service()
    result = DetectionResult(frame_analyzed=False)
    alerts = service.classify(result)
    assert len(alerts) == 1
    assert alerts[0].event_type == "CAMERA_INTERRUPTION"


def test_logger_persists_events(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db.database import Base
    from app.db.models import Attempt, Exam, MonitoringEvent, User
    from app.services.monitoring_service import MonitoringAlert

    engine = create_engine(f"sqlite:///{tmp_path / 'mon.db'}")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()
    try:
        user = User(name="Sam", email="sam@test.com", password_hash="x", role="candidate")
        exam = Exam(title="E", duration_minutes=10)
        db.add_all([user, exam])
        db.commit()
        attempt = Attempt(user_id=user.id, exam_id=exam.id)
        db.add(attempt)
        db.commit()

        logger = MonitoringEventLogger()
        created = logger.log_events(
            db,
            attempt.id,
            [MonitoringAlert("FACE_NOT_DETECTED", 0.8, {"seconds": 10})],
        )
        assert created == 1
        events = db.query(MonitoringEvent).filter(MonitoringEvent.attempt_id == attempt.id).all()
        assert len(events) == 1
        assert events[0].event_metadata["seconds"] == 10
    finally:
        db.close()
    engine.dispose()


def test_face_detector_on_blank_frame():
    from app.services.monitoring_service import FaceDetector

    detector = FaceDetector()
    # a blank frame contains no faces but must not crash
    result = detector.detect(np.zeros((120, 160, 3), dtype=np.uint8))
    assert result.frame_analyzed is True
    assert result.face_count == 0
    assert result.face_present is False


def test_vision_error_when_opencv_missing(monkeypatch):
    from app.services.monitoring_service import FaceDetector

    monkeypatch.setitem(__import__("sys").modules, "cv2", None)
    # FaceDetector lazily imports cv2; simulate absence
    detector = FaceDetector()

    def fake_import(name, *args, **kwargs):
        if name == "cv2":
            raise ImportError("no cv2")
        return __import__(name, *args, **kwargs)

    monkeypatch.setattr(__import__("builtins"), "__import__", fake_import)
    with pytest.raises(VisionError):
        detector.detect(np.zeros((64, 64, 3), dtype=np.uint8))


def test_yunet_face_detector_initialization_and_inference():
    from app.services.monitoring_service import YuNetFaceDetector

    detector = YuNetFaceDetector()
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    result = detector.detect(frame)
    assert result.frame_analyzed is True
    assert result.detector_backend == "yunet"
    assert result.face_count == 0
    assert result.face_present is False


def test_haar_cascade_face_detector_explicit():
    from app.services.monitoring_service import HaarCascadeFaceDetector

    detector = HaarCascadeFaceDetector()
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    result = detector.detect(frame)
    assert result.frame_analyzed is True
    assert result.detector_backend == "haar"
    assert result.face_count == 0


def test_composite_face_detector_backend_selection():
    from app.services.monitoring_service import FaceDetector

    # Explicit haar backend
    detector_haar = FaceDetector(backend="haar")
    assert detector_haar.backend_name == "haar"

    # Explicit yunet backend
    detector_yunet = FaceDetector(backend="yunet")
    assert detector_yunet.backend_name == "yunet"