#!/usr/bin/env python3
"""
Parameterized 7-Phase LLM Observability & Tuning Benchmark Harness (50 runs total).
Supports two modes:
  1. --client-only : Runs repeatable soak, context-scaling, and concurrency-burst tests
     against any running OpenAI-compatible server (no SSH / no systemd changes).
  2. Full 7-phase mode (--ssh-host + model paths): Reproduces all 7 phases from the
     RTX 3060 study (1: Thermal Soak, 2A: q8_0+fa, 2B: f16-fa w/ OOM handling,
     3: --cpu-moe, 4: --parallel 4 c=1/4/6, 5A: -c 16K, 5B: -c 128K, 6: Dense 7B,
     7: Restored MoE + live 3,200-token game generation) while continuously polling
     GPU & host telemetry every 3 seconds into summary.json.

Safety guarantees in full SSH mode:
  - Backs up existing /etc/systemd/system/<service> and records whether it was active.
  - If the unit did not previously exist (e.g. --service-name llama-benchmark.service),
    stops and deletes the temporary unit cleanly in finally.
  - If restoration/cleanup fails in finally, exits with a non-zero exit code (1).
  - Flushes every completed run immediately to runs.csv and writes summary.json.

Zero external dependencies (Python 3 standard library only).
"""
import argparse
import concurrent.futures
import csv
import json
import os
import statistics
import subprocess
import sys
import threading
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

GAME_PROMPT = (
    "Create a complete, single-file HTML5 Canvas 2D arcade game called 'Elastic Stack Defender' where the player "
    "controls an Elasticsearch Cluster Shield intercepting incoming bursts of telemetry packets, thermal spikes, "
    "and OOM meteors while collecting KV-Cache power-ups. Include procedural Web Audio API sound effects, deltaTime "
    "game loop, progressive waves, HUD with localStorage high score, start screen and game over screen. "
    "Output ONLY complete valid HTML with zero placeholders."
)

