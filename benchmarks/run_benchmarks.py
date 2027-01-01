#!/usr/bin/env python3
"""
Parameterized LLM Observability & Tuning Benchmark Harness.
Supports two modes:
  1. --client-only : Runs repeatable soak, context-scaling, and concurrency-burst tests
     against any running OpenAI-compatible server (no SSH required).
  2. Full 7-phase mode (--ssh-host + model paths): Automates systemd reconfigurations on
     a Linux GPU node (Thermal Soak, q8_0+fa vs f16-fa, --cpu-moe, --parallel 4,
     -c 16K/64K/128K, Dense 7B vs MoE, and Observer Effect audit).

Zero external dependencies (Python 3 standard library only).
"""
import argparse
import concurrent.futures
import csv
import json
import os
import statistics
import subprocess
import time
import urllib.request
from datetime import datetime, timezone

PROMPTS = [
    "Write a concise, production-grade Python async rate limiter using token bucket algorithm with unit tests. No intro text.",
    "Write a clean Go HTTP middleware implementing Prometheus RED metrics (rate, errors, duration) with histogram buckets. No intro text.",
    "Implement a thread-safe LRU cache with TTL expiration in TypeScript (strict mode, zero dependencies) plus edge-case tests. No intro text.",
    "Write an Elasticsearch ILM policy JSON and Logstash Grok pipeline for parsing structured inference latency logs. No intro text.",
    "Implement a lock-free ring buffer in C++20 for telemetry samples with clear comments explaining memory ordering. No intro text.",
    "Write a Python script using only standard library to detect thermal throttling anomalies in time-series CSV telemetry. No intro text.",
    "Write a Linux systemd service unit and rsyslog RainerScript config for zero-credential octet-counted RFC5424 log shipping. No intro text.",
    "Implement a deterministic A/B benchmark harness in Python that computes p50, p95, throughput tok/s, and exports Markdown tables. No intro text.",
]


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_long_prompt(target_tokens, seed_id):
    n_lines = max(10, int(target_tokens / 72))
    lines = [
        f"2027-01-01T12:{i%60:02d}:{(i*7)%60:02d}Z host=llm-node seed={seed_id} seq={i} "
        f"metric=nvml_gpu_util val={60+(i%40)} vram_mib={9000+(i%2000)} power_w={120+(i%50)} status=OK"
        for i in range(n_lines)
    ]
    return (
        f"Analyze the following {n_lines} telemetry lines (run_id={seed_id}). "
        "Identify max power_w, peak vram_mib, and write a 15-line Python summary parser:\n\n"
        + "\n".join(lines)
    )


def call_completion(base_url, model, prompt, max_tokens=512, timeout=300):
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a concise senior systems engineer. Reply directly with clean code and zero filler."},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    req = urllib.request.Request(
        base_url.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    ttft = None
    chunks = 0
    timings = {}
    usage = {}
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="ignore").strip()
            if not line.startswith("data: "):
                continue
            data_str = line[6:]
            if data_str == "[DONE]":
                break
            try:
                obj = json.loads(data_str)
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
    total_s = time.perf_counter() - t0
    ttft_s = ttft if ttft is not None else total_s
    prompt_toks = int(timings.get("prompt_n") or usage.get("prompt_tokens") or 0)
    gen_toks = int(timings.get("predicted_n") or usage.get("completion_tokens") or chunks)
    decode_tps = float(timings.get("predicted_per_second") or (gen_toks / max(total_s - ttft_s, 0.01)))
    prefill_tps = float(timings.get("prompt_per_second") or (prompt_toks / max(ttft_s, 0.01)))
    return {
        "prompt_tokens": prompt_toks,
        "generated_tokens": gen_toks,
        "ttft_s": round(ttft_s, 3),
        "total_s": round(total_s, 2),
        "decode_tps": round(decode_tps, 2),
        "prefill_tps": round(prefill_tps, 2),
    }


