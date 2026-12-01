import { BrowserRouter, Navigate, Route, Routes, useParams } from "react-router-dom";

import { BackendConnectionGate } from "./components/BackendConnectionGate";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { WorkspacePage } from "./pages/WorkspacePage";
import { bloggersPath } from "./routes";

function LegacySourceRedirect() {
  const { sourceId, contentId } = useParams();
  return <Navigate to={bloggersPath(sourceId, contentId)} replace />;
}

export default function App() {
  return (
    <ErrorBoundary>
      <BrowserRouter>
        <BackendConnectionGate>
          <Routes>
            <Route path="/" element={<Navigate to="/topics" replace />} />
            <Route path="/topics" element={<WorkspacePage mode="topics" />} />
            <Route path="/topics/pool" element={<WorkspacePage mode="topics" pool />} />
            <Route path="/topics/:topicId" element={<WorkspacePage mode="topics" />} />
            <Route path="/bloggers" element={<WorkspacePage mode="bloggers" />} />
            <Route path="/bloggers/:sourceId" element={<WorkspacePage mode="bloggers" />} />
            <Route path="/timeline/all" element={<Navigate to="/topics" replace />} />
            <Route path="/timeline/all/content/:contentId" element={<Navigate to="/topics/pool" replace />} />
            <Route path="/timeline/sources/:sourceId" element={<LegacySourceRedirect />} />
            <Route path="/timeline/sources/:sourceId/content/:contentId" element={<LegacySourceRedirect />} />
            <Route path="*" element={<Navigate to="/topics" replace />} />
          </Routes>
        </BackendConnectionGate>
      </BrowserRouter>
    </ErrorBoundary>
  );
}
