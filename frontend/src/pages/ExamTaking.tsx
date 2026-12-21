import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../services/api";
import {
  Answer,
  AttemptStatus,
  FrameStatus,
  Question,
} from "../types";
import { Alert, Badge, formatDuration, Modal, Spinner } from "../components/UI";

interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: { length: number; [i: number]: { isFinal: boolean; 0: { transcript: string } } };
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

const AUTOSAVE_MS = 900;
const FRAME_INTERVAL_MS = 2000;

export default function ExamTaking() {
  const { attemptId } = useParams();
  const navigate = useNavigate();

  const [questions, setQuestions] = useState<Question[] | null>(null);
  const [attempt, setAttempt] = useState<AttemptStatus | null>(null);
  const [answers, setAnswers] = useState<Map<number, Answer>>(new Map());
  const [current, setCurrent] = useState(0);
  const [draft, setDraft] = useState("");
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [remaining, setRemaining] = useState(0);
  const [error, setError] = useState("");
  const [submitOpen, setSubmitOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  // voice
  const [speechAvailable, setSpeechAvailable] = useState<boolean | null>(null);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");

  // monitoring
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [camActive, setCamActive] = useState(false);
  const [camError, setCamError] = useState("");
  const [monitor, setMonitor] = useState<FrameStatus | null>(null);
  const [focusWarned, setFocusWarned] = useState(false);

  const streamRef = useRef<MediaStream | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const draftRef = useRef(draft);
  const currentRef = useRef(current);
  const saveTimer = useRef<number | null>(null);
  const lastSavedRef = useRef<number>(0);
  const inFlightSaveRef = useRef<Promise<void> | null>(null);

  draftRef.current = draft;
  currentRef.current = current;

  // ------------------------------------------------------------------ load data
  useEffect(() => {
    if (!attemptId) return;
    void Promise.all([
      api.get<AttemptStatus>(`/attempts/${attemptId}`),
      api.get<Question[]>(`/attempts/${attemptId}/questions`),
      api.get<Answer[]>(`/attempts/${attemptId}/answers`),
    ])
      .then(([status, qs, ans]) => {
        setAttempt(status);
        setQuestions(qs);
        const map = new Map(ans.map((a) => [a.question_id, a]));
        setAnswers(map);
        setRemaining(status.remaining_seconds);
        if (status.is_expired) {
          setError("This attempt has expired. Submit to finalize.");
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load the exam."));
  }, [attemptId]);

  // switch question -> swap draft
  useEffect(() => {
    const q = questions?.[current];
    if (!q) return;
    setDraft(answers.get(q.id)?.answer_text ?? "");
  }, [current, questions, answers]);

  // ------------------------------------------------------------------ timer
  useEffect(() => {
    if (!attempt) return;
    const tick = setInterval(() => {
      setRemaining((prev) => {
        if (prev <= 1) {
          clearInterval(tick);
          void submitNow();
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(tick);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt]);

  // ------------------------------------------------------------------ autosave
  const saveDraft = useCallback(async (force = false): Promise<void> => {
    if (inFlightSaveRef.current) {
      await inFlightSaveRef.current;
    }
    const q = questions?.[currentRef.current];
    const text = draftRef.current;
    if (!attemptId || !q) return;
    const now = Date.now();
    if (!force && now - lastSavedRef.current < 500) return;
    lastSavedRef.current = now;
    setSaveState("saving");
    const task = (async () => {
      try {
        const saved = await api.post<Answer>(`/attempts/${attemptId}/answers`, {
          question_id: q.id,
          answer_text: text,
          answer_source: "typed",
        });
        setAnswers((prev) => {
          const next = new Map(prev);
          next.set(q.id, saved);
          return next;
        });
        setSaveState("saved");
      } catch {
        setSaveState("error");
      } finally {
        inFlightSaveRef.current = null;
      }
    })();
    inFlightSaveRef.current = task;
    await task;
  }, [attemptId, questions]);

  function scheduleSave() {
    setSaveState("saving");
    if (saveTimer.current) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => void saveDraft(), AUTOSAVE_MS);
  }

  useEffect(() => {
    return () => {
      if (saveTimer.current) window.clearTimeout(saveTimer.current);
      if (draftRef.current && questions?.[currentRef.current]) {
        void saveDraft();
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ------------------------------------------------------------------ voice
  useEffect(() => {
    const w = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike;
      webkitSpeechRecognition?: new () => SpeechRecognitionLike;
    };
    const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (Ctor) {
      const rec = new Ctor();
      rec.lang = "en-US";
      rec.interimResults = true;
      rec.continuous = true;
      rec.onresult = (event) => {
        let interimText = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const result = event.results[i];
          const transcript = result[0].transcript;
          if (result.isFinal) {
            setDraft((prev) => `${prev} ${transcript}`.trim());
            interimText = "";
            scheduleSave();
          } else {
            interimText += transcript;
          }
        }
        setInterim(interimText);
      };
      rec.onerror = () => setListening(false);
      rec.onend = () => setListening(false);
      recognitionRef.current = rec;
      setSpeechAvailable(true);
    } else {
      setSpeechAvailable(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function toggleListening() {
    const rec = recognitionRef.current;
    if (!rec) return;
    if (listening) {
      rec.stop();
      setListening(false);
    } else {
      rec.start();
      setListening(true);
    }
  }

  // ------------------------------------------------------------------ webcam monitoring
  useEffect(() => {
    let cancelled = false;
    async function start() {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { width: 640, height: 480 },
          audio: false,
        });
        if (cancelled) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        streamRef.current = stream;
        if (videoRef.current) {
          videoRef.current.srcObject = stream;
          void videoRef.current.play();
        }
        setCamActive(true);
      } catch {
        setCamError(
          "Camera monitoring is unavailable. Please check camera permissions. Your exam continues without monitoring."
        );
      }
    }
    void start();
    return () => {
      cancelled = true;
      streamRef.current?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  useEffect(() => {
    if (!camActive || !attemptId) return;
    const interval = window.setInterval(() => {
      const video = videoRef.current;
      if (!video || video.readyState < 2) return;
      const canvas = document.createElement("canvas");
      canvas.width = 320;
      canvas.height = 240;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const b64 = canvas.toDataURL("image/jpeg", 0.6).split(",")[1];
      api
        .post<FrameStatus>("/monitoring/frames", {
          image_b64: b64,
          attempt_id: attemptId,
        })
        .then(setMonitor)
        .catch(() => {
          /* transient network issues are ignored; exam continues */
        });
    }, FRAME_INTERVAL_MS);
    return () => window.clearInterval(interval);
  }, [camActive, attemptId]);

  useEffect(() => {
    function onBlur() {
      if (focusWarned || !attemptId) return;
      setFocusWarned(true);
      void api.post("/monitoring/events", [
        {
          event_type: "WINDOW_FOCUS_LOST",
          confidence: 0.9,
          metadata: { window: "browser" },
        },
      ]).catch(() => undefined);
    }
    function onFocus() {
      setFocusWarned(false);
    }
    window.addEventListener("blur", onBlur);
    window.addEventListener("focus", onFocus);
    return () => {
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("focus", onFocus);
    };
  }, [attemptId, focusWarned]);

  // ------------------------------------------------------------------ submit
  async function submitNow(): Promise<void> {
    if (!attemptId || submitting) return;
    setSubmitting(true);
    try {
      if (saveTimer.current) {
        window.clearTimeout(saveTimer.current);
        saveTimer.current = null;
      }
      await saveDraft(true);
      await api.post(`/attempts/${attemptId}/submit`);
      navigate(`/results/${attemptId}`, { replace: true });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Submission failed. Please try again.");
      setSubmitting(false);
    }
  }

  function goTo(idx: number) {
    void saveDraft();
    setCurrent(idx);
  }

  if (!questions || !attempt) {
    return (
      <div className="exam-shell">
        {error ? <Alert kind="error">{error}</Alert> : null}
        <Spinner label="Preparing your exam..." />
      </div>
    );
  }

  const q = questions[current];
  const answeredCount = questions.filter((x) => answers.get(x.id)?.answer_text?.trim()).length;
  const isLast = current === questions.length - 1;

  return (
    <div className="exam-shell">
      <header className="exam-topbar">
        <div>
          <h2>Exam in progress</h2>
          <span className="muted">{answeredCount}/{questions.length} answered</span>
        </div>
        <div className="exam-topbar-right">
          <div className={`timer ${remaining < 300 ? "timer-warn" : ""}`}>
            <span className="timer-label">Time remaining</span>
            <strong>{formatDuration(remaining)}</strong>
          </div>
          <button className="btn btn-primary" onClick={() => setSubmitOpen(true)}>
            Submit exam
          </button>
        </div>
      </header>

      {error ? <Alert kind="error">{error}</Alert> : null}

      <div className="exam-layout">
        <div className="exam-main">
          <div className="card">
            <div className="question-head">
              <span className="badge badge-neutral">
                Question {current + 1} of {questions.length}
              </span>
              <span className="badge badge-info">{q.marks} marks</span>
            </div>
            <p className="question-text">{q.question_text}</p>

            <div className="answer-tools">
              <span className="tool-chip">✍️ Typed answer</span>
              {speechAvailable === true ? (
                <span
                  className={`tool-chip tool-chip-action ${listening ? "recording" : ""}`}
                  onClick={toggleListening}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => e.key === "Enter" && toggleListening()}
                >
                  {listening ? "⏹ Stop recording" : "🎤 Speak your answer"}
                </span>
              ) : speechAvailable === false ? (
                <span className="tool-chip tool-chip-disabled" title="Web Speech API not supported">
                  🎤 Voice input unavailable in this browser — please type
                </span>
              ) : null}
              <span className={`save-state save-state-${saveState}`}>
                {saveState === "saving" && "Saving..."}
                {saveState === "saved" && "Saved ✓"}
                {saveState === "error" && "Save failed — retrying on next change"}
                {saveState === "idle" && " "}
              </span>
            </div>

            <textarea
              className="answer-area"
              value={draft}
              onChange={(e) => {
                setDraft(e.target.value);
                scheduleSave();
              }}
              placeholder="Type your answer here..."
              rows={10}
            />
            {interim ? <div className="interim-text">Listening: {interim}…</div> : null}

            <div className="question-nav">
              <button
                className="btn"
                disabled={current === 0}
                onClick={() => goTo(current - 1)}
              >
                ← Previous
              </button>
              {isLast ? (
                <button className="btn btn-primary" onClick={() => setSubmitOpen(true)}>
                  Finish &amp; submit
                </button>
              ) : (
                <button className="btn btn-primary" onClick={() => goTo(current + 1)}>
                  Save &amp; next →
                </button>
              )}
            </div>
          </div>
        </div>

        <aside className="exam-side">
          <div className="card">
            <h3>Questions</h3>
            <div className="question-grid">
              {questions.map((question, idx) => {
                const has = !!answers.get(question.id)?.answer_text?.trim();
                return (
                  <button
                    key={question.id}
                    className={`q-dot ${idx === current ? "q-dot-current" : ""} ${has ? "q-dot-answered" : ""}`}
                    onClick={() => goTo(idx)}
                    title={`Question ${idx + 1}${has ? " (answered)" : ""}`}
                  >
                    {idx + 1}
                  </button>
                );
              })}
            </div>
            <p className="muted small">Green = answered</p>
          </div>

          <div className="card">
            <div className="cam-head">
              <h3>Webcam</h3>
              <Badge kind={camActive ? "success" : "neutral"}>{camActive ? "Active" : "Off"}</Badge>
            </div>
            <video ref={videoRef} className="cam-video" muted playsInline />
            {camError ? <p className="cam-error">{camError}</p> : null}
            {monitor ? (
              <div className="monitor-status">
                <div>
                  Face:{" "}
                  <Badge kind={monitor.face_detected ? "success" : "danger"}>
                    {monitor.face_detected ? "Detected" : "Not detected"}
                  </Badge>
                </div>
                {monitor.face_count > 1 ? (
                  <Alert kind="error">Monitoring alert: multiple faces detected.</Alert>
                ) : null}
                {monitor.alert === "FACE_NOT_DETECTED" && !monitor.face_detected ? (
                  <Alert kind="info">No face detected — ensure you are in front of the camera.</Alert>
                ) : null}
              </div>
            ) : (
              camActive && <p className="monitor-status muted">Monitoring: initializing…</p>
            )}
            <p className="muted small">Frames are analyzed and discarded — footage is never stored.</p>
          </div>
        </aside>
      </div>

      <Modal
        open={submitOpen}
        title="Submit examination"
        onClose={() => setSubmitOpen(false)}
        footer={
          <>
            <button className="btn" onClick={() => setSubmitOpen(false)} disabled={submitting}>
              Keep working
            </button>
            <button
              className="btn btn-primary"
              onClick={() => void submitNow()}
              disabled={submitting}
            >
              {submitting ? "Evaluating..." : "Submit now"}
            </button>
          </>
        }
      >
        <p>
          You answered <strong>{answeredCount}</strong> of <strong>{questions.length}</strong> questions.
        </p>
        <p>
          After submission, all answers are evaluated by the AI pipeline and you will receive your
          score and feedback immediately.
        </p>
      </Modal>
    </div>
  );
}