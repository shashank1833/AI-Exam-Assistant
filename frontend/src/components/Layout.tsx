import { ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

export function Layout({ children, active }: { children: ReactNode; active?: string }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  function handleLogout() {
    logout();
    navigate("/login");
  }

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>
      <header className="topbar">
        <Link to={user?.role === "admin" ? "/admin" : "/"} className="brand">
          <span className="brand-icon" aria-hidden="true">📝</span>
          <span>AI Exam Assistant</span>
        </Link>
        <nav className="topnav" aria-label="Primary navigation">
          {user?.role === "admin" ? (
            <>
              <Link to="/admin" className={active === "dashboard" ? "active" : ""}>
                Dashboard
              </Link>
              <Link to="/admin/exams" className={active === "exams" ? "active" : ""}>
                Exams
              </Link>
              <Link to="/admin/results" className={active === "results" ? "active" : ""}>
                Results
              </Link>
            </>
          ) : (
            <Link to="/" className={active === "dashboard" ? "active" : ""}>
              Dashboard
            </Link>
          )}
        </nav>
        <div className="topbar-user">
          <span className="user-chip">
            {user?.name}
            <span className="user-role">{user?.role === "admin" ? "Admin" : "Candidate"}</span>
          </span>
          <button className="btn btn-ghost" onClick={handleLogout}>
            Log out
          </button>
        </div>
      </header>
      <main id="main-content" className="content" tabIndex={-1}>
        {children}
      </main>
      <footer className="footer">
        AI-Powered Exam Assistant & Evaluation System &middot; FastAPI + React
      </footer>
    </div>
  );
}