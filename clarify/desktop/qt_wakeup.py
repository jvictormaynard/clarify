"""Coalesce worker notifications without handing workers the Qt owner."""

from threading import Lock

from PySide6.QtCore import QObject, Qt, Signal, Slot


class _Relay(QObject):
    requested = Signal()
    ready = Signal()

    def __init__(self, owner, drain):
        super().__init__(owner)
        self.lock = Lock()
        self.pending = False
        self.requested.connect(self._deliver, Qt.ConnectionType.QueuedConnection)
        self.ready.connect(drain)

    @Slot()
    def _deliver(self):
        # A post during the drain must be able to schedule another delivery.
        with self.lock:
            self.pending = False
        self.ready.emit()


def queued_wakeup(owner, drain):
    relay = _Relay(owner, drain)
    lock = relay.lock

    def notify():
        with lock:
            if relay is not None and not relay.pending:
                relay.pending = True
                relay.requested.emit()

    def close():
        nonlocal relay
        with lock:
            relay = None

    # Qt emits destroyed before deleting children. Finish any concurrent
    # emit and detach the relay while its C++ object is still alive.
    owner.destroyed.connect(close, Qt.ConnectionType.DirectConnection)
    return notify
