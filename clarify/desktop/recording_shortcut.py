"""Interpret desktop recording shortcut edges on the Qt thread."""

import math
import time

from PySide6.QtCore import QObject, QTimer, Qt, Signal


class RecordingShortcut(QObject):
    DOUBLE_TAP_SECONDS = 0.5
    changed = Signal()
    locked = Signal()

    def __init__(self, dispatch, *, clock=time.monotonic, parent=None):
        super().__init__(parent)
        self._dispatch = dispatch
        self._clock = clock
        self._timer = QTimer(self, singleShot=True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self.expire)
        self._deadline = None
        self.reset()

    def reset(self):
        was_active = self.active
        self._timer.stop()
        self._deadline = None
        self._released = False
        self._locked = False
        self._modifier_pressed_at = None
        if was_active:
            self.changed.emit()

    @property
    def active(self):
        return self._deadline is not None

    def handle(self, action):
        if action == "recording_shortcut_modifier_down":
            self._modifier_pressed_at = self._clock()
            if self._released and self._modifier_pressed_at < self._deadline:
                # The native adapter still needs to distinguish this press
                # from an ordinary chord that uses the same modifier.
                self._timer.stop()
            return True
        if action == "recording_shortcut_modifier_cancel":
            self._modifier_pressed_at = None
            return self.expire()
        if action == "recording_hold_press":
            return self._press()
        if action == "recording_hold_release":
            return self._release()
        if action == "recording_shortcut_tap":
            self._press()
            return self._release()
        if action == "escape":
            self.reset()
        return self._dispatch(action)

    def interrupt(self):
        active = self.active
        action = (
            "recording_hold_discard" if self._released else "recording_hold_release"
        )
        self.reset()
        if active:
            self._dispatch(action)

    def _press(self):
        pressed_at, self._modifier_pressed_at = self._modifier_pressed_at, None
        if pressed_at is None:
            pressed_at = self._clock()
        if self._locked:
            self.reset()
            return self._dispatch("recording_hold_release")
        if self._released:
            if pressed_at < self._deadline:
                self._timer.stop()
                self._released = False
                self._locked = True
                if self._dispatch("recording_hold_lock"):
                    self.locked.emit()
                    return True
                self.reset()
            self.expire()
        if self._deadline is not None:
            return True
        self._deadline = pressed_at + self.DOUBLE_TAP_SECONDS
        accepted = self._dispatch("recording_hold_press")
        if accepted:
            self.changed.emit()
        else:
            self.reset()
        return accepted

    def _release(self):
        if self._deadline is None or self._locked or self._released:
            return False
        if self._clock() >= self._deadline:
            self.reset()
            return self._dispatch("recording_hold_release")
        self._released = True
        self._schedule_expiry()
        return True

    def _schedule_expiry(self):
        self._timer.start(max(1, math.ceil((self._deadline - self._clock()) * 1000)))

    def expire(self):
        if not self._released:
            return False
        if (
            self._modifier_pressed_at is not None
            and self._modifier_pressed_at < self._deadline
        ):
            return False
        if self._clock() < self._deadline:
            self._schedule_expiry()
            return False
        self.reset()
        return self._dispatch("recording_hold_discard")
