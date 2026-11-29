"""Offscreen screenshot of the study demo window, for checking pages without a screen.
Run with QT_QPA_PLATFORM=offscreen.
usage: shot.py OUT.png [python statements run with w=window] [wait_ms]
"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]
import desktop_app as ui
from study_demo import prepare_study_demo
out = sys.argv[1]; action = sys.argv[2] if len(sys.argv) > 2 else ""; wait = int(sys.argv[3]) if len(sys.argv) > 3 else 1500
app = ui.QApplication(sys.argv[:1]); app.setStyle("Fusion"); app.setStyleSheet(ui.STYLE)
prepare_study_demo(ui.BASE, "zh")
w = ui.ArchiveWindow(demo="study", language_override="zh")
w.setAttribute(ui.Qt.WA_DontShowOnScreen, True); w.resize(1440, 900); w.show()
def go():
    if action:
        exec(action, {"w": w, "ui": ui})
    ui.QTimer.singleShot(wait, snap)
def snap():
    w.grab().save(out); print("saved", out); app.quit()
ui.QTimer.singleShot(800, go)
app.exec()
