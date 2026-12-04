import { Navigate, Route, Routes } from "react-router";

import { Layout } from "@/components/Layout";
import { useMe } from "@/hooks/useAuth";
import { useLiveEvents } from "@/hooks/useLiveEvents";
import { isUnauthorized } from "@/lib/http";
import { IncidentPage } from "@/pages/IncidentPage";
import { IncidentsPage } from "@/pages/IncidentsPage";
import { BreakItPage } from "@/pages/BreakItPage";
import { CostsPage } from "@/pages/CostsPage";
import { SignInPage } from "@/pages/SignInPage";

export function App() {
  const me = useMe();
  const live = useLiveEvents(me.isSuccess);

  if (me.isPending) return <p role="status">Loading…</p>;
  if (me.isError) {
    if (isUnauthorized(me.error)) return <SignInPage />;
    return <p role="alert">Faultline API unreachable.</p>;
  }

  return (
    <Routes>
      <Route element={<Layout me={me.data} live={live} />}>
        <Route index element={<IncidentsPage />} />
        <Route path="incidents/:id" element={<IncidentPage />} />
        <Route path="break" element={<BreakItPage />} />
        <Route path="costs" element={<CostsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
