"""Embedded llama.cpp GGUF provider with zero background daemon and tmpfs prompt caching."""

from __future__ import annotations

import functools
import hashlib
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from core.models import ContextSnapshot, QuoteResult
from core.providers.base import (
    ProviderError,
    QuoteProvider,
    build_prompt,
)

APP_ROOT = Path(__file__).resolve().parent.parent.parent
MIN_TMPFS_FREE_BYTES = 96 * 1024 * 1024  # 96 MiB safety margin before writing KV cache


@functools.lru_cache(maxsize=1)
def detect_physical_cpu_cores() -> tuple[int, int]:
    """Return (physical_cores, logical_threads) tuned for CPU inference."""
    logical = max(1, os.cpu_count() or 2)
    core_pairs: set[tuple[str, str]] = set()
    phys_id = "0"
    try:
        for raw_line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if ":" not in raw_line:
                continue
            key, val = (part.strip() for part in raw_line.split(":", 1))
            if key == "physical id":
                phys_id = val
            elif key == "core id":
                core_pairs.add((phys_id, val))
    except OSError:
        pass

    physical = len(core_pairs) if core_pairs else max(1, logical // 2)
    physical = max(1, min(physical, logical))
    return physical, logical


def default_cpu_threads() -> int:
    """Return physical core count for memory-bandwidth-bound token generation (-t)."""
    physical, _ = detect_physical_cpu_cores()
    return max(1, physical)


def default_batch_cpu_threads() -> int:
    """Return batch prompt-eval thread count (-tb), leaving one SMT thread free for OS/UI."""
    physical, logical = detect_physical_cpu_cores()
    return max(1, physical, logical - 1)


def resolve_llama_binary(explicit_path: str | Path | None = None) -> Path | None:
    """Locate bundled bin/llama-completion (inside repo or AppImage) or system fallback."""
    candidates: list[Path] = []

    if explicit_path:
        candidates.append(Path(explicit_path).expanduser())

    env_bin = os.environ.get("DESKOCRATES_LLAMA_BIN", "").strip()
    if env_bin:
        candidates.append(Path(env_bin).expanduser())

    appdir = os.environ.get("APPDIR", "").strip()
    if appdir:
        appdir_path = Path(appdir)
        candidates.extend(
            [
                appdir_path / "usr" / "bin" / "llama-completion",
                appdir_path / "usr" / "share" / "deskocrates" / "bin" / "llama-completion",
                appdir_path / "bin" / "llama-completion",
            ]
        )

    candidates.extend(
        [
            APP_ROOT / "bin" / "llama-completion",
            APP_ROOT / "bin" / "llama-cli",
        ]
    )

    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()

    for sys_name in ("llama-completion", "llama-cli"):
        found = shutil.which(sys_name)
        if found:
            return Path(found).resolve()

    return None


def _iter_gguf_in_dir(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    preferred_names = (
        "deskocrates.gguf",
        "deskocrates-q4_k_m.gguf",
        "deskocrates-q4_0.gguf",
    )
    results: list[Path] = []
    seen: set[Path] = set()
    for name in preferred_names:
        p = directory / name
        if p.is_file():
            resolved = p.resolve()
            results.append(resolved)
            seen.add(resolved)
    for p in sorted(directory.glob("*.gguf")):
        if p.is_file():
            resolved = p.resolve()
            if resolved not in seen:
                results.append(resolved)
                seen.add(resolved)
    return results


def resolve_gguf_model_path(configured_path: str = "") -> Path | None:
    """Locate an external uncompressed .gguf file for direct OS mmap loading."""
    raw = configured_path.strip()
    if raw:
        expanded = Path(raw).expanduser()
        if expanded.is_file():
            return expanded.resolve()
        # Relative path support relative to AppImage directory or OWD
        for base_env in ("APPIMAGE", "OWD"):
            env_val = os.environ.get(base_env, "").strip()
            if not env_val:
                continue
            base_dir = Path(env_val).parent if base_env == "APPIMAGE" else Path(env_val)
            rel = (base_dir / expanded).expanduser()
            if rel.is_file():
                return rel.resolve()
        rel_repo = (APP_ROOT / expanded).expanduser()
        if rel_repo.is_file():
            return rel_repo.resolve()
        return None

    env_model = os.environ.get("DESKOCRATES_MODEL_PATH", "").strip()
    if env_model:
        env_path = Path(env_model).expanduser()
        if env_path.is_file():
            return env_path.resolve()

    # Empty configured path: only the model sitting beside the .AppImage is used.
    appimage_file = os.environ.get("APPIMAGE", "").strip()
    if appimage_file:
        matches = _iter_gguf_in_dir(Path(appimage_file).resolve().parent)
        if matches:
            return matches[0]

    return None


def compute_model_fingerprint(model_path: Path) -> str:
    """Compute a fast, stable fingerprint for a GGUF file (file name + size + mtime, path-independent)."""
    resolved = model_path.resolve()
    stat = resolved.stat()
    raw = f"{resolved.name}:{stat.st_size}:{int(stat.st_mtime)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def resolve_active_model_fingerprint(configured_path: str = "") -> str | None:
    """Resolve the active GGUF file and return its fingerprint, or None if missing."""
    model = resolve_gguf_model_path(configured_path)
    if model is None:
        return None
    try:
        return compute_model_fingerprint(model)
    except OSError:
        return None


def resolve_prompt_cache_path(
    model_path: Path,
    ctx_size: int,
    time_slot: str | None = None,
) -> Path | None:
    """Return a per-slot tmpfs KV cache path in XDG_RUNTIME_DIR when RAM tmpfs is available."""
    runtime_root = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    cache_dir = Path(runtime_root) / "deskocrates" if runtime_root else Path("/dev/shm/deskocrates")
    probe_dir = cache_dir if cache_dir.exists() else cache_dir.parent
    if not probe_dir.exists():
        return None

    try:
        model_fp = compute_model_fingerprint(model_path)
    except OSError:
        return None

    digest = hashlib.sha1(f"{model_fp}:{ctx_size}".encode("utf-8")).hexdigest()[:12]
    clean_slot = "".join(
        ch for ch in (time_slot or "").strip().lower() if ch.isalnum() or ch == "_"
    )
    valid_prefix = f"kv-{digest}"
    filename = f"{valid_prefix}-{clean_slot}.cache" if clean_slot else f"{valid_prefix}.cache"
    target = cache_dir / filename

    try:
        if target.is_file():
            if target.stat().st_size == 0:
                target.unlink()
        if not target.is_file():
            usage = shutil.disk_usage(probe_dir)
            if usage.free < MIN_TMPFS_FREE_BYTES:
                return None
            cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None

    # Clean up stale KV caches from previous models/ctx sizes while preserving all 4 slot caches
    for old_cache in cache_dir.glob("kv-*.cache"):
        stem = old_cache.stem
        if stem != valid_prefix and not stem.startswith(f"{valid_prefix}-"):
            try:
                old_cache.unlink()
            except OSError:
                pass
    return target


class LlamaCppProvider(QuoteProvider):
    """Runs bundled llama-completion directly on a .gguf model and frees 100% RAM on exit."""

    name = "llama_cpp"

    def __init__(
        self,
        model_path: str = "",
        binary_path: str | Path | None = None,
        threads: int = 0,
        ctx_size: int = 768,
        batch_size: int = 512,
        ubatch_size: int = 256,
        n_predict: int = 80,
        timeout_seconds: float = 75.0,
        use_prompt_cache: bool = True,
    ) -> None:
        self.configured_model_path = model_path.strip()
        self.configured_binary_path = binary_path
        self.configured_threads = max(0, int(threads))
        self.ctx_size = max(128, int(ctx_size))
        self.batch_size = max(64, min(self.ctx_size, int(batch_size)))
        self.ubatch_size = max(64, min(self.batch_size, int(ubatch_size)))
        self.n_predict = max(24, int(n_predict))
        self.timeout_seconds = timeout_seconds
        self.use_prompt_cache = use_prompt_cache
        self._use_modern_flags = True

    def resolve_threads(self) -> tuple[int, int]:
        if self.configured_threads > 0:
            return self.configured_threads, self.configured_threads
        return default_cpu_threads(), default_batch_cpu_threads()

    def build_command(
        self,
        binary: Path,
        model: Path,
        prompt: str,
        cache_path: Path | None = None,
        cache_read_only: bool = False,
        include_modern_flags: bool | None = None,
    ) -> list[str]:
        gen_threads, batch_threads = self.resolve_threads()
        modern = self._use_modern_flags if include_modern_flags is None else include_modern_flags
        cmd = [
            str(binary),
            "-m",
            str(model),
            "-cnv",
            "--single-turn",
            "--no-display-prompt",
            "--simple-io",
            "--no-warmup",
        ]
        if modern:
            # -fit off skips ~4s device-fit dry-run probe on CPU builds;
            # --no-repack keeps weights in read-only OS mmap instead of duplicating ~1.6 GB in heap RAM;
            # --prio -1 lowers worker thread priority so background refills never stutter desktop UI.
            cmd.extend(["-fit", "off", "--no-repack", "--prio", "-1"])
        cmd.extend(
            [
                "-c",
                str(self.ctx_size),
                "-b",
                str(self.batch_size),
                "-ub",
                str(self.ubatch_size),
                "-n",
                str(self.n_predict),
                "-t",
                str(gen_threads),
                "-tb",
                str(batch_threads),
                "--temp",
                "0.85",
                "--top-p",
                "0.95",
                "--repeat-penalty",
                "1.05",
            ]
        )
        if modern:
            # min-p + DRY curb repetitive phrasing without penalizing natural Vietnamese glue words.
            cmd.extend(
                [
                    "--min-p",
                    "0.08",
                    "--dry-multiplier",
                    "0.6",
                    "--dry-allowed-length",
                    "2",
                ]
            )
        # Note: do NOT pass -r "\n" with -cnv --single-turn; chat templates such as
        # Gemma-2 end with "<start_of_turn>model\n" and halt immediately with 0 tokens.
        if cache_path is not None:
            cmd.extend(["--prompt-cache", str(cache_path)])
            if cache_read_only and modern:
                cmd.append("--prompt-cache-ro")
        cmd.extend(["-p", prompt])
        return cmd

    @staticmethod
    def _is_unsupported_flag_error(stderr: str, stdout: str) -> bool:
        combined = f"{stderr}\n{stdout}".lower()
        flag_error_tokens = (
            "invalid argument",
            "unknown argument",
            "unrecognized option",
            "unknown option",
        )
        if not any(tok in combined for tok in flag_error_tokens):
            return False
        return any(
            flag in combined
            for flag in (
                "-fit",
                "--fit",
                "--no-repack",
                "--prio",
                "--min-p",
                "--dry-multiplier",
                "--dry-allowed-length",
            )
        )

    @staticmethod
    def _terminate_process(proc: subprocess.Popen[str], grace_seconds: float = 1.5) -> None:
        if proc.poll() is not None:
            return
        try:
            proc.terminate()
        except OSError:
            return
        deadline = time.monotonic() + grace_seconds
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return
            time.sleep(0.05)
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.0)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def _run_once(
        self,
        binary: Path,
        model: Path,
        prompt: str,
        cache_path: Path | None,
        cache_read_only: bool = False,
        cancel_event: threading.Event | None = None,
    ) -> subprocess.CompletedProcess[str]:
        cmd = self.build_command(
            binary=binary,
            model=model,
            prompt=prompt,
            cache_path=cache_path,
            cache_read_only=cache_read_only,
        )
        env = os.environ.copy()
        # Ensure bundled shared libs (if any) are found when running inside AppImage
        bin_dir = str(binary.parent)
        existing_ld = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = f"{bin_dir}:{existing_ld}" if existing_ld else bin_dir

        if cancel_event is not None and cancel_event.is_set():
            raise ProviderError("llama_cancelled")

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )

        deadline = time.monotonic() + self.timeout_seconds
        try:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    self._terminate_process(proc)
                    try:
                        proc.communicate(timeout=0.5)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                    raise ProviderError("llama_cancelled")

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._terminate_process(proc)
                    try:
                        proc.communicate(timeout=0.5)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                    raise subprocess.TimeoutExpired(cmd=cmd, timeout=self.timeout_seconds)

                try:
                    stdout, stderr = proc.communicate(timeout=min(0.2, remaining))
                    return subprocess.CompletedProcess(
                        args=cmd,
                        returncode=proc.returncode,
                        stdout=stdout or "",
                        stderr=stderr or "",
                    )
                except subprocess.TimeoutExpired:
                    continue
        except Exception:
            if proc.poll() is None:
                self._terminate_process(proc)
            raise

    @staticmethod
    def _extract_output_text(stdout: str) -> str:
        cleaned = stdout.replace("[end of text]", "")
        lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
        filtered = [line for line in lines if line not in {">", "EOF by user"}]
        return filtered[0].strip() if filtered else ""

    def generate(
        self,
        context: ContextSnapshot,
        retry_hint: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> QuoteResult:
        if cancel_event is not None and cancel_event.is_set():
            raise ProviderError("llama_cancelled")

        binary = resolve_llama_binary(self.configured_binary_path)
        if binary is None:
            raise ProviderError("llama_binary_missing: không tìm thấy bin/llama-completion")

        model = resolve_gguf_model_path(self.configured_model_path)
        if model is None:
            raise ProviderError("gguf_model_missing: không tìm thấy tệp model .gguf")

        prompt = build_prompt(context, retry_hint=retry_hint, max_recent=1)
        cache_path = (
            resolve_prompt_cache_path(model, self.ctx_size, context.time_slot)
            if self.use_prompt_cache
            else None
        )
        cache_existed = False
        if cache_path is not None:
            try:
                cache_existed = cache_path.is_file() and cache_path.stat().st_size > 0
            except OSError:
                cache_existed = False
            if not cache_existed and retry_hint is not None:
                # Only seed a fresh slot prefix cache from clean prompts without retry hints
                cache_path = None
        cache_read_only = cache_existed

        try:
            proc = self._run_once(
                binary=binary,
                model=model,
                prompt=prompt,
                cache_path=cache_path,
                cache_read_only=cache_read_only,
                cancel_event=cancel_event,
            )
            if (
                proc.returncode != 0
                and self._use_modern_flags
                and self._is_unsupported_flag_error(proc.stderr, proc.stdout)
                and not (cancel_event is not None and cancel_event.is_set())
            ):
                self._use_modern_flags = False
                proc = self._run_once(
                    binary=binary,
                    model=model,
                    prompt=prompt,
                    cache_path=cache_path,
                    cache_read_only=cache_read_only,
                    cancel_event=cancel_event,
                )

            needs_cache_recovery = cache_path is not None and (
                (proc.returncode != 0 and (cache_existed or cache_path.exists()))
                or (proc.returncode == 0 and cache_existed and not self._extract_output_text(proc.stdout))
            )
            if needs_cache_recovery and not (cancel_event is not None and cancel_event.is_set()):
                # Recover cleanly if a cached KV session became incompatible, corrupted, or empty
                try:
                    cache_path.unlink(missing_ok=True)
                except OSError:
                    pass
                proc = self._run_once(
                    binary=binary,
                    model=model,
                    prompt=prompt,
                    cache_path=None,
                    cache_read_only=False,
                    cancel_event=cancel_event,
                )
        except subprocess.TimeoutExpired as exc:
            raise ProviderError(f"llama_timeout: quá {int(self.timeout_seconds)}s") from exc
        except OSError as exc:
            raise ProviderError(f"llama_exec_error: {exc}") from exc

        if proc.returncode != 0:
            err_tail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
            err_line = err_tail.splitlines()[-1][:140] if err_tail else f"exit {proc.returncode}"
            raise ProviderError(f"llama_failed: {err_line}")

        content = self._extract_output_text(proc.stdout)
        if not content:
            raise ProviderError("llama_empty_response")

        return QuoteResult(
            text=content,
            time_slot=context.time_slot,
            notification_title=context.voice.notification_title,
            source=f"llama_cpp:{model.name}",
            created_at=context.timestamp.isoformat(timespec="seconds"),
            arc_title=f"AI nội bộ ({context.voice.label})",
        )
