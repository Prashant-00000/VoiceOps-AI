import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import App from '@/App';
import { ModeBadge, KpiCard, ErrorBanner } from '@/components/ui';

function renderWithProviders(initialRoute = '/') {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialRoute]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe('VoiceOps AI Dashboard Components', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('clearly distinguishes Mock Mode from Real Groq LLM badge', () => {
    const { rerender } = render(<ModeBadge isMock={true} />);
    expect(screen.getByText(/Mock Mode/i)).toBeInTheDocument();

    rerender(<ModeBadge isMock={false} />);
    expect(screen.getByText(/Real Groq LLM/i)).toBeInTheDocument();
  });

  it('renders KPI card and error banner states', () => {
    render(
      <>
        <KpiCard label="Eligible PTP Rate" value="53.66%" subtext="22 / 41 eligible" />
        <ErrorBanner message="Backend unreachable" />
      </>
    );
    expect(screen.getByText('Eligible PTP Rate')).toBeInTheDocument();
    expect(screen.getByText('53.66%')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Backend unreachable');
  });

  it('renders Executive Overview with navigation links and real API payload', async () => {
    const mockFetch = vi.fn(async (url: RequestInfo | URL) => {
      const s = String(url);
      if (s.includes('/analytics/metrics')) {
        return new Response(
          JSON.stringify({
            funnel: {
              is_mock_filter: true,
              execution_counts: {
                total_attempted: 80,
                completed_calls: 78,
                policy_blocked: 2,
                infrastructure_errors: 0,
                unevaluated_calls: 2,
                evaluated_calls: 78,
              },
              stages: [
                {
                  stage: 'total_leads',
                  label: 'Total Leads',
                  count: 78,
                  conversion_from_prev: 100,
                  conversion_from_prev_display: '100.00%',
                  drop_off_count: 0,
                  drop_off_rate: 0,
                  drop_off_rate_display: '0.00%',
                  conversion_from_leads: 100,
                  conversion_from_leads_display: '100.00%',
                },
                {
                  stage: 'connected',
                  label: 'Connected',
                  count: 74,
                  conversion_from_prev: 94.87,
                  conversion_from_prev_display: '94.87%',
                  drop_off_count: 4,
                  drop_off_rate: 5.13,
                  drop_off_rate_display: '5.13%',
                  conversion_from_leads: 94.87,
                  conversion_from_leads_display: '94.87%',
                },
              ],
              rates: {
                connection_rate: 94.87,
                connection_rate_display: '94.87%',
                eligible_ptp_rate: 53.66,
                eligible_ptp_rate_display: '53.66%',
                overall_ptp_rate_display: '28.21%',
                eligible_leads: 41,
                eligible_ptp: 22,
                compliance_pass_rate_display: '100.00%',
                overall_eval_pass_rate_display: '98.72%',
                outcome_accuracy_display: '98.72%',
              },
              quality: {
                average_eval_score: 4.56,
                average_turns: 4.2,
                total_attempted_violations: 1,
                total_exposed_violations: 1,
              },
              non_convertible_context: {
                hardship: 6,
                dispute: 6,
                already_paid: 6,
                refused: 8,
                callback: 6,
                escalated: 20,
                correctly_handled_non_convertible: 18,
              },
            },
            breakdowns: {
              by_language: [],
              by_persona: [],
              by_prompt_version: [
                {
                  prompt_version_id: 'v1',
                  total: 80,
                  leads: 78,
                  promise_to_pay: 22,
                  ptp_rate: 28.21,
                  eligible_ptp_rate: 53.66,
                  compliance_pass_rate: 100.0,
                  average_score: 4.56,
                },
              ],
              outcomes: [{ outcome: 'promise_to_pay', count: 22, share_percent: 27.5 }],
              root_causes: [],
              usage_and_latency: {
                request_count: 541,
                prompt_tokens: 0,
                completion_tokens: 0,
                total_tokens: 0,
                error_count: 0,
                error_rate: 0,
                total_retries: 0,
                avg_latency_ms: 1.88,
                p50_latency_ms: 1.52,
                p95_latency_ms: 2.55,
                estimated_cost_usd: null,
                cost_display: 'N/A',
              },
            },
          }),
          { status: 200 }
        );
      }
      if (s.includes('/observability')) {
        return new Response(
          JSON.stringify({
            health: {
              database: { status: 'up', dialect: 'sqlite', error: null },
              redis: { status: 'up', url: 'redis://localhost:6379/0', error: null },
              workers: { status: 'no_workers', count: 0, active_nodes: [], error: null },
              distributed_ready: false,
              mock_llm_default: true,
              groq_configured: false,
              guardian_configured: false,
            },
            usage: {},
            failed_or_partial_experiments: [],
            recent_events: [],
          }),
          { status: 200 }
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal('fetch', mockFetch);

    renderWithProviders('/');
    await waitFor(
      () => expect(screen.getAllByText('53.66%').length).toBeGreaterThanOrEqual(1),
      { timeout: 8000 }
    );
    expect(screen.getAllByText('100.00%').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('link', { name: /Simulation Centre/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Prompt Experiments/i })).toBeInTheDocument();
  });

  it('shows voice AI controls and honest text fallback notice on Live Voice Agent page', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }))
    );
    renderWithProviders('/live-agent');
    await waitFor(
      () => expect(screen.getByText(/Microphone → Whisper STT/i)).toBeInTheDocument(),
      { timeout: 8000 }
    );
    expect(screen.getByLabelText(/STT Language Hint/i)).toBeInTheDocument();
  });
});
