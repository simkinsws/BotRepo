"""msbot.ui.prompts (V1 React UI, 2026-12-07): the one way the application asks or tells the user something, and its
two presenters. FAIL CLOSED everywhere: a question has its "no" result unless the user gave an explicit, valid answer
in time. The React presenter is driven by a FAKE page (no Qt WebEngine): it waits in a nested Qt event loop.
The farm start's RequestBroker keeps its semantics through prompts.broker_answerer. Offline: offscreen Qt, no game,
no input."""
import json
import logging
import os
import threading
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from msbot.confirmations import RequestBroker  # noqa: E402
from msbot.ui import prompts as P  # noqa: E402
from msbot.ui import qt_requests as QR  # noqa: E402
from msbot.ui.shell.presenter import ReactPresenter  # noqa: E402

APP = QApplication.instance() or QApplication([])


class Scripted:
    """A presenter that returns scripted answers and records the prompts."""

    def __init__(self, *answers):
        self.answers, self.seen, self.notices = list(answers), [], []

    def present(self, p):
        self.seen.append(p)
        a = self.answers.pop(0) if self.answers else P.Answer("closed")
        if isinstance(a, Exception):
            raise a
        return a

    def notify(self, level, title, text):
        self.notices.append((level, title, text))


class _Active(unittest.TestCase):
    def use(self, presenter):
        P.register(presenter); self.addCleanup(P.unregister, presenter)
        return presenter


class TestApi(_Active):
    def test_prompts_are_validated_and_their_payload_is_the_contract(self):
        for bad in (dict(kind="popup"), dict(buttons=()), dict(buttons=(P.Button("a", "A"), P.Button("a", "B"))),
                    dict(buttons=(P.Button("a", "A", "loud"),)), dict(default_key="zz"),
                    dict(kind="text"), dict(input={"label": "x", "value": "", "max_len": 5})):
            kw = dict(kind="confirm", title="t", text="x", buttons=P.YES_NO); kw.update(bad)
            with self.assertRaises(ValueError, msg=bad):
                P.Prompt(**kw)
        p = P.Prompt("choice", "T", "body", (P.Button("save", "Save", "primary"), P.Button("c", "Cancel", "cancel")),
                     "save", timeout_s=5, parent=object())
        pay = p.payload()
        self.assertEqual(set(pay), {"id", "kind", "title", "text", "buttons", "default_key", "input", "timeout_s"})
        self.assertEqual(pay["buttons"][1], {"key": "c", "label": "Cancel", "role": "cancel"})
        json.dumps(pay)                                                   # JSON-safe; the parent is never sent
        self.assertEqual(p.cancel_key(), "c"); self.assertNotEqual(P.Prompt("info", "a", "b", P.OK_BUTTON).id, p.id)

    def test_a_question_is_no_unless_explicitly_answered(self):
        states = ("cancelled", "timeout", "closed", "busy", "undelivered", "error")
        for st in states:
            self.use(Scripted(P.Answer(st)))
            self.assertIsNone(P.ask("t", "x"), st); P.unregister(P.active())
            self.use(Scripted(P.Answer(st)))
            self.assertFalse(P.confirm("t", "x"), st); P.unregister(P.active())
            self.use(Scripted(P.Answer(st, "save")))
            self.assertIsNone(P.choice("t", "x", (P.Button("save", "Save", "primary"),)), st); P.unregister(P.active())
            self.use(Scripted(P.Answer(st, "ok", "name")))
            self.assertIsNone(P.text_input("t", "Name:"), st); P.unregister(P.active())
        s = self.use(Scripted(P.Answer("answered", "yes"), P.Answer("answered", "no"), P.Answer("answered", "maybe")))
        self.assertIs(P.ask("t", "x"), True); self.assertIs(P.ask("t", "x"), False); self.assertIsNone(P.ask("t", "x"))
        self.assertEqual([x.default_key for x in s.seen], ["no"] * 3)    # the page's default is the safe answer
        self.assertEqual(s.seen[0].timeout_s, P.DECISION_TIMEOUT_S)

    def test_text_input_and_choice(self):
        s = self.use(Scripted(P.Answer("answered", "ok", "ellinia"), P.Answer("answered", "ok", "x" * 11),
                              P.Answer("answered", "cancel", "typed"), P.Answer("answered", "discard")))
        self.assertEqual(P.text_input("New profile", "Name:", value="a"), "ellinia")
        self.assertIsNone(P.text_input("New profile", "Name:", max_len=10))      # longer than allowed: no
        self.assertIsNone(P.text_input("New profile", "Name:"))                  # Cancel
        self.assertEqual(s.seen[0].input, {"label": "Name:", "value": "a", "max_len": P.TEXT_MAX})
        self.assertEqual(P.choice("Change map", "?", (P.Button("save", "Save", "primary"),
                                                       P.Button("discard", "Discard", "destructive"))), "discard")

    def test_errors_are_contained(self):
        self.use(Scripted(RuntimeError("page gone"), "not an Answer", RuntimeError("x")))
        with self.assertLogs("msbot.ui.prompts", "ERROR"):
            self.assertFalse(P.confirm("t", "x"))
        with self.assertLogs("msbot.ui.prompts", "ERROR"):
            self.assertIsNone(P.choice("t", "x", P.OK_CANCEL))
        with self.assertLogs("msbot.ui.prompts", "ERROR"):
            P.warning("t", "a message never raises")

    def test_the_default_presenter_is_qt_and_register_restores_it(self):
        self.assertIsInstance(P.active(), QR.QtPresenter)
        s = Scripted(); P.register(s); self.assertIs(P.active(), s)
        P.unregister(Scripted()); self.assertIs(P.active(), s)              # only the registered one unregisters
        P.unregister(s); self.assertIsInstance(P.active(), QR.QtPresenter)

    def test_notify(self):
        s = self.use(Scripted())
        P.notify("loud", "T", "x"); P.notify("success", "T", "y")
        self.assertEqual(s.notices, [("info", "T", "x"), ("success", "T", "y")])
        s.notify = mock.Mock(side_effect=RuntimeError("x"))
        with self.assertLogs("msbot.ui.prompts", "ERROR"):
            P.notify("info", "T", "never raises")

    def test_native_message_is_not_shown_without_a_desktop(self):
        with self.assertLogs("msbot.ui.prompts", "ERROR") as lg:
            self.assertFalse(P.native_message("MS Farm Bot", "already running"))
        self.assertIn("already running", lg.output[0])


