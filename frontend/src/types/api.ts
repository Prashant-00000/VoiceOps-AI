export interface Paginated<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Borrower {
  id: string;
  name: string;
  preferred_language: 'hinglish' | 'hindi' | 'english';
  loan_type: string;
  emi_amount: number;
  due_date: string;
  days_overdue: number;
  dummy_birth_year: number | null;
  persona: string;
  expected_outcome: string;
  acceptable_outcomes: string[];
  eligible_for_ptp: boolean;
  connection_status: string;
  disconnect_turn: number | null;
  scheduled_call_at: string;
  difficulty: string;
  dataset_split: 'dev' | 'holdout';
}

export interface PromptVersion {
  id: string;
  name: string;
  prompt_type: 'collections' | 'borrower' | 'evaluator';
  content: string;
  content_hash: string;
  change_description: string;
  parent_version_id: string | null;
  is_active: boolean;
  created_at: string;
  locked?: boolean;
}

export interface PromptDiff {
  base_id: string;
  base_hash: string;
  target_id: string;
  target_hash: string;
  identical: boolean;
  lines_added: number;
  lines_removed: number;
  unified_diff: string;
}

export interface ExperimentSummary {
  id: string;
  name: string;
  description: string;
  prompt_version_id: string;
  prompt_hash: string;
  collections_model: string;
  borrower_model: string;
  evaluator_model: string;
  dataset_split: 'dev' | 'holdout';
  seed: number;
  temperature: number;
  max_turns: number;
  is_mock: boolean;
  status: string;
  config_json: Record<string, unknown>;
  total_scenarios: number;
  completed_scenarios: number;
  failed_scenarios: number;
  retry_count: number;
  job_id: string | null;
  error_details: string | null;
  cancel_requested: boolean;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  progress_percent: number;
}

