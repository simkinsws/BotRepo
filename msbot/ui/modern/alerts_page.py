"""Alerts page: the phone alert channel (ntfy) and what triggers an alert.

The channel field is the classic one (validated and saved by save_topic); 'Generate private channel' = new_topic.
'Send test' sends the same test push as the classic Test button (farm.push, same text) but in the background, with
the result shown inline instead of a pop-up. Nothing is sent until a channel is set."""
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout

from ...branding import PRODUCT_NAME
from . import theme as T
from .components import Card, Collapsible, FlowButtons, Notice, button, icon_label, label, q
from .pages import FieldRow, Page

TRIGGERS = (("shield-alert", "Lie Detector on screen", "The bot stops at once and releases every key. Pass it by hand."),
            ("map-pin", "Wrong map or map not confirmed", "You left the map this setup belongs to (portal, town), or "
                                                          "the minimap is closed. The bot stops."))
STEPS = ("Install the free ntfy app on your phone (Android or iPhone).",
         "Tap + (subscribe to topic) and type the channel name exactly - use Copy to avoid typos.",
         "Press Send test - your phone should show it within seconds.")


class AlertsPage(Page):
    def __init__(self, classic, parent=None):
        super().__init__("Alerts", "When the bot needs you, it stops, beeps on this PC and - if you set a channel - "
                         "sends a push message to your phone.", parent)
        self.c = c = classic; f = c.farm
        # ---------------- phone channel
        ph = Card("Phone alerts", "smartphone")
        self.state = label("", "title"); ph.body.addWidget(self.state)
        self.channel = q.PasswordLineEdit()                      # masked: the name is the only key to your alerts
        self.channel.setPlaceholderText("empty = no phone alerts (PC beep only)")
        ph.body.addWidget(FieldRow("Channel name", self.channel,
                                   "Your private ntfy channel. Hidden by default - the eye shows it.",
                                   help="Anyone who knows this name can read your alerts, so it is hidden."))
        self.new_btn = button("Generate private channel", "key-round",
                              "Make a long random channel name nobody can guess, then subscribe to it in the ntfy app")
        self.copy_btn = button("Copy", "copy", "Copy the channel name, to paste it into the ntfy app")
        self.test_btn = button("Send test", "send", "Send a test push to your phone now", primary=True)
        ph.body.addWidget(FlowButtons([self.test_btn, self.copy_btn, self.new_btn]))
        self.feedback = Notice("info", "", "info"); self.feedback.hide(); ph.body.addWidget(self.feedback)
        self.lay.addWidget(ph)
        # ---------------- setup steps (collapsible)
        self.steps = Collapsible("How to set up the ntfy app (3 steps)", "smartphone",
                                 "Step-by-step: get alerts on your phone")
        for i, t in enumerate(STEPS, 1):
            self.steps.body.addWidget(label(f"{i}.  {t}", wrap=True))
        self.steps.body.addWidget(label("Only a short fixed text is sent - no account, no personal data.", "caption",
                                        wrap=True))
        self.lay.addWidget(self.steps)
        # ---------------- triggers
        tr = Card("You are alerted when", "bell")
        for ic, title, text in TRIGGERS:
            r = QHBoxLayout(); r.setSpacing(T.SPACE_M)
            r.addWidget(icon_label(ic, T.WARNING, T.ICON_M), 0, Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout(); col.setSpacing(2)
            col.addWidget(label(title, "title")); col.addWidget(label(text, "caption", wrap=True))
            r.addLayout(col, 1); tr.body.addLayout(r)
        tr.body.addWidget(label("Safety stops (HP limit, fall, character lost, emergency stop) always beep on this PC.",
                                "caption", wrap=True))
        self.lay.addWidget(tr)
        self.finish()
        # ---------------- wiring
        self.channel.setText(f.alert_topic.text())
        self.channel.editingFinished.connect(self._save)
        self.new_btn.clicked.connect(f.new_topic)
        self.copy_btn.clicked.connect(self.copy)
        self.test_btn.clicked.connect(self.send_test)
        self._result = None; self._poll = QTimer(self); self._poll.timeout.connect(self._check_result)
        self.refresh()

    # ---------------------------------------------------------------- actions
    def _save(self):
        f = self.c.farm
        f.alert_topic.setText(self.channel.text().strip())
        return f.save_topic()

    def _show(self, tone, text):
        from .components import TONE, tint
        col = TONE[tone]
        self.feedback.setStyleSheet(f"QFrame#notice {{ background: {tint(col, 0.12)}; border: 1px solid {tint(col, 0.45)}; "
                                    f"border-radius: {T.RADIUS_CONTROL}px; }}")
        self.feedback.text.setText(text); self.feedback.text.setStyleSheet(f"color: {col}; font-weight: 600;")
        self.feedback.show()

    def copy(self):
        QGuiApplication.clipboard().setText(self.c.farm.alert_topic.text().strip())
        self._show("ok", "Channel name copied - paste it into the ntfy app.")

    def send_test(self):
        """Same push as the classic Test (farm.push, same text), in the background; the result shows inline."""
        if not self._save():
            return False
        t = self.c.farm.alert_topic.text().strip()
        if not t:
            self._show("warn", "Set a channel name first (or press Generate private channel)."); return False
        self.test_btn.setEnabled(False); self._show("info", "Sending test notification...")
        self._result = None
        push = self.c.farm.push

        def run():
            self._result = push(t, f"{PRODUCT_NAME} test", "Test alert - phone alerts work.", priority="default", wait=True)
        threading.Thread(target=run, daemon=True, name="test-push").start()
        self._poll.start(150)
        return True

    def _check_result(self):
        if self._result is None:
            return
        self._poll.stop(); ok, detail = self._result
        self._show("ok" if ok else "bad", "Test sent - your phone should show it now." if ok else
                   f"Sending failed ({detail}). Check your internet connection and the channel name.")
        self.test_btn.setEnabled(True)

    def refresh(self):
        t = self.c.farm.alert_topic.text().strip()
        if not self.channel.hasFocus() and self.channel.text() != t:
            self.channel.setText(t)
        self.state.setText("On - phone alerts are set up" if t else "Off - only the PC beeps")
        self.state.setStyleSheet(f"color: {T.SUCCESS if t else T.WARNING};")
        if not self._poll.isActive():
            self.test_btn.setEnabled(bool(t))
        self.copy_btn.setEnabled(bool(t))
