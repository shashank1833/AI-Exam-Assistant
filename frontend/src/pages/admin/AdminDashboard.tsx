import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../services/api";
import { AdminStats } from "../../types";
import { PageHeader, Spinner, StatCard, Badge } from "../../components/UI";
import { Layout } from "../../components/Layout";

export default function AdminDashboard() {
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .get<AdminStats>("/admin/stats")
      .then(setStats)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load stats."));
  }, []);

  return (
    <Layout active="dashboard">
      <PageHeader
        title="Administrator dashboard"
        subtitle="Overview of examinations, candidates and suspicious activity"
        action={
          <Link className="btn btn-primary" to="/admin/exams">
            + New exam
          </Link>
        }
      />
      {error ? <div className="alert alert-error">{error}</div> : null}
      {!stats ? (
        <Spinner label="Loading statistics..." />
      ) : (
        <>
          <div className="stat-grid">
            <StatCard label="Total exams" value={stats.total_exams} />
            <StatCard label="Total candidates" value={stats.total_candidates} />
            <StatCard label="Completed attempts" value={stats.completed_attempts} />
            <StatCard
              label="Average score"
              value={stats.average_score !== null ? stats.average_score.toFixed(2) : "—"}
            />
            <StatCard label="Suspicious events" value={stats.suspicious_events} />
            <StatCard label="Flagged attempts" value={stats.flagged_attempts} />
          </div>
          <div className="quick-links">
            <Link className="card-link" to="/admin/exams">
              <h3>Manage exams</h3>
              <p>Create, edit and delete exams and subjective questions with reference answers.</p>
            </Link>
            <Link className="card-link" to="/admin/results">
              <h3>Review results</h3>
              <p>Inspect candidate scores, AI evaluation details and monitoring events.</p>
              {stats.flagged_attempts > 0 ? (
                <Badge kind="danger">{stats.flagged_attempts} flagged attempt(s) require review</Badge>
              ) : null}
            </Link>
          </div>
        </>
      )}
    </Layout>
  );
}