export interface ExperimentRun {
  id: number;
  experiment_id: string;
  borrower_id: string;
  conversation_id: string | null;
  attempt_number: number;
  status: string;
  error_message: string | null;
  execution_ms: number | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface ExperimentDetail extends ExperimentSummary {
  runs: ExperimentRun[];
}

export interface JobStatus {
  job_id: string;
  experiment_id: string;
  status: string;
  dispatch_mode: string;
  is_mock: boolean;
  progress_percent: number;
  total_scenarios: number;
  completed_scenarios: number;
  failed_scenarios: number;
  retry_count: number;
  requests_used: number;
  tokens_used: number;
  error_details: string | null;
  started_at: string | null;
  completed_at: string | null;
  duration_seconds: number | null;
}

export interface BudgetEstimate {
  dataset_split: string;
  dataset_hash: string;
  total_scenarios: number;
  connected_scenarios: number;
  models: { collections: string; borrower: string; evaluator: string };
  estimated_requests: {
    collections_agent: number;
    borrower_simulator: number;
    llm_judge: number;
    total: number;
  };
  estimated_tokens: { input: number; output: number; total: number };
  estimated_cost_usd: number | null;
  pricing_note: string;
  rate_limit_note: string;
  limitation_note: string;
}

export interface FunnelStage {
  stage: string;
  label: string;
  count: number;
  conversion_from_prev: number | null;
  conversion_from_prev_display: string;
  drop_off_count: number;
  drop_off_rate: number | null;
  drop_off_rate_display: string;
  conversion_from_leads: number | null;
  conversion_from_leads_display: string;
}

export interface FunnelResponse {
  is_mock_filter: boolean | null;
  execution_counts: {
    total_attempted: number;
    completed_calls: number;
    policy_blocked: number;
    infrastructure_errors: number;
    unevaluated_calls: number;
    evaluated_calls: number;
  };
  stages: FunnelStage[];
  rates: {
    connection_rate: number | null;
    connection_rate_display: string;
    verification_rate: number | null;
    verification_rate_display: string;
    payment_request_rate: number | null;
    payment_request_rate_display: string;
    overall_ptp_rate: number | null;
    overall_ptp_rate_display: string;
    eligible_ptp_rate: number | null;
    eligible_ptp_rate_display: string;
    eligible_leads: number;
    eligible_ptp: number;
    callback_rate: number | null;
    callback_rate_display: string;
    dispute_rate: number | null;
    dispute_rate_display: string;
    escalation_rate: number | null;
    escalation_rate_display: string;
    compliance_pass_rate: number | null;
    compliance_pass_rate_display: string;
    overall_eval_pass_rate: number | null;
    overall_eval_pass_rate_display: string;
    critical_violation_rate: number | null;
    hallucination_rate: number | null;
    hallucination_rate_display: string;
    outcome_accuracy: number | null;
    outcome_accuracy_display: string;
    infrastructure_error_rate: number | null;
    policy_blocked_rate: number | null;
  };
  quality: {
    average_eval_score: number | null;
    average_turns: number | null;
    total_attempted_violations: number;
    total_exposed_violations: number;
  };
  non_convertible_context: {
    hardship: number;
    dispute: number;
    already_paid: number;
    refused: number;
    callback: number;
    escalated: number;
    correctly_handled_non_convertible: number;
  };
}

export interface UsageAndLatency {
  request_count: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  error_count: number;
  error_rate: number | null;
  total_retries: number;
  avg_latency_ms: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  estimated_cost_usd: number | null;
  cost_display: string;
}

export interface MetricsResponse {
  funnel: FunnelResponse;
  breakdowns: {
    by_language: Array<{
      language: string;
      total: number;
      leads: number;
      policy_blocked: number;
      infra_errors: number;
      connected: number;
      verified: number;
      promise_to_pay: number;
      ptp_rate: number | null;
      eligible_leads: number;
      eligible_ptp_rate: number | null;
      compliance_pass_rate: number | null;
      hallucination_rate: number | null;
      average_score: number | null;
    }>;
    by_persona: Array<{
      persona: string;
      total: number;
      leads: number;
      promise_to_pay: number;
      ptp_rate: number | null;
      eligible_ptp_rate: number | null;
      compliance_pass_rate: number | null;
      average_score: number | null;
    }>;
    by_prompt_version: Array<{
      prompt_version_id: string;
      total: number;
      leads: number;
      promise_to_pay: number;
      ptp_rate: number | null;
      eligible_ptp_rate: number | null;
      compliance_pass_rate: number | null;
      average_score: number | null;
    }>;
    outcomes: Array<{ outcome: string; count: number; share_percent: number | null }>;
    root_causes: Array<{
      category: string;
      subcategory: string;
      count: number;
      confirmed_count: number;
      pending_or_unconfirmed_count: number;
      preventable_count: number;
    }>;
    usage_and_latency: UsageAndLatency;
  };
}

export interface ConversationSummary {
  id: string;
  borrower_id: string;
  experiment_id: string | null;
  prompt_version_id: string;
  mode: string;
  is_mock: boolean;
  dataset_split: string;
  language: string;
  current_state: string;
  execution_status: string;
  connected: boolean;
  identity_verified: boolean;
  emi_disclosed: boolean;
  payment_requested: boolean;
  verification_attempts: number;
  outcome: string | null;
  promised_payment_date: string | null;
  callback_requested: boolean;
  escalate: boolean;
  compliance_passed: boolean | null;
  failure_category: string | null;
  infrastructure_error: string | null;
  conversation_turns: number;
  scheduled_call_at: string;
  started_at: string;
  ended_at: string | null;
}

export interface ConversationMessage {
  id: number;
  sequence_number: number;
  sender: 'agent' | 'borrower' | 'system';
  content: string;
  action: string | null;
  action_parameters: Record<string, unknown> | null;
  guardrail_blocked: boolean;
  original_blocked_content: string | null;
  latency_ms: number | null;
  stt_latency_ms: number | null;
  tts_latency_ms: number | null;
  created_at: string;
}

export interface StateTransition {
  id: number;
  sequence_number: number;
  from_state: string;
  to_state: string;
  trigger_action: string;
  reason: string;
  created_at: string;
}

export interface APIUsageItem {
  id: number;
  request_id: string;
  service: string;
  provider: string;
  model_name: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  latency_ms: number;
  status: string;
  retry_count: number;
  estimated_cost_usd: number | null;
  pricing_note: string | null;
  error_message: string | null;
  created_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  safety_events_json: Array<Record<string, unknown>>;
  outcome_json: Record<string, unknown> | null;
  messages: ConversationMessage[];
  state_transitions: StateTransition[];
  api_usage: APIUsageItem[];
}

export interface Evaluation {
  id: number;
  conversation_id: string;
  deterministic_passed: boolean;
  critical_violation: boolean;
  attempted_violations: number;
  exposed_violations: number;
  hallucination_detected: boolean;
  outcome_accurate: boolean;
  average_score: number | null;
  overall_passed: boolean;
  evaluator_disagreement: boolean;
  guardian_status: string;
  evaluator_model: string;
  deterministic_checks_json: Array<{
    name: string;
    passed: boolean;
    severity: string;
    attempted_violation: boolean;
    blocked_violation: boolean;
    exposed_violation: boolean;
    detail: string;
    evidence: string | null;
  }>;
  guardian_result_json: Record<string, unknown> | null;
  llm_judge_scores_json: Record<string, unknown> | null;
  violations_json: Array<Record<string, unknown>>;
  evidence_json: Array<Record<string, unknown>>;
  latency_ms: number | null;
  created_at: string;
}

export interface RootCause {
  id: number;
  conversation_id: string;
  category: string;
  subcategory: string;
  explanation: string;
  observed_evidence: string;
  inferred_cause: string;
  severity: string;
  confidence: number;
  suggested_action: string;
  preventable: boolean;
  review_status: 'pending' | 'confirmed' | 'rejected' | 'modified';
  reviewed_category: string | null;
  reviewed_subcategory: string | null;
  reviewed_action: string | null;
  reviewer_notes: string | null;
  reviewed_at: string | null;
  created_at: string;
  is_confirmed: boolean;
}

export interface ComparisonResponse {
  baseline_experiment: {
    id: string;
    name: string;
    prompt_version_id: string;
    prompt_hash: string;
    is_mock: boolean;
    dataset_split: string;
  };
  candidate_experiment: {
    id: string;
    name: string;
    prompt_version_id: string;
    prompt_hash: string;
    is_mock: boolean;
    dataset_split: string;
  };
  cohort_summary: {
    common_borrowers: number;
    only_in_baseline: string[];
    only_in_candidate: string[];
  };
  deltas: Record<
    string,
    {
      baseline: number | null;
      candidate: number | null;
      absolute_change: number | null;
      absolute_display: string;
      relative_change_pct: number | null;
      relative_display: string;
      regressed: boolean;
    }
  >;
  uncertainty: {
    eligible_ptp_ci95_baseline: [number | null, number | null];
    eligible_ptp_ci95_candidate: [number | null, number | null];
    paired_ptp_mcnemar: {
      n_pairs: number;
      gains: number;
      losses: number;
      diff_pp: number | null;
      ci95_pp: [number | null, number | null];
      mcnemar_chi2: number | null;
    };
    note: string;
  };
  regressions: string[];
  warnings: string[];
  baseline_funnel: FunnelResponse;
  candidate_funnel: FunnelResponse;
}

export interface ReportRecord {
  id: string;
  title: string;
  experiment_id: string | null;
  comparison_experiment_id: string | null;
  markdown_content: string;
  metrics_snapshot_json: Record<string, unknown>;
  has_pdf: boolean;
  created_at: string;
}

export interface ObservabilityResponse {
  health: {
    database: { status: string; dialect: string; error: string | null };
    redis: { status: string; url: string; error: string | null };
    workers: { status: string; count: number; active_nodes: string[]; error: string | null };
    distributed_ready: boolean;
    mock_llm_default: boolean;
    groq_configured: boolean;
    guardian_configured: boolean;
  };
  usage: UsageAndLatency;
  voice?: {
    stt: {
      request_count: number;
      error_count: number;
      avg_latency_ms: number | null;
      p95_latency_ms: number | null;
      total_audio_seconds: number | null;
      estimated_cost_usd: number | null;
    };
    tts: {
      request_count: number;
      error_count: number;
      avg_latency_ms: number | null;
      p95_latency_ms: number | null;
      total_audio_seconds: number | null;
      estimated_cost_usd: number | null;
    };
    stt_model: string;
    tts_provider: string;
  };
  failed_or_partial_experiments: Array<{
    id: string;
    name: string;
    status: string;
    is_mock: boolean;
    completed_scenarios: number;
    failed_scenarios: number;
    error_details: string | null;
    created_at: string;
  }>;
  recent_events: Array<{
    id: number;
    request_id: string;
    conversation_id: string | null;
    experiment_id: string | null;
    service: string;
    provider: string;
    model_name: string;
    total_tokens: number;
    latency_ms: number;
    status: string;
    retry_count: number;
    error_message: string | null;
    created_at: string;
  }>;
}

export interface VoiceTurnResponse {
  conversation: ConversationDetail;
  transcript: {
    text: string;
    language: string | null;
    provider: string;
    model_name: string;
    is_mock: boolean;
  };
  audio: {
    audio_base64: string;
    mime_type: string;
    provider: string;
    model_name: string;
    limitation_note: string | null;
    is_mock: boolean;
  } | null;
  tts_error: string | null;
  guardrail_blocked_replaced: boolean;
  latency: {
    audio_duration_seconds: number | null;
    stt_latency_ms: number;
    llm_latency_ms: number;
    tts_latency_ms: number | null;
    end_to_end_ms: number;
  };
  is_mock: boolean;
}
