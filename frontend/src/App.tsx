import { Navigate, Route, Routes } from "react-router";
import { AuthProvider } from "./auth/AuthProvider";
import { RequireAuth } from "./auth/RequireAuth";
import { Layout } from "./layout/Layout";
import { CandidatesPage } from "./pages/CandidatesPage";
import { LoginPage } from "./pages/LoginPage";
import { PositionsPage } from "./pages/PositionsPage";

export function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireAuth />}>
          <Route element={<Layout />}>
            <Route path="/positions" element={<PositionsPage />} />
            <Route path="/candidates" element={<CandidatesPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/positions" replace />} />
      </Routes>
    </AuthProvider>
  );
}
