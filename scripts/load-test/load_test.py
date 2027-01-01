#!/usr/bin/env python3
"""
Zero-dependency streaming LLM load generator for Elastic Stack observability demos.
Measures true TTFT, TPOT (ms/token), Decode TPS, End-to-End TPS, and p50/p95 latencies
across three phases: baseline, concurrency burst, and long-context stress.

Usage:
  python3 scripts/load-test/load_test.py --url http://192.0.2.20:8080 --phase all
  python3 scripts/load-test/load_test.py --url http://192.0.2.20:8080 --phase burst --concurrency 6 --csv burst.csv
"""
import argparse
import concurrent.futures
import csv
import json
import math
import statistics
import sys
import time
import urllib.error
import urllib.request

PROMPTS = [
    "Write a concise Python token-bucket rate limiter with unit tests. No intro.",
    "Write a Go HTTP middleware exposing Prometheus RED metrics. No intro.",
    "Explain how Logstash Grok transforms raw inference timing logs into ECS fields in 120 words.",
    "Write an Elasticsearch ILM policy JSON for 7-day hot / 30-day delete telemetry indices.",
    "Explain why Flash Attention and q8_0 KV cache prevent OOM on 12 GB GPUs at long context.",
    "Write a minimal systemd unit and rsyslog snippet for zero-credential log shipping.",
]


def percentile(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return float(s[int(k)])
    return float(s[f] * (c - k) + s[c] * (k - f))


def make_long_prompt(target_tokens, seed):
    n_lines = max(12, int(target_tokens / 72))
    rows = [
        f"2027-01-01T12:{i%60:02d}:{(i*7)%60:02d}Z host=llm-node seed={seed} seq={i} "
        f"gpu_util={70+(i%30)} vram_mib={9500+(i%1800)} power_w={125+(i%45)} status=OK"
        for i in range(n_lines)
    ]
    return (
        f"Analyze these {n_lines} GPU telemetry lines (seed={seed}). Report peak power_w and write a 10-line Python parser:\n\n"
        + "\n".join(rows)
    )


def stream_request(base_url, model, prompt, max_tokens, phase, req_id, timeout=300):
    url = base_url.rstrip("/") + "/v1/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a concise senior systems engineer. Output direct technical answers."},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    ttft = None
    chunks = 0
    timings = {}
    usage = {}
    err = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", errors="ignore").strip()
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if obj.get("timings"):
                    timings = obj["timings"]
                if obj.get("usage"):
                    usage = obj["usage"]
                choices = obj.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    if delta.get("content") or delta.get("reasoning_content"):
                        if ttft is None:
                            ttft = time.perf_counter() - t0
                        chunks += 1
    except Exception as e:
        err = str(e)

    total_s = time.perf_counter() - t0
    ttft_s = ttft if ttft is not None else total_s
    gen_s = max(total_s - ttft_s, 1e-4)
    prompt_toks = int(timings.get("prompt_n") or usage.get("prompt_tokens") or 0)
    gen_toks = int(timings.get("predicted_n") or usage.get("completion_tokens") or chunks)
    decode_tps = float(timings.get("predicted_per_second") or (gen_toks / gen_s if gen_toks > 0 else 0.0))
    prefill_tps = float(timings.get("prompt_per_second") or (prompt_toks / max(ttft_s, 1e-4) if prompt_toks > 0 else 0.0))
    e2e_tps = gen_toks / max(total_s, 1e-4) if gen_toks > 0 else 0.0
    tpot_ms = (1000.0 / decode_tps) if decode_tps > 0 else 0.0

    return {
        "phase": phase,
        "req_id": req_id,
        "ok": err is None,
        "error": err or "",
        "prompt_tokens": prompt_toks,
        "generated_tokens": gen_toks,
        "ttft_s": round(ttft_s, 3),
        "total_s": round(total_s, 3),
        "tpot_ms": round(tpot_ms, 2),
        "decode_tps": round(decode_tps, 2),
        "prefill_tps": round(prefill_tps, 2),
        "e2e_tps": round(e2e_tps, 2),
    }


