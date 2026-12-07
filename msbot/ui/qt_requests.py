"""Qt presenter for msbot.ui.prompts and Qt answerer for msbot.confirmations: the same QMessageBox / QInputDialog
dialogs the controller used before. The DEFAULT presenter (developer windows, tests); the React shell registers its
own (msbot/ui/shell/presenter.py) for the customer interface."""
import logging

from PySide6.QtWidgets import QInputDialog, QMessageBox

from .prompts import Answer

log = logging.getLogger("msbot.ui.prompts")


def qt_answerer(parent):
    """msbot.confirmations answerer: confirm -> True (Yes) / False (No) / None (closed); warn -> a warning box."""
    def answer(req):
        from PySide6.QtWidgets import QApplication
        owner = QApplication.activeWindow() or parent            # on top of the window in use
        if req.kind == "confirm":
            b = QMessageBox.question(owner, req.title, req.text)
            return True if b == QMessageBox.StandardButton.Yes else False if b == QMessageBox.StandardButton.No else None
        QMessageBox.warning(owner, req.title, req.text)
        return None
    return answer


class QtPresenter:
    """msbot.ui.prompts presenter: native-looking Qt dialogs, modal over the prompt's parent."""
    MESSAGE = {"info": "information", "warning": "warning", "error": "critical"}
    ROLE = {"primary": QMessageBox.ButtonRole.AcceptRole, "secondary": QMessageBox.ButtonRole.ActionRole,
            "destructive": QMessageBox.ButtonRole.DestructiveRole, "cancel": QMessageBox.ButtonRole.RejectRole}

    def present(self, p):
        if p.kind in self.MESSAGE:
            getattr(QMessageBox, self.MESSAGE[p.kind])(p.parent, p.title, p.text)
            return Answer("answered", "ok")
        if p.kind == "confirm":
            b = QMessageBox.question(p.parent, p.title, p.text)
            return (Answer("answered", "yes") if b == QMessageBox.StandardButton.Yes else
                    Answer("answered", "no") if b == QMessageBox.StandardButton.No else Answer("cancelled"))
        if p.kind == "text":
            inp = p.input
            text, ok = (QInputDialog.getText(p.parent, p.title, inp["label"], text=inp["value"]) if inp["value"]
                        else QInputDialog.getText(p.parent, p.title, inp["label"]))
            if not ok:
                return Answer("cancelled")
            return Answer("answered", "ok", text) if len(text) <= inp["max_len"] else Answer("cancelled")
        box = QMessageBox(p.parent)                                # choice: one button per key
        box.setWindowTitle(p.title); box.setText(p.text); box.setIcon(QMessageBox.Icon.Question)
        made = {box.addButton(b.label, self.ROLE[b.role]): b.key for b in p.buttons}
        default = next((w for w, k in made.items() if k == p.default_key), None)
        if default is not None:
            box.setDefaultButton(default)
        cancel = next((w for w, k in made.items() if k == p.cancel_key()), None)
        if cancel is not None:
            box.setEscapeButton(cancel)
        box.exec()
        key = made.get(box.clickedButton())
        box.deleteLater()
        return Answer("answered", key) if key is not None else Answer("cancelled")

    def notify(self, level, title, text):
        log.info("notice (%s) %s: %s", level, title, text)        # the developer windows show it in their log

    def answer_request(self, req, parent):
        return qt_answerer(parent)(req)
