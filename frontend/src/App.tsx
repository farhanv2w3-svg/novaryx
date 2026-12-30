import { Navigate, Route, Routes } from 'react-router-dom';
import Layout from './components/Layout';
import { Spinner } from './components/ui';
import { useAuth } from './lib/auth';
import LoginPage from './pages/LoginPage';
import DashboardPage from './pages/DashboardPage';
import NewProjectPage from './pages/NewProjectPage';
import ProjectLayout from './pages/ProjectLayout';
import ConversationPage from './pages/ConversationPage';
import ResearchPage from './pages/ResearchPage';
import BlueprintPage from './pages/BlueprintPage';
import ArchitecturePage from './pages/ArchitecturePage';
import RoadmapPage from './pages/RoadmapPage';
import TasksPage from './pages/TasksPage';
import ValidationPage from './pages/ValidationPage';
import HistoryPage from './pages/HistoryPage';
import ApiControlPage from './pages/ApiControlPage';
import SettingsPage from './pages/SettingsPage';

function RequireAuth({ children }: { children: JSX.Element }) {
  const { user, loading } = useAuth();
  if (loading) {
    return (
      <div className="splash">
        <Spinner label="Starting NOVARYX…" />
      </div>
    );
  }
  if (!user) return <Navigate to="/login" replace />;
  return children;
}

function AdminOnly({ children }: { children: JSX.Element }) {
  const { user } = useAuth();
  if (user?.role !== 'admin') {
    return (
      <div className="page">
        <div className="empty">
          <div className="empty-title">Administrator access required</div>
          <div className="empty-body">Ask the account that created this workspace (the first registered user) to manage providers and quotas.</div>
        </div>
      </div>
    );
  }
  return children;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<DashboardPage />} />
        <Route path="new" element={<NewProjectPage />} />
        <Route path="projects/:projectId" element={<ProjectLayout />}>
          <Route index element={<Navigate to="conversation" replace />} />
          <Route path="conversation" element={<ConversationPage />} />
          <Route path="research" element={<ResearchPage />} />
          <Route path="blueprint" element={<BlueprintPage />} />
          <Route path="architecture" element={<ArchitecturePage />} />
          <Route path="roadmap" element={<RoadmapPage />} />
          <Route path="tasks" element={<TasksPage />} />
          <Route path="validation" element={<ValidationPage />} />
          <Route path="history" element={<HistoryPage />} />
        </Route>
        <Route
          path="api-control"
          element={
            <AdminOnly>
              <ApiControlPage />
            </AdminOnly>
          }
        />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
