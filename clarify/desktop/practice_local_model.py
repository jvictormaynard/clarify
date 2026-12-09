"""Check saved on-device routes without blocking the Qt thread."""

import threading


def _installed(model, device, cancel_check):
    from local_asr_catalog import installer_for, measured_device, model_device

    selected = model_device(model, device)
    if selected == "auto":
        selected = measured_device(model)
    installed = installer_for(model, selected).status(cancel_check=cancel_check)
    if installed.get("state") == "installed":
        return True
    # Match the existing provider's explicit GPU-to-CPU recovery policy.
    return (
        selected.startswith("cuda:")
        and installer_for(model, "cpu").status(cancel_check=cancel_check).get("state")
        == "installed"
    )


def installed_model_stamp(model, device):
    from local_asr import LocalASRError
    from local_asr_catalog import installer_for, model_device

    selected = model_device(model, device)
    stamps = []
    for candidate in ("cpu",) if selected == "cpu" else ("cpu", "cuda:0"):
        try:
            stamps.append(installer_for(model, candidate).installed_file_stamp())
        except (LocalASRError, OSError, ValueError):
            stamps.append(None)
    return tuple(stamps)


class LocalModelReadiness:
    """Cache the current route's background model check.

    Calls and publications use the Qt scheduler. A replaced check is cancelled;
    at most one asset-verification worker runs at a time. The real provider
    remains responsible for revalidating assets before transcription.
    """

    def __init__(
        self, scheduler, status=_installed, *, changed=lambda: None, stamp=None
    ):
        self._scheduler = scheduler
        self._status = status
        self._changed = changed
        self._stamp = stamp
        self._key = None
        self._value = None
        self._generation = 0
        self._checking = False
        self._closed = False
        self._cancel = threading.Event()

    def invalidate(self):
        self._generation += 1
        self._key = None
        self._value = None
        self._cancel.set()

    def close(self):
        self._closed = True
        self.invalidate()

    def ready(self, model: str, device: str) -> bool | None:
        if self._closed:
            return False
        assets = self._stamp(model, device) if self._stamp else None
        key = (model, device, assets)
        if key != self._key:
            self.invalidate()
            self._key = key
        if self._value is None:
            self.recheck()
        return self._value

    def refresh_if_changed(self):
        if self._key is not None:
            previous = self._key
            self.ready(*previous[:2])
            if self._key != previous:
                self._changed()

    def recheck(self):
        if self._closed or self._key is None or self._checking:
            return
        model, device, _assets = self._key
        generation = self._generation
        cancel = threading.Event()
        self._cancel = cancel
        self._checking = True

        def check():
            try:
                value = self._status(model, device, cancel.is_set) is True
            except Exception:
                value = False
            self._scheduler.call_soon(lambda: self._finish(generation, value))

        self._scheduler.run_in_background(check)

    def _finish(self, generation, value):
        self._checking = False
        if not self._closed and generation == self._generation:
            self._value = value
        if not self._closed:
            self._changed()
