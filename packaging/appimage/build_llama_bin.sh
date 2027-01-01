#!/usr/bin/env bash
# Build a slim, static-ggml llama-completion binary optimized for the host CPU (-march=native).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT_BIN="$REPO_ROOT/bin/llama-completion"
WORK_DIR="${LLAMA_BUILD_CACHE:-$REPO_ROOT/build/llama-cpp-src}"
NATIVE_FLAG="${GGML_NATIVE:-ON}"

if [[ -x "$OUT_BIN" && "${1:-}" != "--rebuild" ]]; then
    echo "[build_llama_bin] Đã có sẵn binary: $OUT_BIN (dùng --rebuild để biên dịch lại)"
    exit 0
fi

mkdir -p "$(dirname "$WORK_DIR")" "$REPO_ROOT/bin"

if [[ ! -d "$WORK_DIR/.git" ]]; then
    echo "[build_llama_bin] Đang tải mã nguồn llama.cpp (shallow clone)..."
    git clone --depth 1 https://github.com/ggml-org/llama.cpp.git "$WORK_DIR"
fi

echo "[build_llama_bin] Đang biên dịch llama-completion (GGML_NATIVE=$NATIVE_FLAG)..."
cmake -S "$WORK_DIR" -B "$WORK_DIR/build" \
    -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_SHARED_LIBS=OFF \
    -DGGML_NATIVE="$NATIVE_FLAG" \
    -DGGML_OPENMP=OFF \
    -DLLAMA_CURL=OFF \
    -DLLAMA_OPENSSL=OFF \
    -DLLAMA_BUILD_TESTS=OFF \
    -DLLAMA_BUILD_EXAMPLES=OFF

cmake --build "$WORK_DIR/build" --target llama-completion -j"$(nproc)"
strip -s "$WORK_DIR/build/bin/llama-completion"
cp -f "$WORK_DIR/build/bin/llama-completion" "$OUT_BIN"
chmod +x "$OUT_BIN"

echo "[build_llama_bin] Hoàn tất: $OUT_BIN ($(du -h "$OUT_BIN" | cut -f1))"
