import { Navigate, Route, Routes } from "react-router";
import { AuthProvider } from "./auth/AuthProvider";
import { RequireAuth } from "./auth/RequireAuth";
import { Layout } from "./layout/Layout";
import { ApplicationDetailPage } from "./pages/ApplicationDetailPage";
import { CandidateDetailPage } from "./pages/CandidateDetailPage";
import { CandidatesPage } from "./pages/CandidatesPage";
import { LoginPage } from "./pages/LoginPage";
import { PositionFormPage } from "./pages/PositionFormPage";
import { PipelinePage } from "./pages/PipelinePage";
import { PositionsPage } from "./pages/PositionsPage";
import { PositionViewPage } from "./pages/PositionViewPage";
import { SourcesPage } from "./pages/SourcesPage";

export function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireAuth />}>
          <Route element={<Layout />}>
            <Route path="/positions" element={<PositionsPage />} />
            <Route path="/positions/new" element={<PositionFormPage />} />
            <Route path="/positions/:id/edit" element={<PositionFormPage />} />
            <Route path="/positions/:id/pipeline" element={<PipelinePage />} />
            <Route path="/positions/:id" element={<PositionViewPage />} />
            <Route path="/candidates" element={<CandidatesPage />} />
            <Route path="/candidates/:id" element={<CandidateDetailPage />} />
            <Route path="/applications/:id" element={<ApplicationDetailPage />} />
            <Route path="/sources" element={<SourcesPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/positions" replace />} />
      </Routes>
    </AuthProvider>
  );
}
