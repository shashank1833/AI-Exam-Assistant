import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../services/api";
import { Exam } from "../types";
import { EmptyState, PageHeader, Spinner } from "../components/UI";
import { Layout } from "../components/Layout";

export default function CandidateDashboard() {
  const [exams, setExams] = useState<Exam[] | null>(null);
  const [error, setError] = useState("");
  const navigate = useNavigate();

  useEffect(() => {
    api
      .get<Exam[]>("/exams")
      .then(setExams)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load exams."));
  }, []);

  async function startExam(exam: Exam) {
    const attempt = await api.post<{ id: number }>(`/exams/${exam.id}/start`);
    navigate(`/exam/${exam.id}/attempt/${attempt.id}`);
  }

  return (
    <Layout active="dashboard">
      <PageHeader
        title="Available examinations"
        subtitle="Select an exam to start. Webcam monitoring and a server-side timer will begin automatically."
      />
      {error ? <div className="alert alert-error">{error}</div> : null}
      {!exams ? (
        <Spinner label="Loading exams..." />
      ) : exams.length === 0 ? (
        <EmptyState title="No exams available" hint="Ask your administrator to publish an exam." />
      ) : (
        <div className="exam-grid">
          {exams.map((exam) => (
            <div className="card exam-card" key={exam.id}>
              <div className="exam-card-head">
                <h3>{exam.title}</h3>
                <div className="exam-meta">
                  <span>{exam.duration_minutes} min</span>
                  <span>{exam.question_count} question{exam.question_count === 1 ? "" : "s"}</span>
                  <span>{exam.total_marks} marks</span>
                </div>
              </div>
              <p className="exam-desc">{exam.description || "No description provided."}</p>
              <button className="btn btn-primary" onClick={() => void startExam(exam)}>
                Start exam
              </button>
            </div>
          ))}
        </div>
      )}
    </Layout>
  );
}