export function buildMatchWsUrl(matchId: string, since: number): string {
  const envWs = process.env.NEXT_PUBLIC_WS_BASE_URL;
  if (envWs) {
    const cleanBase = envWs.replace(/\/$/, "");
    return `${cleanBase}/ws?matchId=${encodeURIComponent(matchId)}&since=${since}`;
  }
  if (typeof window !== "undefined") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.hostname;
    const port = window.location.port === "3000" ? "8000" : window.location.port;
    const hostPart = port ? `${host}:${port}` : host;
    return `${proto}//${hostPart}/ws?matchId=${encodeURIComponent(matchId)}&since=${since}`;
  }
  return `ws://localhost:8000/ws?matchId=${encodeURIComponent(matchId)}&since=${since}`;
}
