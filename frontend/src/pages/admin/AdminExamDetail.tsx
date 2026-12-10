import { FormEvent, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../../services/api";
import { Exam, Question } from "../../types";
import { Alert, EmptyState, Modal, PageHeader, Spinner } from "../../components/UI";
import { Layout } from "../../components/Layout";
import { ApiError } from "../../services/api";

interface QuestionForm {
  question_text: string;
  reference_answer: string;
  marks: number;
  question_type: "subjective";
}

const emptyQuestion: QuestionForm = {
  question_text: "",
  reference_answer: "",
  marks: 5,
  question_type: "subjective",
};

export default function AdminExamDetail() {
  const { examId } = useParams();
  const [exam, setExam] = useState<Exam | null>(null);
  const [questions, setQuestions] = useState<Question[] | null>(null);
  const [error, setError] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Question | null>(null);
  const [form, setForm] = useState<QuestionForm>(emptyQuestion);
  const [busy, setBusy] = useState(false);

  function load() {
    if (!examId) return;
    void Promise.all([
      api.get<Exam>(`/exams/${examId}`),
      api.get<Question[]>(`/exams/${examId}/questions`),
    ])
      .then(([e, qs]) => {
        setExam(e);
        setQuestions(qs);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load exam."));
  }

  useEffect(load, [examId]);

  function openCreate() {
    setEditing(null);
    setForm(emptyQuestion);
    setModalOpen(true);
  }

  function openEdit(q: Question) {
    setEditing(q);
    setForm({
      question_text: q.question_text,
      reference_answer: q.reference_answer,
      marks: q.marks,
      question_type: "subjective",
    });
    setModalOpen(true);
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      if (editing) {
        await api.put(`/questions/${editing.id}`, form);
      } else {
        await api.post(`/exams/${examId}/questions`, form);
      }
      setModalOpen(false);
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(q: Question) {
    if (!window.confirm("Delete this question?")) return;
    try {
      await api.del(`/questions/${q.id}`);
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Delete failed.");
    }
  }

  return (
    <Layout active="exams">
      <PageHeader
        title={exam?.title ?? "Exam"}
        subtitle="Questions are evaluated against their reference answers using semantic embeddings"
        action={
          <button className="btn btn-primary" onClick={openCreate}>
            + Add question
          </button>
        }
      />
      {error ? <Alert kind="error">{error}</Alert> : null}
      {!exam || !questions ? (
        <Spinner label="Loading questions..." />
      ) : questions.length === 0 ? (
        <EmptyState
          title="No questions yet"
          hint="Add subjective questions with reference answers so candidates can be evaluated automatically."
        />
      ) : (
        questions.map((q, i) => (
          <div className="card question-admin-card" key={q.id}>
            <div className="question-admin-head">
              <span className="badge badge-info">{q.marks} marks</span>
              <span className="badge badge-neutral">{q.question_type}</span>
            </div>
            <p className="question-text">
              <strong>Q{i + 1}.</strong> {q.question_text}
            </p>
            <div className="reference-answer">
              <span className="muted small">Reference answer:</span>
              <p>{q.reference_answer || <em>No reference answer set.</em>}</p>
            </div>
            <div className="row-actions">
              <button className="btn btn-sm" onClick={() => openEdit(q)}>
                Edit
              </button>
              <button className="btn btn-sm btn-danger" onClick={() => void handleDelete(q)}>
                Delete
              </button>
            </div>
          </div>
        ))
      )}

      <Modal
        open={modalOpen}
        title={editing ? "Edit question" : "Add question"}
        onClose={() => setModalOpen(false)}
        footer={
          <>
            <button className="btn" onClick={() => setModalOpen(false)}>
              Cancel
            </button>
            <button className="btn btn-primary" form="question-form" disabled={busy}>
              {busy ? "Saving..." : "Save"}
            </button>
          </>
        }
      >
        <form id="question-form" className="form" onSubmit={(e) => void handleSave(e)}>
          <label>
            Question text
            <textarea
              value={form.question_text}
              onChange={(e) => setForm({ ...form, question_text: e.target.value })}
              required
              rows={4}
            />
          </label>
          <label>
            Reference answer (used by the AI evaluator)
            <textarea
              value={form.reference_answer}
              onChange={(e) => setForm({ ...form, reference_answer: e.target.value })}
              rows={5}
            />
          </label>
          <div className="form-row">
            <label>
              Marks
              <input
                type="number"
                min={0.5}
                step={0.5}
                value={form.marks}
                onChange={(e) => setForm({ ...form, marks: Number(e.target.value) || 0 })}
              />
            </label>
          </div>
        </form>
      </Modal>
    </Layout>
  );
}