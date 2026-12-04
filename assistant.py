"""Roo, the small desktop assistant: a drop target with a bit of life in it.

She is the puppet in character.py, and any picture can replace her. Hops and
bounces apply to every look, so a person's own image feels alive too; Roo sways,
breathes and works on her own. Name a folder's pictures idle, excited, working
and happy to give each mood its own.
"""
from __future__ import annotations

import math
import random
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QMovie, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QWidget

from character import Puppet, Rig
from core import _assert_local_path
from pages import image_reader
import roo_props
import theme

MOODS = ("idle", "excited", "working", "happy")
# Her size is a share of the height of the screen she is on, so she looks the same on every screen.
# Medium on a 1440-pixel screen at 125% scaling (1152 logical pixels tall) is 144.
SIZES = {"small": .094, "medium": .125, "large": .167}
SIDE_LIMITS = (64, 360)  # Logical pixels, for unusually small or large screens.
SLIM = .62  # Roo's window is this share of a picture's width: she is tall and narrow.
FIGURE = 1.08  # Her height, as a share of the size.
MAX_IMAGE_BYTES = 20 * 1024 * 1024
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
FRAME_MS = 33
# What she gets up to on her own, and for how many seconds.
PASTIMES = {"reading": 24, "tea": 14}
PLAY_AFTER = (15, 40)  # Seconds between one thing and the next.
NAP_AFTER = 10 * 60  # Seconds nobody has touched her.
BUBBLE_WIDTH = 340


def side_for(screen_height, name):
    """Her size in logical pixels on a screen this many logical pixels tall."""
    low, high = SIDE_LIMITS
    return round(min(max(SIZES.get(name, SIZES["medium"]) * screen_height, low), high))


def readable_image(path) -> bool:
    """Decodes it, because a file can start like a picture and still have nothing in it."""
    try:
        path = _assert_local_path(path)
        return path.suffix.lower() in IMAGE_TYPES and path.is_file() and path.stat().st_size <= MAX_IMAGE_BYTES and not image_reader(path).read().isNull()
    except (OSError, ValueError):
        return False


def install_image(source, folder):
    """Keeps a copy, so the look survives the original being moved. False if it is not usable."""
    if not readable_image(source):
        return False
    picture = Path(source).read_bytes()  # It may be the picture already in use.
    clear_images(folder)
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / f"idle{Path(source).suffix.lower()}").write_bytes(picture)
    return True


def clear_spot(home: QRect, zones, area: QRect, gap=12) -> QPoint:
    """Where Roo stands so she covers none of the zones: her own spot when it is clear,
    otherwise the nearest clear spot on the screen, found by stepping just past the zones she covers.

    `zones` are rectangles to keep uncovered, with `gap` pixels kept round each. If nothing on the screen is clear,
    she stays at her own spot rather than wander off.
    """
    zones = [zone.adjusted(-gap, -gap, gap, gap) for zone in zones if not zone.isEmpty()]

    def on_screen(rect):
        x = max(area.left(), min(rect.x(), area.right() + 1 - rect.width()))
        y = max(area.top(), min(rect.y(), area.bottom() + 1 - rect.height()))
        return QRect(x, y, rect.width(), rect.height())

    def clear(rect):
        return not any(rect.intersects(zone) for zone in zones)

    home = on_screen(home)
    if clear(home):
        return home.topLeft()
    seen, frontier, found = {(home.x(), home.y())}, [home], []
    for _ in range(4):  # Up past the preview's bottom row, then past the path above it, and so on.
        later = []
        for rect in frontier:
            for zone in zones:
                if not rect.intersects(zone):
                    continue
                for x, y in ((rect.x(), zone.top() - rect.height()), (zone.left() - rect.width(), rect.y()),
                             (zone.right() + 1, rect.y()), (rect.x(), zone.bottom() + 1)):
                    spot = on_screen(QRect(x, y, rect.width(), rect.height()))
                    if (spot.x(), spot.y()) in seen:
                        continue
                    seen.add((spot.x(), spot.y()))
                    (found if clear(spot) else later).append(spot)
        if found:
            break
        frontier = later
    if not found:
        return home.topLeft()
    return min(found, key=lambda spot: (spot.topLeft() - home.topLeft()).manhattanLength()).topLeft()