class TestQtPresenter(_Active):
    def test_messages_questions_text_and_choice_use_the_qt_dialogs(self):
        SB = QMessageBox.StandardButton
        with mock.patch.object(QR.QMessageBox, "warning") as w, mock.patch.object(QR.QMessageBox, "information") as i, \
                mock.patch.object(QR.QMessageBox, "critical") as c:
            P.warning("T", "w", "parent"); P.info("T", "i"); P.error("T", "e")
        w.assert_called_once_with("parent", "T", "w"); i.assert_called_once_with(None, "T", "i")
        c.assert_called_once_with(None, "T", "e")
        for button, want in ((SB.Yes, True), (SB.No, False), (SB.Escape, None)):
            with mock.patch.object(QR.QMessageBox, "question", return_value=button):
                self.assertIs(P.ask("T", "q"), want)
        with mock.patch.object(QR.QInputDialog, "getText", return_value=("ellinia", True)) as g:
            self.assertEqual(P.text_input("New profile", "Name:", parent="p"), "ellinia")
        g.assert_called_once_with("p", "New profile", "Name:")
        with mock.patch.object(QR.QInputDialog, "getText", return_value=("x", False)):
            self.assertIsNone(P.text_input("New profile", "Name:"))
        with mock.patch.object(QR.QMessageBox, "exec", lambda box: (box.clickedButton(), 0)[1]):
            self.assertIsNone(P.choice("T", "x", P.OK_CANCEL))             # closed without a button: None

    def test_the_farm_start_broker_keeps_its_semantics(self):
        """confirm True only for Yes; No / closed / error -> False; warn shows a box. Same dialogs as before."""
        SB = QMessageBox.StandardButton
        for button, want, state in ((SB.Yes, True, "yes"), (SB.No, False, "no"), (SB.Escape, False, "cancelled")):
            b = RequestBroker(P.broker_answerer("panel"))
            with mock.patch.object(QR.QMessageBox, "question", return_value=button) as q:
                self.assertIs(b.confirm("Movement only", "Start?"), want)
            self.assertEqual(b.history[-1].state, state); self.assertEqual(q.call_args[0][1:], ("Movement only", "Start?"))
        b = RequestBroker(P.broker_answerer("panel"))
        with mock.patch.object(QR.QMessageBox, "question", side_effect=RuntimeError("x")):
            with self.assertLogs("msbot.confirmations", "ERROR"):
                self.assertFalse(b.confirm("T", "x"))
        self.assertEqual(b.history[-1].state, "error")
        with mock.patch.object(QR.QMessageBox, "warning") as w:
            b.warn("Press START (capture) first.")
        w.assert_called_once(); self.assertEqual(b.history[-1].state, "shown")


class Page:
    """A fake page for the React presenter: records pushes; takes (or refuses) a prompt; answers later by a timer."""

    def __init__(self, take=True):
        self.pushed, self.take, self.delivered = [], take, []

    def push(self, channel, payload):
        self.pushed.append((channel, payload))

    def deliver(self, channel, payload, done):
        self.delivered.append((channel, payload))
        QTimer.singleShot(0, lambda: done(self.take))

    def closed(self):
        return [p for c, p in self.pushed if c == "prompt_closed"]


