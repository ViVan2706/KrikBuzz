import type {
  AskMatchResponse,
  AuthResponse,
  Ball,
  ChatMessage,
  LeaderboardRow,
  MatchDetailResponse,
  MatchListItem,
  Prediction,
  PredictionBucket,
  User,
} from "./types";

export class ApiError extends Error {
  status: number;
  detail: string;
  retryAfter?: number;

  constructor(status: number, detail: string, retryAfter?: number) {
    super(detail);
    this.status = status;
    this.detail = detail;
    this.retryAfter = retryAfter;
  }
}

let accessTokenMemory: string | null = null;
let onTokenRefreshed: ((auth: AuthResponse | null) => void) | null = null;
let inflightRefresh: Promise<string | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessTokenMemory = token;
}

export function setTokenRefreshListener(cb: ((auth: AuthResponse | null) => void) | null): void {
  onTokenRefreshed = cb;
}

export async function refreshAccessTokenSingleFlight(): Promise<string | null> {
  if (inflightRefresh) {
    return inflightRefresh;
  }

  inflightRefresh = (async () => {
    try {
      const res = await fetch("/api/auth/refresh", {
        method: "POST",
        credentials: "include",
      });
      if (!res.ok) {
        accessTokenMemory = null;
        onTokenRefreshed?.(null);
        return null;
      }
      const data = (await res.json()) as AuthResponse;
      accessTokenMemory = data.token;
      onTokenRefreshed?.(data);
      return data.token;
    } catch {
      return null;
    } finally {
      inflightRefresh = null;
    }
  })();

  return inflightRefresh;
}

async function request<T>(
  path: string,
  options: RequestInit & { auth?: boolean; retryOn401?: boolean } = {}
): Promise<T> {
  const { auth = false, retryOn401 = true, headers, ...rest } = options;
  const reqHeaders = new Headers(headers);
  if (!reqHeaders.has("Content-Type") && rest.body) {
    reqHeaders.set("Content-Type", "application/json");
  }
  if ((auth || accessTokenMemory) && accessTokenMemory) {
    reqHeaders.set("Authorization", `Bearer ${accessTokenMemory}`);
  }

  const res = await fetch(path, {
    ...rest,
    headers: reqHeaders,
    credentials: "include",
  });

  if (res.status === 401 && retryOn401 && path !== "/api/auth/refresh" && path !== "/api/auth/login") {
    const freshToken = await refreshAccessTokenSingleFlight();
    if (freshToken) {
      return request<T>(path, { ...options, retryOn401: false });
    }
  }

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (typeof errBody?.detail === "string") {
        detail = errBody.detail;
      } else if (Array.isArray(errBody?.detail) && errBody.detail[0]?.msg) {
        detail = errBody.detail.map((e: { msg: string }) => e.msg).join("; ");
      }
    } catch {
      // Ignore non-JSON error body
    }
    const retryHeader = res.headers.get("Retry-After");
    const retryAfter = retryHeader ? Number.parseInt(retryHeader, 10) : undefined;
    throw new ApiError(res.status, detail, Number.isFinite(retryAfter) ? retryAfter : undefined);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => request<{ status: string }>("/api/health"),

  signup: (payload: { email: string; password: string; name: string }) =>
    request<AuthResponse>("/api/auth/signup", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  login: (payload: { email: string; password: string }) =>
    request<AuthResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  logout: () => request<{ message: string }>("/api/auth/logout", { method: "POST" }),

  me: () => request<User>("/api/auth/me", { auth: true }),

  googleUrl: () => request<{ url: string; state: string }>("/api/auth/google/url"),

  googleCallback: (payload: { code: string; state: string }) =>
    request<AuthResponse>("/api/auth/google/callback", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listMatches: () => request<MatchListItem[]>("/api/matches"),

  getMatchDetail: (matchId: string) => request<MatchDetailResponse>(`/api/matches/${matchId}`),

  getBallsSince: (matchId: string, since: number) =>
    request<{ balls: Ball[] }>(`/api/matches/${matchId}/balls?since=${since}`),

  placePrediction: (
    matchId: string,
    payload: { innings: number; over: number; bucket: PredictionBucket }
  ) =>
    request<Prediction>(`/api/matches/${matchId}/predictions`, {
      method: "POST",
      auth: true,
      body: JSON.stringify(payload),
    }),

  getMyPredictions: (matchId: string) =>
    request<Prediction[]>(`/api/matches/${matchId}/predictions`, { auth: true }),

  getLeaderboard: (matchId: string) =>
    request<{ match_id: string; entries: LeaderboardRow[] }>(
      `/api/matches/${matchId}/leaderboard`
    ),

  getChat: (matchId: string) => request<ChatMessage[]>(`/api/matches/${matchId}/chat`),

  sendChat: (matchId: string, text: string) =>
    request<ChatMessage>(`/api/matches/${matchId}/chat`, {
      method: "POST",
      auth: true,
      body: JSON.stringify({ text }),
    }),

  askMatch: (matchId: string, question: string) =>
    request<AskMatchResponse>(`/api/matches/${matchId}/ask`, {
      method: "POST",
      body: JSON.stringify({ question }),
    }),

  simulate: (
    matchId: string,
    payload: {
      action: "ball" | "next_over" | "end_innings" | "reset_demo" | "pause" | "resume";
      seq?: number;
      runs_batter?: number;
      extras_type?: "wide" | "noball" | "bye" | "legbye";
      extras_runs?: number;
      is_wicket?: boolean;
      wicket_kind?: string;
    }
  ) =>
    request<{ action: string; match_id: string; emitted_balls: Ball[]; message: string }>(
      `/api/matches/${matchId}/simulate`,
      {
        method: "POST",
        auth: true,
        body: JSON.stringify(payload),
      }
    ),

  getVapidPublicKey: () =>
    request<{ public_key: string; enabled: boolean }>("/api/push/vapid-public-key"),

  subscribePush: (payload: {
    endpoint: string;
    keys: { p256dh: string; auth: string };
    match_id?: string | null;
  }) =>
    request<{ id: string }>("/api/push/subscribe", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  unsubscribePush: (endpoint: string) =>
    request<{ message: string }>("/api/push/subscribe", {
      method: "DELETE",
      body: JSON.stringify({ endpoint }),
    }),
};
