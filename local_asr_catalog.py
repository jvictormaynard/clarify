"""Pinned offline profiles and explicit compute selection. No downloads on use."""

from __future__ import annotations
import csv
from contextlib import contextmanager
import wave
import io
import json
import platform
import statistics
import time
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading

from typing import NamedTuple

from transcription_performance import memory_bytes


class Profile(NamedTuple):
    label: str
    description: str


PROFILES = {
    "ggml-base": Profile(
        "Whisper Base (small-memory fallback)",
        "Small-memory fallback. Recognition finishes after recording stops; accuracy can be lower.",
    ),
    "parakeet-v3-int8": Profile(
        "Parakeet v3 INT8 (CPU, provisional)",
        "Accuracy-focused CPU candidate. Transcribes after recording stops. Native acceptance is pending.",
    ),
    "granite-5-turboctc": Profile(
        "Granite TurboCTC multilingual (CPU, provisional)",
        "Lower-memory multilingual CPU candidate. Transcribes after recording stops. Native acceptance is pending.",
    ),
    "ggml-turbo-q5": Profile(
        "Whisper Turbo q5 (NVIDIA GPU candidate)",
        "Quantized Whisper candidate for NVIDIA GPUs. Native acceptance is pending. Processing during recording is a separate experiment.",
    ),
    "nemotron-3.5-streaming": Profile(
        "Nemotron 3.5 Streaming (provisional)",
        "Provisional native streaming on CPU. Shows text during recording. Native acceptance is pending.",
    ),
    "ggml-small": Profile(
        "Whisper Small (compatibility)",
        "Compatibility model. Existing selections remain available; this is no longer a main recommendation.",
    ),
    "ggml-medium": Profile(
        "Whisper Medium (compatibility)",
        "Compatibility model. Existing selections remain available; this is no longer a main recommendation.",
    ),
}
MODELS = tuple(PROFILES)
BATCH_LANGUAGES = {
    "parakeet-v3-int8": frozenset(
        "bg hr cs da nl en et fi fr de el hu it lv lt mt pl pt ro sk sl es sv ru uk".split()
    ),
    "granite-5-turboctc": frozenset("en fr de es pt it ja".split()),
}
BATCH_MODELS = frozenset(BATCH_LANGUAGES)
CPU_ONLY_MODELS = BATCH_MODELS | {"nemotron-3.5-streaming"}


def model_device(model, device):
    return "cpu" if model in CPU_ONLY_MODELS else normalize_device(device)


def normalize_device(value):
    value = str(value or "auto").strip().lower()
    return (
        value
        if value in ("auto", "cpu") or re.fullmatch(r"cuda:[0-9]{1,2}", value)
        else "auto"
    )