class TestReactPresenter(_Active):
    def setUp(self):
        self.page = Page()
        self.r = self.use(ReactPresenter(self.page.push, self.page.deliver, lambda: True))

    def later(self, ms, fn):
        QTimer.singleShot(ms, fn)

    def test_the_page_answers_the_one_open_prompt(self):
        refusals = []

        def page_answers():
            pid = self.r.pending.id
            refusals.extend([self.r.answer(pid + 1, "yes"), self.r.answer(pid, "maybe"), self.r.answer(pid, "yes", "t")])
            refusals.append(self.r.answer(pid, "yes"))
        self.later(20, page_answers)
        self.assertIs(P.confirm("Movement only", "Start?"), True)
        self.assertEqual(refusals[:3], ["no open question with this id", "not an answer to this question",
                                        "this question takes no text"])
        self.assertIsNone(refusals[3])
        (ch, pay), = self.page.delivered
        self.assertEqual((ch, pay["kind"], pay["default_key"]), ("prompt", "confirm", "no"))
        self.assertEqual(self.page.closed(), [{"id": pay["id"], "state": "answered"}])
        self.assertIsNone(self.r.pending)
        self.assertEqual(self.r.answer(pay["id"], "yes"), "no open question with this id")   # stale afterwards

    def test_dismissed_timed_out_closed_and_refused_prompts_are_no(self):
        self.later(20, lambda: self.r.answer(self.r.pending.id, None))
        self.assertFalse(P.confirm("T", "x"))
        self.assertIsNone(P.ask("T", "x", timeout_s=0.05))                 # nobody answers: timeout
        self.assertEqual([c["state"] for c in self.page.closed()], ["cancelled", "timeout"])
        self.page.take = False                                              # the page's __msbotPush did not take it
        self.assertFalse(P.confirm("T", "x"))
        self.assertEqual(self.page.closed()[-1]["state"], "undelivered")
        self.page.take = True
        self.later(20, self.r.close)                                        # the shell closes while it is open
        self.assertFalse(P.confirm("T", "x")); self.assertEqual(self.page.closed()[-1]["state"], "closed")
        n = len(self.page.delivered)
        self.assertFalse(P.confirm("T", "x")); self.assertEqual(len(self.page.delivered), n)   # closed: never shown

    def test_text_prompts(self):
        def answer():
            pid = self.r.pending.id
            self.bad = [self.r.answer(pid, "ok"), self.r.answer(pid, "ok", "x" * 11), self.r.answer(pid, "ok", 5)]
            self.r.answer(pid, "ok", "ellinia")
        self.later(20, answer)
        self.assertEqual(P.text_input("New profile", "Name:", max_len=10), "ellinia")
        self.assertTrue(all(self.bad))
        self.later(20, lambda: self.r.answer(self.r.pending.id, "cancel", None))
        self.assertIsNone(P.text_input("New profile", "Name:"))

    def test_one_prompt_at_a_time(self):
        inner = {}

        def nested():
            inner["q"] = P.confirm("Another", "question")                  # asked while one is open: not asked
            P.warning("Saved", "a message becomes a notice")
            self.r.answer(self.r.pending.id, "yes")
        self.later(20, nested)
        self.assertTrue(P.confirm("First", "?"))
        self.assertIs(inner["q"], False)
        self.assertEqual([c for c, _ in self.page.pushed if c == "notify"], ["notify"])
        self.assertEqual(len(self.page.delivered), 1)
        self.assertEqual([h[3] for h in self.r.history], ["busy", "busy", "answered"])

    def test_not_ready_other_thread_and_errors(self):
        r2 = ReactPresenter(self.page.push, self.page.deliver, lambda: False)
        self.assertEqual(r2.present(P.Prompt("confirm", "T", "x", P.YES_NO, "no")).state, "undelivered")
        out = {}
        t = threading.Thread(target=lambda: out.update(a=self.r.present(P.Prompt("confirm", "T", "x", P.YES_NO))))
        with self.assertLogs("msbot.ui.prompts", "ERROR"):
            t.start(); t.join(5)
        self.assertEqual(out["a"].state, "error")
        r3 = ReactPresenter(self.page.push, mock.Mock(side_effect=RuntimeError("page gone")), lambda: True)
        with self.assertLogs("msbot.ui.prompts", "ERROR"):
            self.assertEqual(r3.present(P.Prompt("confirm", "T", "x", P.YES_NO)).state, "error")
        self.assertIsNone(r3.pending)

    def test_the_farm_start_broker_through_the_page(self):
        b = RequestBroker(P.broker_answerer("panel"))
        self.later(20, lambda: self.r.answer(self.r.pending.id, "yes"))
        self.assertTrue(b.confirm("Movement only", "Start?")); self.assertEqual(b.history[-1].state, "yes")
        self.later(20, lambda: self.r.answer(self.r.pending.id, "no"))
        self.assertFalse(b.confirm("Movement only", "Start?")); self.assertEqual(b.history[-1].state, "no")
        self.assertEqual(self.page.delivered[-1][1]["timeout_s"], b.confirm_timeout_s)
        self.page.take = False
        self.assertFalse(b.confirm("Movement only", "Start?")); self.assertEqual(b.history[-1].state, "cancelled")
        self.page.take = True
        self.later(20, lambda: self.r.answer(self.r.pending.id, "ok"))
        b.warn("Press START (capture) first."); self.assertEqual(b.history[-1].state, "shown")
        self.assertEqual(self.page.delivered[-1][1]["kind"], "warning")


if __name__ == "__main__":
    logging.basicConfig()
    unittest.main()
