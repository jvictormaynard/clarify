"""Closed vocabulary for optional counters. Never pass through provider input."""

_LOCAL_MODELS = {
    "cordel-1": "cordel-1",
    "cordel-live": "cordel-live",
    "ggml-base": "whisper-base",
    "ggml-small": "whisper-small",
    "ggml-medium": "whisper-medium",
    "ggml-turbo-q5": "whisper-turbo",
    "nemotron-3.5-streaming": "nemotron",
    "granite-5-turboctc": "granite",
    "parakeet-v3-int8": "parakeet",
}
_REMOTE_MODELS = {
    ("openai", "whisper-1"): "whisper-1",
    ("openai", "gpt-4o-transcribe"): "gpt-4o-transcribe",
    ("openai", "gpt-4o-mini-transcribe"): "gpt-4o-mini-transcribe",
    ("groq", "whisper-large-v3"): "whisper-large-v3",
    ("groq", "whisper-large-v3-turbo"): "whisper-large-v3-turbo",
    ("gemini", "gemini-2.5-flash"): "gemini-2.5-flash",
}
LOCAL_GROUPS = frozenset({*_LOCAL_MODELS.values(), "other-local"})
LATENCIES = ("lt1", "lt3", "lt10", "ge10")
COMPLETIONS = (*LATENCIES, "untimed")
INSTALL_RESULTS = ("installed", "install_failed", "install_cancelled")
COUNTERS = (*COMPLETIONS, "failed", "cancelled", *INSTALL_RESULTS)
MAX_BATCH = 64
DESKTOP_MODELS = frozenset(
    {*_LOCAL_MODELS.values(), *_REMOTE_MODELS.values(), "other-local", "remote"}
)


def model_group(provider: str, model: str) -> str:
    if provider == "local_asr":
        return _LOCAL_MODELS.get(model, "other-local")
    return _REMOTE_MODELS.get((provider, model), "remote")
