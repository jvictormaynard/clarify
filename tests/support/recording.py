"""Recording fixtures for the Qt workflow tests."""

from workflows import SelectionDisposition


class Clipboard:
    def __init__(self):
        self.outputs = []

    def write_dictation_result(self, target, text):
        self.outputs.append((target, text))
        return SelectionDisposition.PASTED


class Config:
    def recording_usage_context(self, mode):
        return {"mode": mode}


class Statistics:
    def __init__(self):
        self.dictations = []

    def record_dictation(self, context, duration_seconds, result):
        self.dictations.append((context, duration_seconds, result))
