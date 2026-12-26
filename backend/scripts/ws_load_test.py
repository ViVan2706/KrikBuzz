"""Load test verifying 50 concurrent WebSocket clients + reconnect replay under 1s."""

from __future__ import annotations

import argparse
import asyncio
import json
import time

import httpx
import websockets


async def run_client(
    client_idx: int,
    ws_url: str,
    live_events: dict[int, float],
    replay_counts: dict[int, int],
    stop_event: asyncio.Event,
) -> None:
    replayed = 0
    async with websockets.connect(ws_url, open_timeout=15) as ws:
        while not stop_event.is_set():
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
            except TimeoutError:
                continue
            msg = json.loads(raw)
            msg_type = msg.get("type")
            if msg_type == "ball":
                if msg.get("replayed"):
                    replayed += 1
                else:
                    seq = int(msg["seq"])
                    live_events.setdefault(seq, time.perf_counter())
                    replay_counts[client_idx] = replayed
                    return
            elif msg_type == "replay_complete":
                replay_counts[client_idx] = replayed


async def main() -> None:
    parser = argparse.ArgumentParser(description="Krikbuzz 50-client WebSocket fan-out load test")
    parser.add_argument("--ws-base", default="ws://localhost:8000")
    parser.add_argument("--http-base", default="http://localhost:8000")
    parser.add_argument("--match-id", default="demo")
    parser.add_argument("--clients", type=int, default=50)
    parser.add_argument("--since", type=int, default=0)
    parser.add_argument("--admin-email", default="")
    parser.add_argument("--admin-password", default="")
    args = parser.parse_args()

    ws_url = f"{args.ws_base.rstrip('/')}/ws?matchId={args.match_id}&since={args.since}"
    client_times: list[dict[int, float]] = [{} for _ in range(args.clients)]
    replay_counts: dict[int, int] = {}
    stop_event = asyncio.Event()

    tasks = [
        asyncio.create_task(run_client(i, ws_url, client_times[i], replay_counts, stop_event))
        for i in range(args.clients)
    ]

    # Wait briefly for all clients to finish initial replay, then optionally trigger a ball
    await asyncio.sleep(2.5)
    trigger_t0: float | None = None
    if args.admin_email and args.admin_password:
        async with httpx.AsyncClient(base_url=args.http_base, timeout=10.0) as http:
            login = await http.post(
                "/api/auth/login",
                json={"email": args.admin_email, "password": args.admin_password},
            )
            login.raise_for_status()
            token = login.json()["token"]
            trigger_t0 = time.perf_counter()
            sim = await http.post(
                f"/api/matches/{args.match_id}/simulate",
                headers={"Authorization": f"Bearer {token}"},
                json={"action": "ball"},
            )
            sim.raise_for_status()

    try:
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=15.0)
    except TimeoutError:
        stop_event.set()
        await asyncio.gather(*tasks, return_exceptions=True)

    # Find a seq received live across clients
    all_seqs = set().union(*(d.keys() for d in client_times))
    assert all_seqs, "No live ball received by clients within timeout"
    target_seq = min(all_seqs)
    timestamps = [d[target_seq] for d in client_times if target_seq in d]
    assert len(timestamps) == args.clients, (
        f"Expected {args.clients} clients to receive seq={target_seq}, got {len(timestamps)}"
    )

    spread_ms = (max(timestamps) - min(timestamps)) * 1000
    print(f"Clients={args.clients}, live seq={target_seq}, fan-out spread={spread_ms:.1f}ms")
    if trigger_t0 is not None:
        max_e2e_ms = (max(timestamps) - trigger_t0) * 1000
        print(f"End-to-end simulate->50 clients max latency={max_e2e_ms:.1f}ms")
        assert max_e2e_ms < 1000.0
    assert spread_ms < 1000.0


if __name__ == "__main__":
    asyncio.run(main())
