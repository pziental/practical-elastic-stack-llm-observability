#!/usr/bin/env bash
# Launch llama-server with Prometheus metrics enabled (/metrics) and multi-slot batching.
#
# Usage:
#   MODEL_PATH=/path/to/model.gguf ./start-llama-server.sh
#
# Optional overrides:
#   LLAMA_SERVER_BIN=llama-server   # Path to llama-server binary
#   HOST=0.0.0.0                    # Bind address
#   PORT=8080                       # HTTP API + /metrics port
#   CTX_SIZE=8192                   # Total KV cache context shared across slots
#   PARALLEL=4                      # Number of concurrent inference slots
#   GPU_LAYERS=99                   # 99 = full GPU offload; try e.g. 15 for partial CPU offload demo

set -euo pipefail

LLAMA_SERVER_BIN="${LLAMA_SERVER_BIN:-llama-server}"
MODEL_PATH="${MODEL_PATH:-./models/model.gguf}"
HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8080}"
CTX_SIZE="${CTX_SIZE:-8192}"
PARALLEL="${PARALLEL:-4}"
GPU_LAYERS="${GPU_LAYERS:-99}"

if [[ ! -f "${MODEL_PATH}" ]]; then
  echo "ERROR: Model file not found at: ${MODEL_PATH}"
  echo "Download a GGUF model (e.g. Qwen2.5-7B-Instruct Q4_K_M or Llama-3.1-8B-Instruct Q4_K_M)"
  echo "and run: MODEL_PATH=/path/to/model.gguf $0"
  exit 1
fi

echo "Starting llama-server..."
echo "  Model:      ${MODEL_PATH}"
echo "  Endpoint:   http://${HOST}:${PORT}"
echo "  Metrics:    http://${HOST}:${PORT}/metrics"
echo "  Context:    ${CTX_SIZE} tokens | Slots: ${PARALLEL} | GPU layers: ${GPU_LAYERS}"

exec "${LLAMA_SERVER_BIN}" \
  -m "${MODEL_PATH}" \
  --host "${HOST}" \
  --port "${PORT}" \
  -c "${CTX_SIZE}" \
  --parallel "${PARALLEL}" \
  -ngl "${GPU_LAYERS}" \
  --metrics \
  --slot-save-path ""
