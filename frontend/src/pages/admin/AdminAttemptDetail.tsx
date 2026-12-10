import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../../services/api";
import type { AdminAttemptDetail, EvaluationDetail } from "../../types";
import { Alert, Badge, PageHeader, Spinner, statusKind } from "../../components/UI";
import { Layout } from "../../components/Layout";
import { ApiError } from "../../services/api";

export default function AdminAttemptDetail() {
  const { attemptId } = useParams();
  const [detail, setDetail] = useState<AdminAttemptDetail | null>(null);
  const [error, setError] = useState("");
  const [overrideBusy, setOverrideBusy] = useState<Record<number, boolean>>({});

  function load() {
    if (!attemptId) return;
    api
      .get<AdminAttemptDetail>(`/admin/attempts/${attemptId}`)
      .then(setDetail)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load attempt."));
  }

  useEffect(load, [attemptId]);

  async function override(ev: AdminAttemptDetail["evaluations"][number], finalScore: number) {
    if (!ev.evaluation) return;
    setOverrideBusy((b) => ({ ...b, [ev.evaluation!.id]: true }));
    try {
      await api.put(`/admin/evaluations/${ev.evaluation.id}/override`, {
        marks_awarded: finalScore,
        note: "Manual override by examiner",
      });
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Override failed.");
    } finally {
      setOverrideBusy((b) => ({ ...b, [(ev.evaluation as EvaluationDetail).id]: false }));
    }
  }

  return (
    <Layout active="results">
      <PageHeader
        title="Attempt review"
        subtitle={`${detail?.candidate_name ?? "Candidate"} — ${detail?.exam_title ?? ""}`}
      />
      {error ? <Alert kind="error">{error}</Alert> : null}
      {!detail ? (
        <Spinner label="Loading attempt detail..." />
      ) : (
        <>
          <div className="card">
            <div className="detail-meta">
              <div>
                <span className="muted">Candidate</span>
                <strong>
                  {detail.candidate_name} ({detail.candidate_email})
                </strong>
              </div>
              <div>
                <span className="muted">Exam</span>
                <strong>{detail.exam_title}</strong>
              </div>
              <div>
                <span className="muted">Status</span>
                <Badge kind={statusKind(detail.status)}>{detail.status}</Badge>
              </div>
              <div>
                <span className="muted">Total score</span>
                <strong>{detail.total_score ?? "pending"}</strong>
              </div>
              <div>
                <span className="muted">Started</span>
                <strong>{new Date(detail.started_at).toLocaleString()}</strong>
              </div>
              <div>
                <span className="muted">Submitted</span>
                <strong>
                  {detail.submitted_at ? new Date(detail.submitted_at).toLocaleString() : "—"}
                </strong>
              </div>
              <div>
                <span className="muted">Suspicious events</span>
                <strong>{detail.suspicious_event_count}</strong>
              </div>
            </div>
          </div>

          <h2 className="section-title">Answer evaluations</h2>
          {detail.evaluations.map((ev, i) => (
            <div className="card eval-admin-card" key={ev.question_id}>
              <div className="eval-admin-head">
                <span className="badge badge-info">
                  Q{i + 1} · {ev.evaluation?.max_marks ?? "?"} marks
                </span>
                {ev.evaluation?.overridden ? <Badge kind="warning">manually overridden</Badge> : null}
              </div>
              <p className="question-text">
                <strong>{ev.question_text}</strong>
              </p>
              <div className="answer-compare">
                <div className="answer-box">
                  <span className="muted small">Reference answer</span>
                  <p>{ev.reference_answer || <em>none</em>}</p>
                </div>
                <div className="answer-box candidate">
                  <span className="muted small">
                    Candidate answer ({ev.answer_source})
                  </span>
                  <p>{ev.candidate_answer || <em>no answer given</em>}</p>
                </div>
              </div>
              {ev.evaluation ? (
                <>
                  <div className="score-grid">
                  <div>
                    <span className="muted">Semantic</span>
                    <strong>{((ev.evaluation.semantic_score ?? 0) * 100).toFixed(0)}</strong>
                  </div>
                  <div>
                    <span className="muted">Concept</span>
                    <strong>{((ev.evaluation.concept_score ?? 0) * 100).toFixed(0)}</strong>
                  </div>
                  <div>
                    <span className="muted">Relevance</span>
                    <strong>{((ev.evaluation.relevance_score ?? 0) * 100).toFixed(0)}</strong>
                  </div>
                  <div>
                    <span className="muted">Marks awarded</span>
                    <strong className="hl">
                      {ev.evaluation.marks_awarded}/{ev.evaluation.max_marks}
                    </strong>
                  </div>
                </div>
                {ev.evaluation.feedback ? (
                  <p className="eval-feedback">"{ev.evaluation.feedback}"</p>
                ) : null}
                <div className="override-bar">
                  <span className="muted small">Override marks:</span>
                  <button
                    className="btn btn-sm"
                    disabled={overrideBusy[ev.evaluation.id] || (ev.evaluation.marks_awarded ?? 0) === 0}
                    onClick={() => void override(ev, 0)}
                  >
                    0
                  </button>
                  {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((m) =>
                    m <= (ev.evaluation?.max_marks ?? 0) ? (
                      <button
                        key={m}
                        className="btn btn-sm"
                        disabled={overrideBusy[ev.evaluation!.id]}
                        onClick={() => void override(ev, m)}
                      >
                        {m}
                      </button>
                    ) : null
                  )}
                </div>
                  </>
                ) : (
                <p className="muted">Not evaluated yet.</p>
              )}
            </div>
          ))}

          <h2 className="section-title">Monitoring events</h2>
          {detail.monitoring_events.length === 0 ? (
            <div className="card">
              <p className="muted">No monitoring events recorded for this attempt.</p>
            </div>
          ) : (
            <div className="table-card">
              <table className="table">
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Event</th>
                    <th>Confidence</th>
                    <th>Details</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.monitoring_events.map((ev) => (
                    <tr key={ev.id}>
                      <td>{new Date(ev.timestamp).toLocaleString()}</td>
                      <td>
                        <Badge kind={ev.event_type.includes("FALSE") ? "neutral" : "info"}>
                          {ev.event_type}
                        </Badge>
                      </td>
                      <td>{ev.confidence !== null ? `${(ev.confidence * 100).toFixed(0)}%` : "—"}</td>
                      <td className="muted small">
                        {ev.metadata ? JSON.stringify(ev.metadata) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <a className="btn" href="/admin/results">
            ← Back to results
          </a>
        </>
      )}
    </Layout>
  );
}