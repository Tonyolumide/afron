import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "@/auth/AuthContext";
import { DashboardLayout, PublicLayout } from "@/components/Layout";
import { LandingPage } from "@/pages/LandingPage";
import { LoginPage } from "@/pages/LoginPage";
import { OverviewPage } from "@/pages/dashboard/OverviewPage";
import { ProvidersPage } from "@/pages/dashboard/ProvidersPage";
import { ProviderDetailPage } from "@/pages/dashboard/ProviderDetailPage";
import { TransactionsPage } from "@/pages/dashboard/TransactionsPage";
import { TransactionDetailPage } from "@/pages/dashboard/TransactionDetailPage";
import { ComplianceQueuePage } from "@/pages/dashboard/ComplianceQueuePage";

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { token, loading } = useAuth();
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-ink-500">
        Loading session…
      </div>
    );
  }
  if (!token) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <Routes>
      <Route element={<PublicLayout />}>
        <Route index element={<LandingPage />} />
        <Route path="login" element={<LoginPage />} />
      </Route>
      <Route
        path="dashboard"
        element={
          <RequireAuth>
            <DashboardLayout />
          </RequireAuth>
        }
      >
        <Route index element={<OverviewPage />} />
        <Route path="providers" element={<ProvidersPage />} />
        <Route path="providers/:providerId" element={<ProviderDetailPage />} />
        <Route path="transactions" element={<TransactionsPage />} />
        <Route
          path="transactions/:transactionId"
          element={<TransactionDetailPage />}
        />
        <Route path="compliance" element={<ComplianceQueuePage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
