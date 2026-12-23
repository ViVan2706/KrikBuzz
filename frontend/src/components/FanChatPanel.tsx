"use client";

import { Send } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError, api } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { ChatMessage } from "@/lib/types";

interface FanChatPanelProps {
  matchId: string;
  messages: ChatMessage[];
  onSent: (msg: ChatMessage) => void;
  onRequireAuth: () => void;
}

export function FanChatPanel({
  matchId,
  messages,
  onSent,
  onRequireAuth,
}: FanChatPanelProps) {
  const { user } = useAuth();
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [messages.length]);

  async function handleSend(e: FormEvent) {
    e.preventDefault();
    if (!user) {
      onRequireAuth();
      return;
    }
    const trimmed = text.trim();
    if (!trimmed) return;

    setFeedback(null);
    setSending(true);
    try {
      const created = await api.sendChat(matchId, trimmed);
      setText("");
      onSent(created);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 422) {
          setFeedback(err.detail);
        } else if (err.status === 429) {
          setFeedback(
            err.retryAfter
              ? `Slow down — you can send again in ${err.retryAfter}s (5 msgs / 10s limit).`
              : err.detail
          );
        } else {
          setFeedback(err.detail);
        }
      } else {
        setFeedback("Could not send message.");
      }
    } finally {
      setSending(false);
    }
  }

  return (
    <section
      aria-label="Live fan chat"
      className="flex h-[420px] flex-col rounded-xl border border-slate-800/90 bg-[#111622]"
    >
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2.5">
        <h3 className="text-sm font-semibold text-white">Fan Chat</h3>
        <span className="text-[11px] text-slate-400">Moderated • 5 msgs / 10s</span>
      </div>

      <div
        aria-live="polite"
        className="flex-1 space-y-2.5 overflow-y-auto px-4 py-3 text-xs"
      >
        {messages.length === 0 ? (
          <p className="py-12 text-center text-slate-500">
            No messages yet. Start the match conversation.
          </p>
        ) : (
          messages.map((msg) => {
            const isOwn = user?.id === msg.user_id;
            return (
              <div key={msg.id} className="leading-relaxed">
                <span
                  className={`font-semibold ${
                    isOwn ? "text-emerald-400" : "text-slate-200"
                  }`}
                >
                  {msg.user_name}
                </span>
                <span className="ml-2 text-[10px] text-slate-500">
                  {new Date(msg.created_at).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </span>
                <p className="text-slate-300 break-words">{msg.text}</p>
              </div>
            );
          })
        )}
        <div ref={endRef} />
      </div>

      {feedback && (
        <div
          role="alert"
          className="mx-3 mb-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
        >
          {feedback}
        </div>
      )}

      <form onSubmit={handleSend} className="border-t border-slate-800 p-3">
        {user ? (
          <div className="flex items-center gap-2">
            <label htmlFor="fan-chat-input" className="sr-only">
              Chat message
            </label>
            <input
              id="fan-chat-input"
              type="text"
              maxLength={500}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Share your take on the match…"
              className="flex-1 rounded-lg border border-slate-800 bg-[#090d16] px-3 py-2 text-xs text-white placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={sending || !text.trim()}
              aria-label="Send chat message"
              className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-emerald-500 text-slate-950 transition hover:bg-emerald-400 disabled:opacity-40"
            >
              <Send className="h-3.5 w-3.5" />
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={onRequireAuth}
            className="w-full rounded-lg border border-slate-700 bg-[#090d16] py-2 text-xs font-medium text-slate-200 transition hover:border-slate-600 hover:text-white"
          >
            Sign in to join fan chat
          </button>
        )}
      </form>
    </section>
  );
}
