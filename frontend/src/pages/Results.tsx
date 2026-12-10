import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../services/api";
import { Result } from "../types";
import { Alert, Badge, Spinner, statusKind } from "../components/UI";
import { Layout } from "../components/Layout";
import { useAuth } from "../context/AuthContext";

export default function Results() {
  const { attemptId } = useParams();
  const { user } = useAuth();
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!attemptId) return;
    api
      .get<Result>(`/results/${attemptId}`)
      .then(setResult)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load the result."));
  }, [attemptId]);

  return (
    <Layout active="dashboard">
      {error ? <Alert kind="error">{error}</Alert> : null}
      {!result ? (
        <Spinner label="Loading result..." />
      ) : (
        <div className="results-wrap">
          <div className="card result-header">
            <div>
              <h1>{result.exam_title}</h1>
              <p className="muted">Evaluation status: {result.evaluation_status}</p>
            </div>
            <div className="result-score">
              <div className="result-big">
                {result.marks_obtained}/{result.total_marks}
              </div>
              <div className="result-pct">{result.percentage ?? "—"}%</div>
              <Badge kind={statusKind(result.final_status)}>{result.final_status}</Badge>
              {result.suspicious_event_count > 0 ? (
                <p className="muted small">
                  {result.suspicious_event_count} suspicious event(s) recorded during this attempt —
                  will be reviewed by the examiner.
                </p>
              ) : null}
            </div>
          </div>

          <div className="card">
            <h2>Questions</h2>
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Question</th>
                  <th>Score</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {result.question_scores.map((qs, i) => (
                  <tr key={qs.question_id}>
                    <td>{i + 1}</td>
                    <td>{qs.question_text}</td>
                    <td>
                      {qs.marks_awarded !== null ? (
                        <strong>
                          {qs.marks_awarded}/{qs.max_marks}
                        </strong>
                      ) : (
                        <em>pending review</em>
                      )}
                    </td>
                    <td>
                      <Badge kind={statusKind(qs.status)}>{qs.status}</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="feedback-grid">
            <div className="card">
              <h2>AI evaluation — strengths</h2>
              {result.strengths.length ? (
                <ul className="feedback-list">
                  {result.strengths.map((s, i) => (
                    <li key={i}>• {s}</li>
                  ))}
                </ul>
              ) : (
                <p className="muted">No strengths identified.</p>
              )}
            </div>
            <div className="card">
              <h2>Areas for improvement</h2>
              {result.improvements.length ? (
                <ul className="feedback-list">
                  {result.improvements.map((s, i) => (
                    <li key={i}>• {s}</li>
                  ))}
                </ul>
              ) : (
                <p className="muted">No improvement areas identified.</p>
              )}
            </div>
          </div>

          <p className="muted small disclaimer">
            This is an AI-assisted evaluation based on semantic similarity and concept coverage.
            Results are always subject to examiner review.
          </p>
          {user?.role === "admin" ? (
            <a className="btn" href={`/admin/attempts/${result.attempt_id}`}>
              Open evaluation review →
            </a>
          ) : null}
        </div>
      )}
    </Layout>
  );
}