"""Collects the pictures an example program makes while it is recorded.

There is no screen in the container, so nobody sees the windows. This package
keeps what they would show, and trace-program.py attaches it to each step:

- matplotlib, and libraries built on it: the figures, at each `show()`;
- Pillow: the image, at each `show()`;
- turtle: the drawing, after every step;
- tkinter: the window, when the main loop starts;
- any library: image files that the program saves in its folder.

Windows of turtle and tkinter are really opened, in a virtual screen (Xvfb).
A window is closed as soon as its picture is taken, as if by the user.
"""

import ast
import hashlib
import io
import os
import subprocess
import time
from pathlib import Path

TYPES = {".png": "png", ".jpg": "jpg", ".jpeg": "jpg", ".gif": "gif", ".svg": "svg", ".webp": "webp"}
MOST = 4_000_000            # bytes in one picture
SCREEN = "960x640x24"
INTERVAL = 0.2              # seconds between pictures of a long drawing

current = None              # the collection in use, for the libraries to call


def mainloop(n=0):
    """Replaces the one in tkinter."""
    import tkinter
    current.main_loop(tkinter._get_default_root("run the main loop"))


class Pictures:
    def __init__(self, folder, nodes, every=None):
        """The first `every` pictures follow every change; then a drawing is seen at intervals."""
        global current
        current = self
        self.folder = Path(folder)
        self.kept = []          # every different picture: {"name", "type", "data"}
        self.indexes = {}
        self.window = []        # what the last window shows: indexes in `kept`
        self.files = {}         # saved file -> index
        self.seen = {}          # saved file -> size and time, to notice changes
        self.told = []          # news for the next caption
        self.turtle = None
        self.every, self.grabbed = every, 0
        for path in self.images():      # files that the program received, not made
            self.seen[path] = self.state(path)
        used = {name.split(".")[0] for node in ast.walk(nodes) if isinstance(node, (ast.Import, ast.ImportFrom))
                for name in ([node.module or ""] if isinstance(node, ast.ImportFrom) else [item.name for item in node.names])}
        # Prepared before the program runs, so any way of importing works.
        if "PIL" in used:
            self.prepare_pillow()
        if used & {"turtle", "tkinter"}:
            self.prepare_windows("turtle" in used)

    def keep(self, data, kind, name=""):
        if len(data) > MOST:
            raise SystemExit(f"a picture has {len(data)} bytes; the limit is {MOST}")
        key = hashlib.sha256(data).hexdigest(), name
        if key not in self.indexes:
            self.indexes[key] = len(self.kept)
            self.kept.append({"name": name, "type": kind, "data": data})
        return self.indexes[key]

    def open_window(self, images):
        """The program opened windows, with these PNG images."""
        if images:
            self.window = [self.keep(data, "png") for data in images]
            self.told.append("O programa abriu uma janela." if len(images) == 1 else f"O programa abriu {len(images)} janelas.")

    def images(self):
        return [path for path in sorted(self.folder.rglob("*")) if path.suffix.lower() in TYPES and path.is_file()]

    @staticmethod
    def state(path):
        return path.stat().st_size, path.stat().st_mtime_ns

    def collect(self, last=False):
        for path in self.images():
            kind, state = TYPES[path.suffix.lower()], self.state(path)
            if state[0] and self.seen.get(path) != state:
                self.seen[path] = state
                name = str(path.relative_to(self.folder))
                self.files[name] = self.keep(path.read_bytes(), kind, name)
                self.told.append(f"O programa salvou o arquivo `{name}`.")
        due = last or self.every is None or len(self.kept) < self.every or time.monotonic() - self.grabbed >= INTERVAL
        if due and self.turtle is not None and self.turtle.Turtle._screen is not None:
            self.grabbed = time.monotonic()
            self.window = [self.keep(self.grab(self.turtle.Turtle._screen.getcanvas()), "png")]

    def news(self):
        """Sentences about the pictures that appeared since the last call."""
        self.collect()
        told, self.told = self.told, []
        return told

    def now(self, last=False):
        """Indexes of the pictures that can be seen at this moment."""
        self.collect(last)
        return [*self.window, *(index for name, index in self.files.items() if (self.folder / name).exists())]

    # --- Libraries

    def prepare_pillow(self):
        from PIL import ImageShow

        def show(image, *_, **__):
            data = io.BytesIO()
            image.save(data, "PNG")
            self.open_window([data.getvalue()])
            return True

        ImageShow.show = show

    def prepare_windows(self, drawing):
        if "DISPLAY" not in os.environ:
            reading, writing = os.pipe()
            try:
                self.server = subprocess.Popen(["Xvfb", "-displayfd", str(writing), "-screen", "0", SCREEN, "-nolisten", "tcp"],
                                               pass_fds=[writing], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except FileNotFoundError:
                raise SystemExit("programs that open windows need Xvfb, which the container has") from None
            os.close(writing)
            with os.fdopen(reading) as answer:
                os.environ["DISPLAY"] = f":{answer.readline().strip()}"
        import tkinter
        tkinter.Misc.mainloop = lambda widget, n=0: current.main_loop(widget._root())
        tkinter.mainloop = mainloop
        if drawing:
            import turtle
            self.turtle = turtle
            # Without the pauses of the animation; the picture is the same.
            turtle.TurtleScreenBase._delay = lambda screen, delay: None
            turtle.TurtleScreenBase.mainloop = lambda screen: None

    def main_loop(self, root):
        import tkinter
        root.update()
        self.open_window([self.grab(item) for item in [root, *root.winfo_children()]
                          if isinstance(item, (tkinter.Tk, tkinter.Toplevel))])
        root.destroy()

    @staticmethod
    def grab(widget):
        from PIL import ImageGrab
        widget.update()
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        data = io.BytesIO()
        ImageGrab.grab((x, y, x + widget.winfo_width(), y + widget.winfo_height()), xdisplay=os.environ["DISPLAY"]).save(data, "PNG")
        return data.getvalue()
