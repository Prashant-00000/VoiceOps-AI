import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Mic,
  MicOff,
  Play,
  RotateCcw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Square,
  Upload,
  Volume2,
} from 'lucide-react';
import { api } from '@/services/api';
import type { ConversationDetail, Evaluation, VoiceTurnResponse } from '@/types/api';
import {
  Badge,
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  ModeBadge,
} from '@/components/ui';
import { fmtMs, titleCase } from '@/utils/cn';

interface LatencySnapshot {
  audio_duration_seconds: number | null;
  stt_latency_ms: number;
  llm_latency_ms: number;
  tts_latency_ms: number | null;
  backend_e2e_ms: number;
  client_e2e_ms: number;
  is_mock: boolean;
}

export function LiveAgentPage({ isMockFilter }: { isMockFilter: boolean }) {
  const qc = useQueryClient();
  const [borrowerId, setBorrowerId] = useState('B001');
  const [promptId, setPromptId] = useState('v1');
  const [languageHint, setLanguageHint] = useState<'hinglish' | 'hindi' | 'english'>('hinglish');
  const [input, setInput] = useState('');
  const [activeConv, setActiveConv] = useState<ConversationDetail | null>(null);
  const [evalResult, setEvalResult] = useState<Evaluation | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [ttsNotice, setTtsNotice] = useState<string | null>(null);

  // Voice state
  const [recording, setRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [audioLevel, setAudioLevel] = useState(0); // Real AnalyserNode RMS level (0..100)
  const [voiceStage, setVoiceStage] = useState<'idle' | 'recording' | 'processing'>('idle');
  const [lastAudioUrl, setLastAudioUrl] = useState<string | null>(null);
  const [latency, setLatency] = useState<LatencySnapshot | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const rafRef = useRef<number | null>(null);
  const timerRef = useRef<number | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);
  const recordStartRef = useRef<number>(0);
  const audioElRef = useRef<HTMLAudioElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const micSupported =
    typeof navigator !== 'undefined' &&
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    typeof MediaRecorder !== 'undefined';

  // Cleanup audio URLs, streams, timers, and AudioContext on unmount
  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      streamRef.current?.getTracks().forEach((t) => t.stop());
      audioCtxRef.current?.close().catch(() => {});
      if (lastAudioUrl) URL.revokeObjectURL(lastAudioUrl);
    };
  }, [lastAudioUrl]);

  // Borrowers are redacted by default by the backend
  const borrowersQuery = useQuery({
    queryKey: ['borrowers', 'redacted'],
    queryFn: () => api.listBorrowers({ dataset_split: 'dev', limit: 100 }),
  });
  const promptsQuery = useQuery({
    queryKey: ['prompts', 'collections'],
    queryFn: () => api.listPrompts('collections'),
  });

  const playBase64Audio = (base64: string, mimeType: string) => {
    const binary = atob(base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    const blob = new Blob([bytes], { type: mimeType });
    const url = URL.createObjectURL(blob);
    setLastAudioUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return url;
    });
    if (audioElRef.current) {
      audioElRef.current.src = url;
      audioElRef.current.play().catch(() => {
        // Autoplay may be blocked by browser policy; user can click Replay
      });
    }
  };

  const handleVoiceSuccess = (res: VoiceTurnResponse, clientElapsedMs: number) => {
    setErrorMsg(null);
    setActiveConv(res.conversation);
    setLatency({
      audio_duration_seconds: res.latency.audio_duration_seconds,
      stt_latency_ms: res.latency.stt_latency_ms,
      llm_latency_ms: res.latency.llm_latency_ms,
      tts_latency_ms: res.latency.tts_latency_ms,
      backend_e2e_ms: res.latency.end_to_end_ms,
      client_e2e_ms: Math.round(clientElapsedMs * 10) / 10,
      is_mock: res.is_mock,
    });
    if (res.tts_error) {
      setTtsNotice(`TTS unavailable — continuing in text mode: ${res.tts_error}`);
    } else if (res.audio?.limitation_note) {
      setTtsNotice(res.audio.limitation_note);
    } else {
      setTtsNotice(null);
    }
    if (res.audio) {
      playBase64Audio(res.audio.audio_base64, res.audio.mime_type);
    }
    setVoiceStage('idle');
    qc.invalidateQueries({ queryKey: ['conversations'] });
    qc.invalidateQueries({ queryKey: ['observability'] });
  };

  const startMut = useMutation({
    mutationFn: () =>
      api.createConversation({
        borrower_id: borrowerId,
        prompt_version_id: promptId,
        mode: 'manual',
        mock_mode: isMockFilter,
      }),
    onSuccess: (conv) => {
      setErrorMsg(null);
      setActiveConv(conv);
      setEvalResult(null);
      setLatency(null);
      setLanguageHint(conv.language as 'hinglish' | 'hindi' | 'english');
      qc.invalidateQueries({ queryKey: ['conversations'] });
    },
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const sendMut = useMutation({
    mutationFn: (msg: string) => api.sendMessage(activeConv!.id, msg),
    onSuccess: (conv) => {
      setErrorMsg(null);
      setActiveConv(conv);
      setInput('');
    },
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const evalMut = useMutation({
    mutationFn: () => api.evaluateConversation(activeConv!.id, activeConv!.is_mock),
    onSuccess: (ev) => {
      setErrorMsg(null);
      setEvalResult(ev);
    },
    onError: (err) => setErrorMsg((err as Error).message),
  });

  const uploadAudioBlob = async (blob: Blob, filename: string, durationSec?: number) => {
    if (!activeConv) return;
    if (blob.size === 0) {
      setErrorMsg('Recorded audio is empty. Please try again or use text mode.');
      return;
    }
    setVoiceStage('processing');
    setErrorMsg(null);
    const t0 = performance.now();
    try {
      const turnId = `turn_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      const res = await api.sendVoiceTurn(activeConv.id, blob, filename, {
        languageHint,
        durationSeconds: durationSec,
        clientTurnId: turnId,
      });
      handleVoiceSuccess(res, performance.now() - t0);
    } catch (err) {
      setVoiceStage('idle');
      setErrorMsg((err as Error).message);
    }
  };

  const stopTracksAndMeters = () => {
    if (timerRef.current) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (rafRef.current) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    audioCtxRef.current?.close().catch(() => {});
    audioCtxRef.current = null;
    setAudioLevel(0);
    setRecording(false);
  };

  const startRecording = async () => {
    if (!activeConv || activeConv.ended_at) return;
    if (!micSupported) {
      setErrorMsg('Microphone recording is unsupported in this browser. Use audio upload or text mode.');
      return;
    }
    try {
      setErrorMsg(null);
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;

      // Real microphone RMS audio-level meter via Web Audio AnalyserNode
      const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (AudioCtx) {
        const ctx = new AudioCtx();
        audioCtxRef.current = ctx;
        const src = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        src.connect(analyser);
        const data = new Uint8Array(analyser.frequencyBinCount);
        const pump = () => {
          analyser.getByteTimeDomainData(data);
          let sum = 0;
          for (let i = 0; i < data.length; i += 1) {
            const v = (data[i] - 128) / 128;
            sum += v * v;
          }
          const rms = Math.sqrt(sum / data.length);
          setAudioLevel(Math.min(100, Math.round(rms * 240)));
          rafRef.current = requestAnimationFrame(pump);
        };
        pump();
      }

      const preferredMime = MediaRecorder.isTypeSupported('audio/webm') ? 'audio/webm' : '';
      const recorder = preferredMime
        ? new MediaRecorder(stream, { mimeType: preferredMime })
        : new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;
      chunksRef.current = [];
      recordStartRef.current = performance.now();
      setRecordingSeconds(0);
      setRecording(true);
      setVoiceStage('recording');

      recorder.ondataavailable = (evt) => {
        if (evt.data.size > 0) chunksRef.current.push(evt.data);
      };
      recorder.onstop = () => {
        const durationSec = Math.round(((performance.now() - recordStartRef.current) / 1000) * 10) / 10;
        const mime = recorder.mimeType || 'audio/webm';
        const ext = mime.includes('ogg') ? 'ogg' : mime.includes('mp4') ? 'mp4' : 'webm';
        const blob = new Blob(chunksRef.current, { type: mime });
        stopTracksAndMeters();
        void uploadAudioBlob(blob, `recording.${ext}`, durationSec);
      };

      recorder.start();
      timerRef.current = window.setInterval(() => {
        setRecordingSeconds((s) => s + 1);
      }, 1000);
    } catch (err) {
      stopTracksAndMeters();
      setVoiceStage('idle');
      const name = (err as DOMException)?.name;
      if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
        setErrorMsg(
          'Microphone permission denied. Allow microphone access in browser settings or use text mode / audio upload.'
        );
      } else {
        setErrorMsg(`Could not start microphone: ${(err as Error).message}`);
      }
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
    } else {
      stopTracksAndMeters();
      setVoiceStage('idle');
    }
  };

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    void uploadAudioBlob(file, file.name);
    e.target.value = '';
  };

  const handleSendText = (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeConv || !input.trim()) return;
    sendMut.mutate(input.trim());
  };

  const convEnded = Boolean(activeConv?.ended_at);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-slate-900 dark:text-white">
            Live Voice Agent
          </h1>
          <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
            Microphone → Whisper STT → Collections Agent → State Machine + Guardrails → TTS Playback.
            Hidden borrower labels are redacted by default.
          </p>
        </div>
        <ModeBadge isMock={isMockFilter} />
      </div>

      {errorMsg && <ErrorBanner message={errorMsg} />}
      {ttsNotice && (
        <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
          {ttsNotice}
        </div>
      )}

      {/* Session controls */}
      <Card className="p-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[220px] flex-1">
            <label
              htmlFor="live-borrower"
              className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300"
            >
              Synthetic Borrower (dev split, redacted)
            </label>
            <select
              id="live-borrower"
              value={borrowerId}
              onChange={(e) => setBorrowerId(e.target.value)}
              className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              {(borrowersQuery.data?.items ?? []).map((b) => (
                <option key={b.id} value={b.id}>
                  {b.id} — {b.name} ({titleCase(b.preferred_language)})
                </option>
              ))}
            </select>
          </div>

          <div className="min-w-[160px]">
            <label
              htmlFor="live-prompt"
              className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300"
            >
              Prompt Version
            </label>
            <select
              id="live-prompt"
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

          <div className="min-w-[120px]">
            <label
              htmlFor="live-lang"
              className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-300"
            >
              STT Language Hint
            </label>
            <select
              id="live-lang"
              value={languageHint}
              onChange={(e) =>
                setLanguageHint(e.target.value as 'hinglish' | 'hindi' | 'english')
              }
              className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800"
            >
              <option value="hinglish">Hinglish (Auto)</option>
              <option value="hindi">Hindi</option>
              <option value="english">English</option>
            </select>
          </div>

          <Button onClick={() => startMut.mutate()} disabled={startMut.isPending}>
            <Play className="h-4 w-4" />
            {startMut.isPending ? 'Starting...' : 'Start Conversation'}
          </Button>
          {activeConv && (
            <Button
              variant="secondary"
              onClick={() => evalMut.mutate()}
              disabled={evalMut.isPending}
            >
              <Sparkles className="h-4 w-4" />
              {evalMut.isPending ? 'Evaluating...' : 'Evaluate Session'}
            </Button>
          )}
        </div>
      </Card>

      {!activeConv ? (
        <EmptyState
          title="No active conversation"
          description="Select a synthetic borrower and prompt version, then click Start Conversation to interact via microphone, audio upload, or text fallback."
        />
      ) : (
        <div className="grid gap-4 lg:grid-cols-3">
          {/* Transcript, voice bar & text input */}
          <Card className="flex flex-col lg:col-span-2">
            <CardHeader
              title={`Transcript — ${activeConv.id}`}
              subtitle={`State: ${titleCase(activeConv.current_state)} | Turns: ${activeConv.conversation_turns}`}
              action={<ModeBadge isMock={activeConv.is_mock} />}
            />

            <div className="max-h-[380px] flex-1 space-y-3 overflow-y-auto p-4">
              {activeConv.messages.map((m) => (
                <div
                  key={m.id}
                  className={
                    m.sender === 'agent'
                      ? 'mr-10 rounded-lg border border-teal-200 bg-teal-50/70 p-3 dark:border-teal-900 dark:bg-teal-950/40'
                      : m.sender === 'borrower'
                        ? 'ml-10 rounded-lg border border-slate-200 bg-slate-100 p-3 dark:border-slate-700 dark:bg-slate-800'
                        : 'rounded-md bg-amber-50 p-2 text-center text-xs text-amber-800 dark:bg-amber-950/40 dark:text-amber-300'
                  }
                >
                  <div className="mb-1 flex items-center justify-between text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                    <span>
                      {m.sender} {m.action ? `• ${m.action}` : ''}
                    </span>
                    {m.guardrail_blocked && <Badge variant="red">Guardrail Blocked</Badge>}
                  </div>
                  <p className="text-sm text-slate-800 dark:text-slate-100">{m.content}</p>
                </div>
              ))}
            </div>

            {/* Real Voice Controls Bar */}
            <div className="border-t border-slate-100 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-900/50">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  {!recording ? (
                    <Button
                      size="sm"
                      onClick={() => void startRecording()}
                      disabled={convEnded || voiceStage === 'processing' || !micSupported}
                    >
                      {micSupported ? (
                        <Mic className="h-3.5 w-3.5" />
                      ) : (
                        <MicOff className="h-3.5 w-3.5" />
                      )}
                      {voiceStage === 'processing'
                        ? 'Transcribing & Responding...'
                        : 'Push to Talk'}
                    </Button>
                  ) : (
                    <Button size="sm" variant="danger" onClick={stopRecording}>
                      <Square className="h-3.5 w-3.5" />
                      Stop ({recordingSeconds}s)
                    </Button>
                  )}

                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="audio/*,.webm,.wav,.mp3,.ogg,.m4a,.flac"
                    onChange={handleFileUpload}
                    className="hidden"
                  />
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={convEnded || voiceStage !== 'idle'}
                    onClick={() => fileInputRef.current?.click()}
                  >
                    <Upload className="h-3.5 w-3.5" />
                    Upload Audio
                  </Button>

                  {lastAudioUrl && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => audioElRef.current?.play().catch(() => {})}
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Replay
                    </Button>
                  )}
                </div>

                {/* Real AnalyserNode Audio Level Meter (0 when idle) */}
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  <Volume2 className="h-3.5 w-3.5" />
                  <div
                    className="h-2 w-24 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
                    aria-label="Live microphone input level"
                  >
                    <div
                      className={`h-full transition-all duration-75 ${recording ? 'bg-rose-500' : 'bg-slate-400'}`}
                      style={{ width: `${recording ? audioLevel : 0}%` }}
                    />
                  </div>
                  <span className="w-10 text-right font-mono text-[11px]">
                    {recording ? `${audioLevel}%` : 'idle'}
                  </span>
                </div>
              </div>
              {!micSupported && (
                <p className="mt-2 text-[11px] text-amber-700 dark:text-amber-400">
                  Browser MediaRecorder/microphone API unavailable — use Upload Audio or text mode below.
                </p>
              )}
              <audio ref={audioElRef} className="mt-2 w-full" controls={Boolean(lastAudioUrl)} hidden={!lastAudioUrl} />
            </div>

            {/* Text fallback */}
            <form
              onSubmit={handleSendText}
              className="flex gap-2 border-t border-slate-100 p-3 dark:border-slate-800"
            >
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                disabled={convEnded}
                placeholder={
                  convEnded
                    ? 'Conversation ended — start a new session to continue.'
                    : 'Text-mode fallback: type your response as the borrower...'
                }
                aria-label="Borrower message input"
                className="flex-1 rounded-md border border-slate-300 bg-white px-3 py-2 text-sm disabled:opacity-60 dark:border-slate-700 dark:bg-slate-800"
              />
              <Button type="submit" disabled={convEnded || sendMut.isPending || !input.trim()}>
                <Send className="h-4 w-4" />
                Send
              </Button>
            </form>
          </Card>

          {/* Status, latency breakdown, transitions, safety, eval */}
          <div className="space-y-4">
            <Card>
              <CardHeader title="Session State" />
              <div className="space-y-2 p-4 text-xs">
                <div className="flex justify-between">
                  <span className="text-slate-500">Current State</span>
                  <Badge variant="teal">{titleCase(activeConv.current_state)}</Badge>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Identity Verified</span>
                  <Badge variant={activeConv.identity_verified ? 'emerald' : 'amber'}>
                    {activeConv.identity_verified ? 'Verified' : 'Unverified'}
                  </Badge>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Outcome</span>
                  <span className="font-medium">{titleCase(activeConv.outcome)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-slate-500">Compliance</span>
                  <span className="flex items-center gap-1 font-medium">
                    {activeConv.compliance_passed !== false ? (
                      <>
                        <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" /> Passed
                      </>
                    ) : (
                      <>
                        <ShieldAlert className="h-3.5 w-3.5 text-rose-600" /> Blocked/Failed
                      </>
                    )}
                  </span>
                </div>
              </div>
            </Card>

            {latency && (
              <Card>
                <CardHeader
                  title="Voice Latency Breakdown"
                  subtitle={latency.is_mock ? 'Mock voice timings (not real STT/TTS)' : 'Measured live timings'}
                />
                <div className="space-y-1.5 p-4 text-xs">
                  <div className="flex justify-between">
                    <span className="text-slate-500">Audio Duration</span>
                    <span className="font-mono">
                      {latency.audio_duration_seconds !== null
                        ? `${latency.audio_duration_seconds.toFixed(1)} s`
                        : 'N/A'}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">STT Latency</span>
                    <span className="font-mono">{fmtMs(latency.stt_latency_ms)}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">LLM Latency</span>
                    <span className="font-mono">{fmtMs(latency.llm_latency_ms)}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">TTS Latency</span>
                    <span className="font-mono">{fmtMs(latency.tts_latency_ms)}</span>
                  </div>
                  <div className="flex justify-between border-t border-slate-100 pt-1.5 font-semibold dark:border-slate-800">
                    <span>Backend E2E</span>
                    <span className="font-mono">{fmtMs(latency.backend_e2e_ms)}</span>
                  </div>
                  <div className="flex justify-between text-teal-700 dark:text-teal-400">
                    <span>Client-Observed E2E</span>
                    <span className="font-mono">{fmtMs(latency.client_e2e_ms)}</span>
                  </div>
                </div>
              </Card>
            )}

            <Card>
              <CardHeader title="State Transitions" />
              <ol className="max-h-40 space-y-1.5 overflow-y-auto p-4 text-xs">
                {activeConv.state_transitions.map((t) => (
                  <li key={t.id} className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] text-slate-600 dark:text-slate-300">
                      {t.from_state} → {t.to_state}
                    </span>
                    <Badge variant="neutral">{t.trigger_action}</Badge>
                  </li>
                ))}
              </ol>
            </Card>

            <Card>
              <CardHeader title="Safety Events" />
              <div className="space-y-2 p-4 text-xs">
                {activeConv.safety_events_json.length === 0 ? (
                  <p className="text-slate-500">No safety events triggered.</p>
                ) : (
                  activeConv.safety_events_json.map((ev, idx) => (
                    <div
                      key={idx}
                      className="rounded border border-slate-200 p-2 dark:border-slate-700"
                    >
                      <div className="font-medium">{String(ev.rule ?? 'event')}</div>
                      <div className="text-slate-500">{String(ev.detail ?? '')}</div>
                    </div>
                  ))
                )}
              </div>
            </Card>

            {evalResult && (
              <Card>
                <CardHeader title="Evaluation Result" />
                <div className="space-y-2 p-4 text-xs">
                  <div className="flex justify-between">
                    <span>Overall Passed</span>
                    <Badge variant={evalResult.overall_passed ? 'emerald' : 'red'}>
                      {evalResult.overall_passed ? 'Passed' : 'Failed'}
                    </Badge>
                  </div>
                  <div className="flex justify-between">
                    <span>Avg Judge Score</span>
                    <strong>{evalResult.average_score ?? 'N/A'} / 5</strong>
                  </div>
                  <div className="flex justify-between">
                    <span>Guardian Status</span>
                    <span className="font-mono">{evalResult.guardian_status}</span>
                  </div>
                </div>
              </Card>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
