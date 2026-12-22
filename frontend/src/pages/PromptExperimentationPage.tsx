import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Lock, Plus, RotateCcw } from 'lucide-react';
import { api } from '@/services/api';
import {
  Badge,
  Button,
  Card,
  CardHeader,
  ErrorBanner,
} from '@/components/ui';
import { titleCase } from '@/utils/cn';

export function PromptExperimentationPage({ isMockFilter }: { isMockFilter: boolean }) {
  const qc = useQueryClient();
  const [newId, setNewId] = useState('');
  const [newName, setNewName] = useState('');
  const [newContent, setNewContent] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [baseId, setBaseId] = useState('v1');
  const [targetId, setTargetId] = useState('v1');
  const [expA, setExpA] = useState('');
  const [expB, setExpB] = useState('');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const promptsQuery = useQuery({
    queryKey: ['prompts', 'all'],
    queryFn: () => api.listPrompts(),
  });
  const diffQuery = useQuery({
    queryKey: ['prompt-diff', baseId, targetId],
    queryFn: () => api.diffPrompts(baseId, targetId),
    enabled: Boolean(baseId && targetId),
  });
  const expsQuery = useQuery({
    queryKey: ['experiments', isMockFilter],
    queryFn: () => api.listExperiments({ is_mock: isMockFilter }),
  });
  const compQuery = useQuery({
    queryKey: ['comparison', expA, expB],
    queryFn: () => api.getComparison(expA, expB),
    enabled: Boolean(expA && expB),
  });

  const createMut = useMutation({
    mutationFn: () =>
      api.createPrompt({
        id: newId.trim(),
        name: newName.trim(),
        prompt_type: 'collections',
        content: newContent,
        change_description: newDesc,
        parent_version_id: 'v1',
        activate: false,
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setNewId('');
      setNewName('');
      setNewContent('');
      setNewDesc('');
      qc.invalidateQueries({ queryKey: ['prompts'] });
    },
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const activateMut = useMutation({
    mutationFn: (id: string) => api.activatePrompt(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['prompts'] }),
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const rollbackMut = useMutation({
    mutationFn: (id: string) => api.rollbackPrompt(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['prompts'] }),
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const prompts = promptsQuery.data ?? [];
  const collectionsPrompts = prompts.filter((p) => p.prompt_type === 'collections');

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
          Prompt Experimentation
        </h1>
        <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
          Manage immutable hashed prompts, inspect diffs, activate/roll back versions, and run
          paired experiment comparisons with uncertainty estimates.
        </p>
      </div>

      {errorMsg && <ErrorBanner message={errorMsg} />}

      {/* Version history */}
      <Card>
        <CardHeader
          title="Prompt Registry & History"
          subtitle="Prompts referenced by experiments cannot be overwritten (create a new version instead)"
        />
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
              <tr>
                <th className="px-4 py-2.5">Version</th>
                <th className="px-4 py-2.5">Type</th>
                <th className="px-4 py-2.5">SHA-256 Hash</th>
                <th className="px-4 py-2.5">Description</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {prompts.map((p) => (
                <tr key={p.id}>
                  <td className="px-4 py-2.5">
                    <div className="font-mono font-semibold">{p.id}</div>
                    <div className="text-[11px] text-slate-500">{p.name}</div>
                  </td>
                  <td className="px-4 py-2.5">{titleCase(p.prompt_type)}</td>
                  <td className="px-4 py-2.5 font-mono text-[11px] text-slate-500">
                    {p.content_hash.slice(0, 12)}…
                  </td>
                  <td className="px-4 py-2.5 max-w-xs truncate text-slate-600 dark:text-slate-300">
                    {p.change_description}
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="flex items-center gap-1.5">
                      {p.is_active && <Badge variant="emerald">Active</Badge>}
                      {p.prompt_type === 'collections' && p.id === 'v1' && (
                        <Badge variant="amber">
                          <Lock className="mr-1 h-3 w-3" /> Locked by V1
                        </Badge>
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    {!p.is_active && (
                      <div className="flex justify-end gap-1">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => activateMut.mutate(p.id)}
                        >
                          Activate
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => rollbackMut.mutate(p.id)}
                        >
                          <RotateCcw className="h-3 w-3" /> Rollback
                        </Button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        {/* Create new prompt version */}
        <Card>
          <CardHeader
            title="Create New Prompt Version"
            subtitle="Do not create V2 until actual V1 development results are reviewed"
          />
          <div className="space-y-3 p-4 text-xs">
            <div className="grid gap-3 sm:grid-cols-2">
              <input
                value={newId}
                onChange={(e) => setNewId(e.target.value)}
                placeholder="Version ID (e.g. v2_draft)"
                className="rounded-md border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
              />
              <input
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="Display Name"
                className="rounded-md border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
              />
            </div>
            <input
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
              placeholder="Change description (what hypothesis is being tested?)"
              className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-800"
            />
            <textarea
              rows={7}
              value={newContent}
              onChange={(e) => setNewContent(e.target.value)}
              placeholder="Enter prompt instructions (must preserve all safety guardrails)..."
              className="w-full rounded-md border border-slate-300 bg-white p-3 font-mono text-xs dark:border-slate-700 dark:bg-slate-800"
            />
            <Button
              onClick={() => createMut.mutate()}
              disabled={createMut.isPending || !newId.trim() || !newName.trim() || newContent.length < 10}
            >
              <Plus className="h-4 w-4" />
              Save Immutable Version
            </Button>
          </div>
        </Card>

        {/* Diff viewer */}
        <Card>
          <CardHeader title="Prompt Diff Viewer" subtitle="Unified text diff with SHA-256 hashes" />
          <div className="space-y-3 p-4 text-xs">
            <div className="flex gap-2">
              <select
                value={baseId}
                onChange={(e) => setBaseId(e.target.value)}
                className="flex-1 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-800"
              >
                {collectionsPrompts.map((p) => (
                  <option key={p.id} value={p.id}>
                    Base: {p.id}
                  </option>
                ))}
              </select>
              <select
                value={targetId}
                onChange={(e) => setTargetId(e.target.value)}
                className="flex-1 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-800"
              >
                {collectionsPrompts.map((p) => (
                  <option key={p.id} value={p.id}>
                    Target: {p.id}
                  </option>
                ))}
              </select>
            </div>
            <pre className="max-h-64 overflow-auto rounded-md bg-slate-950 p-3 font-mono text-[11px] text-slate-200">
              {diffQuery.data?.identical
                ? 'Selected prompt versions have identical SHA-256 content hashes.'
                : diffQuery.data?.unified_diff || 'Select two prompt versions to inspect differences.'}
            </pre>
          </div>
        </Card>
      </div>

      {/* Side-by-side experiment comparison */}
      <Card>
        <CardHeader
          title="Paired Experiment Comparison"
          subtitle="Reports percentage-point deltas, McNemar paired 95% CI, and regressions"
        />
        <div className="space-y-4 p-4">
          <div className="flex flex-wrap gap-3 text-xs">
            <select
              value={expA}
              onChange={(e) => setExpA(e.target.value)}
              className="min-w-[240px] flex-1 rounded-md border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="">Select Baseline Experiment (A)</option>
              {(expsQuery.data ?? []).map((e) => (
                <option key={e.id} value={e.id}>
                  {e.id} — {e.name} ({e.prompt_version_id})
                </option>
              ))}
            </select>
            <select
              value={expB}
              onChange={(e) => setExpB(e.target.value)}
              className="min-w-[240px] flex-1 rounded-md border border-slate-300 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="">Select Candidate Experiment (B)</option>
              {(expsQuery.data ?? []).map((e) => (
                <option key={e.id} value={e.id}>
                  {e.id} — {e.name} ({e.prompt_version_id})
                </option>
              ))}
            </select>
          </div>

          {compQuery.data && (
            <div className="space-y-3">
              {compQuery.data.warnings.length > 0 && (
                <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
                  {compQuery.data.warnings.join(' | ')}
                </div>
              )}
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/50">
                  <tr>
                    <th className="px-4 py-2">Metric</th>
                    <th className="px-4 py-2 text-right">Baseline (A)</th>
                    <th className="px-4 py-2 text-right">Candidate (B)</th>
                    <th className="px-4 py-2 text-right">Abs. Change</th>
                    <th className="px-4 py-2 text-right">Rel. Change</th>
                    <th className="px-4 py-2 text-right">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {Object.entries(compQuery.data.deltas).map(([k, d]) => (
                    <tr key={k}>
                      <td className="px-4 py-2 font-medium">{titleCase(k)}</td>
                      <td className="px-4 py-2 text-right">{d.baseline ?? 'N/A'}</td>
                      <td className="px-4 py-2 text-right">{d.candidate ?? 'N/A'}</td>
                      <td className="px-4 py-2 text-right font-mono">{d.absolute_display}</td>
                      <td className="px-4 py-2 text-right font-mono">{d.relative_display}</td>
                      <td className="px-4 py-2 text-right">
                        <Badge variant={d.regressed ? 'red' : 'emerald'}>
                          {d.regressed ? 'Regression' : 'Neutral / Better'}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="text-[11px] text-slate-500">
                Paired McNemar (n={compQuery.data.uncertainty.paired_ptp_mcnemar.n_pairs}): gains=
                {compQuery.data.uncertainty.paired_ptp_mcnemar.gains}, losses=
                {compQuery.data.uncertainty.paired_ptp_mcnemar.losses}, 95% CI=
                {JSON.stringify(compQuery.data.uncertainty.paired_ptp_mcnemar.ci95_pp)}.{' '}
                {compQuery.data.uncertainty.note}
              </p>
            </div>
          )}
        </div>
      </Card>
    </div>
  );
}
