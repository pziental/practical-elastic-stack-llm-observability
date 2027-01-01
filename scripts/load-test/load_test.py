#!/usr/bin/env python3
"""
LLM Inference Load Generator for llama-server + Elastic Stack Observability Lab.

Generates 3 distinct traffic patterns against llama-server's OpenAI-compatible API
so that Kibana dashboards show clear, educational telemetry transitions:
  Phase 1 - Baseline:          Single sequential user (clean decode tok/s baseline)
  Phase 2 - Concurrency Burst: Parallel requests > slot count (triggers queue/deferred & KV cache spike)
  Phase 3 - Long Context:      Large prompts (highlights prefill compute vs decode memory bandwidth)

Uses Python 3 standard library only (zero pip dependencies).
"""

import argparse
import concurrent.futures
import datetime
import json
import sys
import time
import urllib.error
import urllib.request


SHORT_PROMPTS = [
    "Explain in 5 concise bullet points why observability matters for distributed systems.",
    "Compare Elasticsearch inverted indexes and B-trees in one short paragraph.",
    "List 4 key metrics to monitor when running an LLM server locally.",
    "Briefly explain the difference between prefill and decode phases in LLM inference.",
]

MEDIUM_PROMPTS = [
    "Write a detailed engineering explanation of how Elasticsearch shards, replicas, and index lifecycle management work together to keep a cluster healthy under heavy metric ingestion.",
    "Design a complete observability strategy combining metrics, logs, and traces for an AI inference microservice running on a single GPU node.",
    "Explain KV cache memory consumption in transformer models, how context length and concurrency affect VRAM, and practical ways to tune llama.cpp server flags.",
]


def make_long_context_prompt(repeat_blocks: int = 18) -> str:
    sample_log_block = (
        "2026-12-19T10:15:01Z service=checkout-api host=node-03 level=WARN "
        "latency_ms=482 status=200 db_pool_active=47 db_pool_max=50 "
        "msg='Connection pool nearing saturation during flash sale traffic burst'\n"
        "2026-12-19T10:15:02Z service=payment-gw host=node-02 level=ERROR "
        "latency_ms=3012 status=504 upstream=stripe-eu retry=2 "
        "msg='Upstream timeout while authorizing transaction tx_984210'\n"
        "2026-12-19T10:15:03Z service=search-es host=es-01 level=INFO "
        "heap_used_pct=78 gc_pause_ms=145 index=logs-app-2026.12.19 "
        "msg='Old generation GC completed; indexing throughput steady at 14200 docs/s'\n"
    )
    logs = sample_log_block * repeat_blocks
    return (
        "Analyze the following production telemetry logs, identify the top 3 root-cause "
        "hypotheses, and recommend concrete Elasticsearch alerts and Kibana visualizations:\n\n"
        f"{logs}"
    )


def now_str() -> str:
    return datetime.datetime.now().strftime("%H:%M:%S")


def send_chat_request(base_url: str, model: str, prompt: str, max_tokens: int, req_id: str) -> dict:
    url = base_url.rstrip("/") + "/v1/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a concise, technical SRE and Elastic Stack expert."},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.7,
        "stream": False,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        elapsed = time.perf_counter() - t0
        usage = body.get("usage", {})
        prompt_toks = usage.get("prompt_tokens", 0)
        comp_toks = usage.get("completion_tokens", 0)
        tps = comp_toks / elapsed if elapsed > 0 and comp_toks else 0.0
        print(
            f"[{now_str()}] {req_id:<14} OK   {elapsed:6.2f}s | "
            f"prompt={prompt_toks:4d} tok | gen={comp_toks:4d} tok | eff={tps:5.1f} tok/s"
        )
        return {"ok": True, "elapsed": elapsed, "prompt_tokens": prompt_toks, "completion_tokens": comp_toks}
    except (urllib.error.URLError, TimeoutError, Exception) as exc:
        elapsed = time.perf_counter() - t0
        print(f"[{now_str()}] {req_id:<14} FAIL {elapsed:6.2f}s | {exc}", file=sys.stderr)
        return {"ok": False, "elapsed": elapsed, "error": str(exc)}


def run_phase_baseline(args) -> None:
    print(f"\n=== [{now_str()}] PHASE 1: BASELINE (1 sequential user) ===")
    for i, prompt in enumerate(SHORT_PROMPTS, start=1):
        send_chat_request(args.url, args.model, prompt, max_tokens=200, req_id=f"base-{i}")
        time.sleep(2)


def run_phase_burst(args) -> None:
    print(
        f"\n=== [{now_str()}] PHASE 2: CONCURRENCY BURST "
        f"({args.burst_workers} parallel workers, {args.burst_requests} total requests) ==="
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.burst_workers) as pool:
        futures = []
        for i in range(1, args.burst_requests + 1):
            prompt = MEDIUM_PROMPTS[(i - 1) % len(MEDIUM_PROMPTS)]
            futures.append(
                pool.submit(
                    send_chat_request,
                    args.url,
                    args.model,
                    prompt,
                    320,
                    f"burst-{i:02d}",
                )
            )
        for f in concurrent.futures.as_completed(futures):
            f.result()


def run_phase_long_context(args) -> None:
    print(
        f"\n=== [{now_str()}] PHASE 3: LONG CONTEXT STRESS "
        f"({args.long_workers} parallel workers, large prompt prefill) ==="
    )
    long_prompt = make_long_context_prompt(repeat_blocks=args.long_blocks)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.long_workers) as pool:
        futures = [
            pool.submit(
                send_chat_request,
                args.url,
                args.model,
                long_prompt,
                250,
                f"long-{i:02d}",
            )
            for i in range(1, args.long_workers * 2 + 1)
        ]
        for f in concurrent.futures.as_completed(futures):
            f.result()


def main() -> None:
    parser = argparse.ArgumentParser(description="Load generator for llama-server Kibana observability demo")
    parser.add_argument("--url", default="http://127.0.0.1:8080", help="llama-server base URL")
    parser.add_argument("--model", default="local-model", help="Model name passed to OpenAI API")
    parser.add_argument("--pause", type=int, default=20, help="Cooldown seconds between phases (makes charts clearer)")
    parser.add_argument("--burst-workers", type=int, default=6, help="Parallel workers in Phase 2 (> --parallel slots)")
    parser.add_argument("--burst-requests", type=int, default=12, help="Total requests in Phase 2")
    parser.add_argument("--long-workers", type=int, default=3, help="Parallel workers in Phase 3")
    parser.add_argument("--long-blocks", type=int, default=18, help="Repetition count for synthetic long log context")
    parser.add_argument(
        "--phase",
        choices=["all", "baseline", "burst", "long"],
        default="all",
        help="Run all phases or a single phase",
    )
    args = parser.parse_args()

    print(f"Target llama-server: {args.url}")
    print(f"Start time:          {now_str()}")

    if args.phase in ("all", "baseline"):
        run_phase_baseline(args)
        if args.phase == "all":
            print(f"[{now_str()}] Cooldown {args.pause}s for clear visual separation in Kibana...")
            time.sleep(args.pause)

    if args.phase in ("all", "burst"):
        run_phase_burst(args)
        if args.phase == "all":
            print(f"[{now_str()}] Cooldown {args.pause}s for clear visual separation in Kibana...")
            time.sleep(args.pause)

    if args.phase in ("all", "long"):
        run_phase_long_context(args)

    print(f"\n[{now_str()}] Load test finished. Inspect the time window in Kibana!")


if __name__ == "__main__":
    main()
