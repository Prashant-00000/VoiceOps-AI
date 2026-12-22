import type {
  Borrower,
  BudgetEstimate,
  ComparisonResponse,
  ConversationDetail,
  ConversationSummary,
  Evaluation,
  ExperimentDetail,
  ExperimentSummary,
  FunnelResponse,
  JobStatus,
  MetricsResponse,
  ObservabilityResponse,
  Paginated,
  PromptDiff,
  PromptVersion,
  ReportRecord,
  RootCause,
  VoiceTurnResponse,
} from '@/types/api';

export const API_BASE =
  import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000/api/v1';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) detail = String(errBody.detail);
    } catch {
      // Keep status fallback
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') {
      sp.set(k, String(v));
    }
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
}

export const api = {
  // Borrowers
  listBorrowers: (params: {
    dataset_split?: string;
    redact_hidden?: boolean;
    limit?: number;
    offset?: number;
  }) => request<Paginated<Borrower>>(`/borrowers${qs(params)}`),

  // Analytics
  getFunnel: (params: Record<string, string | number | boolean | undefined | null>) =>
    request<FunnelResponse>(`/analytics/funnel${qs(params)}`),
  getMetrics: (params: Record<string, string | number | boolean | undefined | null>) =>
    request<MetricsResponse>(`/analytics/metrics${qs(params)}`),
  getComparison: (expA: string, expB: string) =>
    request<ComparisonResponse>(`/analytics/comparison${qs({ exp_a: expA, exp_b: expB })}`),
  exportCsvUrl: (params: Record<string, string | number | boolean | undefined | null>) =>
    `${API_BASE}/analytics/export/csv${qs(params)}`,

  // Conversations & Live Agent
  listConversations: (params: Record<string, string | number | boolean | undefined | null>) =>
    request<Paginated<ConversationSummary>>(`/conversations${qs(params)}`),
  getConversation: (id: string) => request<ConversationDetail>(`/conversations/${id}`),
  createConversation: (body: {
    borrower_id: string;
    prompt_version_id: string;
    mode: 'manual' | 'automated';
    mock_mode: boolean;
  }) =>
    request<ConversationDetail>('/conversations', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  sendMessage: (id: string, message: string) =>
    request<ConversationDetail>(`/conversations/${id}/messages`, {
      method: 'POST',
      body: JSON.stringify({ message }),
    }),
  sendVoiceTurn: async (
    id: string,
    audioBlob: Blob,
    filename: string,
    options?: { languageHint?: string; durationSeconds?: number; clientTurnId?: string }
  ): Promise<VoiceTurnResponse> => {
    const fd = new FormData();
    fd.append('file', audioBlob, filename);
    if (options?.languageHint) fd.append('language_hint', options.languageHint);
    if (options?.durationSeconds !== undefined) {
      fd.append('duration_seconds', String(options.durationSeconds));
    }
    if (options?.clientTurnId) fd.append('client_turn_id', options.clientTurnId);
    const res = await fetch(`${API_BASE}/voice/conversations/${id}/turn`, {
      method: 'POST',
      body: fd,
    });
    if (!res.ok) {
      let detail = `Voice turn failed (${res.status})`;
      try {
        const errBody = await res.json();
        if (errBody?.detail) detail = String(errBody.detail);
      } catch {
        // Keep status fallback
      }
      throw new Error(detail);
    }
    return res.json() as Promise<VoiceTurnResponse>;
  },
  synthesizeSpeech: (body: {
    text: string;
    language: 'english' | 'hindi' | 'hinglish';
    mock_mode: boolean;
    conversation_id?: string;
  }) =>
    request<{
      audio_base64: string;
      mime_type: string;
      provider: string;
      model_name: string;
      latency_ms: number;
      limitation_note: string | null;
      is_mock: boolean;
    }>('/voice/synthesize', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Evaluation & Root Cause
  evaluateConversation: (id: string, mockMode: boolean) =>
    request<Evaluation>(`/conversations/${id}/evaluate`, {
      method: 'POST',
      body: JSON.stringify({ mock_mode: mockMode }),
    }),
  getEvaluation: (id: string) => request<Evaluation>(`/conversations/${id}/evaluation`),
  getRootCauses: (id: string) => request<RootCause[]>(`/conversations/${id}/root-cause`),
  reviewRootCause: (
    rcId: number,
    body: {
      review_status: 'confirmed' | 'rejected' | 'modified';
      reviewed_category?: string;
      reviewed_action?: string;
      reviewer_notes?: string;
    }
  ) =>
    request<RootCause>(`/root-causes/${rcId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),

  // Prompts
  listPrompts: (promptType?: string) =>
    request<PromptVersion[]>(`/prompts${qs({ prompt_type: promptType })}`),
  getPrompt: (id: string) => request<PromptVersion>(`/prompts/${id}`),
  createPrompt: (body: {
    id: string;
    name: string;
    prompt_type: 'collections' | 'borrower' | 'evaluator';
    content: string;
    change_description: string;
    parent_version_id?: string | null;
    activate?: boolean;
  }) =>
    request<PromptVersion>('/prompts', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updatePrompt: (id: string, body: { name?: string; content?: string; change_description?: string }) =>
    request<PromptVersion>(`/prompts/${id}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  diffPrompts: (base: string, target: string) =>
    request<PromptDiff>(`/prompts/diff${qs({ base, target })}`),
  activatePrompt: (id: string) =>
    request<PromptVersion>(`/prompts/${id}/activate`, { method: 'POST' }),
  rollbackPrompt: (id: string) =>
    request<PromptVersion>(`/prompts/${id}/rollback`, { method: 'POST' }),

  // Experiments & Jobs
  estimateBudget: (datasetSplit: string, sampleSize?: number) =>
    request<BudgetEstimate>(
      `/experiments/estimate${qs({ dataset_split: datasetSplit, sample_size: sampleSize })}`
    ),
  listExperiments: (params?: { is_mock?: boolean; dataset_split?: string }) =>
    request<ExperimentSummary[]>(`/experiments${qs(params ?? {})}`),
  getExperiment: (id: string) => request<ExperimentDetail>(`/experiments/${id}`),
  createExperiment: (body: {
    name: string;
    description?: string;
    prompt_version_id: string;
    dataset_split: 'dev' | 'holdout';
    sample_size?: number;
    seed: number;
    temperature: number;
    max_turns: number;
    mock_mode: boolean;
    max_api_requests?: number;
    max_tokens?: number;
    run_evaluation?: boolean;
  }) =>
    request<ExperimentSummary>('/experiments', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  startExperiment: (id: string, dispatchMode: 'celery' | 'local_sync') =>
    request<JobStatus>(`/experiments/${id}/start`, {
      method: 'POST',
      body: JSON.stringify({ dispatch_mode: dispatchMode }),
    }),
  cancelExperiment: (id: string) =>
    request<JobStatus>(`/experiments/${id}/cancel`, { method: 'POST' }),
  resumeExperiment: (id: string, dispatchMode: 'celery' | 'local_sync') =>
    request<JobStatus>(`/experiments/${id}/resume`, {
      method: 'POST',
      body: JSON.stringify({ dispatch_mode: dispatchMode }),
    }),
  retryRun: (expId: string, runId: number, dispatchMode: 'celery' | 'local_sync') =>
    request(`/experiments/${expId}/runs/${runId}/retry${qs({ dispatch_mode: dispatchMode })}`, {
      method: 'POST',
    }),
  jobEventsUrl: (jobId: string) => `${API_BASE}/jobs/${jobId}/events`,

  // Reports
  listReports: () => request<ReportRecord[]>('/reports'),
  createReport: (body: {
    experiment_id: string;
    comparison_experiment_id?: string | null;
    title?: string;
  }) =>
    request<ReportRecord>('/reports', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  reportMarkdownUrl: (id: string) => `${API_BASE}/reports/${id}/markdown`,
  reportPdfUrl: (id: string) => `${API_BASE}/reports/${id}/pdf`,

  // Observability
  getObservability: (params?: {
    is_mock?: boolean | null;
    experiment_id?: string;
    recent_limit?: number;
  }) => request<ObservabilityResponse>(`/observability${qs(params ?? {})}`),
};
