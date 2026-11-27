"""Qt answerer for msbot.confirmations: the same QMessageBox dialogs the controller used before phase 4."""
from PySide6.QtWidgets import QMessageBox


def qt_answerer(parent):
    def answer(req):
        if req.kind == "confirm":
            b = QMessageBox.question(parent, req.title, req.text)
            return True if b == QMessageBox.StandardButton.Yes else False if b == QMessageBox.StandardButton.No else None
        QMessageBox.warning(parent, req.title, req.text)
        return None
    return answer
