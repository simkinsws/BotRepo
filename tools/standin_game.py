"""Stand-in 'game' (separate process, like MapleStory): a 1366x768 window titled MSBotStandinGame showing real Forest
screenshots. argv: seconds_to_live start_frame step_s"""
import glob
import os
import sys
import time

import cv2
from PySide6.QtCore import QTimer
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

ROOT = r"C:\GIT\MapleStoryFarmingBot"; sys.path.insert(0, ROOT)
from msbot.capture import enable_dpi_awareness                           # noqa: E402

enable_dpi_awareness()
live, k0, step = float(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
TITLE = sys.argv[4] if len(sys.argv) > 4 else "MSBotStandinGame"
frames = [cv2.imread(f) for f in sorted(glob.glob(os.path.join(ROOT, "live_runs", "setup_forest_of_wisdom", "*.png")))]
app = QApplication([])


class Standin(QWidget):
    def __init__(self):
        super().__init__(); self.k = k0
        self.setWindowTitle(TITLE)
        dpr = self.devicePixelRatioF()
        self.setFixedSize(int(round(1366 / dpr)), int(round(768 / dpr)))

    def paintEvent(self, e):
        f = cv2.cvtColor(frames[self.k % len(frames)], cv2.COLOR_BGR2RGB)
        img = QImage(f.data, f.shape[1], f.shape[0], f.strides[0], QImage.Format.Format_RGB888).copy()
        pm = QPixmap.fromImage(img); pm.setDevicePixelRatio(self.devicePixelRatioF())
        QPainter(self).drawPixmap(0, 0, pm)

    def tick(self):
        if step > 0:
            self.k += 1; self.update()
        with open(os.path.join(os.path.dirname(__file__), "standin_frame.txt"), "w") as fh:
            fh.write(str(self.k % len(frames)))


g = Standin(); g.move(40, 40); g.show(); g.tick()
t = QTimer(); t.timeout.connect(g.tick)
if step > 0:
    t.start(int(step * 1000))
QTimer.singleShot(int(live * 1000), app.quit)
app.exec()
