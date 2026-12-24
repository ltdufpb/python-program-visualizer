"""Step-by-step visualizer of Python programs.

RECORDER is the script that records a program; WEB has the files that show the
recording in a browser. Both work by themselves, without importing this package.
"""

from pathlib import Path

__version__ = "1.0.0"
RECORDER = Path(__file__).parent / "recorder" / "trace-program.py"
WEB = Path(__file__).parent / "web"
