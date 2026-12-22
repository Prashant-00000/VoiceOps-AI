import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, FileText } from 'lucide-react';
import { api } from '@/services/api';
import type { ReportRecord } from '@/types/api';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
} from '@/components/ui';
import { fmtDate } from '@/utils/cn';

export function ClientReportsPage({ isMockFilter }: { isMockFilter: boolean }) {
  const qc = useQueryClient();
  const [experimentId, setExperimentId] = useState('');
  const [compId, setCompId] = useState('');
  const [selected, setSelected] = useState<ReportRecord | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const expsQuery = useQuery({
    queryKey: ['experiments', isMockFilter],
    queryFn: () => api.listExperiments({ is_mock: isMockFilter }),
  });
  const reportsQuery = useQuery({
    queryKey: ['reports'],
    queryFn: () => api.listReports(),
  });

  const genMut = useMutation({
    mutationFn: () =>
      api.createReport({
        experiment_id: experimentId,
        comparison_experiment_id: compId || null,
      }),
    onSuccess: (rep) => {
      setErrorMsg(null);
      setSelected(rep);
      qc.invalidateQueries({ queryKey: ['reports'] });
    },
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const activeReport = selected ?? reportsQuery.data?.[0] ?? null;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
          Client Reports
        </h1>
        <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
          Generate deterministic, SQL-backed one-page client updates downloadable as Markdown or
          PDF.
        </p>
      </div>

      {errorMsg && <ErrorBanner message={errorMsg} />}

      <Card className="p-4">
        <div className="flex flex-wrap items-end gap-3 text-xs">
          <div className="min-w-[240px] flex-1">
            <label className="mb-1 block font-medium text-slate-600 dark:text-slate-300">
              Primary Experiment
            </label>
            <select
              value={experimentId}
              onChange={(e) => setExperimentId(e.target.value)}
              className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="">Select experiment...</option>
              {(expsQuery.data ?? []).map((e) => (
                <option key={e.id} value={e.id}>
                  {e.id} — {e.name}
                </option>
              ))}
            </select>
          </div>
          <div className="min-w-[220px] flex-1">
            <label className="mb-1 block font-medium text-slate-600 dark:text-slate-300">
              Optional Comparison Run
            </label>
            <select
              value={compId}
              onChange={(e) => setCompId(e.target.value)}
              className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="">None (baseline report)</option>
              {(expsQuery.data ?? []).map((e) => (
                <option key={e.id} value={e.id}>
                  {e.id} — {e.name}
                </option>
              ))}
            </select>
          </div>
          <Button onClick={() => genMut.mutate()} disabled={!experimentId || genMut.isPending}>
            <FileText className="h-4 w-4" />
            {genMut.isPending ? 'Generating...' : 'Generate Report'}
          </Button>
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader title="Generated Reports" />
          {(reportsQuery.data ?? []).length === 0 ? (
            <div className="p-4">
              <EmptyState
                title="No reports yet"
                description="Select an experiment above and click Generate Report."
              />
            </div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {(reportsQuery.data ?? []).map((r) => (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => setSelected(r)}
                  className={`w-full cursor-pointer px-4 py-3 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-800/40 ${
                    activeReport?.id === r.id ? 'bg-teal-50/70 dark:bg-teal-950/30' : ''
                  }`}
                >
                  <div className="font-medium text-slate-900 dark:text-slate-100">{r.title}</div>
                  <div className="mt-0.5 text-slate-500">
                    {r.id} • {fmtDate(r.created_at)}
                  </div>
                </button>
              ))}
            </div>
          )}
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader
            title={activeReport ? activeReport.title : 'Report Preview'}
            subtitle={activeReport ? `${activeReport.id} • Generated ${fmtDate(activeReport.created_at)}` : undefined}
            action={
              activeReport && (
                <div className="flex gap-2">
                  <a
                    href={api.reportMarkdownUrl(activeReport.id)}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2.5 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
                  >
                    <Download className="h-3.5 w-3.5" /> Markdown
                  </a>
                  {activeReport.has_pdf && (
                    <a
                      href={api.reportPdfUrl(activeReport.id)}
                      className="inline-flex items-center gap-1 rounded-md bg-teal-700 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-teal-800"
                    >
                      <Download className="h-3.5 w-3.5" /> PDF
                    </a>
                  )}
                </div>
              )
            }
          />
          {activeReport ? (
            <pre className="max-h-[540px] overflow-auto whitespace-pre-wrap p-5 font-mono text-xs leading-relaxed text-slate-800 dark:text-slate-200">
              {activeReport.markdown_content}
            </pre>
          ) : (
            <div className="p-6 text-center text-xs text-slate-500">
              Generate or select a report to preview its SQL-verified contents.
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
