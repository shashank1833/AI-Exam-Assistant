import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./context/AuthContext";
import Login from "./pages/Login";
import Register from "./pages/Register";
import CandidateDashboard from "./pages/CandidateDashboard";
import ExamTaking from "./pages/ExamTaking";
import Results from "./pages/Results";
import AdminDashboard from "./pages/admin/AdminDashboard";
import AdminExams from "./pages/admin/AdminExams";
import AdminExamDetail from "./pages/admin/AdminExamDetail";
import AdminResults from "./pages/admin/AdminResults";
import AdminAttemptDetail from "./pages/admin/AdminAttemptDetail";
import { Spinner } from "./components/UI";

function Protected({ children, roles }: { children: JSX.Element; roles?: string[] }) {
  const { user, loading } = useAuth();
  if (loading) return <Spinner label="Loading..." />;
  if (!user) return <Navigate to="/login" replace />;
  if (roles && !roles.includes(user.role)) return <Navigate to="/" replace />;
  return children;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route
        path="/"
        element={
          <Protected>
            <CandidateDashboard />
          </Protected>
        }
      />
      <Route
        path="/exam/:examId/attempt/:attemptId"
        element={
          <Protected>
            <ExamTaking />
          </Protected>
        }
      />
      <Route
        path="/results/:attemptId"
        element={
          <Protected>
            <Results />
          </Protected>
        }
      />
      <Route
        path="/admin"
        element={
          <Protected roles={["admin"]}>
            <AdminDashboard />
          </Protected>
        }
      />
      <Route
        path="/admin/exams"
        element={
          <Protected roles={["admin"]}>
            <AdminExams />
          </Protected>
        }
      />
      <Route
        path="/admin/exams/:examId"
        element={
          <Protected roles={["admin"]}>
            <AdminExamDetail />
          </Protected>
        }
      />
      <Route
        path="/admin/results"
        element={
          <Protected roles={["admin"]}>
            <AdminResults />
          </Protected>
        }
      />
      <Route
        path="/admin/attempts/:attemptId"
        element={
          <Protected roles={["admin"]}>
            <AdminAttemptDetail />
          </Protected>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}