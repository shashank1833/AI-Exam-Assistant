import { FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../services/api";
import { Exam } from "../../types";
import { Alert, EmptyState, Modal, PageHeader, Spinner } from "../../components/UI";
import { Layout } from "../../components/Layout";
import { ApiError } from "../../services/api";

interface ExamForm {
  title: string;
  description: string;
  duration_minutes: number;
  total_marks: number;
}

const emptyForm: ExamForm = { title: "", description: "", duration_minutes: 30, total_marks: 0 };

export default function AdminExams() {
  const [exams, setExams] = useState<Exam[] | null>(null);
  const [error, setError] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Exam | null>(null);
  const [form, setForm] = useState<ExamForm>(emptyForm);
  const [busy, setBusy] = useState(false);

  function load() {
    api
      .get<Exam[]>("/exams")
      .then(setExams)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load exams."));
  }

  useEffect(load, []);

  function openCreate() {
    setEditing(null);
    setForm(emptyForm);
    setModalOpen(true);
  }

  function openEdit(exam: Exam) {
    setEditing(exam);
    setForm({
      title: exam.title,
      description: exam.description,
      duration_minutes: exam.duration_minutes,
      total_marks: exam.total_marks,
    });
    setModalOpen(true);
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      if (editing) {
        await api.put(`/exams/${editing.id}`, form);
      } else {
        await api.post("/exams", form);
      }
      setModalOpen(false);
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Save failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(exam: Exam) {
    if (!window.confirm(`Delete exam "${exam.title}" and all its questions? This cannot be undone.`)) return;
    try {
      await api.del(`/exams/${exam.id}`);
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Delete failed.");
    }
  }

  return (
    <Layout active="exams">
      <PageHeader
        title="Exam management"
        subtitle="Create examinations and manage their subjective questions"
        action={
          <button className="btn btn-primary" onClick={openCreate}>
            + New exam
          </button>
        }
      />
      {error ? <Alert kind="error">{error}</Alert> : null}
      {!exams ? (
        <Spinner label="Loading exams..." />
      ) : exams.length === 0 ? (
        <EmptyState title="No exams yet" hint="Create your first exam to get started." />
      ) : (
        <div className="table-card">
          <table className="table">
            <thead>
              <tr>
                <th>Title</th>
                <th>Duration</th>
                <th>Questions</th>
                <th>Total marks</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {exams.map((exam) => (
                <tr key={exam.id}>
                  <td>
                    <Link to={`/admin/exams/${exam.id}`} className="link">
                      {exam.title}
                    </Link>
                  </td>
                  <td>{exam.duration_minutes} min</td>
                  <td>{exam.question_count}</td>
                  <td>{exam.total_marks}</td>
                  <td className="row-actions">
                    <button className="btn btn-sm" onClick={() => openEdit(exam)}>
                      Edit
                    </button>
                    <button className="btn btn-sm btn-danger" onClick={() => void handleDelete(exam)}>
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal
        open={modalOpen}
        title={editing ? "Edit exam" : "Create exam"}
        onClose={() => setModalOpen(false)}
        footer={
          <>
            <button className="btn" onClick={() => setModalOpen(false)}>
              Cancel
            </button>
            <button className="btn btn-primary" form="exam-form" disabled={busy}>
              {busy ? "Saving..." : "Save"}
            </button>
          </>
        }
      >
        <form id="exam-form" className="form" onSubmit={(e) => void handleSave(e)}>
          <label>
            Title
            <input
              value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
              required
            />
          </label>
          <label>
            Description
            <textarea
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              rows={3}
            />
          </label>
          <div className="form-row">
            <label>
              Duration (minutes)
              <input
                type="number"
                min={1}
                max={1440}
                value={form.duration_minutes}
                onChange={(e) =>
                  setForm({ ...form, duration_minutes: Number(e.target.value) || 30 })
                }
              />
            </label>
            <label>
              Total marks
              <input
                type="number"
                min={0}
                step="0.5"
                value={form.total_marks}
                onChange={(e) => setForm({ ...form, total_marks: Number(e.target.value) || 0 })}
              />
            </label>
          </div>
        </form>
      </Modal>
    </Layout>
  );
}