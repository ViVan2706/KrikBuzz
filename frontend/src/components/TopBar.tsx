"use client";

import { LogIn, LogOut, Shield, Wifi, WifiOff } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useAuth } from "@/lib/auth-context";
import { AuthDialog } from "./AuthDialog";

interface TopBarProps {
  connectionState?: "live" | "reconnecting" | "offline";
}

export function TopBar({ connectionState }: TopBarProps) {
  const { user, logout } = useAuth();
  const [authOpen, setAuthOpen] = useState(false);

  return (
    <>
      <header className="border-b border-slate-800/90 bg-[#0b101b]">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4">
          <Link
            href="/"
            className="flex items-center gap-2.5 rounded-md focus-visible:outline-2 focus-visible:outline-emerald-400"
          >
            <img src="/icon.svg" alt="" className="h-7 w-7 rounded-md" />
            <div className="flex items-baseline gap-1.5">
              <span className="text-base font-bold tracking-tight text-white">Krikbuzz</span>
              <span className="text-[11px] font-semibold uppercase tracking-widest text-emerald-400">
                Live
              </span>
            </div>
          </Link>

          <div className="flex items-center gap-2.5">
            {connectionState && (
              <span
                aria-live="polite"
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
                  connectionState === "live"
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                    : connectionState === "reconnecting"
                      ? "border-amber-500/30 bg-amber-500/10 text-amber-300"
                      : "border-slate-700 bg-slate-800/70 text-slate-300"
                }`}
              >
                {connectionState === "offline" ? (
                  <WifiOff className="h-3 w-3" />
                ) : (
                  <Wifi className="h-3 w-3" />
                )}
                <span className="hidden sm:inline">
                  {connectionState === "live"
                    ? "Live"
                    : connectionState === "reconnecting"
                      ? "Reconnecting"
                      : "Offline"}
                </span>
              </span>
            )}

            {user ? (
              <div className="flex items-center gap-2">
                <div className="flex items-center gap-1.5 rounded-lg border border-slate-800 bg-[#111622] px-2.5 py-1.5 text-xs">
                  {user.role === "admin" && (
                    <Shield className="h-3.5 w-3.5 text-amber-400" aria-label="Admin role" />
                  )}
                  <span className="max-w-[110px] truncate font-medium text-slate-200">
                    {user.name}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => void logout()}
                  aria-label="Sign out"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-[#111622] px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-slate-700 hover:text-white"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">Sign out</span>
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setAuthOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-white"
              >
                <LogIn className="h-3.5 w-3.5" />
                Sign in
              </button>
            )}
          </div>
        </div>
      </header>
      <AuthDialog open={authOpen} onOpenChange={setAuthOpen} />
    </>
  );
}
