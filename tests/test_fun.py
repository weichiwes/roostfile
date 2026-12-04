"""The motion helpers survive animations that have already finished and deleted themselves."""
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".vendor"), str(ROOT)]
from PySide6.QtWidgets import QApplication, QWidget

import fun


class FinishedAnimationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def settle(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def test_a_second_toast_after_the_first_has_finished_animating(self):
        host = QWidget()
        host.resize(600, 400)
        host.show()
        self.addCleanup(host.close)
        fun.set_reduced(False)
        fun.toast(host, "first", 1)
        self.settle(0.6)  # The rise has finished, and its animation has deleted itself.
        fun.toast(host, "second", 1)  # Used to raise "Internal C++ object already deleted".
        self.settle(0.1)

    def test_stop_accepts_none_finished_and_running(self):
        host = QWidget()
        fun.stop(None)
        finished = fun.tween(host, 10, lambda x: None)
        self.settle(0.2)
        fun.stop(finished)
        running = fun.tween(host, 5000, lambda x: None)
        fun.stop(running)


if __name__ == "__main__":
    unittest.main()
