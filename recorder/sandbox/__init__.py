"""Run the recorder on a program without risk to this computer.

The program really runs. In a container of its own, it has no network, sees only
its own folder and the recorder, both read-only, and writes to a temporary folder
that disappears at the end. Podman is needed only when some program has to be
recorded again. It runs without root.

To run the programs directly, for example where there are no containers, set
VISUALIZER_SANDBOX=none. Do that only with programs you trust.
"""

import hashlib
import os
import shutil
import subprocess
import sys
from functools import cache
from pathlib import Path
from threading import Lock

RECORDER = Path(__file__).resolve().parent.parent / "trace-program.py"
CONTAINERFILE = Path(__file__).with_name("Containerfile")
PICTURES = RECORDER.with_name("program_pictures")
VARIABLES = {"MPLBACKEND": "module://program_pictures.matplotlib_window", "MPLCONFIGDIR": "/tmp", "PYTHONDONTWRITEBYTECODE": "1"}
PREPARING = Lock()


class SandboxError(Exception):
    pass


def isolated():
    return os.environ.get("VISUALIZER_SANDBOX", "container") != "none"


def identity():
    """Changes when the programs would run with another Python or other libraries."""
    return hashlib.sha256(CONTAINERFILE.read_bytes()).hexdigest()[:12] if isolated() else sys.version


@cache
def prepare():
    """The image, which is built the first time."""
    image = f"example-programs:{identity()}"
    if not shutil.which("podman") or subprocess.run(["podman", "info"], capture_output=True).returncode:
        raise SandboxError("the example programs run in containers, and Podman is not available. "
                           "Install it or, if you trust the programs, set VISUALIZER_SANDBOX=none")
    if subprocess.run(["podman", "image", "inspect", image], capture_output=True).returncode:
        print("sandbox: building the image (only the first time)", file=sys.stderr)
        built = subprocess.run(["podman", "build", "--quiet", "--tag", image, "-"], input=CONTAINERFILE.read_bytes(),
                               capture_output=True)
        if built.returncode:
            raise SandboxError(f"could not build the image:\n{built.stderr.decode()}")
    return image


def run_recorder(program, *options, hash_seed="0", seconds=60):
    """Record a program, which sees the other files of its folder. Returns the finished process."""
    source = Path(program).resolve()
    variables = {**VARIABLES, "PYTHONHASHSEED": hash_seed}
    if not isolated():
        return subprocess.run([sys.executable, str(RECORDER), str(source), *options], text=True, capture_output=True,
                              timeout=seconds, env={**os.environ, **variables})
    with PREPARING:  # programs are recorded in parallel, but the image is built once
        image = prepare()
    command = ["podman", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp:size=64m", "--workdir", "/tmp",
               "--user", "65534:65534", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--memory", "512m", "--pids-limit", "64", "--cpus", "1"]
    for name, value in variables.items():
        command += ["--env", f"{name}={value}"]
    for path, place in ((source.parent, "/program"), (RECORDER, f"/recorder/{RECORDER.name}"), (PICTURES, f"/recorder/{PICTURES.name}")):
        command += ["--volume", f"{path}:{place}:ro"]
    # The time limit is inside the container, so that nothing is left running.
    command += [image, "timeout", "--kill-after", "2", str(seconds), "python", f"/recorder/{RECORDER.name}",
                f"/program/{source.name}", *options]
    result = subprocess.run(command, capture_output=True, text=True, timeout=seconds + 60)
    if result.returncode in (124, 137):
        raise subprocess.TimeoutExpired(str(program), seconds)
    return result