def print_summary(name, rows, wall_s):
    ok = [r for r in rows if r["ok"]]
    if not ok:
        print(f"[{name}] ALL FAILED ({len(rows)} requests)")
        return
    ttfts = [r["ttft_s"] for r in ok]
    decs = [r["decode_tps"] for r in ok]
    e2es = [r["e2e_tps"] for r in ok]
    tpots = [r["tpot_ms"] for r in ok]
    tot_gen = sum(r["generated_tokens"] for r in ok)
    agg_tps = tot_gen / max(wall_s, 1e-4)
    print(
        f"\n=== {name} Summary ({len(ok)}/{len(rows)} OK, wall={wall_s:.2f}s, aggregate={agg_tps:.1f} tok/s) ===\n"
        f"  TTFT (s):       p50={statistics.median(ttfts):.3f}  p95={percentile(ttfts, 95):.3f}  max={max(ttfts):.3f}\n"
        f"  TPOT (ms/tok):  p50={statistics.median(tpots):.2f}   p95={percentile(tpots, 95):.2f}\n"
        f"  Decode (tok/s): p50={statistics.median(decs):.2f}   min={min(decs):.2f}  max={max(decs):.2f}\n"
        f"  E2E (tok/s):    p50={statistics.median(e2es):.2f}   (includes queue + prefill + decode)"
    )


def main():
    ap = argparse.ArgumentParser(description="Streaming LLM load generator with TTFT/TPOT/p95 reporting")
    ap.add_argument("--url", default="http://127.0.0.1:8080", help="Base URL of OpenAI-compatible LLM server")
    ap.add_argument("--model", default="local-llm", help="Model name/alias")
    ap.add_argument("--phase", choices=["baseline", "burst", "longctx", "all"], default="all")
    ap.add_argument("--runs", type=int, default=4, help="Baseline sequential runs")
    ap.add_argument("--concurrency", type=int, default=6, help="Burst parallel requests (triggers queueing when > --parallel)")
    ap.add_argument("--max-tokens", type=int, default=350, help="Max output tokens per request")
    ap.add_argument("--csv", default="", help="Optional path to save per-request CSV telemetry")
    args = ap.parse_args()

    all_rows = []
    phases = ["baseline", "burst", "longctx"] if args.phase == "all" else [args.phase]

    for ph in phases:
        if ph == "baseline":
            print(f"\n>>> Phase: BASELINE ({args.runs} sequential streaming requests)")
            t0 = time.perf_counter()
            rows = []
            for i in range(args.runs):
                r = stream_request(args.url, args.model, PROMPTS[i % len(PROMPTS)], args.max_tokens, "baseline", i + 1)
                print(f"  req {i+1}: TTFT={r['ttft_s']}s  decode={r['decode_tps']} tok/s  TPOT={r['tpot_ms']} ms  e2e={r['e2e_tps']} tok/s")
                rows.append(r)
            print_summary("BASELINE", rows, time.perf_counter() - t0)
            all_rows.extend(rows)

        elif ph == "burst":
            print(f"\n>>> Phase: CONCURRENCY BURST ({args.concurrency} simultaneous requests)")
            t0 = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as ex:
                futs = [
                    ex.submit(stream_request, args.url, args.model, PROMPTS[i % len(PROMPTS)], args.max_tokens, "burst", i + 1)
                    for i in range(args.concurrency)
                ]
                rows = [f.result() for f in futs]
            for r in rows:
                print(f"  req {r['req_id']}: TTFT={r['ttft_s']}s  decode={r['decode_tps']} tok/s  e2e={r['e2e_tps']} tok/s")
            print_summary("BURST", rows, time.perf_counter() - t0)
            all_rows.extend(rows)

        elif ph == "longctx":
            print("\n>>> Phase: LONG CONTEXT SWEEP (2K -> 8K -> 16K tokens)")
            t0 = time.perf_counter()
            rows = []
            for idx, ctx in enumerate([2000, 8000, 16000]):
                pr = make_long_prompt(ctx, seed=f"longctx_{ctx}_{idx}")
                r = stream_request(args.url, args.model, pr, 220, f"longctx_{ctx}", idx + 1)
                print(f"  ctx~{ctx} (prompt={r['prompt_tokens']} tok): TTFT={r['ttft_s']}s  prefill={r['prefill_tps']} tok/s  decode={r['decode_tps']} tok/s")
                rows.append(r)
            print_summary("LONG CONTEXT", rows, time.perf_counter() - t0)
            all_rows.extend(rows)

    if args.csv and all_rows:
        with open(args.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
            w.writeheader()
            w.writerows(all_rows)
        print(f"\nSaved {len(all_rows)} rows to {args.csv}")


if __name__ == "__main__":
    main()