def devices():
    """Bounded NVIDIA inventory. Availability is not proof of working offload."""
    result = [{"id": "auto", "label": "Automatic"}, {"id": "cpu", "label": "CPU"}]
    executable = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32"
        / "nvidia-smi.exe"
    )
    if not executable.is_file():
        return result
    try:
        output = subprocess.run(
            [
                str(executable),
                "--query-gpu=index,name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=0x08000000,
            check=True,
        ).stdout
        for row in csv.reader(io.StringIO(output)):
            if len(row) == 4 and re.fullmatch(r"[0-9]{1,2}", row[0].strip()):
                result.append(
                    {
                        "id": "cuda:" + row[0].strip(),
                        "label": row[1].strip(),
                        "memory_mb": int(row[2]),
                        "driver": row[3].strip(),
                    }
                )
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return result


def installer_for(model, device="cpu"):
    from local_asr import LocalASRInstaller, default_install_root, default_manifest_path

    if model in BATCH_MODELS:
        from local_asr_batch_assets import installer_for_batch

        return installer_for_batch(model)
    if model == "nemotron-3.5-streaming":
        from local_asr_live_assets import installer_for_native

        return installer_for_native()
    if model not in MODELS:
        raise ValueError("Unknown local model")
    backend = "cuda" if normalize_device(device).startswith("cuda:") else "cpu"

    def make(kind):
        if model == "ggml-small" and kind == "cpu":
            return LocalASRInstaller()
        return LocalASRInstaller(
            root=default_install_root().parent
            / "local-asr-profiles"
            / f"{model}-{kind}",
            manifest_path=default_manifest_path().parent
            / "local_asr_manifests"
            / f"{model}-{kind}.json",
        )

    installer = make(backend)
    installer.model_sources = (make("cpu" if backend == "cuda" else "cuda").model_path,)
    return installer


def _candidate_installer(model, device):
    """An unavailable pack must not hide other models during discovery."""
    from local_asr import LocalASRUnsupportedPlatformError

    try:
        return installer_for(model, device)
    except LocalASRUnsupportedPlatformError:
        return None


def model_supported(model):
    """Check the packaged runtime without inspecting the user's installation."""
    installer = _candidate_installer(model, "cpu")
    return bool(installer and installer.platform_supported())


def installed_models(device, token) -> tuple[str, ...]:
    installed = []
    for model in MODELS:
        selected = model_device(model, device)
        for target in ("cpu", selected) if selected.startswith("cuda:") else ("cpu",):
            token.raise_if_cancelled()
            installer = _candidate_installer(model, target)
            if (
                installer
                and installer.status(cancel_check=lambda: token.cancelled)["state"]
                == "installed"
            ):
                installed.append(model)
                break
    return tuple(installed)


def _free_install_disk():
    from local_asr import default_install_root

    root = default_install_root().parent
    try:
        while not root.exists() and root != root.parent:
            root = root.parent
        return shutil.disk_usage(root).free
    except OSError:
        return None


def _turbo_gpu(inventory):
    eligible = []
    for gpu in inventory:
        if not gpu["id"].startswith("cuda:") or gpu["memory_mb"] < 4096:
            continue
        # Driver shipped with CUDA 11.8 on Windows. Use this conservative
        # threshold rather than relying on CUDA minor-version compatibility.
        if re.fullmatch(r"\d+(?:\.\d+)+", gpu["driver"]) and tuple(
            int(part) for part in gpu["driver"].split(".")
        ) >= (522, 6):
            eligible.append(gpu)
    return max(eligible, key=lambda gpu: gpu["memory_mb"], default=None)


SPEECH_PRIORITIES = ("balanced", "speed", "accuracy", "live")
LIVE_MODEL = "nemotron-3.5-streaming"


def apple_silicon():
    return platform.system() == "Darwin" and platform.machine().lower() in {
        "arm64",
        "aarch64",
    }


def recommend_model(language, automatic_languages, token, priority="balanced"):
    """Choose a candidate from local hardware and the pinned pack requirements."""
    if priority not in SPEECH_PRIORITIES:
        raise ValueError("Unknown speech priority.")
    total, available = memory_bytes() or (0, 0)
    free_disk = _free_install_disk()
    cores = os.cpu_count() or 1
    gib = 1024**3
    gpu = _turbo_gpu(devices())
    apple = apple_silicon()
    parakeet = ("parakeet-v3-int8", "cpu", "setup_recommend_parakeet")
    granite = ("granite-5-turboctc", "cpu", "setup_recommend_granite")
    fallback = ("ggml-base", "cpu", "setup_recommend_base")
    live = (
        LIVE_MODEL,
        "cpu",
        "setup_recommend_apple" if apple else "setup_recommend_live",
    )
    candidates = []
    if apple:
        # The Windows Whisper fallback cannot run on Apple silicon.
        candidates.append(live)
    else:
        if priority == "live":
            candidates.append(live)
        if gpu:
            candidates.append(("ggml-turbo-q5", gpu["id"], "setup_recommend_gpu"))
        if priority == "speed":
            candidates.append(granite)
        if cores >= 4 and total >= 4 * gib:
            if priority == "accuracy":
                candidates.insert(0, parakeet)
            else:
                candidates.append(parakeet)
        if priority != "speed":
            candidates.append(granite)
        candidates.append(fallback)
    needed_languages = set(automatic_languages) if language == "auto" else {language}
    for model, device, reason in candidates:
        token.raise_if_cancelled()
        last_resort = model == candidates[-1][0]
        if model in BATCH_LANGUAGES and not needed_languages <= BATCH_LANGUAGES[model]:
            continue
        installer = _candidate_installer(model, device)
        if installer is None:
            continue
        requirements = installer.requirements()
        memory = requirements.get("memory_bytes", 0)
        disk = requirements.get("disk_bytes", 0)
        if not installer.platform_supported():
            continue
        if not last_resort and (
            not memory or total < memory or not disk or free_disk is None
        ):
            continue
        installed = (
            installer.status(cancel_check=lambda: token.cancelled).get("state")
            == "installed"
        )
        shortage = disk and free_disk is not None and free_disk < disk and not installed
        if not last_resort and shortage:
            continue
        # GPU process RAM was below 400 MiB in the comparison. Allow setup
        # headroom while keeping the pinned 8 GiB total-system RAM requirement.
        free_memory_needed = 2 * gib if device.startswith("cuda:") else memory
        return {
            "priority": priority,
            "providerId": "local_asr",
            "modelId": model,
            "label": PROFILES[model].label,
            "reason": reason,
            "reasonValues": {
                "v0": gpu["label"] if device.startswith("cuda:") else cores,
                "v1": gpu["memory_mb"] / 1024
                if device.startswith("cuda:")
                else round(total / gib, 1),
            },
            "availableRamMiB": available // 1024**2,
            "lowMemory": bool(
                free_memory_needed and total and available < free_memory_needed
            ),
            "lowDisk": bool(shortage),
            "executionDevice": device,
            "downloadBytes": requirements.get("download_bytes", 0),
            "requirements": requirements,
            "description": PROFILES[model].description,
            "installed": installed,
        }
    raise ValueError("No compatible speech model is available on this computer.")


class ModelInstaller:
    """One user installation prepares CPU and detected NVIDIA GPUs, then measures."""

    def __init__(self, model, pool, inventory=None, device="cpu"):
        self.inventory = (
            inventory if inventory is not None else [{"id": "auto"}, {"id": "cpu"}]
        )
        self.model = model
        self.pool = pool
        self.device = model_device(model, device)
        self.cpu = installer_for(model, "cpu")

    def __getattr__(self, name):
        return getattr(self.cpu, name)

    def requirements(self):
        result = self.cpu.requirements()
        if self.model in CPU_ONLY_MODELS:
            return result
        gpu = len(self.inventory) > 2
        if gpu:
            extra = installer_for(self.model, "cuda:0").requirements()
            result["download_bytes"] += max(
                0, extra.get("download_bytes", 0) - self.cpu.asset("model").size
            )
            result["disk_bytes"] += extra.get("disk_bytes", 0)
            result["memory_bytes"] = max(
                result.get("memory_bytes", 0), extra.get("memory_bytes", 0)
            )
        result["compute"] = (
            "CPU and detected NVIDIA GPU; fastest measured device in Automatic mode"
            if gpu
            else "CPU; no compatible NVIDIA GPU detected"
        )
        return result

    def status(self, **kwargs):
        self.inventory = devices()
        result = self.cpu.status(**kwargs)
        if self.model in CPU_ONLY_MODELS:
            result["requirements"] = self.cpu.requirements()
            return result
        if result["state"] != "installed" and self.device.startswith("cuda:"):
            selected = installer_for(self.model, self.device).status(**kwargs)
            if selected["state"] == "installed":
                selected["detail"] = (
                    "CUDA pack installed. Optimize CPU/GPU to install the CPU pack and compare speeds."
                )
                selected["requirements"] = self.requirements()
                return selected
        if result["state"] == "installed":
            gpu = installer_for(self.model, "cuda:0")
            if len(self.inventory) > 2 and not gpu.model_path.exists():
                result["detail"] = (
                    "Model installed. Optimize CPU/GPU to add GPU support without downloading the model again."
                )
            else:
                result["detail"] = (
                    "Model installed. Automatic uses the fastest measured device."
                )
        result["requirements"] = self.requirements()
        return result

    def install(self, callback=None, cancel_event=None):
        from local_asr import (
            LocalASRCancelledError,
            LocalASRError,
            default_manifest_path,
        )

        event = cancel_event if cancel_event is not None else threading.Event()

        class Token:
            def cancel(self):
                event.set()

            def is_set(self):
                return event.is_set()

            def raise_if_cancelled(self):
                if event.is_set():
                    raise LocalASRCancelledError("Local setup was cancelled")

        token = Token()
        self.inventory = devices()
        self.cpu.install(callback, event)
        warning = ""
        if len(self.inventory) > 2 and self.model not in CPU_ONLY_MODELS:
            token.raise_if_cancelled()
            try:
                installer_for(self.model, "cuda:0").install(callback, event)
            except LocalASRCancelledError:
                raise
            except (LocalASRError, OSError):
                warning = " GPU setup failed; CPU remains available. Use Optimize CPU/GPU to retry."
        token.raise_if_cancelled()
        if self.model in CPU_ONLY_MODELS:
            status = self.cpu.status()
            status["detail"] = (
                "Installed provisional CPU model. Native acceptance is pending; no automatic default selection."
            )
            return status
        if callback:
            callback("Measuring CPU/GPU speed", 0, 0)
        speed = None
        try:
            result = calibrate(
                self.pool,
                self.model,
                default_manifest_path().parent / "assets" / "asr-benchmark.wav",
                token,
            )
            speed = speed_result(self.model, result["median_ms"][result["selected"]])
            detail = "Ready. Automatic selected " + result["selected"] + "." + warning
        except LocalASRCancelledError:
            raise
        except Exception:
            detail = (
                "Model installed. Speed measurement did not finish; use Optimize CPU/GPU to retry."
                + warning
            )
        status = self.cpu.status()
        status["detail"] = detail
        status["speed"] = speed
        status["requirements"] = self.requirements()
        return status

    def remove(self, cancel_event=None):
        with self.pool.removing(self.model):
            if self.model not in CPU_ONLY_MODELS:
                installer_for(self.model, "cuda:0").remove(cancel_event)
            return self.cpu.remove(cancel_event)


class EnginePool:
    def __init__(self, default):
        self._lock = threading.RLock()
        self._measurement = None
        self._engines = {("ggml-small", "cpu"): default}
        self._removing = set()

    @contextmanager
    def removing(self, model):
        from local_asr import LocalASRSidecarError

        with self._lock:
            if model in self._removing:
                raise LocalASRSidecarError("The model is already being removed.")
            self._removing.add(model)
            keys = [key for key in self._engines if key[0] == model]
            engines = [self._engines.pop(key) for key in keys]
        try:
            # Shutdown is permanent. A later install needs fresh engines.
            for engine in engines:
                engine.shutdown()
            yield
        finally:
            with self._lock:
                self._removing.remove(model)

    def get(self, model, device="auto"):
        from local_asr import LocalASRSidecarManager, LocalASRSidecarError

        with self._lock:
            measurement = self._measurement
        if measurement is not None and measurement[0] != threading.get_ident():
            measurement[1].cancel()
            if not measurement[2].wait(5.0):
                raise LocalASRSidecarError(
                    "Local measurement is stopping. Try again shortly."
                )
        device = model_device(model, device)
        if device == "auto":
            device = measured_device(model)
        key = (model, device)
        with self._lock:
            if model in self._removing:
                raise LocalASRSidecarError("The model is being removed.")
            for other_key, engine in self._engines.items():
                if other_key != key and isinstance(engine, LocalASRSidecarManager):
                    with engine._lock:
                        if (
                            not engine._active_cancellations
                            and engine._startup_cancel is None
                        ):
                            engine._stop_locked()
            if (
                key not in self._engines
                or getattr(self._engines[key], "_closed", False) is True
            ):
                if model in BATCH_MODELS:
                    from local_asr_batch import create_engine

                    self._engines[key] = create_engine(model, installer_for(model))
                elif model == "nemotron-3.5-streaming":
                    from local_asr_live import NativeEngine

                    # Cancellation must stop native compute. Otherwise a slow
                    # finalize keeps the recording owner busy and blocks Retry.
                    self._engines[key] = NativeEngine(
                        installer_for(model), native_abort=True
                    )
                else:
                    self._engines[key] = LocalASRSidecarManager(
                        installer_for(model, device), compute_device=device
                    )
            return self._engines[key]

    def cancel(self):
        with self._lock:
            engines = tuple(self._engines.values())
        for engine in engines:
            engine.cancel()

    def shutdown(self):
        with self._lock:
            engines = tuple(self._engines.values())
        for engine in engines:
            engine.shutdown()


def _benchmark_path():
    from local_asr import default_install_root

    return default_install_root().parent / "local-asr-device-benchmarks.json"


def _fingerprint(model, inventory):
    cpu = installer_for(model).manifest
    cuda = installer_for(model, "cuda:0").manifest
    return {
        "model": cpu["assets"]["model"]["sha256"],
        "cpu_runtime": cpu["assets"]["runtime"]["sha256"],
        "gpu_runtime": cuda["assets"]["runtime"]["sha256"],
        "cublas": cuda["assets"]["cublas"]["sha256"],
        "cpu": platform.processor(),
        "cores": os.cpu_count(),
        "gpus": inventory[2:],
    }


def measured_device(model):
    if model in CPU_ONLY_MODELS:
        return "cpu"
    try:
        data = json.loads(_benchmark_path().read_text(encoding="utf8"))[model]
        if data["fingerprint"] != _fingerprint(model, devices()):
            return "cpu"
        device = normalize_device(data["selected"])
        return device if device != "auto" else "cpu"
    except (OSError, ValueError, KeyError, TypeError):
        return "cpu"


def _calibrate(pool, model, audio, cancel_token):
    """Measure installed engines on synthetic local audio. Never download assets."""
    if model in CPU_ONLY_MODELS:
        raise ValueError(
            "This model uses CPU only; CPU/GPU measurement is not available."
        )
    inventory = devices()
    scores = {}
    for item in inventory[1:]:
        cancel_token.raise_if_cancelled()
        engine = pool.get(model, item["id"])
        if (
            engine.installer.status(cancel_check=cancel_token.is_set).get("state")
            != "installed"
        ):
            continue
        try:
            scores[item["id"]] = _sample_ms(engine, audio, cancel_token)
        except Exception:
            cancel_token.raise_if_cancelled()
        finally:
            engine.stop()
    if "cpu" not in scores:
        raise ValueError("Install the CPU version of this model before measuring.")
    selected = min(scores, key=scores.get)
    result = {
        "fingerprint": _fingerprint(model, inventory),
        "selected": selected,
        "median_ms": scores,
    }
    path = _benchmark_path()
    try:
        data = json.loads(path.read_text(encoding="utf8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    cancel_token.raise_if_cancelled()
    data[model] = result
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf8")
    temporary.replace(path)
    return result


@contextmanager
def _measurement(pool, cancel_token):
    """Recording requests cancel measurement before starting their own engine."""
    from local_asr import LocalASRSidecarManager

    completed = threading.Event()
    with pool._lock:
        if pool._measurement is not None:
            raise ValueError("A local measurement is already running.")
        for engine in pool._engines.values():
            if isinstance(engine, LocalASRSidecarManager):
                with engine._lock:
                    if (
                        engine._active_cancellations
                        or engine._startup_cancel is not None
                    ):
                        raise ValueError(
                            "Finish the current dictation before measuring."
                        )
            elif (
                getattr(engine, "_abort", None) is not None
                or getattr(engine, "_sessions", None)
                or getattr(engine, "_reservation", None) is not None
            ):
                raise ValueError("Finish the current dictation before measuring.")
        pool._measurement = (threading.get_ident(), cancel_token, completed)
    try:
        yield
    finally:
        with pool._lock:
            pool._measurement = None
            completed.set()


def calibrate(pool, model, audio, cancel_token):
    with _measurement(pool, cancel_token):
        return _calibrate(pool, model, audio, cancel_token)


def _sample_ms(engine, audio, token):
    """Use the same sample and median for device and model comparisons."""
    token.raise_if_cancelled()
    engine.transcribe(audio, "en", cancel_event=token)
    times = []
    for _ in range(3):
        token.raise_if_cancelled()
        started = time.perf_counter()
        text = engine.transcribe(audio, "en", cancel_event=token)
        token.raise_if_cancelled()
        if not text or not str(text).strip():
            raise ValueError("The speed check returned no text.")
        times.append((time.perf_counter() - started) * 1000)
    return statistics.median(times)


def speed_result(model, milliseconds):
    from local_asr import default_manifest_path

    with wave.open(
        str(default_manifest_path().parent / "assets" / "asr-benchmark.wav"), "rb"
    ) as sample:
        seconds = sample.getnframes() / sample.getframerate()
    return {"modelId": model, "sampleSeconds": seconds, "elapsedMs": milliseconds}


def check_speech_speed(pool, model, device, languages, token, *, compare=False):
    """Measure the selected pack. Only compare already installed, compatible packs."""
    from local_asr import default_manifest_path

    audio = default_manifest_path().parent / "assets" / "asr-benchmark.wav"
    targets = [model]
    if compare and model != LIVE_MODEL:
        targets.extend(
            other
            for other in MODELS
            if other != model
            and other not in ("ggml-small", "ggml-medium", LIVE_MODEL)
            and (other not in BATCH_LANGUAGES or languages <= BATCH_LANGUAGES[other])
        )
    scores = {}
    incomplete = False
    with _measurement(pool, token):
        for other in targets:
            token.raise_if_cancelled()
            try:
                target = model_device(other, device if other == model else "auto")
                if target == "auto":
                    target = measured_device(other)
                installer = _candidate_installer(other, target)
                if (
                    not installer
                    or not installer.platform_supported()
                    or installer.status(cancel_check=token.is_set).get("state")
                    != "installed"
                ):
                    if other == model:
                        raise ValueError("Install this model before measuring.")
                    continue
                engine = pool.get(other, target)
                try:
                    scores[other] = _sample_ms(engine, audio, token)
                finally:
                    engine.stop()
            except Exception:
                token.raise_if_cancelled()
                if other == model:
                    raise
                incomplete = True
    token.raise_if_cancelled()
    elapsed = scores[model]
    result = speed_result(model, elapsed)
    if compare:
        result["count"] = len(scores)
        result["incomplete"] = incomplete
    fastest = min(scores, key=scores.get)
    # A faster batch engine cannot replace live captions. Ignore small timing noise.
    if model != LIVE_MODEL and elapsed - scores[fastest] >= max(100, elapsed * 0.2):
        result.update(
            alternative=fastest,
            gainPercent=round(100 * (1 - scores[fastest] / elapsed)),
        )
    return result
