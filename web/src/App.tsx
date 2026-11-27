import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { BackendConnectionGate } from "./components/BackendConnectionGate";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { WorkspacePage } from "./pages/WorkspacePage";

export default function App() {
  return (
    <ErrorBoundary>
      <BrowserRouter>
        <BackendConnectionGate>
          <Routes>
            <Route path="/" element={<Navigate to="/timeline/all" replace />} />
            <Route path="/timeline/all" element={<WorkspacePage />} />
            <Route path="/timeline/all/content/:contentId" element={<WorkspacePage />} />
            <Route path="/timeline/sources/:sourceId" element={<WorkspacePage />} />
            <Route path="/timeline/sources/:sourceId/content/:contentId" element={<WorkspacePage />} />
            <Route path="*" element={<Navigate to="/timeline/all" replace />} />
          </Routes>
        </BackendConnectionGate>
      </BrowserRouter>
    </ErrorBoundary>
  );
}
