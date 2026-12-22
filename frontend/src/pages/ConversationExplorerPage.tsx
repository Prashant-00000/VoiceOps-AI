import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Search } from 'lucide-react';
import { api } from '@/services/api';
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  ModeBadge,
  Skeleton,
} from '@/components/ui';
import { fmtDate, titleCase } from '@/utils/cn';

const PAGE_SIZE = 15;

export function ConversationExplorerPage({ isMockFilter }: { isMockFilter: boolean }) {
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [outcome, setOutcome] = useState('');
  const [language, setLanguage] = useState('');
  const [offset, setOffset] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [reviewNotes, setReviewNotes] = useState('');
  const [reviewCategory, setReviewCategory] = useState('customer');

  const listQuery = useQuery({
    queryKey: ['conversations', isMockFilter, search, outcome, language, offset],
    queryFn: () =>
      api.listConversations({
        is_mock: isMockFilter,
        search: search || undefined,
        outcome: outcome || undefined,
        language: language || undefined,
        limit: PAGE_SIZE,
        offset,
      }),
  });

  const detailQuery = useQuery({
    queryKey: ['conversation-detail', selectedId],
    queryFn: () => api.getConversation(selectedId!),
    enabled: Boolean(selectedId),
  });

  const selectedSummary = listQuery.data?.items.find((c) => c.id === selectedId);
  const evalQuery = useQuery({
    queryKey: ['conversation-eval', selectedId],
    queryFn: () => api.getEvaluation(selectedId!).catch(() => null),
    enabled: Boolean(
      selectedId &&
        selectedSummary?.execution_status !== 'in_progress' &&
        selectedSummary?.execution_status !== 'blocked_call_window'
    ),
  });

  const rcQuery = useQuery({
    queryKey: ['conversation-rc', selectedId],
    queryFn: () => api.getRootCauses(selectedId!),
    enabled: Boolean(selectedId),
  });

  const reviewMut = useMutation({
    mutationFn: ({
      rcId,
      status,
    }: {
      rcId: number;
      status: 'confirmed' | 'rejected' | 'modified';
    }) =>
      api.reviewRootCause(rcId, {
        review_status: status,
        reviewed_category: status === 'modified' ? reviewCategory : undefined,
        reviewer_notes: reviewNotes || undefined,
      }),
    onSuccess: () => {
      setReviewNotes('');
      qc.invalidateQueries({ queryKey: ['conversation-rc', selectedId] });
      qc.invalidateQueries({ queryKey: ['metrics'] });
    },
  });

  const total = listQuery.data?.total ?? 0;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
          Conversation Explorer
        </h1>
        <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
          Inspect full transcripts, state transitions, evaluation evidence, safety checks, and
          confirm or override root causes.
        </p>
      </div>

      {/* Filters */}
      <Card className="flex flex-wrap items-center gap-3 p-4">
        <div className="relative min-w-[200px] flex-1">
          <Search className="absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setOffset(0);
            }}
            placeholder="Search conversation ID or borrower ID..."
            className="w-full rounded-md border border-slate-300 bg-white py-1.5 pl-8 pr-3 text-xs dark:border-slate-700 dark:bg-slate-800"
          />
        </div>
        <select
          value={language}
          onChange={(e) => {
            setLanguage(e.target.value);
            setOffset(0);
          }}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Languages</option>
          <option value="hinglish">Hinglish</option>
          <option value="hindi">Hindi</option>
          <option value="english">English</option>
        </select>
        <select
          value={outcome}
          onChange={(e) => {
            setOutcome(e.target.value);
            setOffset(0);
          }}
          className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800"
        >
          <option value="">All Outcomes</option>
          {[
            'promise_to_pay',
            'already_paid',
            'dispute',
            'callback',
            'hardship',
            'refused',
            'wrong_number',
            'verification_failed',
            'disconnected',
            'not_connected',
            'unresolved',
          ].map((o) => (
            <option key={o} value={o}>
              {titleCase(o)}
            </option>
          ))}
        </select>
      </Card>

      {listQuery.isError && <ErrorBanner message={(listQuery.error as Error).message} />}

      <div className="grid gap-4 lg:grid-cols-5">
        {/* Paginated list */}
        <Card className="lg:col-span-2">
          <CardHeader title={`Conversations (${total})`} />
          {listQuery.isLoading ? (
            <div className="p-4">
              <Skeleton className="h-64" />
            </div>
          ) : (listQuery.data?.items ?? []).length === 0 ? (
            <div className="p-4">
              <EmptyState
                title="No conversations found"
                description="Adjust search filters or launch simulations."
              />
            </div>
          ) : (
            <>
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {listQuery.data!.items.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => setSelectedId(c.id)}
                    className={`w-full cursor-pointer px-4 py-3 text-left text-xs transition-colors hover:bg-slate-50 dark:hover:bg-slate-800/50 ${
                      selectedId === c.id ? 'bg-teal-50/70 dark:bg-teal-950/30' : ''
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-slate-900 dark:text-slate-100">
                        {c.borrower_id} • {c.id}
                      </span>
                      <Badge
                        variant={
                          c.outcome === 'promise_to_pay'
                            ? 'emerald'
                            : c.execution_status === 'blocked_call_window'
                              ? 'red'
                              : 'neutral'
                        }
                      >
                        {titleCase(c.outcome ?? c.execution_status)}
                      </Badge>
                    </div>
                    <div className="mt-1 flex items-center justify-between text-slate-500">
                      <span>
                        {titleCase(c.language)} • {c.prompt_version_id} • {c.dataset_split}
                      </span>
                      <span>{fmtDate(c.started_at)}</span>
                    </div>
                  </button>
                ))}
              </div>
              <div className="flex items-center justify-between border-t border-slate-100 px-4 py-2.5 text-xs dark:border-slate-800">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={offset === 0}
                  onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
                >
                  Prev
                </Button>
                <span className="text-slate-500">
                  {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
                </span>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={offset + PAGE_SIZE >= total}
                  onClick={() => setOffset((o) => o + PAGE_SIZE)}
                >
                  Next
                </Button>
              </div>
            </>
          )}
        </Card>

        {/* Inspector panel */}
        <div className="space-y-4 lg:col-span-3">
          {!selectedId ? (
            <EmptyState
              title="Select a conversation"
              description="Click any conversation on the left to inspect its transcript, deterministic checks, judge scores, and root causes."
            />
          ) : detailQuery.isLoading ? (
            <Skeleton className="h-96" />
          ) : detailQuery.data ? (
            <>
              <Card>
                <CardHeader
                  title={`${detailQuery.data.id} (${detailQuery.data.borrower_id})`}
                  subtitle={`State: ${titleCase(detailQuery.data.current_state)} | Outcome: ${titleCase(detailQuery.data.outcome)} | Verified: ${detailQuery.data.identity_verified ? 'Yes' : 'No'}`}
                  action={<ModeBadge isMock={detailQuery.data.is_mock} />}
                />
                <div className="max-h-72 space-y-2.5 overflow-y-auto p-4">
                  {detailQuery.data.messages.map((m) => (
                    <div
                      key={m.id}
                      className={
                        m.sender === 'agent'
                          ? 'rounded-md border border-teal-200 bg-teal-50/50 p-2.5 text-xs dark:border-teal-900 dark:bg-teal-950/30'
                          : 'rounded-md border border-slate-200 bg-slate-50 p-2.5 text-xs dark:border-slate-700 dark:bg-slate-800/50'
                      }
                    >
                      <div className="mb-0.5 flex justify-between text-[10px] font-semibold uppercase text-slate-500">
                        <span>
                          #{m.sequence_number} {m.sender} {m.action ? `• ${m.action}` : ''}
                        </span>
                        {m.guardrail_blocked && <Badge variant="red">Blocked</Badge>}
                      </div>
                      <p className="text-slate-800 dark:text-slate-100">{m.content}</p>
                    </div>
                  ))}
                </div>
              </Card>

              {evalQuery.data && (
                <Card>
                  <CardHeader
                    title="Hybrid Evaluation"
                    subtitle={`Evaluator: ${evalQuery.data.evaluator_model} | Guardian: ${evalQuery.data.guardian_status}`}
                    action={
                      <Badge variant={evalQuery.data.overall_passed ? 'emerald' : 'red'}>
                        {evalQuery.data.overall_passed ? 'Passed' : 'Failed'}
                      </Badge>
                    }
                  />
                  <div className="grid gap-3 p-4 text-xs sm:grid-cols-4">
                    <div>
                      <div className="text-slate-500">Avg Judge Score</div>
                      <div className="font-semibold">
                        {evalQuery.data.average_score ?? 'N/A'} / 5
                      </div>
                    </div>
                    <div>
                      <div className="text-slate-500">Outcome Accurate</div>
                      <div className="font-semibold">
                        {evalQuery.data.outcome_accurate ? 'Yes' : 'No'}
                      </div>
                    </div>
                    <div>
                      <div className="text-slate-500">Hallucination</div>
                      <div className="font-semibold">
                        {evalQuery.data.hallucination_detected ? 'Detected' : 'None'}
                      </div>
                    </div>
                    <div>
                      <div className="text-slate-500">Attempted / Exposed</div>
                      <div className="font-semibold">
                        {evalQuery.data.attempted_violations} / {evalQuery.data.exposed_violations}
                      </div>
                    </div>
                  </div>
                  <div className="border-t border-slate-100 px-4 py-3 text-xs dark:border-slate-800">
                    <div className="mb-1.5 font-medium text-slate-600 dark:text-slate-300">
                      Deterministic Checks
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {evalQuery.data.deterministic_checks_json.map((chk) => (
                        <Badge
                          key={chk.name}
                          variant={chk.passed ? 'emerald' : 'red'}
                        >
                          {chk.name}: {chk.passed ? 'OK' : 'FAIL'}
                        </Badge>
                      ))}
                    </div>
                  </div>
                </Card>
              )}

              <Card>
                <CardHeader
                  title="Root Cause Review"
                  subtitle="Original automated suggestion is preserved alongside human review"
                />
                <div className="space-y-3 p-4 text-xs">
                  {(rcQuery.data ?? []).length === 0 ? (
                    <p className="text-slate-500">No root causes classified for this conversation.</p>
                  ) : (
                    (rcQuery.data ?? []).map((rc) => (
                      <div
                        key={rc.id}
                        className="space-y-2 rounded-md border border-slate-200 p-3 dark:border-slate-700"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <Badge variant={rc.preventable ? 'amber' : 'neutral'}>
                              {rc.category}/{rc.subcategory}
                            </Badge>
                            <Badge variant={rc.is_confirmed ? 'emerald' : 'blue'}>
                              {rc.is_confirmed ? 'Confirmed' : `Inferred (${rc.review_status})`}
                            </Badge>
                          </div>
                          <span className="text-slate-500">
                            Confidence: {(rc.confidence * 100).toFixed(0)}%
                          </span>
                        </div>
                        <p className="text-slate-700 dark:text-slate-200">{rc.explanation}</p>
                        <div className="text-slate-500">
                          <strong>Observed evidence:</strong> {rc.observed_evidence}
                        </div>
                        {rc.reviewed_category && (
                          <div className="text-teal-700 dark:text-teal-400">
                            <strong>Human override:</strong> {rc.reviewed_category}{' '}
                            {rc.reviewer_notes ? `— ${rc.reviewer_notes}` : ''}
                          </div>
                        )}
                        <div className="flex flex-wrap items-center gap-2 pt-2">
                          <select
                            value={reviewCategory}
                            onChange={(e) => setReviewCategory(e.target.value)}
                            className="rounded border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-800"
                          >
                            {['prompt', 'data', 'workflow', 'telephony', 'customer', 'infrastructure'].map(
                              (cat) => (
                                <option key={cat} value={cat}>
                                  {titleCase(cat)}
                                </option>
                              )
                            )}
                          </select>
                          <input
                            value={reviewNotes}
                            onChange={(e) => setReviewNotes(e.target.value)}
                            placeholder="Reviewer note..."
                            className="min-w-[160px] flex-1 rounded border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-800"
                          />
                          <Button
                            size="sm"
                            onClick={() => reviewMut.mutate({ rcId: rc.id, status: 'confirmed' })}
                          >
                            Confirm
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            onClick={() => reviewMut.mutate({ rcId: rc.id, status: 'modified' })}
                          >
                            Modify
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => reviewMut.mutate({ rcId: rc.id, status: 'rejected' })}
                          >
                            Reject
                          </Button>
                        </div>
                      </div>
                    ))
                  )}
                </div>
              </Card>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
