#!/usr/bin/env bash
# Pre-release AppImage Docker build & runtime verification runner.
# Builds Deskocrates-x86_64.AppImage in the same Ubuntu 22.04 Docker environment
# as .github/workflows/release.yml, runs clean-container + local-host runtime
# checks, and writes a complete timestamped log report.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BUILDER_IMAGE="deskocrates-appimage-builder"
RUNTIME_BASE_IMAGE="ubuntu:22.04"
APPIMAGE_REL="dist/Deskocrates-x86_64.AppImage"
SHA256_REL="dist/Deskocrates-x86_64.AppImage.sha256"

SKIP_BUILD=0
REUSE_LLAMA=0
NO_HOST_TEST=0
SKIP_GGUF=0
REBUILD_RUNTIME_IMAGE=0
LOG_FILE=""

usage() {
    cat <<'EOF'
Usage: packaging/appimage/test_release_appimage.sh [OPTIONS]

Tự động build AppImage bằng Docker (Ubuntu 22.04 giống GitHub Actions), chạy
kiểm thử runtime trong container Linux sạch và trên máy host, đồng thời lưu
toàn bộ nhật ký kiểm thử ra file log trước khi phát hành.

Options:
  --skip-build            Bỏ qua bước docker build & đóng gói AppImage (chỉ test file dist/ hiện có).
  --reuse-llama           Tái sử dụng bin/llama-completion hiện có thay vì biên dịch lại llama.cpp.
  --no-host-test          Bỏ qua bước test trực tiếp trên máy host (hữu ích khi chạy trong CI headless).
  --skip-gguf             Bỏ qua bước test suy luận thật với dist/deskocrates.gguf.
  --rebuild-runtime-image Ép build lại Docker image test runtime thay vì dùng image đã cache.
  --runtime-image <img >  Base image sạch để test runtime (mặc định: ubuntu:22.04).
  --log <path>            Đường dẫn file log đầu ra (mặc định: build/logs/appimage-release-test-<timestamp>.log).
  -h, --help              Hiển thị hướng dẫn này.
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --skip-build)
            SKIP_BUILD=1
            shift
            ;;
        --reuse-llama)
            REUSE_LLAMA=1
            shift
            ;;
        --no-host-test)
            NO_HOST_TEST=1
            shift
            ;;
        --skip-gguf)
            SKIP_GGUF=1
            shift
            ;;
        --rebuild-runtime-image)
            REBUILD_RUNTIME_IMAGE=1
            shift
            ;;
        --runtime-image)
            [[ $# -ge 2 ]] || { echo "Thiếu giá trị cho --runtime-image" >&2; exit 2; }
            RUNTIME_BASE_IMAGE="$2"
            shift 2
            ;;
        --log)
            [[ $# -ge 2 ]] || { echo "Thiếu giá trị cho --log" >&2; exit 2; }
            LOG_FILE="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Tham số không hợp lệ: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

TIMESTAMP="$(date '+%Y%m%d-%H%M%S')"
if [[ -z "$LOG_FILE" ]]; then
    LOG_FILE="$REPO_ROOT/build/logs/appimage-release-test-${TIMESTAMP}.log"
fi
mkdir -p "$(dirname "$LOG_FILE")"
: > "$LOG_FILE"

# Mirror all stdout/stderr both to terminal and to the log file.
exec > >(tee -a "$LOG_FILE") 2>&1

# Keep a convenient symlink to the latest log when using default build/logs dir.
if [[ "$(dirname "$LOG_FILE")" == "$REPO_ROOT/build/logs" ]]; then
    ln -sfn "$(basename "$LOG_FILE")" "$REPO_ROOT/build/logs/latest.log"
fi

PASS_COUNT=0
FAIL_COUNT=0
SKIP_COUNT=0
declare -a SUMMARY_LINES=()

ts() {
    date '+%Y-%m-%d %H:%M:%S'
}

section() {
    echo ""
    echo "========================================================================"
    echo "[$(ts)] $1"
    echo "========================================================================"
}

record_pass() {
    PASS_COUNT=$((PASS_COUNT + 1))
    SUMMARY_LINES+=("  [PASS] $1")
    echo "[PASS] $1"
}

record_fail() {
    FAIL_COUNT=$((FAIL_COUNT + 1))
    SUMMARY_LINES+=("  [FAIL] $1")
    echo "[FAIL] $1"
}

record_skip() {
    SKIP_COUNT=$((SKIP_COUNT + 1))
    SUMMARY_LINES+=("  [SKIP] $1")
    echo "[SKIP] $1"
}

sanitize_tag() {
    echo "$1" | tr ':/' '--' | tr -cd 'a-zA-Z0-9._-'
}

cd "$REPO_ROOT"

PKG_VERSION="$(sed -nE 's/^version\s*=\s*"([^"]+)"/\1/p' pyproject.toml | head -n 1)"
GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo 'unknown')"
GIT_COMMIT="$(git rev-parse --short HEAD 2>/dev/null || echo 'unknown')"
GIT_DIRTY="$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')"

section "DESKOCRATES PRE-RELEASE APPIMAGE TEST REPORT"
echo "Time          : $(date -Iseconds)"
echo "Repository    : $REPO_ROOT"
echo "Version       : ${PKG_VERSION:-unknown}"
echo "Git           : branch=${GIT_BRANCH} commit=${GIT_COMMIT} dirty_files=${GIT_DIRTY}"
echo "Host OS       : $(grep -E '^PRETTY_NAME=' /etc/os-release 2>/dev/null | cut -d= -f2- | tr -d '"' || uname -a)"
echo "Builder Image : $BUILDER_IMAGE"
echo "Runtime Base  : $RUNTIME_BASE_IMAGE"
echo "Options       : skip_build=${SKIP_BUILD} reuse_llama=${REUSE_LLAMA} no_host_test=${NO_HOST_TEST} skip_gguf=${SKIP_GGUF}"
echo "Log File      : $LOG_FILE"

if ! command -v docker >/dev/null 2>&1; then
    record_fail "Docker CLI không được cài đặt trên máy"
    exit 1
fi
if ! docker info --format '{{.ServerVersion}}' >/dev/null 2>&1; then
    record_fail "Docker daemon không chạy hoặc user hiện tại không có quyền truy cập /var/run/docker.sock"
    exit 1
fi
echo "Docker Server : $(docker info --format '{{.ServerVersion}}')"

# ------------------------------------------------------------------------------
# STEP 1: Docker build & package AppImage
# ------------------------------------------------------------------------------
section "STEP 1: Docker Build & Package AppImage"
if [[ "$SKIP_BUILD" -eq 1 ]]; then
    record_skip "Docker build & đóng gói AppImage (--skip-build)"
else
    if docker build -f packaging/appimage/Dockerfile.build -t "$BUILDER_IMAGE" .; then
        record_pass "Build Docker image $BUILDER_IMAGE"
    else
        record_fail "Build Docker image $BUILDER_IMAGE"
    fi

    if [[ "$FAIL_COUNT" -eq 0 ]]; then
        HOST_UID="$(id -u)"
        HOST_GID="$(id -g)"
        if [[ "$REUSE_LLAMA" -eq 1 && -x "$REPO_ROOT/bin/llama-completion" ]]; then
            BUILD_CMD="set -euo pipefail; python3 packaging/appimage/build_appimage.py --output $APPIMAGE_REL; chown -R ${HOST_UID}:${HOST_GID} /src/build /src/dist"
            echo "[INFO] Chế độ --reuse-llama: tái sử dụng bin/llama-completion hiện có."
        else
            BUILD_CMD="set -euo pipefail; bash packaging/appimage/build_llama_bin.sh --rebuild; python3 packaging/appimage/build_appimage.py --output $APPIMAGE_REL; chown -R ${HOST_UID}:${HOST_GID} /src/build /src/bin /src/dist"
        fi

        if docker run --rm -v "${REPO_ROOT}":/src -w /src "$BUILDER_IMAGE" bash -c "$BUILD_CMD"; then
            record_pass "Đóng gói $APPIMAGE_REL trong container Ubuntu 22.04"
        else
            record_fail "Đóng gói $APPIMAGE_REL trong container Ubuntu 22.04"
        fi
    fi
fi

if [[ ! -x "$REPO_ROOT/$APPIMAGE_REL" ]]; then
    record_fail "Không tìm thấy file thực thi $APPIMAGE_REL"
    exit 1
fi

ls -lh "$REPO_ROOT/$APPIMAGE_REL" "$REPO_ROOT/$SHA256_REL" 2>/dev/null || true
if [[ -f "$REPO_ROOT/$SHA256_REL" ]]; then
    if (cd "$REPO_ROOT/dist" && sha256sum -c "$(basename "$SHA256_REL")"); then
        record_pass "Xác minh checksum SHA-256"
    else
        record_fail "Xác minh checksum SHA-256"
    fi
else
    record_skip "Không có file $SHA256_REL để kiểm tra checksum"
fi

# ------------------------------------------------------------------------------
# STEP 2: Build cached minimal desktop runtime test image (NO Python / NO PyQt6)
# ------------------------------------------------------------------------------
RUNTIME_TEST_IMAGE="deskocrates-appimage-runtime-test:$(sanitize_tag "$RUNTIME_BASE_IMAGE")"
section "STEP 2: Chuẩn bị container sạch test runtime ($RUNTIME_TEST_IMAGE)"

if [[ "$REBUILD_RUNTIME_IMAGE" -eq 0 ]] && docker image inspect "$RUNTIME_TEST_IMAGE" >/dev/null 2>&1; then
    echo "[INFO] Tái sử dụng runtime test image đã có sẵn: $RUNTIME_TEST_IMAGE (dùng --rebuild-runtime-image để build lại)."
    record_pass "Tái sử dụng runtime test image $RUNTIME_TEST_IMAGE (không có Python/PyQt6)"
elif docker build -t "$RUNTIME_TEST_IMAGE" - <<EOF
FROM ${RUNTIME_BASE_IMAGE}
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    dbus-x11 \
    libegl1 \
    libfontconfig1 \
    libfreetype6 \
    libgl1 \
    libwayland-client0 \
    libwayland-cursor0 \
    libwayland-egl1 \
    libx11-xcb1 \
    xvfb \
    && rm -rf /var/lib/apt/lists/*
EOF
then
    record_pass "Chuẩn bị runtime test image $RUNTIME_TEST_IMAGE (không có Python/PyQt6)"
else
    record_fail "Chuẩn bị runtime test image $RUNTIME_TEST_IMAGE"
fi

# ------------------------------------------------------------------------------
# STEP 3: Clean-container runtime verification
# ------------------------------------------------------------------------------
section "STEP 3: Kiểm thử runtime trong container sạch ($RUNTIME_TEST_IMAGE)"

if [[ "$FAIL_COUNT" -eq 0 ]]; then
    CONTAINER_TEST_OUT="$(mktemp /tmp/deskocrates-container-test.XXXXXX)"
    docker run --rm -i \
        -e "SKIP_GGUF=${SKIP_GGUF}" \
        -v "${REPO_ROOT}/dist":/app:ro \
        "$RUNTIME_TEST_IMAGE" bash -s <<'CONTAINER_EOF' | tee "$CONTAINER_TEST_OUT"
set -u
export APPIMAGE_EXTRACT_AND_RUN=1
export HOME=/tmp/test-home
export XDG_RUNTIME_DIR=/tmp/test-run
mkdir -p "$HOME" "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"

c_pass() { echo "CHECK_PASS:$1"; }
c_fail() { echo "CHECK_FAIL:$1"; }
c_skip() { echo "CHECK_SKIP:$1"; }

echo "--- 3.1 Verify container has no host Python3 ---"
if command -v python3 >/dev/null 2>&1; then
    echo "Host python3 found at: $(command -v python3)"
    c_fail "Container sạch không nên có sẵn python3 trên host"
else
    echo "No host python3 (OK)"
    c_pass "Container test sạch không có Python host"
fi

echo "--- 3.2 Extract AppImage & ldd audit ---"
cd /tmp
if ! /app/Deskocrates-x86_64.AppImage --appimage-extract >/dev/null; then
    c_fail "Giải nén --appimage-extract"
    exit 1
fi
APPDIR=/tmp/squashfs-root

missing_files=0
while IFS= read -r f; do
    out="$(LD_LIBRARY_PATH="$APPDIR/usr/lib" ldd "$f" 2>/dev/null | grep 'not found' || true)"
    if [[ -n "$out" ]]; then
        echo "MISSING in ${f#$APPDIR/}:"
        echo "$out"
        missing_files=$((missing_files + 1))
    fi
done < <(find "$APPDIR" -type f \( -name '*.so*' -o -name 'python3' -o -name 'llama-completion' \) | sort)

if [[ "$missing_files" -eq 0 ]]; then
    c_pass "Quét ldd toàn bộ ELF/.so (0 thư viện thiếu)"
else
    c_fail "Quét ldd phát hiện $missing_files file thiếu thư viện"
fi

echo "--- 3.3 Verify excluded host libs are not bundled ---"
bad_bundled="$(ls "$APPDIR/usr/lib/" | grep -E '^(libfontconfig|libexpat|libfreetype|libstdc\+\+|libgcc_s|libz|libuuid)\.so' || true)"
if [[ -z "$bad_bundled" ]]; then
    c_pass "Không đóng gói nhầm thư viện host (fontconfig/expat/freetype/stdc++/gcc_s/z/uuid)"
else
    echo "Unexpectedly bundled host libs:"
    echo "$bad_bundled"
    c_fail "Phát hiện thư viện host bị đóng gói nhầm vào usr/lib"
fi

echo "--- 3.4 CLI --help & --once ---"
if /app/Deskocrates-x86_64.AppImage --help >/tmp/help.out 2>&1; then
    c_pass "CLI --help thoát 0"
else
    cat /tmp/help.out
    c_fail "CLI --help thất bại"
fi

once_out="$(/app/Deskocrates-x86_64.AppImage --once 2>&1 || true)"
echo "$once_out"
if echo "$once_out" | grep -qE '^\[Triết lý '; then
    c_pass "CLI --once sinh triết lý hợp lệ"
else
    c_fail "CLI --once không sinh được triết lý"
fi

echo "--- 3.5 Bundled llama-completion --version & GGUF inference ---"
if LD_LIBRARY_PATH="$APPDIR/usr/lib" "$APPDIR/usr/share/deskocrates/bin/llama-completion" --version; then
    c_pass "Binary llama-completion --version"
else
    c_fail "Binary llama-completion --version"
fi

if [[ "${SKIP_GGUF:-0}" -eq 1 ]]; then
    c_skip "Suy luận GGUF (--skip-gguf)"
elif [[ -f /app/deskocrates.gguf ]]; then
    if LD_LIBRARY_PATH="$APPDIR/usr/lib" timeout 45s \
        "$APPDIR/usr/share/deskocrates/bin/llama-completion" \
        -m /app/deskocrates.gguf -p "Xin chào" -n 8 --no-display-prompt --single-turn -ngl 0 \
        >/tmp/llama.out 2>/tmp/llama.err; then
        echo "GGUF output: $(tr '\n' ' ' < /tmp/llama.out)"
        tail -n 3 /tmp/llama.err
        c_pass "Suy luận thật llama-completion với dist/deskocrates.gguf"
    else
        echo "GGUF stderr:"
        tail -n 20 /tmp/llama.err
        c_fail "Suy luận thật llama-completion với dist/deskocrates.gguf"
    fi
else
    c_skip "Không có dist/deskocrates.gguf để test suy luận"
fi

echo "--- 3.6 Concurrent lock race test (2 simultaneous AppRun instances) ---"
RACE_HOME=/tmp/race-home
RACE_RUN=/tmp/race-run
mkdir -p "$RACE_HOME" "$RACE_RUN" && chmod 700 "$RACE_RUN"
dbus-run-session -- xvfb-run -a -s "-screen 0 1280x800x24" bash -c "
    export HOME=$RACE_HOME XDG_RUNTIME_DIR=$RACE_RUN
    timeout 6s $APPDIR/AppRun >/tmp/race1.out 2>/tmp/race1.err &
    P1=\$!
    timeout 6s $APPDIR/AppRun >/tmp/race2.out 2>/tmp/race2.err &
    P2=\$!
    wait \$P1; E1=\$?
    wait \$P2; E2=\$?
    echo RACE_EXITS=\$E1,\$E2
"
cat /tmp/race1.out /tmp/race2.out
cat /tmp/race1.err /tmp/race2.err
if grep -qiE "OperationalError|database is locked|Traceback" /tmp/race1.err /tmp/race2.err; then
    c_fail "Race condition mở 2 instance cùng lúc (có lỗi SQLite/Traceback)"
else
    c_pass "Race condition mở 2 instance cùng lúc (không lỗi database is locked)"
fi

echo "--- 3.7 GUI Xvfb + D-Bus startup, activation socket & 2nd-instance wakeup ---"
GUI_HOME=/tmp/gui-home
GUI_RUN=/tmp/gui-run
mkdir -p "$GUI_HOME" "$GUI_RUN" && chmod 700 "$GUI_RUN"
gui_result="$(dbus-run-session -- xvfb-run -a -s "-screen 0 1280x800x24" bash -c "
    export APPIMAGE_EXTRACT_AND_RUN=1 HOME=$GUI_HOME XDG_RUNTIME_DIR=$GUI_RUN
    t0=\$(date +%s%3N)
    /app/Deskocrates-x86_64.AppImage >/tmp/gui.out 2>/tmp/gui.err &
    PID=\$!
    SOCK=$GUI_RUN/deskocrates-\$(id -u).sock
    ready_ms=-1
    for i in \$(seq 1 80); do
        if [ -S \"\$SOCK\" ]; then
            t1=\$(date +%s%3N)
            ready_ms=\$((t1 - t0))
            break
        fi
        if ! kill -0 \$PID 2>/dev/null; then
            break
        fi
        sleep 0.25
    done
    echo SOCK_READY_MS=\$ready_ms
    if [ \"\$ready_ms\" -ge 0 ]; then
        wake_out=\$(timeout 15s /app/Deskocrates-x86_64.AppImage 2>&1)
        wake_rc=\$?
        echo WAKE_RC=\$wake_rc
        echo WAKE_OUT=\$wake_out
        if kill -0 \$PID 2>/dev/null; then
            echo GUI_ALIVE=YES
        else
            echo GUI_ALIVE=NO
        fi
    fi
    kill -TERM \$PID 2>/dev/null || true
    wait \$PID 2>/dev/null || true
")"
echo "$gui_result"
echo "GUI stderr:"
cat /tmp/gui.err

sock_ms="$(echo "$gui_result" | sed -nE 's/^SOCK_READY_MS=(-?[0-9]+)$/\1/p' | tail -n 1)"
wake_rc="$(echo "$gui_result" | sed -nE 's/^WAKE_RC=([0-9]+)$/\1/p' | tail -n 1)"
gui_alive="$(echo "$gui_result" | sed -nE 's/^GUI_ALIVE=(YES|NO)$/\1/p' | tail -n 1)"
if [[ "${sock_ms:- -1}" -ge 0 && "${wake_rc:-1}" -eq 0 && "${gui_alive:-NO}" == "YES" ]] \
   && echo "$gui_result" | grep -q "Đã đánh thức cửa sổ Deskocrates đang chạy"; then
    c_pass "GUI Xvfb+D-Bus khởi động (${sock_ms}ms) & đánh thức instance 2 thành công"
else
    c_fail "GUI Xvfb+D-Bus hoặc đánh thức instance 2 thất bại"
fi

echo "--- 3.8 GUI Offscreen smoke test ---"
OFF_HOME=/tmp/off-home
OFF_RUN=/tmp/off-run
mkdir -p "$OFF_HOME" "$OFF_RUN" && chmod 700 "$OFF_RUN"
timeout 4s env APPIMAGE_EXTRACT_AND_RUN=1 HOME="$OFF_HOME" XDG_RUNTIME_DIR="$OFF_RUN" \
    QT_QPA_PLATFORM=offscreen /app/Deskocrates-x86_64.AppImage >/tmp/off.out 2>/tmp/off.err
off_rc=$?
cat /tmp/off.err
if [[ "$off_rc" -eq 124 ]]; then
    c_pass "GUI QT_QPA_PLATFORM=offscreen chạy ổn định 4s (exit 124)"
else
    c_fail "GUI QT_QPA_PLATFORM=offscreen thoát bất thường (exit $off_rc)"
fi
CONTAINER_EOF

    CONTAINER_RC="${PIPESTATUS[0]}"
    CONTAINER_CHECKS=0
    while IFS= read -r line; do
        case "$line" in
            CHECK_PASS:*)
                CONTAINER_CHECKS=$((CONTAINER_CHECKS + 1))
                record_pass "[Container] ${line#CHECK_PASS:}"
                ;;
            CHECK_FAIL:*)
                CONTAINER_CHECKS=$((CONTAINER_CHECKS + 1))
                record_fail "[Container] ${line#CHECK_FAIL:}"
                ;;
            CHECK_SKIP:*)
                CONTAINER_CHECKS=$((CONTAINER_CHECKS + 1))
                record_skip "[Container] ${line#CHECK_SKIP:}"
                ;;
        esac
    done < "$CONTAINER_TEST_OUT"
    rm -f "$CONTAINER_TEST_OUT"
    if [[ "$CONTAINER_RC" -ne 0 ]]; then
        record_fail "[Container] Container test thoát lỗi (exit $CONTAINER_RC)"
    elif [[ "$CONTAINER_CHECKS" -eq 0 ]]; then
        record_fail "[Container] Không nhận được kết quả kiểm thử nào từ container"
    fi
fi

# ------------------------------------------------------------------------------
# STEP 4: Local host cross-distro test (FUSE, Fontconfig, Wayland)
# ------------------------------------------------------------------------------
section "STEP 4: Kiểm thử trên máy host ($(grep -E '^ID=' /etc/os-release 2>/dev/null | cut -d= -f2 || uname -s))"

if [[ "$NO_HOST_TEST" -eq 1 ]]; then
    record_skip "Kiểm thử trên máy host (--no-host-test)"
else
    HOST_TMP="$(mktemp -d /tmp/deskocrates-host-release-test.XXXXXX)"
    HOST_RUN="$HOST_TMP/run"
    mkdir -p "$HOST_RUN" && chmod 700 "$HOST_RUN"
    trap 'rm -rf "$HOST_TMP"' EXIT

    if env -i HOME="$HOST_TMP" XDG_RUNTIME_DIR="$HOST_RUN" PATH="/usr/bin:/bin" \
        "$REPO_ROOT/$APPIMAGE_REL" --help >/dev/null 2>"$HOST_TMP/help.err"; then
        record_pass "[Host] FUSE mount trực tiếp & --help"
    else
        cat "$HOST_TMP/help.err"
        record_fail "[Host] FUSE mount trực tiếp & --help"
    fi

    if command -v dbus-run-session >/dev/null 2>&1; then
        host_off="$(env -i HOME="$HOST_TMP" XDG_RUNTIME_DIR="$HOST_RUN" PATH="/usr/bin:/bin" \
            QT_QPA_PLATFORM=offscreen \
            dbus-run-session -- bash -c '
                t0=$(date +%s%3N)
                "'"$REPO_ROOT/$APPIMAGE_REL"'" >"'"$HOST_TMP"'/off.out" 2>"'"$HOST_TMP"'/off.err" &
                PID=$!
                SOCK="'"$HOST_RUN"'/deskocrates-$(id -u).sock"
                ready_ms=-1
                for i in $(seq 1 40); do
                    if [ -S "$SOCK" ]; then
                        t1=$(date +%s%3N)
                        ready_ms=$((t1 - t0))
                        break
                    fi
                    if ! kill -0 $PID 2>/dev/null; then
                        break
                    fi
                    sleep 0.25
                done
                echo "HOST_SOCK_MS=$ready_ms"
                if [ "$ready_ms" -ge 0 ]; then
                    wake_out=$(timeout 10s "'"$REPO_ROOT/$APPIMAGE_REL"'" 2>&1)
                    echo "HOST_WAKE_RC=$?"
                    echo "HOST_WAKE_OUT=$wake_out"
                fi
                kill -TERM $PID 2>/dev/null || true
                wait $PID 2>/dev/null || true
            ')"
        echo "$host_off"
        fc_errs="$(grep -ci 'fontconfig' "$HOST_TMP/off.err" || true)"
        echo "Host offscreen Fontconfig lines: $fc_errs"
        cat "$HOST_TMP/off.err"

        h_ms="$(echo "$host_off" | sed -nE 's/^HOST_SOCK_MS=(-?[0-9]+)$/\1/p' | tail -n 1)"
        h_wake_rc="$(echo "$host_off" | sed -nE 's/^HOST_WAKE_RC=([0-9]+)$/\1/p' | tail -n 1)"
        if [[ "${h_ms:- -1}" -ge 0 && "${h_ms:-99999}" -lt 10000 && "$fc_errs" -eq 0 && "${h_wake_rc:-1}" -eq 0 ]]; then
            record_pass "[Host] Khởi động offscreen (${h_ms}ms), 0 lỗi Fontconfig & wakeup OK"
        else
            record_fail "[Host] Khởi động offscreen / Fontconfig / wakeup thất bại (ms=${h_ms:-?}, fc=${fc_errs})"
        fi
    else
        record_skip "[Host] Không có dbus-run-session trên máy host"
    fi

    if [[ -n "${XDG_RUNTIME_DIR:-}" && -n "${WAYLAND_DISPLAY:-}" && -S "${XDG_RUNTIME_DIR}/${WAYLAND_DISPLAY}" ]]; then
        ln -sf "${XDG_RUNTIME_DIR}/${WAYLAND_DISPLAY}" "${HOST_RUN}/${WAYLAND_DISPLAY}"
        timeout 4s env -i HOME="$HOST_TMP" XDG_RUNTIME_DIR="$HOST_RUN" \
            WAYLAND_DISPLAY="$WAYLAND_DISPLAY" \
            XDG_SESSION_TYPE=wayland \
            QT_QPA_PLATFORM=wayland \
            PATH="/usr/bin:/bin" \
            "$REPO_ROOT/$APPIMAGE_REL" >"$HOST_TMP/wl.out" 2>"$HOST_TMP/wl.err"
        wl_rc=$?
        wl_fc="$(grep -ci 'fontconfig' "$HOST_TMP/wl.err" || true)"
        cat "$HOST_TMP/wl.err"
        if [[ "$wl_rc" -eq 124 && "$wl_fc" -eq 0 ]]; then
            record_pass "[Host] GUI Wayland thật chạy ổn định 4s (0 lỗi Fontconfig)"
        else
            record_fail "[Host] GUI Wayland thật thất bại (exit=$wl_rc, fontconfig_lines=$wl_fc)"
        fi
    else
        record_skip "[Host] Không có phiên Wayland đang chạy để test plugin Wayland thật"
    fi
fi

# ------------------------------------------------------------------------------
# FINAL SUMMARY
# ------------------------------------------------------------------------------
section "TỔNG KẾT KIỂM THỬ TRƯỚC PHÁT HÀNH"
for item in "${SUMMARY_LINES[@]}"; do
    echo "$item"
done
echo ""
echo "Passed : $PASS_COUNT"
echo "Failed : $FAIL_COUNT"
echo "Skipped: $SKIP_COUNT"
echo "Log    : $LOG_FILE"

if [[ "$FAIL_COUNT" -eq 0 ]]; then
    echo "OVERALL RESULT: PASS — Sẵn sàng phát hành!"
    exit 0
else
    echo "OVERALL RESULT: FAIL — Phát hiện $FAIL_COUNT hạng mục lỗi, kiểm tra log trước khi phát hành!"
    exit 1
fi
