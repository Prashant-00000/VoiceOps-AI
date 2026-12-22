import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { PauseCircle, Play, RefreshCw, RotateCcw } from 'lucide-react';
import { api } from '@/services/api';
import type { JobStatus } from '@/types/api';
import {
  Badge,
  Button,
  Card,
  CardHeader,
  ErrorBanner,
  ModeBadge,
} from '@/components/ui';
import { fmtDate, titleCase } from '@/utils/cn';

export function SimulationCentrePage({ isMockFilter }: { isMockFilter: boolean }) {
  const qc = useQueryClient();
  const [name, setName] = useState('Dev Cohort Batch Run');
  const [promptId, setPromptId] = useState('v1');
  const [split, setSplit] = useState<'dev' | 'holdout'>('dev');
  const [sampleSize, setSampleSize] = useState<number>(12);
  const [seed, setSeed] = useState<number>(42);
  const [maxRequests, setMaxRequests] = useState<number>(1000);
  const [dispatchMode, setDispatchMode] = useState<'local_sync' | 'celery'>('local_sync');
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [liveStatus, setLiveStatus] = useState<JobStatus | null>(null);
  const [sseState, setSseState] = useState<'idle' | 'connected' | 'reconnecting'>('idle');
  const [selectedExpId, setSelectedExpId] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const retryTimer = useRef<number | null>(null);

  const promptsQuery = useQuery({
    queryKey: ['prompts', 'collections'],
    queryFn: () => api.listPrompts('collections'),
  });
  const estimateQuery = useQuery({
    queryKey: ['budget-estimate', split, sampleSize],
    queryFn: () => api.estimateBudget(split, sampleSize),
  });
  const expsQuery = useQuery({
    queryKey: ['experiments', isMockFilter],
    queryFn: () => api.listExperiments({ is_mock: isMockFilter }),
  });
  const detailQuery = useQuery({
    queryKey: ['experiment-detail', selectedExpId],
    queryFn: () => api.getExperiment(selectedExpId!),
    enabled: Boolean(selectedExpId),
  });

  // Robust SSE subscription with reconnection + cleanup
  useEffect(() => {
    if (!activeJobId) return;
    let closed = false;
    let es: EventSource | null = null;

    const connect = () => {
      if (closed) return;
      es = new EventSource(api.jobEventsUrl(activeJobId));
      es.onopen = () => setSseState('connected');
      es.onmessage = (evt) => {
        try {
          const payload = JSON.parse(evt.data) as JobStatus;
          setLiveStatus(payload);
          if (
            ['completed', 'completed_with_errors', 'failed', 'cancelled', 'budget_exhausted'].includes(
              payload.status
            )
          ) {
            closed = true;
            es?.close();
            setSseState('idle');
            qc.invalidateQueries({ queryKey: ['experiments'] });
            qc.invalidateQueries({ queryKey: ['metrics'] });
          }
        } catch {
          // Ignore malformed chunk
        }
      };
      es.onerror = () => {
        es?.close();
        if (!closed) {
          setSseState('reconnecting');
          retryTimer.current = window.setTimeout(connect, 2000);
        }
      };
    };

    connect();
    return () => {
      closed = true;
      es?.close();
      if (retryTimer.current) window.clearTimeout(retryTimer.current);
      setSseState('idle');
    };
  }, [activeJobId, qc]);

  const launchMut = useMutation({
    mutationFn: async () => {
      const created = await api.createExperiment({
        name: `${name} (${isMockFilter ? 'MOCK' : 'REAL'})`,
        prompt_version_id: promptId,
        dataset_split: split,
        sample_size: sampleSize,
        seed,
        temperature: 0.2,
        max_turns: 12,
        mock_mode: isMockFilter,
        max_api_requests: maxRequests,
        run_evaluation: true,
      });
      setSelectedExpId(created.id);
      if (created.job_id) setActiveJobId(created.job_id);
      const started = await api.startExperiment(created.id, dispatchMode);
      setLiveStatus(started);
      return started;
    },
    onSuccess: () => {
      setErrorMsg(null);
      qc.invalidateQueries({ queryKey: ['experiments'] });
      qc.invalidateQueries({ queryKey: ['metrics'] });
    },
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const cancelMut = useMutation({
    mutationFn: (id: string) => api.cancelExperiment(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['experiments'] }),
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const resumeMut = useMutation({
    mutationFn: (id: string) => api.resumeExperiment(id, dispatchMode),
    onSuccess: (st) => {
      setLiveStatus(st);
      qc.invalidateQueries({ queryKey: ['experiments'] });
      qc.invalidateQueries({ queryKey: ['experiment-detail'] });
    },
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const retryRunMut = useMutation({
    mutationFn: ({ expId, runId }: { expId: string; runId: number }) =>
      api.retryRun(expId, runId, dispatchMode),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['experiments'] });
      qc.invalidateQueries({ queryKey: ['experiment-detail'] });
    },
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const est = estimateQuery.data;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
          Simulation Centre
        </h1>
        <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
          Configure batch runs, inspect Groq API budgets, stream live job progress, cancel, resume,
          and retry failed scenarios.
        </p>
      </div>

      {errorMsg && <ErrorBanner message={errorMsg} />}

      <div className="grid gap-4 lg:grid-cols-3">
        {/* Form */}
        <Card className="lg:col-span-2">
          <CardHeader
            title="New Batch Experiment"
            subtitle="Uses current global Mock / Real LLM switch"
            action={<ModeBadge isMock={isMockFilter} />}
          />
          <div className="grid gap-4 p-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
                Experiment Name
              </label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
                Prompt Version
              </label>
              <select
                value={promptId}
                onChange={(e) => setPromptId(e.target.value)}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              >
                {(promptsQuery.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.id} — {p.name}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
                Dataset Split
              </label>
              <select
                value={split}
                onChange={(e) => setSplit(e.target.value as 'dev' | 'holdout')}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="dev">Development (80 borrowers)</option>
                <option value="holdout">Holdout (40 borrowers — eval only)</option>
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
                Sample Size
              </label>
              <input
                type="number"
                min={1}
                max={split === 'dev' ? 80 : 40}
                value={sampleSize}
                onChange={(e) => setSampleSize(Number(e.target.value))}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
                Random Seed
              </label>
              <input
                type="number"
                value={seed}
                onChange={(e) => setSeed(Number(e.target.value))}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
                Max API Request Budget
              </label>
              <input
                type="number"
                min={1}
                max={5000}
                value={maxRequests}
                onChange={(e) => setMaxRequests(Number(e.target.value))}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300">
                Execution Mode
              </label>
              <select
                value={dispatchMode}
                onChange={(e) => setDispatchMode(e.target.value as 'local_sync' | 'celery')}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
              >
                <option value="local_sync">Local Synchronous (dev / SQLite)</option>
                <option value="celery">Distributed Celery Worker (Redis)</option>
              </select>
            </div>

            <div className="sm:col-span-2">
              <Button onClick={() => launchMut.mutate()} disabled={launchMut.isPending}>
                <Play className="h-4 w-4" />
                {launchMut.isPending ? 'Running Batch...' : 'Launch Experiment'}
              </Button>
            </div>
          </div>
        </Card>

        {/* Budget estimate */}
        <Card>
          <CardHeader title="Estimated API Budget" subtitle="Groq Developer Plan planning estimate" />
          <div className="space-y-3 p-4 text-xs">
            <div className="flex justify-between">
              <span className="text-slate-500">Scenarios (connected)</span>
              <strong>
                {est ? `${est.total_scenarios} (${est.connected_scenarios})` : '...'}
              </strong>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Estimated Requests</span>
              <strong>{est?.estimated_requests.total ?? '...'}</strong>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Estimated Tokens</span>
              <strong>{est?.estimated_tokens.total.toLocaleString() ?? '...'}</strong>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Est. Real-LLM Cost</span>
              <strong className="text-teal-700 dark:text-teal-400">
                {est?.estimated_cost_usd !== null && est?.estimated_cost_usd !== undefined
                  ? `$${est.estimated_cost_usd.toFixed(4)} USD`
                  : 'N/A'}
              </strong>
            </div>
            {est && (
              <p className="rounded bg-slate-100 p-2 text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-400">
                {est.rate_limit_note}
              </p>
            )}
            {liveStatus && (
              <div className="space-y-1.5 border-t border-slate-100 pt-3 dark:border-slate-800">
                <div className="flex items-center justify-between">
                  <span className="font-medium">Job Progress</span>
                  <Badge variant="blue">SSE: {sseState}</Badge>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                  <div
                    className="h-full bg-teal-600 transition-all"
                    style={{ width: `${liveStatus.progress_percent}%` }}
                  />
                </div>
                <div className="flex justify-between text-[11px] text-slate-500">
                  <span>{titleCase(liveStatus.status)}</span>
                  <span>
                    {liveStatus.completed_scenarios}/{liveStatus.total_scenarios} (
                    {liveStatus.progress_percent}%)
                  </span>
                </div>
              </div>
            )}
          </div>
        </Card>
      </div>

      {/* Job history */}
      <Card>
        <CardHeader
          title="Experiment & Job History"
          subtitle="Select a row to inspect per-scenario runs and retry individual failures"
        />
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
              <tr>
                <th className="px-4 py-2.5 font-medium">Experiment</th>
                <th className="px-4 py-2.5 font-medium">Split</th>
                <th className="px-4 py-2.5 font-medium">Prompt</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
                <th className="px-4 py-2.5 text-right font-medium">Progress</th>
                <th className="px-4 py-2.5 text-right font-medium">Created</th>
                <th className="px-4 py-2.5 text-right font-medium">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {(expsQuery.data ?? []).map((exp) => (
                <tr
                  key={exp.id}
                  onClick={() => setSelectedExpId(exp.id)}
                  className="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/40"
                >
                  <td className="px-4 py-2.5">
                    <div className="font-medium">{exp.name}</div>
                    <div className="font-mono text-[10px] text-slate-500">{exp.id}</div>
                  </td>
                  <td className="px-4 py-2.5">{exp.dataset_split}</td>
                  <td className="px-4 py-2.5 font-mono">{exp.prompt_version_id}</td>
                  <td className="px-4 py-2.5">
                    <Badge
                      variant={
                        exp.status === 'completed'
                          ? 'emerald'
                          : exp.status === 'cancelled' || exp.status === 'failed'
                            ? 'red'
                            : 'amber'
                      }
                    >
                      {titleCase(exp.status)}
                    </Badge>
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    {exp.completed_scenarios}/{exp.total_scenarios} ({exp.progress_percent}%)
                  </td>
                  <td className="px-4 py-2.5 text-right text-slate-500">
                    {fmtDate(exp.created_at)}
                  </td>
                  <td className="px-4 py-2.5 text-right" onClick={(e) => e.stopPropagation()}>
                    <div className="flex justify-end gap-1">
                      {['running', 'queued', 'created', 'interrupted'].includes(exp.status) && (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => cancelMut.mutate(exp.id)}
                        >
                          <PauseCircle className="h-3.5 w-3.5" />
                        </Button>
                      )}
                      {['interrupted', 'cancelled', 'failed', 'completed_with_errors'].includes(
                        exp.status
                      ) && (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => resumeMut.mutate(exp.id)}
                        >
                          <RefreshCw className="h-3.5 w-3.5" />
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {selectedExpId && detailQuery.data && (
        <Card>
          <CardHeader
            title={`Scenario Runs — ${detailQuery.data.name}`}
            subtitle={`Policy-blocked: ${String(detailQuery.data.config_json.policy_blocked_scenarios ?? 0)} | Infra errors: ${String(detailQuery.data.config_json.infrastructure_error_scenarios ?? 0)}`}
          />
          <div className="max-h-72 overflow-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-slate-50 text-slate-500 dark:bg-slate-800">
                <tr>
                  <th className="px-4 py-2">Borrower</th>
                  <th className="px-4 py-2">Attempt</th>
                  <th className="px-4 py-2">Status</th>
                  <th className="px-4 py-2">Error / Policy Note</th>
                  <th className="px-4 py-2 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {detailQuery.data.runs.map((run) => (
                  <tr key={run.id}>
                    <td className="px-4 py-2 font-mono">{run.borrower_id}</td>
                    <td className="px-4 py-2">#{run.attempt_number}</td>
                    <td className="px-4 py-2">
                      <Badge
                        variant={
                          run.status === 'completed'
                            ? 'emerald'
                            : run.status.includes('failed')
                              ? 'red'
                              : 'neutral'
                        }
                      >
                        {titleCase(run.status)}
                      </Badge>
                    </td>
                    <td className="px-4 py-2 text-slate-500">{run.error_message ?? '—'}</td>
                    <td className="px-4 py-2 text-right">
                      {run.status.includes('failed') && (
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() =>
                            retryRunMut.mutate({ expId: detailQuery.data!.id, runId: run.id })
                          }
                        >
                          <RotateCcw className="h-3 w-3" /> Retry
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