def install_image_set(source, folder):
    """Copies idle, excited, working and happy pictures from a folder. Returns how many it found."""
    found = [path for path in Path(source).iterdir() if path.stem.casefold() in MOODS and readable_image(path)]
    if not found:
        return 0
    pictures = {f"{path.stem.casefold()}{path.suffix.lower()}": path.read_bytes() for path in found}
    clear_images(folder)
    Path(folder).mkdir(parents=True, exist_ok=True)
    for name, picture in pictures.items():
        (Path(folder) / name).write_bytes(picture)
    return len(pictures)


def clear_images(folder):
    shutil.rmtree(folder, ignore_errors=True)


class Bubble(QFrame):
    """What Roo has to say, beside it. Never takes the keyboard."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 8, 14, 8)
        self.text = QLabel()
        self.text.setTextFormat(Qt.PlainText)
        self.apply_theme()
        self.text.setWordWrap(True)
        row.addWidget(self.text)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def apply_theme(self):
        """The words take the palette's ink; the bubble itself is painted from it each time."""
        self.text.setStyleSheet(f"color:{theme.TEXT}; font-size:13px; background:transparent;")
        self.update()

    def say(self, text, anchor: QRectF, seconds=5):
        self.apply_theme()
        self.text.setText(text)
        # Left to itself a wrapping label breaks short sentences well before it runs out of room.
        self.text.setFixedWidth(min(BUBBLE_WIDTH, self.text.fontMetrics().horizontalAdvance(text) + 2))
        self.text.setFixedHeight(self.text.heightForWidth(self.text.width()))
        self.adjustSize()
        screen = (QApplication.screenAt(anchor.center().toPoint()) or QApplication.primaryScreen()).availableGeometry()
        x = min(max(screen.left() + 8, int(anchor.center().x() - self.width() / 2)), screen.right() - self.width() - 8)
        y = int(anchor.top()) - self.height() - 6
        self.move(x, y if y > screen.top() else int(anchor.bottom()) + 6)
        self.show()
        self.timer.start(seconds * 1000)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(theme.BG))
        painter.setPen(QPen(QColor(theme.HAIRLINE_STRONG), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)


class Assistant(QWidget):
    clicked = Signal()
    dropped = Signal(list)
    menu_requested = Signal(QPoint)
    moved = Signal(QPoint)

    def __init__(self, images_folder, size="medium", reduced_motion=False):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setAcceptDrops(True)
        self.setToolTip("")
        self.images_folder = Path(images_folder)
        self.mood = "idle"
        self.puppet = Puppet()
        self.rig = Rig(reduced_motion)
        self.frame = 0
        self.hop = 0.0
        self.pressed_at = None
        self.travelled = False
        self.lifting = False
        self.margin = QPoint(0, 0)  # While she is held her window grows, so she can swing.
        self.grip = QPoint(0, 0)
        self.pull = 0.0
        self.last_x = 0
        self.after_lift = "idle"
        self.plays = True
        self.pinned = False
        self.last_touch = 0
        self.last_pastime = ""
        self.next_play = random.uniform(*PLAY_AFTER) * 1000 / FRAME_MS
        self.setCursor(Qt.OpenHandCursor)
        self.pictures = {}
        self.movies = {}
        self.bubble = Bubble()
        self.props = ()  # What a module asked her to wear or hold (roo_props.PROPS). None at all by default.
        self.cheer_until = 0.0  # Pom-poms out and bouncing for a moment, asked or not.
        self.hat_until = 0.0  # The hat stays on a while after it lands, whatever was asked.
        self.hat_dropped = 0.0
        self.celebration = None
        self.size_name = "medium"
        self.sized = side_for(600, "medium")
        self.load_images()
        self.set_size(size)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(FRAME_MS)
        self.mood_timer = QTimer(self)
        self.mood_timer.setSingleShot(True)
        self.mood_timer.timeout.connect(lambda: self.set_mood("idle"))

    @property
    def reduced_motion(self):
        return self.rig.reduced_motion

    @reduced_motion.setter
    def reduced_motion(self, value):
        self.rig.reduced_motion = value

    def set_size(self, name):
        self.size_name = name if name in SIZES else "medium"
        screen = self.screen() or QApplication.primaryScreen()
        self.sized = side_for(screen.geometry().height(), self.size_name)
        self.setFixedSize(self.base_width(), round(self.sized * 1.25))

    def base_width(self):
        return self.sized if self.custom else round(self.sized * SLIM)

    def moveEvent(self, event):
        """Carried to another screen, she takes that screen's size."""
        screen = self.screen() or QApplication.primaryScreen()
        if not self.lifting and side_for(screen.geometry().height(), self.size_name) != self.sized:
            self.set_size(self.size_name)
        super().moveEvent(event)

    def release_images(self):
        """A playing GIF keeps its file open, and Windows will not replace an open file."""
        for movie in self.movies.values():
            movie.stop()
            movie.setFileName("")
        self.pictures, self.movies = {}, {}

    def load_images(self):
        self.release_images()
        for path in sorted(self.images_folder.iterdir()) if self.images_folder.is_dir() else ():
            if path.stem not in MOODS or not readable_image(path):
                continue
            if path.suffix.lower() == ".gif":
                movie = QMovie(str(path))
                movie.start()
                self.movies[path.stem] = movie
            else:
                self.pictures[path.stem] = QPixmap(str(path))
        if not self.lifting:
            self.set_size(self.size_name)  # A picture takes a wider window than Roo.

    @property
    def custom(self):
        return bool(self.pictures or self.movies)

    def picture(self):
        """The image for this mood, falling back to the main one."""
        for mood in (self.mood, "idle", *MOODS):
            if mood in self.movies:
                return self.movies[mood].currentPixmap()
            if mood in self.pictures:
                return self.pictures[mood]
        return None

    def set_mood(self, mood, seconds=0):
        if self.lifting and mood != "dangling":
            self.after_lift = mood  # She can only hang there until she is put down.
            return
        self.mood = mood
        self.mood_timer.stop()
        if seconds:
            self.mood_timer.start(seconds * 1000)
        if mood in ("happy", "greeting"):
            self.hop = 1.0
        if self.reduced_motion:
            self.rig.step(0, mood)
        self.update()

    def set_props(self, props):
        props = tuple(name for name in roo_props.PROPS if name in set(props or ()))
        if props != self.props:
            self.props = props
            self.update()

    def shown_props(self):
        now = time.monotonic()
        props = set(self.props)
        if now < self.cheer_until:
            props.add("cheer")
        if now < self.hat_until:
            props.add("hat")
        return tuple(name for name in roo_props.PROPS if name in props)

    def hat_drop(self):
        """0 when the hat is on her head, up to 1 while it is still falling onto it."""
        if self.reduced_motion or not self.hat_dropped:
            return 0.0
        x = (time.monotonic() - self.hat_dropped) / .55
        if x >= 1:
            return 0.0
        # Falls, lands, bounces once.
        return (1 - x / .7) ** 2 if x < .7 else math.sin((x - .7) / .3 * math.pi) * .08

    def drop_hat(self, keep=12):
        """The hat falls onto her head, the end of a celebration."""
        self.hat_dropped = time.monotonic()
        self.hat_until = time.monotonic() + keep
        self.update()

    def celebrate(self, kind):
        """A golden scroll and fireworks ("landed"), or a quick pom-pom bounce ("cheer"), in a see-through window around her."""
        if not self.isVisible():
            return None
        if self.celebration is not None:
            try:
                self.celebration.close()
            except RuntimeError:  # Already gone.
                pass
        if kind == "landed":
            self.set_mood("excited", 3)
        else:
            self.cheer_until = time.monotonic() + 1.4
            self.set_mood("happy", 2)
        self.celebration = roo_props.Celebration(self.geometry(), kind, self.drop_hat if kind == "landed" else None).start()
        self.celebration.destroyed.connect(lambda *args: setattr(self, "celebration", None))
        return self.celebration

    def say(self, text, seconds=5):
        if self.isVisible():  # Hidden for a game or a presentation, so it keeps quiet too.
            self.bubble.say(text, QRectF(self.geometry()), seconds)

    def tick(self):
        if not self.isVisible():
            return
        self.frame += 1
        if self.lifting and not QApplication.mouseButtons() & Qt.LeftButton:
            self.pressed_at = None  # The release went elsewhere, such as during Alt Tab. She must not hang there.
            self.put_down()
        if not self.reduced_motion and random.random() < .0008:
            self.hop = 1.0
        self.hop = max(0.0, self.hop - .03)
        self.pull += ((self.x() - self.last_x) * 1000 / FRAME_MS - self.pull) * .35 if self.lifting else -self.pull
        self.last_x = self.x()
        pose = self.rig.step(FRAME_MS / 1000, self.mood, self.pull)
        self.maybe_play()
        # Sitting still needs few frames, and this runs all day.
        calm = self.mood == "idle" or self.mood in PASTIMES or self.mood == "napping"
        moving_props = self.hat_drop() or time.monotonic() < self.cheer_until
        if not calm or self.hop or pose.mix < 1 or pose.shut or moving_props or not self.frame % 2:
            self.update()

    def maybe_play(self):
        """Left alone, she finds something to do where she stands. This is a timer: it watches nothing."""
        if self.mood != "idle" or not self.plays or self.custom or self.reduced_motion or self.frame < self.next_play:
            return
        if (self.frame - self.last_touch) * FRAME_MS / 1000 > NAP_AFTER:
            self.set_mood("napping")
            return
        self.last_pastime = random.choice([name for name in PASTIMES if name != self.last_pastime])
        seconds = PASTIMES[self.last_pastime]
        self.set_mood(self.last_pastime, seconds)
        self.next_play = self.frame + (seconds + random.uniform(*PLAY_AFTER)) * 1000 / FRAME_MS

    def touched(self):
        """Someone has noticed her, so she looks up from whatever she was doing."""
        self.last_touch = self.frame
        self.next_play = self.frame + random.uniform(*PLAY_AFTER) * 1000 / FRAME_MS
        if self.mood == "napping":
            self.set_mood("greeting", 2)  # Woken, she bows.
        elif self.mood in PASTIMES:
            self.set_mood("idle")

    def pose(self):
        """(lift, squash, tilt) for this moment. A picture gets all of it; Roo moves for herself, so she gets the hops and the excited bounce."""
        if self.reduced_motion or self.lifting:
            return 0.0, 1.0, 0.0
        now = self.frame * FRAME_MS / 1000
        hop = math.sin(self.hop * math.pi * 3) * self.hop
        if not self.custom and self.mood != "excited":  # She moves for herself, so only hops come from here.
            return 14 * abs(hop), 1 - .06 * hop, 0.0
        if self.mood == "working":
            return 2 * abs(math.sin(now * 7)), 1 + .03 * math.sin(now * 14), 5 * math.sin(now * 7)
        if self.mood == "excited":
            return 5 * abs(math.sin(now * 6)), 1 + .06 * math.sin(now * 12), 4 * math.sin(now * 12)
        return 2 * math.sin(now * 2) + 14 * abs(hop), 1 + .015 * math.sin(now * 2) - .06 * hop, 0.0

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        side = float(self.sized)
        width, height = self.base_width(), round(side * 1.25)
        lift, squash, tilt = self.pose()
        painter.setPen(Qt.NoPen)
        # Fully clear pixels let clicks and drops through to the desktop, so a near miss would be lost.
        painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
        painter.translate(self.margin)
        if not self.lifting:
            painter.setBrush(QColor(0, 0, 0, 46))
            shadow = side * (.52 if self.custom else .34)
            painter.drawEllipse(QRectF(width / 2 - shadow / 2, height - side * .1, shadow, side * .08))
        picture = self.picture()
        drawn = picture is not None and not picture.isNull()
        if not drawn:  # She leans and breathes for herself, so the hops stay small.
            lift, squash, tilt = lift * side / 110, 1 + (squash - 1) * .6, 0.0
        painter.translate(width / 2, height - side * .06 - lift)
        painter.rotate(tilt)
        painter.scale(2 - squash, squash)
        props = self.shown_props()
        still = self.reduced_motion
        bouncing = self.mood in ("happy", "excited") or time.monotonic() < self.cheer_until
        if drawn:
            scaled = picture.size().scaled(round(side), round(height * .92), Qt.KeepAspectRatio)
            box = QRectF(-scaled.width() / 2, -scaled.height(), scaled.width(), scaled.height())
            painter.drawPixmap(box, picture, QRectF(picture.rect()))
            if props:  # A person's own picture has no head to find: they sit at its top centre.
                roo_props.paint(painter, roo_props.anchors_for_box(box), props, self.frame * FRAME_MS / 1000, still, bouncing,
                                hat_drop=self.hat_drop())
        else:
            self.puppet.draw(painter, side * FIGURE, self.rig.pose, self.devicePixelRatioF(), props, still, bouncing, self.hat_drop())

    def enterEvent(self, event):
        self.hop = max(self.hop, .5)
        self.touched()

    @staticmethod
    def take_as_copy(event):
        """File Explorer defaults to a move within a drive, and removes the original if a drop agrees."""
        if not event.possibleActions() & Qt.CopyAction:
            event.ignore()
            return False
        event.setDropAction(Qt.CopyAction)
        event.accept()
        return True

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()) and self.take_as_copy(event) and self.mood != "working":
            self.touched()
            self.set_mood("excited")

    def dragMoveEvent(self, event):
        self.take_as_copy(event)

    def dragLeaveEvent(self, event):
        if self.mood == "excited":
            self.set_mood("idle")

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths and self.take_as_copy(event):
            self.dropped.emit(paths)
        else:
            self.dragLeaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pressed_at = event.globalPosition().toPoint() - self.pos()
            self.grip = self.pressed_at
            self.travelled = False
            self.touched()

    def mouseMoveEvent(self, event):
        if self.pressed_at is None or self.pinned or not event.buttons() & Qt.LeftButton:
            return
        where = event.globalPosition().toPoint()
        if not self.travelled:
            if (where - self.pos() - self.pressed_at).manhattanLength() <= 3:
                return
            self.travelled = True
            self.bubble.hide()
            self.pick_up()
        self.move(where - self.grip)

    def pick_up(self):
        """By her collar. A picture has no collar, so it just follows the pointer."""
        if self.custom:
            return
        side = self.sized
        width, height = self.base_width(), round(side * 1.25)
        scale = side * FIGURE / self.puppet.height
        at = self.puppet.grip
        self.margin = QPoint(round(side * .5), round(side * .6))
        self.after_lift = "working" if self.mood == "working" else "idle"
        self.mood_timer.stop()
        self.setFixedSize(width + self.margin.x() * 2, height + self.margin.y() + round(side * .3))
        self.grip = self.margin + QPoint(round(width / 2 + (at.x() - self.puppet.width / 2) * scale),
                                         round(height - side * .06 + (at.y() - self.puppet.height) * scale))
        self.set_mood("dangling")
        self.lifting = True
        self.last_x = self.x()
        self.setCursor(Qt.ClosedHandCursor)  # The pointer is the hand that holds her.

    def put_down(self):
        if self.lifting:
            spot = self.pos() + self.margin
            self.lifting = False
            self.margin = QPoint(0, 0)
            self.set_size(self.size_name)
            self.move(spot)
            self.setCursor(Qt.OpenHandCursor)
            self.set_mood(self.after_lift) if self.after_lift != "idle" else self.set_mood("happy", 1)
        self.moved.emit(self.pos())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.pressed_at is not None:
            self.pressed_at = None
            if self.travelled:
                self.put_down()
            else:
                self.hop = 1.0
                self.rig.poke()
                self.clicked.emit()

    def contextMenuEvent(self, event):
        self.menu_requested.emit(event.globalPos())

    def closeEvent(self, event):
        self.bubble.close()
        if self.celebration is not None:
            try:
                self.celebration.close()
            except RuntimeError:
                pass
        super().closeEvent(event)
