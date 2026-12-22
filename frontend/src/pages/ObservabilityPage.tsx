import { useQuery } from '@tanstack/react-query';
import { Activity, AlertTriangle, Clock, Cpu, DollarSign, RefreshCw } from 'lucide-react';
import { api } from '@/services/api';
import {
  Badge,
  Card,
  CardHeader,
  ErrorBanner,
  KpiCard,
  Skeleton,
} from '@/components/ui';
import { fmtDate, fmtMs, fmtNum, titleCase } from '@/utils/cn';

export function ObservabilityPage({ isMockFilter }: { isMockFilter: boolean }) {
  const obsQuery = useQuery({
    queryKey: ['observability', isMockFilter],
    queryFn: () => api.getObservability({ is_mock: isMockFilter, recent_limit: 40 }),
    refetchInterval: 30_000,
  });

  if (obsQuery.isLoading) {
    return (
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <Skeleton key={i} className="h-24" />
          ))}
        </div>
        <Skeleton className="h-72" />
      </div>
    );
  }
  if (obsQuery.isError) return <ErrorBanner message={(obsQuery.error as Error).message} />;

  const { health, usage, voice, failed_or_partial_experiments, recent_events } = obsQuery.data!;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
          System Observability
        </h1>
        <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
          API request volume, token consumption, latency percentiles, retries, worker health, and
          estimated costs (N/A when pricing unavailable).
        </p>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <KpiCard
          label="API Requests"
          value={fmtNum(usage.request_count)}
          subtext={`Error rate: ${usage.error_rate !== null ? `${usage.error_rate}%` : 'N/A'}`}
          icon={<Activity className="h-4 w-4" />}
        />
        <KpiCard
          label="Total Tokens"
          value={fmtNum(usage.total_tokens)}
          subtext={`In: ${fmtNum(usage.prompt_tokens)} / Out: ${fmtNum(usage.completion_tokens)}`}
          icon={<Cpu className="h-4 w-4" />}
        />
        <KpiCard
          label="P50 / P95 Latency"
          value={fmtMs(usage.p50_latency_ms)}
          subtext={`P95: ${fmtMs(usage.p95_latency_ms)} | Avg: ${fmtMs(usage.avg_latency_ms)}`}
          icon={<Clock className="h-4 w-4" />}
        />
        <KpiCard
          label="Total Retries"
          value={fmtNum(usage.total_retries)}
          subtext={`Errors: ${usage.error_count}`}
          icon={<RefreshCw className="h-4 w-4" />}
        />
        <KpiCard
          label="Estimated Cost"
          value={usage.cost_display}
          subtext={isMockFilter ? 'Mock mode has zero billing' : 'Verified Groq pricing'}
          icon={<DollarSign className="h-4 w-4" />}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader title="Service & Worker Health" />
          <div className="space-y-3 p-4 text-xs">
            <div className="flex justify-between">
              <span>Database ({health.database.dialect})</span>
              <Badge variant={health.database.status === 'up' ? 'emerald' : 'red'}>
                {health.database.status}
              </Badge>
            </div>
            <div className="flex justify-between">
              <span>Redis Broker</span>
              <Badge variant={health.redis.status === 'up' ? 'emerald' : 'amber'}>
                {health.redis.status}
              </Badge>
            </div>
            <div className="flex justify-between">
              <span>Celery Workers</span>
              <Badge variant={health.distributed_ready ? 'emerald' : 'amber'}>
                {health.workers.status} ({health.workers.count})
              </Badge>
            </div>
            <div className="flex justify-between">
              <span>Voice Pipeline STT/TTS</span>
              <Badge variant={health.groq_configured ? 'emerald' : 'amber'}>
                {health.groq_configured ? 'Groq Whisper Ready' : 'Mock / Fallback'}
              </Badge>
            </div>
            {voice && (
              <div className="space-y-1.5 border-t border-slate-100 pt-2.5 dark:border-slate-800">
                <div className="font-medium text-slate-700 dark:text-slate-300">
                  Voice Telemetry ({voice.stt_model} / {voice.tts_provider})
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">STT Reqs / Errors</span>
                  <span className="font-mono">
                    {voice.stt.request_count} / {voice.stt.error_count}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">STT Avg / P95</span>
                  <span className="font-mono">
                    {fmtMs(voice.stt.avg_latency_ms)} / {fmtMs(voice.stt.p95_latency_ms)}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">TTS Reqs / Errors</span>
                  <span className="font-mono">
                    {voice.tts.request_count} / {voice.tts.error_count}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Audio Processed</span>
                  <span className="font-mono">
                    {voice.stt.total_audio_seconds !== null
                      ? `${voice.stt.total_audio_seconds.toFixed(1)} s`
                      : 'N/A'}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Est. STT Cost</span>
                  <span className="font-mono">
                    {voice.stt.estimated_cost_usd !== null
                      ? `$${voice.stt.estimated_cost_usd.toFixed(5)}`
                      : 'N/A'}
                  </span>
                </div>
              </div>
            )}
            {health.workers.error && (
              <p className="rounded bg-amber-50 p-2 text-[11px] text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">
                {health.workers.error}
              </p>
            )}
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader
            title="Failed / Partial Experiments"
            action={<AlertTriangle className="h-4 w-4 text-amber-500" />}
          />
          <div className="overflow-x-auto">
            {failed_or_partial_experiments.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">
                No failed or partial experiments recorded.
              </div>
            ) : (
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-500 dark:bg-slate-800/50">
                  <tr>
                    <th className="px-4 py-2">Experiment</th>
                    <th className="px-4 py-2">Status</th>
                    <th className="px-4 py-2 text-right">Completed / Failed</th>
                    <th className="px-4 py-2">Error</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {failed_or_partial_experiments.map((e) => (
                    <tr key={e.id}>
                      <td className="px-4 py-2 font-mono">{e.id}</td>
                      <td className="px-4 py-2">
                        <Badge variant="amber">{titleCase(e.status)}</Badge>
                      </td>
                      <td className="px-4 py-2 text-right">
                        {e.completed_scenarios} / {e.failed_scenarios}
                      </td>
                      <td className="px-4 py-2 text-slate-500">{e.error_details ?? 'See run logs'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </Card>
      </div>

      <Card>
        <CardHeader title="Recent System & API Events" subtitle="Credentials and borrower secrets are never logged" />
        <div className="max-h-96 overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-slate-50 text-slate-500 dark:bg-slate-800">
              <tr>
                <th className="px-4 py-2">Request ID</th>
                <th className="px-4 py-2">Provider / Model</th>
                <th className="px-4 py-2">Status</th>
                <th className="px-4 py-2 text-right">Tokens</th>
                <th className="px-4 py-2 text-right">Latency</th>
                <th className="px-4 py-2 text-right">Time</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {recent_events.map((ev) => (
                <tr key={ev.id}>
                  <td className="px-4 py-2 font-mono text-[11px]">{ev.request_id}</td>
                  <td className="px-4 py-2">
                    <span className="font-medium">{ev.provider}</span> /{' '}
                    <span className="font-mono text-slate-500">{ev.model_name}</span>
                  </td>
                  <td className="px-4 py-2">
                    <Badge variant={ev.status === 'success' ? 'emerald' : 'red'}>
                      {ev.status}
                    </Badge>
                  </td>
                  <td className="px-4 py-2 text-right">{ev.total_tokens}</td>
                  <td className="px-4 py-2 text-right">{fmtMs(ev.latency_ms)}</td>
                  <td className="px-4 py-2 text-right text-slate-500">{fmtDate(ev.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
