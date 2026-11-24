"""Alerts page: the phone alert channel (ntfy) and what triggers an alert.

Same classic methods: the channel field is the classic one (validated and saved by save_topic), 'Generate private
channel' = new_topic, 'Send test' = test_push. Nothing is sent until a channel is set."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from . import theme as T
from .components import Card, FlowButtons, Notice, button, icon_label, label, q
from .pages import FieldRow, Page

TRIGGERS = (("shield-alert", "Lie Detector on screen", "The bot stops at once and releases every key. Pass it by hand."),
            ("map-pin", "Wrong map or map not confirmed", "You left the map this setup belongs to (portal, town), or "
                                                          "the minimap is closed. The bot stops."))


class AlertsPage(Page):
    def __init__(self, classic, parent=None):
        super().__init__("Alerts", "When the bot needs you, it stops, beeps on this PC and - if you set a channel - "
                         "sends a push message to your phone.", parent)
        self.c = c = classic; f = c.farm
        # ---------------- phone channel
        ph = Card("Phone alerts", "smartphone")
        self.state = label("", "title"); ph.body.addWidget(self.state)
        self.channel = q.LineEdit(); self.channel.setPlaceholderText("empty = no phone alerts (PC beep only)")
        ph.body.addWidget(FieldRow("Channel name", self.channel, f.alert_topic.toolTip()))
        self.new_btn = button("Generate private channel", "key-round",
                              "Make a long random channel name nobody can guess, then subscribe to it in the ntfy app")
        self.test_btn = button("Send test", "send", "Send a test push to your phone now")
        ph.body.addWidget(FlowButtons([self.new_btn, self.test_btn]))
        steps = QVBoxLayout(); steps.setSpacing(T.SPACE_XS)
        for i, t in enumerate(("Install the free ntfy app on your phone (Android or iPhone).",
                               "Tap + (subscribe to topic) and type the channel name exactly.",
                               "Press Send test - your phone should show it within seconds."), 1):
            steps.addWidget(label(f"{i}.  {t}", "caption", wrap=True))
        ph.body.addLayout(steps)
        ph.body.addWidget(Notice("info", "Keep the channel name private: anyone who knows it can read your alerts. "
                                         "Only a short fixed text is sent - no account or personal data.", "info"))
        self.lay.addWidget(ph)
        # ---------------- triggers
        tr = Card("You are alerted when", "bell")
        for ic, title, text in TRIGGERS:
            r = QHBoxLayout(); r.setSpacing(T.SPACE_M)
            r.addWidget(icon_label(ic, T.WARNING, T.ICON_M), 0, Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout(); col.setSpacing(2)
            col.addWidget(label(title, "title")); col.addWidget(label(text, "caption", wrap=True))
            r.addLayout(col, 1); tr.body.addLayout(r)
        tr.body.addWidget(label("Safety stops (HP limit, fall, character lost, emergency stop) always beep on this PC.",
                                "faint", wrap=True))
        self.lay.addWidget(tr)
        self.finish()
        # ---------------- wiring (classic widgets / methods)
        self.channel.setText(f.alert_topic.text())
        self.channel.editingFinished.connect(self._save)
        self.new_btn.clicked.connect(f.new_topic)
        self.test_btn.clicked.connect(self._test)
        self.refresh()

    def _save(self):
        f = self.c.farm
        f.alert_topic.setText(self.channel.text().strip())
        return f.save_topic()

    def _test(self):
        if self._save():
            self.c.farm.test_push()

    def refresh(self):
        t = self.c.farm.alert_topic.text().strip()
        if not self.channel.hasFocus() and self.channel.text() != t:
            self.channel.setText(t)
        self.state.setText(f"On - channel {t}" if t else "Off - only the PC beeps")
        self.state.setStyleSheet(f"color: {T.SUCCESS if t else T.WARNING};")
        self.test_btn.setEnabled(bool(t))
