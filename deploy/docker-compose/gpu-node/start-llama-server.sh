#!/usr/bin/env bash
# Launch llama-server with Prometheus metrics (/metrics), Flash Attention,
# quantized KV cache (q8_0), and optional MoE GPU cache fitting (--moe-cache-fit).
#
# Verified baseline on NVIDIA GeForce RTX 3060 12 GB + 42 GiB RAM:
#   - Qwen4-35B-A3B-Uncensored Q4_K_M @ 64K ctx -> 71.1 tok/s decode at 143 W (short prompts), up to 2,014 tok/s prefill (8K prompt)
#
# Usage (MoE model > VRAM, e.g. Qwen4-35B-A3B on 12 GB RTX 3060):
#   MOE_CACHE_FIT=1 MODEL_PATH=/opt/llm-models/Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf ./start-llama-server.sh
#
# Usage (Dense model fitting 100% in VRAM, e.g. Qwen2.5-7B):
#   MODEL_PATH=/opt/llm-models/Qwen2.5-7B-Instruct-Q4_K_M.gguf ./start-llama-server.sh
#
# Optional overrides:
#   LLAMA_SERVER_BIN=llama-server   # Path to llama-server binary
#   CUDA_LIB_DIR=""                 # Optional extra LD_LIBRARY_PATH dir (e.g. bundled cudart — required to avoid silent CPU fallback!)
#   MODEL_ALIAS=local-llm           # Model alias exposed on /v1/chat/completions & /v1/messages
#   HOST=0.0.0.0                    # Bind address
#   PORT=8080                       # HTTP API + /metrics port
#   CTX_SIZE=65536                  # Total KV cache context (e.g. 16384, 65536, 131072)
#   PARALLEL=1                      # 1 for single-user agentic coding (64K/slot); 4 for concurrent team bursts
#   GPU_LAYERS=99                   # 99 = full GPU offload
#   KV_TYPE=q8_0                    # q8_0 cuts KV VRAM in half vs f16 and prevents 32K OOM on 12 GB GPUs
#   FLASH_ATTN=on                   # Keep 'on' for 2.3x faster prefill and stable long-context decode
#   MOE_CACHE_FIT=1                 # Set to 1 for large MoE models exceeding VRAM; 0 for dense models fitting in VRAM

set -euo pipefail

LLAMA_SERVER_BIN="${LLAMA_SERVER_BIN:-llama-server}"
CUDA_LIB_DIR="${CUDA_LIB_DIR:-}"
MODEL_PATH="${MODEL_PATH:-./models/model.gguf}"
MODEL_ALIAS="${MODEL_ALIAS:-local-llm}"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8080}"
CTX_SIZE="${CTX_SIZE:-65536}"
PARALLEL="${PARALLEL:-1}"
GPU_LAYERS="${GPU_LAYERS:-99}"
KV_TYPE="${KV_TYPE:-q8_0}"
FLASH_ATTN="${FLASH_ATTN:-on}"
MOE_CACHE_FIT="${MOE_CACHE_FIT:-0}"

if [[ ! -f "${MODEL_PATH}" ]]; then
  echo "ERROR: Model file not found at: ${MODEL_PATH}"
  echo "Download a GGUF model (e.g. Qwen4-35B-A3B Q4_K_M or Qwen2.5-7B-Instruct Q4_K_M)"
  echo "and run: MODEL_PATH=/path/to/model.gguf $0"
  exit 1
fi

if [[ -n "${CUDA_LIB_DIR}" ]]; then
  export LD_LIBRARY_PATH="${CUDA_LIB_DIR}:${LD_LIBRARY_PATH:-}"
fi

EXTRA_ARGS=()
if [[ "${MOE_CACHE_FIT}" == "1" ]]; then
  EXTRA_ARGS+=(--moe-cache-fit)
fi

echo "Starting llama-server..."
echo "  Model:      ${MODEL_PATH} (alias: ${MODEL_ALIAS})"
echo "  Endpoint:   http://${HOST}:${PORT}"
echo "  Metrics:    http://${HOST}:${PORT}/metrics"
echo "  Context:    ${CTX_SIZE} tokens | Slots: ${PARALLEL} | KV: ${KV_TYPE} | FlashAttn: ${FLASH_ATTN} | MoE-Fit: ${MOE_CACHE_FIT}"

exec "${LLAMA_SERVER_BIN}" \
  -m "${MODEL_PATH}" \
  --alias "${MODEL_ALIAS}" \
  --host "${HOST}" \
  --port "${PORT}" \
  -c "${CTX_SIZE}" \
  --parallel "${PARALLEL}" \
  -ctk "${KV_TYPE}" \
  -ctv "${KV_TYPE}" \
  -fa "${FLASH_ATTN}" \
  --jinja \
  -ngl "${GPU_LAYERS}" \
  "${EXTRA_ARGS[@]}" \
  --metrics
