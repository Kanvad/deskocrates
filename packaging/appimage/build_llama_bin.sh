#!/usr/bin/env bash
# Build a slim, static-ggml llama-completion binary.
# Defaults to GGML_NATIVE=OFF for portable distribution across x86_64 CPUs.
# Pass --native to optimize for the local host CPU (-march=native).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT_BIN="$REPO_ROOT/bin/llama-completion"
WORK_DIR="${LLAMA_BUILD_CACHE:-$REPO_ROOT/build/llama-cpp-src}"
LLAMA_CPP_REF="${LLAMA_CPP_REF:-v1.3.0}"
NATIVE_FLAG="${GGML_NATIVE:-OFF}"
REBUILD=0

for arg in "$@"; do
    case "$arg" in
        --rebuild)
            REBUILD=1
            ;;
        --native)
            NATIVE_FLAG="ON"
            ;;
        -h|--help)
            echo "Usage: $0 [--rebuild] [--native]"
            echo "Env overrides: LLAMA_CPP_REF=<tag|commit>, GGML_NATIVE=ON|OFF, LLAMA_BUILD_CACHE=<dir>"
            exit 0
            ;;
        *)
            echo "[build_llama_bin] Tham số không hợp lệ: $arg" >&2
            exit 2
            ;;
    esac
done

if [[ -x "$OUT_BIN" && "$REBUILD" -eq 0 ]]; then
    echo "[build_llama_bin] Đã có sẵn binary: $OUT_BIN (dùng --rebuild để biên dịch lại)"
    exit 0
fi

mkdir -p "$(dirname "$WORK_DIR")" "$REPO_ROOT/bin"

if [[ ! -d "$WORK_DIR/.git" ]]; then
    echo "[build_llama_bin] Khởi tạo repo llama.cpp..."
    mkdir -p "$WORK_DIR"
    git -C "$WORK_DIR" init
    git -C "$WORK_DIR" remote add origin https://github.com/ggml-org/llama.cpp.git
fi

echo "[build_llama_bin] Đang đồng bộ mã nguồn llama.cpp tại ref ${LLAMA_CPP_REF}..."
git -C "$WORK_DIR" fetch --depth 1 origin "$LLAMA_CPP_REF"
git -C "$WORK_DIR" checkout --detach FETCH_HEAD

echo "[build_llama_bin] Đang biên dịch llama-completion (ref=$LLAMA_CPP_REF, GGML_NATIVE=$NATIVE_FLAG)..."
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
