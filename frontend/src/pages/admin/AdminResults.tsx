import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../services/api";
import { AdminResultRow } from "../../types";
import { Alert, Badge, EmptyState, PageHeader, Spinner, statusKind } from "../../components/UI";
import { Layout } from "../../components/Layout";

export default function AdminResults() {
  const [rows, setRows] = useState<AdminResultRow[] | null>(null);
  const [error, setError] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [query, setQuery] = useState("");

  function load(filter: string, q: string) {
    const params = new URLSearchParams();
    if (filter !== "all") params.set("final_status", filter);
    if (q.trim()) params.set("q", q.trim());
    api
      .get<AdminResultRow[]>(`/admin/results?${params.toString()}`)
      .then(setRows)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load results."));
  }

  useEffect(() => {
    load(statusFilter, query);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter]);

  function handleSearch(e: FormEvent) {
    e.preventDefault();
    load(statusFilter, query);
  }

  const statusOptions = ["all", "passed", "failed", "under_review", "flagged"];

  return (
    <Layout active="results">
      <PageHeader title="Results overview" subtitle="All completed attempts, filterable by status" />
      {error ? <Alert kind="error">{error}</Alert> : null}

      <div className="filter-bar">
        {statusOptions.map((s) => (
          <button
            key={s}
            className={`btn btn-sm ${statusFilter === s ? "btn-primary" : ""}`}
            onClick={() => setStatusFilter(s)}
          >
            {s === "all" ? "All" : s.replace("_", " ")}
          </button>
        ))}
        <form onSubmit={(e) => handleSearch(e)} className="search-form">
          <input
            placeholder="Search candidate or exam..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button className="btn btn-sm btn-primary" type="submit">
            Search
          </button>
        </form>
      </div>

      {!rows ? (
        <Spinner label="Loading results..." />
      ) : rows.length === 0 ? (
        <EmptyState title="No results found" hint="Completed attempts will appear here." />
      ) : (
        <div className="table-card">
          <table className="table">
            <thead>
              <tr>
                <th>Candidate</th>
                <th>Exam</th>
                <th>Score</th>
                <th>Status</th>
                <th>Suspicious</th>
                <th>Submitted</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.attempt_id}>
                  <td>
                    <div>{r.candidate_name}</div>
                    <div className="muted small">{r.candidate_email}</div>
                  </td>
                  <td>{r.exam_title}</td>
                  <td>
                    {r.marks_obtained !== null ? (
                      <>
                        <strong>
                          {r.marks_obtained}/{r.total_marks}
                        </strong>
                        <div className="muted small">{r.percentage?.toFixed(1)}%</div>
                      </>
                    ) : (
                      <em>pending</em>
                    )}
                  </td>
                  <td>
                    <Badge kind={statusKind(r.final_status)}>{r.final_status}</Badge>
                  </td>
                  <td>{r.suspicious_event_count}</td>
                  <td>{r.submitted_at ? new Date(r.submitted_at).toLocaleString() : "—"}</td>
                  <td>
                    <Link className="btn btn-sm" to={`/admin/attempts/${r.attempt_id}`}>
                      Review →
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Layout>
  );
}