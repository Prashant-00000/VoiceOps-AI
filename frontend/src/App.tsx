import { Suspense, lazy, useEffect, useState } from 'react';
import { Route, Routes } from 'react-router-dom';
import { DashboardLayout } from '@/layouts/DashboardLayout';
import { Skeleton } from '@/components/ui';

// Route-based code splitting to reduce initial JS bundle size
const OverviewPage = lazy(() =>
  import('@/pages/OverviewPage').then((m) => ({ default: m.OverviewPage }))
);
const LiveAgentPage = lazy(() =>
  import('@/pages/LiveAgentPage').then((m) => ({ default: m.LiveAgentPage }))
);
const SimulationCentrePage = lazy(() =>
  import('@/pages/SimulationCentrePage').then((m) => ({ default: m.SimulationCentrePage }))
);
const FunnelAnalyticsPage = lazy(() =>
  import('@/pages/FunnelAnalyticsPage').then((m) => ({ default: m.FunnelAnalyticsPage }))
);
const ConversationExplorerPage = lazy(() =>
  import('@/pages/ConversationExplorerPage').then((m) => ({
    default: m.ConversationExplorerPage,
  }))
);
const PromptExperimentationPage = lazy(() =>
  import('@/pages/PromptExperimentationPage').then((m) => ({
    default: m.PromptExperimentationPage,
  }))
);
const ClientReportsPage = lazy(() =>
  import('@/pages/ClientReportsPage').then((m) => ({ default: m.ClientReportsPage }))
);
const ObservabilityPage = lazy(() =>
  import('@/pages/ObservabilityPage').then((m) => ({ default: m.ObservabilityPage }))
);

function RouteFallback() {
  return (
    <div className="space-y-4">
      <Skeleton className="h-10 w-64" />
      <div className="grid gap-4 sm:grid-cols-3">
        <Skeleton className="h-24" />
        <Skeleton className="h-24" />
        <Skeleton className="h-24" />
      </div>
      <Skeleton className="h-72" />
    </div>
  );
}

export default function App() {
  const [darkMode, setDarkMode] = useState(false);
  // Default to Mock mode strictly separated from Real LLM runs
  const [isMockFilter, setIsMockFilter] = useState(true);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', darkMode);
  }, [darkMode]);

  return (
    <DashboardLayout
      darkMode={darkMode}
      onToggleDark={() => setDarkMode((d) => !d)}
      isMockFilter={isMockFilter}
      onChangeMockFilter={setIsMockFilter}
    >
      <Suspense fallback={<RouteFallback />}>
        <Routes>
          <Route path="/" element={<OverviewPage isMockFilter={isMockFilter} />} />
          <Route path="/live-agent" element={<LiveAgentPage isMockFilter={isMockFilter} />} />
          <Route
            path="/simulations"
            element={<SimulationCentrePage isMockFilter={isMockFilter} />}
          />
          <Route
            path="/analytics"
            element={<FunnelAnalyticsPage isMockFilter={isMockFilter} />}
          />
          <Route
            path="/conversations"
            element={<ConversationExplorerPage isMockFilter={isMockFilter} />}
          />
          <Route
            path="/prompts"
            element={<PromptExperimentationPage isMockFilter={isMockFilter} />}
          />
          <Route path="/reports" element={<ClientReportsPage isMockFilter={isMockFilter} />} />
          <Route
            path="/observability"
            element={<ObservabilityPage isMockFilter={isMockFilter} />}
          />
        </Routes>
      </Suspense>
    </DashboardLayout>
  );
}