CSV_FIELDS = [
    "phase",
    "run_index",
    "target_ctx",
    "prompt_tokens",
    "generated_tokens",
    "ttft_s",
    "total_s",
    "decode_tps",
    "prefill_tps",
    "note",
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


def sample_while_running(ssh_host, interval_s, fn):
    """Polls GPU/host telemetry continuously on a background thread while fn() runs.
    Uses threading.Event so polling stops immediately and is never billed to wall_s.
    """
    samples = []
    stop_event = threading.Event()

    def poller():
        while not stop_event.is_set():
            try:
                samples.append(snapshot_gpu(ssh_host))
            except Exception:
                pass
            if stop_event.wait(interval_s):
                break

    if not ssh_host:
        t0 = time.perf_counter()
        res = fn()
        return res, [], round(time.perf_counter() - t0, 3)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        fut = ex.submit(poller)
        t0 = time.perf_counter()
        try:
            res = fn()
            elapsed = round(time.perf_counter() - t0, 3)
        finally:
            stop_event.set()
            fut.result(timeout=20)
    return res, samples, elapsed


def summarize_phase(runs, gpu_samples, wall_s):
    ok = [r for r in runs if r.get("decode_tps", 0) > 0]
    decs = [r["decode_tps"] for r in ok]
    prefs = [r["prefill_tps"] for r in ok]
    tot_gen = sum(r.get("generated_tokens", 0) for r in ok)
    return {
        "n": len(ok),
        "wall_s": wall_s,
        "total_generated_tokens": tot_gen,
        "aggregate_wall_tps": round(tot_gen / max(wall_s, 0.01), 2) if tot_gen else 0.0,
        "decode_tps_median": round(statistics.median(decs), 2) if decs else 0.0,
        "prefill_tps_median": round(statistics.median(prefs), 2) if prefs else 0.0,
        "gpu_samples": len(gpu_samples),
        "gpu_util_avg_pct": round(statistics.mean(s["gpu_util"] for s in gpu_samples), 1) if gpu_samples else 0.0,
        "mem_util_avg_pct": round(statistics.mean(s["mem_util"] for s in gpu_samples), 1) if gpu_samples else 0.0,
        "vram_max_mib": max((s["vram_mib"] for s in gpu_samples), default=0.0),
        "gpu_power_max_w": max((s["power_w"] for s in gpu_samples), default=0.0),
        "gpu_temp_max_c": max((s["temp_c"] for s in gpu_samples), default=0.0),
        "sw_power_cap_samples": sum(1 for s in gpu_samples if s.get("sw_power_cap", 0) > 0),
        "host_load1_max": max((s["load1"] for s in gpu_samples), default=0.0),
    }


def backup_systemd_state(ssh_host, service_name):
    bak_path = f"/tmp/{service_name}.bak.{int(time.time())}"
    cmd = (
        f"ACTIVE=$(systemctl is-active --quiet {service_name} && echo 1 || echo 0); "
        f"if [ -f /etc/systemd/system/{service_name} ]; then "
        f"sudo cp /etc/systemd/system/{service_name} {bak_path} && echo \"EXISTS|$ACTIVE|{bak_path}\"; "
        f"else echo \"NEW|$ACTIVE|NONE\"; fi"
    )
    kind, active, path = ssh_run(ssh_host, cmd, timeout=30).splitlines()[-1].split("|")
    return {"existed": kind == "EXISTS", "was_active": active == "1", "bak_path": None if path == "NONE" else path}


def restore_systemd_state(ssh_host, service_name, state):
    if not state:
        return
    if state["existed"] and state["bak_path"]:
        print(f"[{utc_now()}] Restoring original /etc/systemd/system/{service_name} (was_active={state['was_active']}) ...", flush=True)
        action = f"sudo systemctl restart {service_name}" if state["was_active"] else f"sudo systemctl stop {service_name}"
        ssh_run(
            ssh_host,
            f"sudo cp {state['bak_path']} /etc/systemd/system/{service_name} && sudo systemctl daemon-reload && {action}",
            timeout=90,
        )
    elif state["was_active"]:
        print(f"[{utc_now()}] Removing temporary override and restarting preexisting unit {service_name} ...", flush=True)
        ssh_run(
            ssh_host,
            f"sudo rm -f /etc/systemd/system/{service_name} && sudo systemctl daemon-reload && sudo systemctl restart {service_name}",
            timeout=90,
        )
    else:
        print(f"[{utc_now()}] Removing temporary benchmark unit /etc/systemd/system/{service_name} ...", flush=True)
        ssh_run(
            ssh_host,
            f"sudo systemctl stop {service_name} && sudo rm -f /etc/systemd/system/{service_name} && sudo systemctl daemon-reload",
            timeout=60,
        )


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
        f"cat << 'EOF' | sudo tee /etc/systemd/system/{args.service_name} > /dev/null\n"
        + unit
        + f"EOF\nsudo systemctl daemon-reload && sudo systemctl restart {args.service_name}",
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
    ap = argparse.ArgumentParser(description="Reproducible 7-Phase LLM Observability & Tuning Benchmark Harness")
    ap.add_argument("--url", default="http://127.0.0.1:8080", help="OpenAI-compatible server base URL")
    ap.add_argument("--port", type=int, default=8080, help="Port bound by llama-server in full SSH mode")
    ap.add_argument("--model", default="local-llm", help="Model alias")
    ap.add_argument("--client-only", action="store_true", help="Run soak + context + burst without SSH server restarts")
    ap.add_argument("--ssh-host", default="", help="SSH host alias for full 7-phase systemd automation")
    ap.add_argument("--service-name", default="llama-server.service", help="systemd unit to manage (backed up & restored, or removed if new)")
    ap.add_argument("--service-user", default="ubuntu", help="Linux user running llama-server")
    ap.add_argument("--poll-interval", type=float, default=3.0, help="GPU/host telemetry polling interval in seconds")
    ap.add_argument("--llama-bin", default="/opt/llama.cpp/llama-server")
    ap.add_argument("--cuda-lib-dir", default="", help="Colon-separated LD_LIBRARY_PATH dirs (include cudart!)")
    ap.add_argument("--model-moe", default="", help="Path to large MoE GGUF model on GPU host")
    ap.add_argument("--model-dense", default="", help="Path to dense 7B/8B GGUF model on GPU host")
    ap.add_argument("--out-dir", default="./benchmark-results")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    csv_path = os.path.join(args.out_dir, "runs.csv")
    summary_path = os.path.join(args.out_dir, "summary.json")
    csv_file = open(csv_path, "w", newline="")
    writer = csv.DictWriter(csv_file, fieldnames=CSV_FIELDS)
    writer.writeheader()
    csv_file.flush()
    run_count = [0]
    summary_doc = {"started_utc": utc_now(), "url": args.url, "port": args.port, "phases": {}}

    def record(phase, idx, r, target_ctx=0, note=""):
        if not note and r.get("generated_tokens", 0) == 0:
            note = "empty SSE stream (0 tokens received)"
        elif not note and phase == "phase7_live_game_gen":
            note = "Restored optimal MoE 64K"
        row = {"phase": phase, "run_index": idx, "target_ctx": target_ctx, **r, "note": note}
        writer.writerow(row)
        csv_file.flush()
        run_count[0] += 1
        print(
            f"  [{phase} #{idx}] prompt={r['prompt_tokens']} gen={r['generated_tokens']} "
            f"decode={r['decode_tps']} tok/s prefill={r['prefill_tps']} tok/s TTFT={r['ttft_s']}s {note}".rstrip(),
            flush=True,
        )
        return r

    def run_phase(phase_key, fn):
        runs, gpu_samples, wall_s = sample_while_running(args.ssh_host if not args.client_only else "", args.poll_interval, fn)
        summary_doc["phases"][phase_key] = summarize_phase(runs, gpu_samples, wall_s)
        with open(summary_path, "w") as sf:
            json.dump(summary_doc, sf, indent=2)
        return runs

    systemd_state = None
    restore_failed = False
    try:
        try:
            if args.client_only or not args.ssh_host:
                print(f"[{utc_now()}] Running CLIENT-ONLY suite against {args.url}")
                run_phase("soak", lambda: [record("soak", i + 1, call_completion(args.url, args.model, PROMPTS[i % len(PROMPTS)], 600)) for i in range(6)])
                run_phase("context_sweep", lambda: [record("context_sweep", idx, call_completion(args.url, args.model, make_long_prompt(ctx, f"c_{ctx}"), 220), ctx) for idx, ctx in enumerate([2000, 8000, 16000], 1)])

                def run_c4_client():
                    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                        return [record("concurrency_4", idx, r) for idx, r in enumerate(ex.map(lambda p: call_completion(args.url, args.model, p, 350), PROMPTS[:4]), 1)]

                run_phase("concurrency_4", run_c4_client)
            else:
                systemd_state = backup_systemd_state(args.ssh_host, args.service_name)
                print(f"[{utc_now()}] Captured systemd state for {args.service_name}: {systemd_state}", flush=True)

                base_moe = (
                    f"-m {args.model_moe} --alias {args.model} --host 0.0.0.0 --port {args.port} "
                    "-c 65536 --parallel 1 -ctk q8_0 -ctv q8_0 -fa on --jinja -ngl 99 --moe-cache-fit --metrics"
                )

                # Phase 1: Thermal Soak (12 runs)
                configure_server(args, base_moe, "phase1-thermal-soak")
                run_phase("phase1_thermal_soak_moe_optimized", lambda: [
                    record("phase1_thermal_soak_moe_optimized", i + 1, call_completion(args.url, args.model, PROMPTS[i % len(PROMPTS)], 850))
                    for i in range(12)
                ])

                # Phase 2A: Context Scaling q8_0 + -fa on (5 runs)
                run_phase("phase2a_context_scaling_q8_fa_on", lambda: [
                    record("phase2a_context_scaling_q8_fa_on", idx, call_completion(args.url, args.model, make_long_prompt(ctx, f"q8_{ctx}"), 220), ctx)
                    for idx, ctx in enumerate([2000, 8000, 16000, 32000, 56000], 1)
                ])

                # Phase 2B: Default f16 + -fa off (up to 4 runs, records timeout/OOM cleanly)
                f16_moe = base_moe.replace("-ctk q8_0 -ctv q8_0 -fa on", "-ctk f16 -ctv f16 -fa off")
                configure_server(args, f16_moe, "phase2b-f16-fa-off")

                def run_p2b():
                    out = []
                    for idx, ctx in enumerate([2000, 8000, 16000, 32000], 1):
                        try:
                            out.append(record("phase2b_context_scaling_f16_fa_off", idx, call_completion(args.url, args.model, make_long_prompt(ctx, f"f16_{ctx}"), 220), ctx))
                        except TimeoutError as e:
                            out.append(record(
                                "phase2b_context_scaling_f16_fa_off",
                                idx,
                                {"prompt_tokens": 0, "generated_tokens": 0, "ttft_s": 0, "total_s": 0, "decode_tps": 0, "prefill_tps": 0},
                                ctx,
                                note=f"request timeout: {e}",
                            ))
                            break
                        except Exception as e:
                            out.append(record(
                                "phase2b_context_scaling_f16_fa_off",
                                idx,
                                {"prompt_tokens": 0, "generated_tokens": 0, "ttft_s": 0, "total_s": 0, "decode_tps": 0, "prefill_tps": 0},
                                ctx,
                                note=f"CUDA OOM / failure: {e}",
                            ))
                            break
                    return out

                run_phase("phase2b_context_scaling_f16_fa_off", run_p2b)

                # Phase 3: Naive --cpu-moe Offload (4 runs)
                configure_server(args, base_moe.replace("--moe-cache-fit", "--cpu-moe"), "phase3-cpu-moe")
                run_phase("phase3_cpu_moe_bottleneck", lambda: [
                    record("phase3_cpu_moe_bottleneck", i + 1, call_completion(args.url, args.model, PROMPTS[i], 260))
                    for i in range(4)
                ])

                # Phase 4: Concurrency --parallel 4 (c=1, c=4, c=6 -> 11 runs, separate wall-clock groups)
                configure_server(args, base_moe.replace("--parallel 1", "--parallel 4"), "phase4-parallel-4")
                run_phase("phase4_c1", lambda: [record("phase4_c1", 1, call_completion(args.url, args.model, PROMPTS[0], 400))])

                def run_p4_c4():
                    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                        return [record("phase4_c4", idx, r) for idx, r in enumerate(ex.map(lambda p: call_completion(args.url, args.model, p, 450), PROMPTS[:4]), 1)]

                def run_p4_c6():
                    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                        return [record("phase4_c6_burst", idx, r) for idx, r in enumerate(ex.map(lambda p: call_completion(args.url, args.model, p, 400), PROMPTS[:6]), 1)]

                run_phase("phase4_c4", run_p4_c4)
                run_phase("phase4_c6_burst", run_p4_c6)

                # Phase 5A: Context Alloc -c 16K (4 runs)
                configure_server(args, base_moe.replace("-c 65536", "-c 16384"), "phase5a-ctx-16k")
                run_phase("phase5a_ctx_alloc_16k", lambda: [
                    record("phase5a_ctx_alloc_16k", i + 1, call_completion(args.url, args.model, PROMPTS[i], 600))
                    for i in range(4)
                ])

                # Phase 5B: Context Alloc -c 128K (4 runs)
                configure_server(args, base_moe.replace("-c 65536", "-c 131072"), "phase5b-ctx-128k")
                run_phase("phase5b_ctx_alloc_128k", lambda: [
                    record("phase5b_ctx_alloc_128k", i + 1, call_completion(args.url, args.model, PROMPTS[i], 600))
                    for i in range(4)
                ])

                # Phase 6: Dense 7B 100% VRAM (5 runs)
                dense_args = (
                    f"-m {args.model_dense} --alias dense-7b --host 0.0.0.0 --port {args.port} "
                    "-c 32768 --parallel 1 -ctk q8_0 -ctv q8_0 -fa on --jinja -ngl 99 --metrics"
                )
                configure_server(args, dense_args, "phase6-dense-7b")
                run_phase("phase6_dense_7b_vram", lambda: [
                    record("phase6_dense_7b_vram", i + 1, call_completion(args.url, "dense-7b", PROMPTS[i], 700))
                    for i in range(5)
                ])

                # Phase 7: Restore Optimal MoE + Live 3,200-token Game Generation (1 run -> 50 runs total)
                configure_server(args, base_moe, "phase7-live-game-gen")
                run_phase("phase7_live_game_gen", lambda: [
                    record("phase7_live_game_gen", 1, call_completion(args.url, args.model, GAME_PROMPT, 3200))
                ])
        finally:
            try:
                csv_file.close()
            finally:
                summary_doc["finished_utc"] = utc_now()
                with open(summary_path, "w") as sf:
                    json.dump(summary_doc, sf, indent=2)
    finally:
        if systemd_state is not None and args.ssh_host:
            try:
                restore_systemd_state(args.ssh_host, args.service_name, systemd_state)
            except Exception as e:
                restore_failed = True
                print(f"ERROR: failed to restore/clean up {args.service_name}: {e}", file=sys.stderr, flush=True)
        print(f"\nSaved {run_count[0]} runs to {csv_path} and phase GPU summary to {summary_path}")

    if restore_failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
