"""Computer-vision monitoring for suspicious-activity indicators.

Pipeline: Camera -> CameraManager -> Frame -> FaceDetector -> DetectionResult
-> MonitoringService -> event classification -> MonitoringEventLogger -> DB.

Events are *indicators* to be reviewed by examiners, never accusations of
cheating. Raw frames are not stored (configurable via RECORDING_ENABLED).
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class VisionError(RuntimeError):
    """Raised when the camera or face-detection layer cannot run."""


@dataclass
class DetectionResult:
    face_count: int = 0
    face_present: bool = False
    detected_boxes: list[tuple[int, int, int, int]] = field(default_factory=list)
    confidence: float = 0.0  # 0..1
    frame_analyzed: bool = False
    detector_backend: str = "haar"
    landmarks: list[list[float]] = field(default_factory=list)
    head_orientation: str = "forward"  # forward | tilted_left | tilted_right | looking_away | unknown


@dataclass
class MonitoringAlert:
    event_type: str = ""
    confidence: float = 1.0
    metadata: dict = field(default_factory=dict)


class BaseFaceDetector:
    """Base interface for all face detector implementations."""
    backend_name: str = "base"

    def detect(self, frame: np.ndarray) -> DetectionResult:
        raise NotImplementedError


class HaarCascadeFaceDetector(BaseFaceDetector):
    """Haar-cascade face detection (lightweight, bundled cascade file)."""
    backend_name = "haar"
    CASCADE_FILENAME = "haarcascade_frontalface_default.xml"

    def __init__(self, cascade_path: str = "") -> None:
        self._cascade = None
        self._cascade_path = cascade_path or get_settings().FACE_CASCADE_PATH
        self._min_size = 40

    def _candidate_paths(self) -> list[str]:
        import cv2

        paths: list[str] = []
        if self._cascade_path:
            paths.append(self._cascade_path)
        haarcascades = getattr(getattr(cv2, "data", None), "haarcascades", None)
        if haarcascades:
            paths.append(str(Path(haarcascades) / self.CASCADE_FILENAME))
        repo_root = Path(__file__).resolve().parents[3]
        paths.append(str(repo_root / "models" / self.CASCADE_FILENAME))
        return paths

    def _load(self):
        if self._cascade is not None:
            return self._cascade
        try:
            import cv2
        except ImportError as exc:
            raise VisionError("OpenCV (opencv-python) is not installed.") from exc
        cascade = None
        for path in self._candidate_paths():
            if Path(path).exists():
                cascade = cv2.CascadeClassifier(path)
                if not cascade.empty():
                    break
        if cascade is None or cascade.empty():
            raise VisionError(
                f"Face-detection cascade not found. Place {self.CASCADE_FILENAME} in models/"
            )
        self._cascade = cascade
        return cascade

    def detect(self, frame: np.ndarray) -> DetectionResult:
        cascade = self._load()
        try:
            import cv2

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        except Exception as exc:  # pragma: no cover
            raise VisionError(f"Failed to process frame: {exc}") from exc
        gray = cv2.equalizeHist(gray)
        faces = cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(self._min_size, self._min_size)
        )
        boxes = [tuple(map(int, b)) for b in faces]
        confidence = 1.0
        if boxes:
            confidence = max(
                0.5, min(1.0, float(np.sqrt(max(w * h for _, _, w, h in boxes)) / max(self._min_size, 1)) / 4.0)
            )
            confidence = min(1.0, 0.5 + 0.5 * confidence)
        if not boxes:
            confidence = 0.0
        return DetectionResult(
            face_count=len(boxes),
            face_present=len(boxes) > 0,
            detected_boxes=boxes,
            confidence=round(confidence, 3),
            frame_analyzed=True,
            detector_backend=self.backend_name,
        )


class YuNetFaceDetector(BaseFaceDetector):
    """Modern deep-learning face detector using OpenCV YuNet (ONNX).

    Provides high accuracy across pose, lighting, and occlusions, with exact
    confidence scores and 5 facial landmarks.
    """
    backend_name = "yunet"
    MODEL_FILENAME = "face_detection_yunet_2023mar.onnx"

    def __init__(self, model_path: str = "", score_threshold: float = 0.6) -> None:
        self._detector = None
        self._model_path = model_path or get_settings().FACE_MODEL_PATH
        self._score_threshold = score_threshold
        self._input_size: tuple[int, int] = (320, 240)

    def _candidate_paths(self) -> list[str]:
        paths: list[str] = []
        if self._model_path:
            paths.append(self._model_path)
        repo_root = Path(__file__).resolve().parents[3]
        paths.append(str(repo_root / "models" / self.MODEL_FILENAME))
        return paths

    def _load(self):
        if self._detector is not None:
            return self._detector
        try:
            import cv2
        except ImportError as exc:
            raise VisionError("OpenCV (opencv-python) is not installed.") from exc

        if not hasattr(cv2, "FaceDetectorYN"):
            raise VisionError("cv2.FaceDetectorYN is not supported in this OpenCV build.")

        resolved_path = None
        for p in self._candidate_paths():
            if Path(p).exists():
                resolved_path = p
                break

        if not resolved_path:
            raise VisionError(f"YuNet ONNX model not found at {self.MODEL_FILENAME}.")

        try:
            detector = cv2.FaceDetectorYN.create(
                resolved_path,
                "",
                self._input_size,
                score_threshold=self._score_threshold,
                nms_threshold=0.3,
                top_k=5000,
            )
            self._detector = detector
            return self._detector
        except Exception as exc:
            raise VisionError(f"Failed to initialize YuNet detector: {exc}") from exc

    def detect(self, frame: np.ndarray) -> DetectionResult:
        detector = self._load()
        h, w = frame.shape[:2]
        if (w, h) != self._input_size:
            self._input_size = (w, h)
            detector.setInputSize((w, h))

        try:
            _, faces = detector.detect(frame)
        except Exception as exc:
            raise VisionError(f"YuNet inference failed: {exc}") from exc

        boxes: list[tuple[int, int, int, int]] = []
        confidences: list[float] = []
        landmarks_list: list[list[float]] = []
        orientation = "forward"

        if faces is not None and len(faces) > 0:
            for face in faces:
                x, y, fw, fh = int(face[0]), int(face[1]), int(face[2]), int(face[3])
                score = float(face[14])
                boxes.append((x, y, fw, fh))
                confidences.append(score)
                # Landmarks: right eye, left eye, nose, right mouth, left mouth
                lms = [float(v) for v in face[4:14]]
                landmarks_list.append(lms)

            # Estimate orientation from the primary (largest) face landmarks
            if landmarks_list:
                re_x, re_y, le_x, le_y, n_x, n_y = landmarks_list[0][:6]
                eye_dist = abs(le_x - re_x)
                if eye_dist > 5:
                    # Ratio of nose offset between eyes
                    nose_ratio = (n_x - re_x) / eye_dist
                    if nose_ratio < 0.25:
                        orientation = "tilted_right"
                    elif nose_ratio > 0.75:
                        orientation = "tilted_left"
                    else:
                        orientation = "forward"

        avg_conf = float(np.mean(confidences)) if confidences else 0.0
        return DetectionResult(
            face_count=len(boxes),
            face_present=len(boxes) > 0,
            detected_boxes=boxes,
            confidence=round(avg_conf, 3),
            frame_analyzed=True,
            detector_backend=self.backend_name,
            landmarks=landmarks_list,
            head_orientation=orientation,
        )


class FaceDetector:
    """Composite detector with automatic fallback.

    Prefers modern deep learning (YuNet) when available; falls back to Haar cascade.
    """

    def __init__(self, backend: str | None = None, cascade_path: str = "") -> None:
        settings = get_settings()
        self.requested_backend = backend or settings.FACE_DETECTOR_BACKEND
        self._cascade_path = cascade_path
        self._active_detector: BaseFaceDetector | None = None

    def _resolve_detector(self) -> BaseFaceDetector:
        if self._active_detector is not None:
            return self._active_detector

        if self.requested_backend.lower() in ("yunet", "dnn", "auto"):
            try:
                yunet = YuNetFaceDetector()
                yunet._load()
                self._active_detector = yunet
                logger.info("Using deep-learning YuNet face detector.")
                return self._active_detector
            except Exception as exc:
                logger.warning("YuNet unavailable (%s); falling back to Haar cascade.", exc)

        # Fallback to Haar
        self._active_detector = HaarCascadeFaceDetector(self._cascade_path)
        logger.info("Using Haar cascade face detector.")
        return self._active_detector

    def detect(self, frame: np.ndarray) -> DetectionResult:
        detector = self._resolve_detector()
        return detector.detect(frame)

    @property
    def backend_name(self) -> str:
        detector = self._resolve_detector()
        return detector.backend_name


class CameraManager:
    """Thin wrapper around cv2.VideoCapture with clean lifecycle handling."""

    def __init__(self, device: int = 0) -> None:
        self._device = device
        self._cap = None

    def open(self):
        try:
            import cv2
        except ImportError as exc:
            raise VisionError("OpenCV (opencv-python) is not installed.") from exc
        cap = cv2.VideoCapture(self._device)
        if not cap.isOpened():
            cap.release()
            raise VisionError("Camera unavailable. Please check camera permissions.")
        self._cap = cap
        return self

    def read(self) -> np.ndarray:
        if self._cap is None:
            raise VisionError("Camera is not open.")
        ok, frame = self._cap.read()
        if not ok or frame is None:
            raise VisionError("Could not read a frame from the camera.")
        return frame

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()
        return False


class MonitoringService:
    """Classifies detection results into monitoring events using grace
    periods and cooldowns so a moment of noise does not spam the log."""

    def __init__(
        self,
        detector: FaceDetector | None = None,
        no_face_grace: float | None = None,
        multi_face_grace: float | None = None,
        event_cooldown: float | None = None,
        movement_threshold_px: int = 90,
    ) -> None:
        self._detector = detector or FaceDetector()
        settings = get_settings()
        self._no_face_grace = (
            no_face_grace if no_face_grace is not None else settings.MONITORING_NO_FACE_GRACE_SECONDS
        )
        self._multi_face_grace = (
            multi_face_grace
            if multi_face_grace is not None
            else settings.MONITORING_MULTI_FACE_GRACE_SECONDS
        )
        self._cooldown = (
            event_cooldown if event_cooldown is not None else settings.MONITORING_EVENT_COOLDOWN_SECONDS
        )
        self._movement_threshold_px = movement_threshold_px
        self._state: dict[str, float] = {}
        self._last_center: tuple[int, int] | None = None

    def _elapsed(self, key: str) -> float:
        last = self._state.get(key)
        return time.monotonic() - last if last else float("inf")

    def _emit(self, key: str) -> bool:
        now = time.monotonic()
        if now - self._state.get(key, 0.0) >= self._cooldown:
            self._state[key] = now
            return True
        return False

    def classify(self, result: DetectionResult) -> list[MonitoringAlert]:
        alerts: list[MonitoringAlert] = []
        now = time.monotonic()

        if not result.frame_analyzed:
            if self._emit("camera_interruption"):
                alerts.append(MonitoringAlert("CAMERA_INTERRUPTION", 1.0, {"state": "no_frame"}))
            return alerts

        if result.face_count == 0:
            previously_missing = "face_lost_since" in self._state
            if not previously_missing:
                self._state["face_lost_since"] = now
            else:
                lost_for = now - self._state["face_lost_since"]
                if lost_for >= self._no_face_grace and self._emit("face_not_detected"):
                    alerts.append(
                        MonitoringAlert(
                            "FACE_NOT_DETECTED",
                            round(min(1.0, lost_for / max(self._no_face_grace * 2, 1.0)), 3),
                            {"seconds_without_face": round(lost_for, 1)},
                        )
                    )
        else:
            self._state.pop("face_lost_since", None)
            if result.face_count > 1:
                previously_multi = "multi_face_since" in self._state
                if not previously_multi:
                    self._state["multi_face_since"] = now
                else:
                    multi_for = now - self._state["multi_face_since"]
                    if multi_for >= self._multi_face_grace and self._emit("multiple_faces"):
                        alerts.append(
                            MonitoringAlert(
                                "MULTIPLE_FACES",
                                result.confidence,
                                {"face_count": result.face_count},
                            )
                        )
            else:
                self._state.pop("multi_face_since", None)

            if result.detected_boxes:
                x, y, w, h = result.detected_boxes[0]
                center = (x + w // 2, y + h // 2)
                if self._last_center is not None:
                    dist = int(np.hypot(center[0] - self._last_center[0], center[1] - self._last_center[1]))
                    if dist >= self._movement_threshold_px and self._emit("suspicious_movement"):
                        alerts.append(
                            MonitoringAlert(
                                "SUSPICIOUS_MOVEMENT",
                                round(min(1.0, 0.6 + dist / 800.0), 3),
                                {"pixel_displacement": dist},
                            )
                        )
                self._last_center = center
            else:
                self._last_center = None
        return alerts

    def status_snapshot(self, result: DetectionResult) -> dict:
        return {
            "face_detected": result.face_present,
            "face_count": result.face_count,
            "analyzed": result.frame_analyzed,
            "confidence": result.confidence,
            "detector_backend": getattr(result, "detector_backend", "haar"),
            "head_orientation": getattr(result, "head_orientation", "forward"),
        }

    def reset(self) -> None:
        self._state = {}
        self._last_center = None


class MonitoringEventLogger:
    """Persists monitoring events; deduplicates bursts."""

    def log_events(self, db, attempt_id: int, alerts: list[MonitoringAlert]) -> int:
        from app.db.models import MonitoringEvent

        created = 0
        for alert in alerts:
            event = MonitoringEvent(
                attempt_id=attempt_id,
                event_type=alert.event_type,
                confidence=alert.confidence,
                event_metadata=alert.metadata,
            )
            db.add(event)
            created += 1
        if created:
            db.commit()
        return created

    def dedupe_key(self, alert: MonitoringAlert) -> str:
        return alert.event_type


def face_detector_factory() -> FaceDetector:
    return FaceDetector()


monitoring_service = MonitoringService()
event_logger = MonitoringEventLogger()