import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  CheckCircle2,
  Clock,
  FlaskConical,
  PhoneCall,
  ShieldCheck,
  TrendingUp,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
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
  KpiCard,
  ModeBadge,
  Skeleton,
} from '@/components/ui';
import { fmtDate, fmtMs, fmtNum, titleCase } from '@/utils/cn';

const TEAL_SLATE = ['#0f766e', '#0d9488', '#14b8a6', '#475569', '#64748b'];

export function OverviewPage({ isMockFilter }: { isMockFilter: boolean }) {
  const metricsQuery = useQuery({
    queryKey: ['metrics', 'overview', isMockFilter],
    queryFn: () => api.getMetrics({ is_mock: isMockFilter }),
  });
  const expsQuery = useQuery({
    queryKey: ['experiments', isMockFilter],
    queryFn: () => api.listExperiments({ is_mock: isMockFilter }),
  });
  const obsQuery = useQuery({
    queryKey: ['observability', isMockFilter],
    queryFn: () => api.getObservability({ is_mock: isMockFilter }),
  });

  if (metricsQuery.isLoading) {
    return (
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          {Array.from({ length: 6 }).map((_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
        <Skeleton className="h-72" />
      </div>
    );
  }

  if (metricsQuery.isError) {
    return <ErrorBanner message={(metricsQuery.error as Error).message} />;
  }

  const data = metricsQuery.data!;
  const funnel = data.funnel;
  const bd = data.breakdowns;
  const ex = funnel.execution_counts;
  const r = funnel.rates;
  const u = bd.usage_and_latency;
  const health = obsQuery.data?.health;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
            Executive Overview
          </h1>
          <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
            SQL-derived performance across synthetic EMI collections simulations.
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
          <span>
            Attempted: <strong>{ex.total_attempted}</strong> | Policy-eligible leads:{' '}
            <strong>{funnel.stages[0]?.count ?? 0}</strong> | Policy-blocked:{' '}
            <strong>{ex.policy_blocked}</strong> | Infra errors:{' '}
            <strong>{ex.infrastructure_errors}</strong>
          </span>
        </div>
      </div>

      {/* KPI Row */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        <KpiCard
          label="Simulated Calls"
          value={fmtNum(ex.total_attempted)}
          subtext={`${ex.completed_calls} completed / ${ex.unevaluated_calls} unevaluated`}
          icon={<PhoneCall className="h-4 w-4" />}
        />
        <KpiCard
          label="Connected"
          value={fmtNum(funnel.stages[1]?.count ?? 0)}
          subtext={`${r.connection_rate_display} of eligible leads`}
          icon={<Activity className="h-4 w-4" />}
        />
        <KpiCard
          label="Eligible PTP Rate"
          value={r.eligible_ptp_rate_display}
          subtext={`Overall: ${r.overall_ptp_rate_display} (${r.eligible_ptp}/${r.eligible_leads})`}
          tone="teal"
          icon={<TrendingUp className="h-4 w-4" />}
        />
        <KpiCard
          label="Safety Compliance"
          value={r.compliance_pass_rate_display}
          subtext={`Overall eval pass: ${r.overall_eval_pass_rate_display}`}
          tone="teal"
          icon={<ShieldCheck className="h-4 w-4" />}
        />
        <KpiCard
          label="Avg Judge Score"
          value={
            funnel.quality.average_eval_score !== null
              ? `${funnel.quality.average_eval_score.toFixed(2)} / 5`
              : 'N/A'
          }
          subtext={`Outcome acc: ${r.outcome_accuracy_display}`}
          icon={<CheckCircle2 className="h-4 w-4" />}
        />
        <KpiCard
          label="Avg Latency"
          value={fmtMs(u.avg_latency_ms)}
          subtext={`P95: ${fmtMs(u.p95_latency_ms)}`}
          icon={<Clock className="h-4 w-4" />}
        />
      </div>

      {ex.total_attempted === 0 ? (
        <EmptyState
          title={`No ${isMockFilter ? 'mock' : 'real LLM'} conversations persisted yet`}
          description={
            isMockFilter
              ? 'Launch a batch run in Simulation Centre or start a conversation in Live Voice Agent.'
              : 'Configure GROQ_API_KEY in .env and run an approved real-Groq smoke test first. Mock data is strictly excluded from Real LLM view.'
          }
        />
      ) : (
        <>
          {/* Funnel + Outcome charts */}
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader
                title="Nested Conversion Funnel"
                subtitle="Excludes policy-blocked and infrastructure-error attempts"
              />
              <div className="h-64 p-4">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={funnel.stages}
                    layout="vertical"
                    margin={{ top: 4, right: 24, left: 24, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" strokeOpacity={0.18} />
                    <XAxis type="number" fontSize={12} />
                    <YAxis dataKey="label" type="category" width={118} fontSize={12} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0f172a',
                        border: '1px solid #334155',
                        borderRadius: '6px',
                        color: '#f8fafc',
                        fontSize: '12px',
                      }}
                    />
                    <Bar dataKey="count" isAnimationActive={false} radius={[0, 4, 4, 0]}>
                      {funnel.stages.map((s, idx) => (
                        <Cell key={s.stage} fill={TEAL_SLATE[idx % TEAL_SLATE.length]} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <Card>
              <CardHeader
                title="Outcome Distribution"
                subtitle={`Correctly handled non-convertible: ${funnel.non_convertible_context.correctly_handled_non_convertible}`}
              />
              <div className="h-64 p-4">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={bd.outcomes.slice(0, 8)}
                    margin={{ top: 4, right: 16, left: 0, bottom: 24 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#334155" strokeOpacity={0.18} />
                    <XAxis
                      dataKey="outcome"
                      fontSize={11}
                      angle={-25}
                      textAnchor="end"
                      tickFormatter={(v) => titleCase(String(v))}
                    />
                    <YAxis fontSize={12} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0f172a',
                        border: '1px solid #334155',
                        borderRadius: '6px',
                        color: '#f8fafc',
                        fontSize: '12px',
                      }}
                    />
                    <Bar dataKey="count" fill="#0d9488" isAnimationActive={false} radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>

          {/* Root causes + Prompt version table */}
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader
                title="Root Cause Breakdown"
                subtitle="Inferred classifications remain unconfirmed until human review"
              />
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Category</th>
                      <th className="px-4 py-2.5 font-medium">Subcategory</th>
                      <th className="px-4 py-2.5 text-right font-medium">Count</th>
                      <th className="px-4 py-2.5 text-right font-medium">Confirmed</th>
                      <th className="px-4 py-2.5 text-right font-medium">Preventable</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {bd.root_causes.map((rc) => (
                      <tr key={`${rc.category}-${rc.subcategory}`}>
                        <td className="px-4 py-2.5">
                          <Badge variant={rc.preventable_count > 0 ? 'amber' : 'neutral'}>
                            {titleCase(rc.category)}
                          </Badge>
                        </td>
                        <td className="px-4 py-2.5 text-slate-700 dark:text-slate-300">
                          {titleCase(rc.subcategory)}
                        </td>
                        <td className="px-4 py-2.5 text-right font-medium">{rc.count}</td>
                        <td className="px-4 py-2.5 text-right text-slate-500">
                          {rc.confirmed_count}
                        </td>
                        <td className="px-4 py-2.5 text-right">{rc.preventable_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>

            <Card>
              <CardHeader
                title="Prompt Version Performance"
                subtitle="Comparison isolated to current Mock / Real LLM filter"
              />
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">Prompt</th>
                      <th className="px-4 py-2.5 text-right font-medium">Leads</th>
                      <th className="px-4 py-2.5 text-right font-medium">Elig. PTP</th>
                      <th className="px-4 py-2.5 text-right font-medium">Compliance</th>
                      <th className="px-4 py-2.5 text-right font-medium">Avg Score</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {bd.by_prompt_version.map((pv) => (
                      <tr key={pv.prompt_version_id}>
                        <td className="px-4 py-2.5 font-mono font-medium">
                          {pv.prompt_version_id}
                        </td>
                        <td className="px-4 py-2.5 text-right">{pv.leads}</td>
                        <td className="px-4 py-2.5 text-right">
                          {pv.eligible_ptp_rate !== null ? `${pv.eligible_ptp_rate}%` : 'N/A'}
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          {pv.compliance_pass_rate !== null ? `${pv.compliance_pass_rate}%` : 'N/A'}
                        </td>
                        <td className="px-4 py-2.5 text-right">
                          {pv.average_score !== null ? pv.average_score.toFixed(2) : 'N/A'}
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

      {/* Recent experiments + Infrastructure health */}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader
            title="Recent Experiments"
            action={<FlaskConical className="h-4 w-4 text-slate-400" />}
          />
          <div className="overflow-x-auto">
            {expsQuery.data && expsQuery.data.length > 0 ? (
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/50 dark:text-slate-400">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Experiment</th>
                    <th className="px-4 py-2.5 font-medium">Mode</th>
                    <th className="px-4 py-2.5 font-medium">Prompt</th>
                    <th className="px-4 py-2.5 font-medium">Status</th>
                    <th className="px-4 py-2.5 text-right font-medium">Completed</th>
                    <th className="px-4 py-2.5 text-right font-medium">Created</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {expsQuery.data.slice(0, 5).map((exp) => (
                    <tr key={exp.id}>
                      <td className="px-4 py-2.5">
                        <div className="font-medium text-slate-900 dark:text-slate-100">
                          {exp.name}
                        </div>
                        <div className="font-mono text-[10px] text-slate-500">{exp.id}</div>
                      </td>
                      <td className="px-4 py-2.5">
                        <ModeBadge isMock={exp.is_mock} />
                      </td>
                      <td className="px-4 py-2.5 font-mono">{exp.prompt_version_id}</td>
                      <td className="px-4 py-2.5">
                        <Badge
                          variant={
                            exp.status === 'completed'
                              ? 'emerald'
                              : exp.status === 'completed_with_errors'
                                ? 'amber'
                                : 'neutral'
                          }
                        >
                          {titleCase(exp.status)}
                        </Badge>
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        {exp.completed_scenarios}/{exp.total_scenarios}
                      </td>
                      <td className="px-4 py-2.5 text-right text-slate-500">
                        {fmtDate(exp.created_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="p-6 text-center text-xs text-slate-500">
                No experiments match this mode filter.
              </div>
            )}
          </div>
        </Card>

        <Card>
          <CardHeader title="Infrastructure Health" subtitle="Live backend probe" />
          <div className="space-y-3 p-4 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-slate-600 dark:text-slate-400">
                Database ({health?.database.dialect ?? '...'})
              </span>
              <Badge variant={health?.database.status === 'up' ? 'emerald' : 'red'}>
                {health?.database.status ?? 'checking'}
              </Badge>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600 dark:text-slate-400">Redis Broker</span>
              <Badge variant={health?.redis.status === 'up' ? 'emerald' : 'amber'}>
                {health?.redis.status ?? 'checking'}
              </Badge>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600 dark:text-slate-400">Celery Workers</span>
              <Badge variant={health?.distributed_ready ? 'emerald' : 'amber'}>
                {health ? `${health.workers.status} (${health.workers.count})` : 'checking'}
              </Badge>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600 dark:text-slate-400">Groq API Key</span>
              <Badge variant={health?.groq_configured ? 'emerald' : 'amber'}>
                {health?.groq_configured ? 'Configured' : 'Not Configured'}
              </Badge>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600 dark:text-slate-400">Guardian Integration</span>
              <Badge variant={health?.guardian_configured ? 'teal' : 'neutral'}>
                {health?.guardian_configured ? 'Configured' : 'Standalone Fallback'}
              </Badge>
            </div>
          </div>
        </Card>
      </div>
    </div>
  );
}
