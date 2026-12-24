"""A matplotlib backend whose windows become pictures of the recording.

Chosen with MPLBACKEND=module://program_pictures.matplotlib_window.
"""

import io

from matplotlib._pylab_helpers import Gcf
from matplotlib.backend_bases import FigureManagerBase
from matplotlib.backends.backend_agg import FigureCanvasAgg

import program_pictures

SHARPER = 2     # times the resolution of the figure, for screens and for the PDF


class Window(FigureManagerBase):
    @classmethod
    def pyplot_show(cls, *, block=None):
        images = []
        for manager in Gcf.get_all_fig_managers():
            figure, data = manager.canvas.figure, io.BytesIO()
            figure.savefig(data, format="png", dpi=figure.dpi * SHARPER)
            images.append(data.getvalue())
        program_pictures.current.open_window(images)
        Gcf.destroy_all()


class FigureCanvas(FigureCanvasAgg):
    manager_class = Window


FigureManager = Window
