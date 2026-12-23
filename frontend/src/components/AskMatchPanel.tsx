"use client";

import { Loader2, Mic, MicOff, Search, Volume2 } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError, api } from "@/lib/api";

interface BrowserSpeechRecognitionEvent {
  results: ArrayLike<ArrayLike<{ transcript: string }>>;
}

interface BrowserSpeechRecognition {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((ev: BrowserSpeechRecognitionEvent) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

type SpeechCtor = new () => BrowserSpeechRecognition;

interface QaItem {
  id: string;
  question: string;
  answer: string;
}

const QUICK_QUESTIONS = [
  "Who is the top scorer?",
  "Who is the leading bowler?",
  "What is the current run rate?",
  "What happened in over 1?",
];

export function AskMatchPanel({ matchId }: { matchId: string }) {
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<QaItem[]>([]);
  const [speechSupported, setSpeechSupported] = useState(false);
  const [listening, setListening] = useState(false);
  const [speakAnswers, setSpeakAnswers] = useState(false);
  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null);

  useEffect(() => {
    const win = window as unknown as {
      SpeechRecognition?: SpeechCtor;
      webkitSpeechRecognition?: SpeechCtor;
    };
    setSpeechSupported(Boolean(win.SpeechRecognition || win.webkitSpeechRecognition));
    return () => {
      recognitionRef.current?.stop();
    };
  }, []);

  async function submitQuestion(rawQuestion: string) {
    const q = rawQuestion.trim();
    if (q.length < 2) return;

    setError(null);
    setAsking(true);
    try {
      const res = await api.askMatch(matchId, q);
      const item: QaItem = {
        id: `${Date.now()}`,
        question: q,
        answer: res.answer,
      };
      setHistory((prev) => [item, ...prev.slice(0, 9)]);
      setQuestion("");

      if (speakAnswers && typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance(res.answer);
        window.speechSynthesis.speak(utterance);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Could not retrieve match answer.");
    } finally {
      setAsking(false);
    }
  }

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    void submitQuestion(question);
  }

  function toggleVoiceInput() {
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }

    const win = window as unknown as {
      SpeechRecognition?: SpeechCtor;
      webkitSpeechRecognition?: SpeechCtor;
    };
    const Ctor = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!Ctor) return;

    const rec = new Ctor();
    rec.lang = "en-US";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript?.trim();
      if (transcript) {
        setQuestion(transcript);
        void submitQuestion(transcript);
      }
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);

    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  }

  return (
    <section
      aria-label="Ask the match"
      className="rounded-xl border border-slate-800/90 bg-[#111622] p-4"
    >
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-white">Ask the Match</h3>
          <p className="mt-0.5 text-xs text-slate-400">
            Stats & over lookups directly from stored match records.
          </p>
        </div>

        {"speechSynthesis" in (typeof window !== "undefined" ? window : {}) && (
          <button
            type="button"
            aria-pressed={speakAnswers}
            onClick={() => setSpeakAnswers((v) => !v)}
            title="Read answers aloud"
            className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition ${
              speakAnswers
                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                : "border-slate-800 bg-[#090d16] text-slate-400 hover:text-slate-200"
            }`}
          >
            <Volume2 className="h-3 w-3" />
            <span>Audio</span>
          </button>
        )}
      </div>

      <form onSubmit={handleFormSubmit} className="mt-3 flex items-center gap-2">
        <label htmlFor="ask-match-input" className="sr-only">
          Ask a question about the match
        </label>
        <input
          id="ask-match-input"
          type="text"
          maxLength={400}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="e.g. Who is the top scorer?"
          className="flex-1 rounded-lg border border-slate-800 bg-[#090d16] px-3 py-2 text-xs text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
        />

        {speechSupported && (
          <button
            type="button"
            onClick={toggleVoiceInput}
            aria-label={listening ? "Stop voice input" : "Ask by voice"}
            aria-pressed={listening}
            className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border transition ${
              listening
                ? "border-rose-500/50 bg-rose-500/20 text-rose-300 animate-pulse"
                : "border-slate-700 bg-[#090d16] text-slate-300 hover:border-slate-600 hover:text-white"
            }`}
          >
            {listening ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
          </button>
        )}

        <button
          type="submit"
          disabled={asking || question.trim().length < 2}
          aria-label="Submit match question"
          className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-slate-100 px-3 text-xs font-semibold text-slate-950 transition hover:bg-white disabled:opacity-40"
        >
          {asking ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Search className="h-3.5 w-3.5" />}
          Ask
        </button>
      </form>

      {!speechSupported && (
        <p className="mt-1.5 text-[11px] text-slate-500">
          Voice input unavailable in this browser — text lookup is active.
        </p>
      )}

      <div className="mt-2.5 flex flex-wrap gap-1.5">
        {QUICK_QUESTIONS.map((q) => (
          <button
            key={q}
            type="button"
            disabled={asking}
            onClick={() => void submitQuestion(q)}
            className="rounded-md border border-slate-800 bg-[#090d16] px-2 py-1 text-[11px] text-slate-300 transition hover:border-slate-700 hover:text-white disabled:opacity-50"
          >
            {q}
          </button>
        ))}
      </div>

      {error && (
        <p
          role="alert"
          className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300"
        >
          {error}
        </p>
      )}

      {history.length > 0 && (
        <div className="mt-4 space-y-2.5 border-t border-slate-800/80 pt-3">
          {history.map((item) => (
            <div key={item.id} className="rounded-lg border border-slate-800/70 bg-[#090d16] p-3">
              <p className="text-[11px] font-medium text-slate-400">{item.question}</p>
              <p className="mt-1 text-xs leading-relaxed text-slate-100">{item.answer}</p>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