def ssh_run(ssh_host, cmd, timeout=120):
    res = subprocess.run(["ssh", "-o", "BatchMode=yes", ssh_host, cmd], capture_output=True, text=True, timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(f"SSH failed ({res.returncode}): {res.stderr.strip()}")
    return res.stdout.strip()


def snapshot_gpu(ssh_host):
    cmd = (
        "nvidia-smi --query-gpu=temperature.gpu,power.draw,memory.used,utilization.gpu,utilization.memory "
        "--format=csv,noheader,nounits && echo '---' && "
        "curl -s http://127.0.0.1:9835/metrics | grep -E '^nvidia_smi_clocks_event_reasons_sw_power_cap' || true; "
        "echo '---' && awk '{print $1}' /proc/loadavg"
    )
    parts = [p.strip() for p in ssh_run(ssh_host, cmd, timeout=20).split("---")]
    g = [float(x.strip()) for x in parts[0].split(",")]
    sw_cap = 0.0
    for ln in parts[1].splitlines():
        if ln.strip():
            sw_cap = float(ln.split()[-1])
    return {
        "temp_c": g[0],
        "power_w": g[1],
        "vram_mib": g[2],
        "gpu_util": g[3],
        "mem_util": g[4],
        "sw_power_cap": sw_cap,
        "load1": float(parts[2].splitlines()[0]),
    }


def configure_server(args, exec_args, label):
    env_line = f'Environment="LD_LIBRARY_PATH={args.cuda_lib_dir}"\n' if args.cuda_lib_dir else ""
    unit = f"""[Unit]
Description=llama-server ({label})
After=network-online.target

[Service]
Type=simple
User={args.service_user}
{env_line}ExecStart={args.llama_bin} {exec_args}
Restart=on-failure
RestartSec=5
TimeoutStopSec=10
LimitMEMLOCK=infinity
StandardOutput=journal
StandardError=journal
SyslogIdentifier=llama-server

[Install]
WantedBy=multi-user.target
"""
    ssh_run(
        args.ssh_host,
        "cat << 'EOF' | sudo tee /etc/systemd/system/llama-server.service > /dev/null\n"
        + unit
        + "EOF\nsudo systemctl daemon-reload && sudo systemctl restart llama-server",
        timeout=60,
    )
    t0 = time.time()
    while time.time() - t0 < 180:
        try:
            with urllib.request.urlopen(args.url.rstrip("/") + "/health", timeout=5) as resp:
                if resp.status == 200 and json.loads(resp.read().decode()).get("status") == "ok":
                    snap = snapshot_gpu(args.ssh_host)
                    if snap["vram_mib"] < 1500:
                        raise RuntimeError(f"Silent CPU fallback detected! VRAM={snap['vram_mib']} MiB")
                    print(f"[{utc_now()}] READY [{label}] in {time.time()-t0:.1f}s (VRAM={snap['vram_mib']:.0f} MiB)", flush=True)
                    return
        except RuntimeError:
            raise
        except Exception:
            pass
        time.sleep(2)
    raise RuntimeError(f"llama-server did not become healthy for [{label}]")


def main():
    ap = argparse.ArgumentParser(description="Reproducible LLM Observability & Tuning Benchmark Harness")
    ap.add_argument("--url", default="http://127.0.0.1:8080", help="OpenAI-compatible server base URL")
    ap.add_argument("--model", default="local-llm", help="Model alias")
    ap.add_argument("--client-only", action="store_true", help="Run soak + context + burst without SSH server restarts")
    ap.add_argument("--ssh-host", default="", help="SSH host alias for full 7-phase systemd automation")
    ap.add_argument("--service-user", default="ubuntu", help="Linux user running llama-server.service")
    ap.add_argument("--llama-bin", default="/opt/llama.cpp/llama-server")
    ap.add_argument("--cuda-lib-dir", default="", help="Colon-separated LD_LIBRARY_PATH dirs (include cudart!)")
    ap.add_argument("--model-moe", default="", help="Path to large MoE GGUF model on GPU host")
    ap.add_argument("--model-dense", default="", help="Path to dense 7B/8B GGUF model on GPU host")
    ap.add_argument("--out-dir", default="./benchmark-results")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    csv_rows = []

    def record(phase, idx, r, target_ctx=0):
        row = {"phase": phase, "run_index": idx, "target_ctx": target_ctx, **r}
        csv_rows.append(row)
        print(f"  [{phase} #{idx}] prompt={r['prompt_tokens']} gen={r['generated_tokens']} decode={r['decode_tps']} tok/s prefill={r['prefill_tps']} tok/s TTFT={r['ttft_s']}s", flush=True)

    if args.client_only or not args.ssh_host:
        print(f"[{utc_now()}] Running CLIENT-ONLY suite against {args.url}")
        for i in range(6):
            record("soak", i + 1, call_completion(args.url, args.model, PROMPTS[i % len(PROMPTS)], 600))
        for idx, ctx in enumerate([2000, 8000, 16000], 1):
            record("context_sweep", idx, call_completion(args.url, args.model, make_long_prompt(ctx, f"c_{ctx}"), 220), ctx)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(call_completion, args.url, args.model, PROMPTS[i], 350) for i in range(4)]
            for idx, f in enumerate(futs, 1):
                record("concurrency_4", idx, f.result())
    else:
        base_moe = f"-m {args.model_moe} --alias {args.model} --host 0.0.0.0 --port 8080 -c 65536 --parallel 1 -ctk q8_0 -ctv q8_0 -fa on --jinja -ngl 99 --moe-cache-fit --metrics"
        phases = [
            ("phase1_thermal_soak", base_moe, lambda: [record("phase1_thermal_soak", i + 1, call_completion(args.url, args.model, PROMPTS[i % len(PROMPTS)], 850)) for i in range(12)]),
            ("phase2a_ctx_q8_fa_on", None, lambda: [record("phase2a_ctx_q8_fa_on", i + 1, call_completion(args.url, args.model, make_long_prompt(c, f"q8_{c}"), 220), c) for i, c in enumerate([2000, 8000, 16000, 32000, 56000])]),
            ("phase3_cpu_moe", f"-m {args.model_moe} --alias {args.model} --host 0.0.0.0 --port 8080 -c 65536 --parallel 1 -ctk q8_0 -ctv q8_0 -fa on --jinja -ngl 99 --cpu-moe --metrics", lambda: [record("phase3_cpu_moe", i + 1, call_completion(args.url, args.model, PROMPTS[i], 260)) for i in range(4)]),
            ("phase4_parallel_4", f"-m {args.model_moe} --alias {args.model} --host 0.0.0.0 --port 8080 -c 65536 --parallel 4 -ctk q8_0 -ctv q8_0 -fa on --jinja -ngl 99 --moe-cache-fit --metrics", lambda: [
                record("phase4_c1", 1, call_completion(args.url, args.model, PROMPTS[0], 400)),
                *[record("phase4_c4", idx + 1, r) for idx, r in enumerate(concurrent.futures.ThreadPoolExecutor(4).map(lambda p: call_completion(args.url, args.model, p, 450), PROMPTS[:4]))],
                *[record("phase4_c6_burst", idx + 1, r) for idx, r in enumerate(concurrent.futures.ThreadPoolExecutor(6).map(lambda p: call_completion(args.url, args.model, p, 400), PROMPTS[:6]))],
            ]),
            ("phase5a_ctx_16k", base_moe.replace("-c 65536", "-c 16384"), lambda: [record("phase5a_ctx_16k", i + 1, call_completion(args.url, args.model, PROMPTS[i], 600)) for i in range(4)]),
            ("phase5b_ctx_128k", base_moe.replace("-c 65536", "-c 131072"), lambda: [record("phase5b_ctx_128k", i + 1, call_completion(args.url, args.model, PROMPTS[i], 600)) for i in range(4)]),
            ("phase6_dense_7b", f"-m {args.model_dense} --alias dense-7b --host 0.0.0.0 --port 8080 -c 32768 --parallel 1 -ctk q8_0 -ctv q8_0 -fa on --jinja -ngl 99 --metrics", lambda: [record("phase6_dense_7b", i + 1, call_completion(args.url, "dense-7b", PROMPTS[i], 700)) for i in range(5)]),
        ]
        for label, cfg, fn in phases:
            if cfg:
                configure_server(args, cfg, label)
            fn()
        configure_server(args, base_moe, "restore-optimal-moe")

    csv_path = os.path.join(args.out_dir, "runs.csv")
    if csv_rows:
        with open(csv_path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()))
            w.writeheader()
            w.writerows(csv_rows)
        print(f"\nSaved {len(csv_rows)} runs to {csv_path}")


if __name__ == "__main__":
    main()
