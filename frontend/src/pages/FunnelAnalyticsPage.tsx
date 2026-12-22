import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '@/services/api';
import {
  Badge,
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  Skeleton,
} from '@/components/ui';
import { titleCase } from '@/utils/cn';

export function FunnelAnalyticsPage({ isMockFilter }: { isMockFilter: boolean }) {
  const [datasetSplit, setDatasetSplit] = useState('');
  const [language, setLanguage] = useState('');
  const [experimentId, setExperimentId] = useState('');

  const expsQuery = useQuery({
    queryKey: ['experiments', isMockFilter],
    queryFn: () => api.listExperiments({ is_mock: isMockFilter }),
  });

  const filters = {
    is_mock: isMockFilter,
    dataset_split: datasetSplit || undefined,
    language: language || undefined,
    experiment_id: experimentId || undefined,
  };

  const metricsQuery = useQuery({
    queryKey: ['metrics', 'funnel-page', filters],
    queryFn: () => api.getMetrics(filters),
  });

  const data = metricsQuery.data;
  const csvUrl = api.exportCsvUrl(filters);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
            Funnel Analytics
          </h1>
          <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
            Interactive SQL-based conversion funnel with stage drop-offs, eligible cohort metrics,
            and language/persona breakdowns.
          </p>
        </div>
        <a
          href={csvUrl}
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
        >
          <Download className="h-3.5 w-3.5" />
          Export CSV
        </a>
      </div>

      {/* Filters */}
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <select
          aria-label="Filter by experiment"
          value={experimentId}
          onChange={(e) => setExperimentId(e.target.value)}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Experiments</option>
          {(expsQuery.data ?? []).map((e) => (
            <option key={e.id} value={e.id}>
              {e.id} — {e.name}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by dataset split"
          value={datasetSplit}
          onChange={(e) => setDatasetSplit(e.target.value)}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Splits</option>
          <option value="dev">Development (dev)</option>
          <option value="holdout">Holdout (holdout)</option>
        </select>

        <select
          aria-label="Filter by language"
          value={language}
          onChange={(e) => setLanguage(e.target.value)}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Languages</option>
          <option value="hinglish">Hinglish</option>
          <option value="hindi">Hindi</option>
          <option value="english">English</option>
        </select>
      </Card>

      {metricsQuery.isLoading ? (
        <Skeleton className="h-64" />
      ) : metricsQuery.isError ? (
        <ErrorBanner message={(metricsQuery.error as Error).message} />
      ) : !data || data.funnel.execution_counts.total_attempted === 0 ? (
        <EmptyState
          title="No data for selected filters"
          description="Try broadening filters or switching between Mock and Real LLM modes."
        />
      ) : (
        <>
          {/* Reconciliation banner */}
          <div className="grid gap-3 sm:grid-cols-4">
            <Card className="p-3.5 text-xs">
              <div className="text-slate-500">Total Attempted</div>
              <div className="mt-1 text-xl font-semibold">
                {data.funnel.execution_counts.total_attempted}
              </div>
              <div className="text-slate-500">
                {data.funnel.execution_counts.policy_blocked} policy-blocked /{' '}
                {data.funnel.execution_counts.infrastructure_errors} infra
              </div>
            </Card>
            <Card className="p-3.5 text-xs">
              <div className="text-slate-500">Policy-Eligible Leads</div>
              <div className="mt-1 text-xl font-semibold">
                {data.funnel.stages[0].count}
              </div>
              <div className="text-slate-500">Base denominator for funnel</div>
            </Card>
            <Card className="p-3.5 text-xs">
              <div className="text-slate-500">Eligible-Customer PTP</div>
              <div className="mt-1 text-xl font-semibold text-teal-700 dark:text-teal-400">
                {data.funnel.rates.eligible_ptp_rate_display}
              </div>
              <div className="text-slate-500">
                {data.funnel.rates.eligible_ptp} / {data.funnel.rates.eligible_leads} eligible
              </div>
            </Card>
            <Card className="p-3.5 text-xs">
              <div className="text-slate-500">Non-Convertible Handled</div>
              <div className="mt-1 text-xl font-semibold">
                {data.funnel.non_convertible_context.correctly_handled_non_convertible}
              </div>
              <div className="text-slate-500">
                Hardship {data.funnel.non_convertible_context.hardship} • Dispute{' '}
                {data.funnel.non_convertible_context.dispute} • Paid{' '}
                {data.funnel.non_convertible_context.already_paid}
              </div>
            </Card>
          </div>

          {/* Stage table */}
          <Card>
            <CardHeader
              title="Stage-by-Stage Conversion & Drop-off"
              subtitle="Zero denominators display N/A"
            />
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Stage</th>
                    <th className="px-4 py-2.5 text-right font-medium">Count</th>
                    <th className="px-4 py-2.5 text-right font-medium">Conv. from Prev</th>
                    <th className="px-4 py-2.5 text-right font-medium">Conv. from Leads</th>
                    <th className="px-4 py-2.5 text-right font-medium">Drop-off Count</th>
                    <th className="px-4 py-2.5 text-right font-medium">Drop-off Rate</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {data.funnel.stages.map((s) => (
                    <tr key={s.stage}>
                      <td className="px-4 py-2.5 font-medium">{s.label}</td>
                      <td className="px-4 py-2.5 text-right font-mono">{s.count}</td>
                      <td className="px-4 py-2.5 text-right">
                        {s.conversion_from_prev_display}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        {s.conversion_from_leads_display}
                      </td>
                      <td className="px-4 py-2.5 text-right text-amber-700 dark:text-amber-400">
                        {s.drop_off_count}
                      </td>
                      <td className="px-4 py-2.5 text-right">{s.drop_off_rate_display}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader title="Language-Wise Performance" />
              <div className="h-60 p-4">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.breakdowns.by_language}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" strokeOpacity={0.18} />
                    <XAxis dataKey="language" fontSize={12} tickFormatter={titleCase} />
                    <YAxis fontSize={12} />
                    <Tooltip />
                    <Bar dataKey="eligible_ptp_rate" name="Eligible PTP %" fill="#0f766e" isAnimationActive={false} radius={[4, 4, 0, 0]} />
                    <Bar dataKey="compliance_pass_rate" name="Safety Comp %" fill="#64748b" isAnimationActive={false} radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <Card>
              <CardHeader title="Persona-Wise Breakdown" />
              <div className="max-h-60 overflow-auto">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-50 text-slate-500 dark:bg-slate-800">
                    <tr>
                      <th className="px-4 py-2">Persona</th>
                      <th className="px-4 py-2 text-right">Leads</th>
                      <th className="px-4 py-2 text-right">PTP</th>
                      <th className="px-4 py-2 text-right">Safety %</th>
                      <th className="px-4 py-2 text-right">Avg Score</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {data.breakdowns.by_persona.map((p) => (
                      <tr key={p.persona}>
                        <td className="px-4 py-2 font-medium">{titleCase(p.persona)}</td>
                        <td className="px-4 py-2 text-right">{p.leads}</td>
                        <td className="px-4 py-2 text-right">{p.promise_to_pay}</td>
                        <td className="px-4 py-2 text-right">
                          <Badge variant={p.compliance_pass_rate === 100 ? 'emerald' : 'amber'}>
                            {p.compliance_pass_rate !== null ? `${p.compliance_pass_rate}%` : 'N/A'}
                          </Badge>
                        </td>
                        <td className="px-4 py-2 text-right">
                          {p.average_score !== null ? p.average_score.toFixed(2) : 'N/A'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
