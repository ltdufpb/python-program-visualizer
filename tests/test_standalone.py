"""The visualizer works without the rest of the project. Run in the root folder: python3 -m unittest discover tests"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "python_program_visualizer"
WEB = PACKAGE / "web"
FORMAT = re.compile(r"\bFORMAT = (\d+)")


class Standalone(unittest.TestCase):
    def test_the_two_sides_use_the_same_format(self):
        recorder, browser = (FORMAT.search((PACKAGE / name).read_text(encoding="utf-8"))[1]
                             for name in ("recorder/trace-program.py", "web/visualizer.js"))
        self.assertEqual(recorder, browser)

    def test_the_recording_of_the_demo_is_current(self):
        fresh = subprocess.run([sys.executable, str(PACKAGE / "recorder/trace-program.py"), str(WEB / "demo.py"),
                                "--inputs", '["8"]'], capture_output=True, text=True, check=True).stdout
        kept = (WEB / "demo.js").read_text(encoding="utf-8").removeprefix("window.demo = ")
        self.assertEqual(json.loads(kept), json.loads(fresh),
                         """in web/, run: (printf 'window.demo = '; python3 ../recorder/trace-program.py demo.py --inputs '["8"]') > demo.js""")

    @unittest.skipUnless(shutil.which("chromium"), "needs chromium")
    def test_a_copy_of_this_folder_shows_the_demo(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            shutil.copytree(WEB, Path(folder) / "web")
            page = subprocess.run(
                ["chromium", "--headless", "--disable-gpu", f"--user-data-dir={folder}/profile", "--dump-dom",
                 (Path(folder) / "web/demo.html").as_uri()], capture_output=True, text=True, timeout=60).stdout
        self.assertIn("Passo 1 de", page)
        self.assertIn("O programa ainda não executou nenhuma linha.", page)

    @unittest.skipUnless(shutil.which("chromium"), "needs chromium")
    def test_each_panel_can_be_hidden(self):
        script = """<script>
            const find = (name) => document.querySelector(name), next = find(".viz-main"), seen = [];
            const panels = ["code", "state", "output"];
            const press = (panel) => find(`[data-panel=${panel}]`).click();
            const look = () => seen.push(panels.map((panel) => {
                const shown = find(`.viz-${panel}`).offsetHeight > 0;
                const pressed = find(`[data-panel=${panel}]`).getAttribute("aria-pressed") === "true";
                return shown === pressed ? Number(shown) : "wrong";
            }).join(""));
            look();
            for (const panel of panels) { press(panel); next.click(); look(); press(panel); look(); }
            press("code"); press("output"); look(); press("state"); look();
            panels.forEach(press); look();
            // Drawn again in the step the reader is at
            seen.push(find(".viz-count").textContent.split(" de")[0], find(".viz-state").querySelectorAll(".viz-object").length > 0);
            document.body.append("RESULT " + seen.join("|") + " END");
        </script>"""
        for width in (500, 1200):
            with self.subTest(width=width), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                shutil.copytree(WEB, Path(folder) / "web")
                page = Path(folder) / "web/demo.html"
                page.write_text(page.read_text(encoding="utf-8") + script, encoding="utf-8")
                shown = subprocess.run(
                    ["chromium", "--headless", "--disable-gpu", f"--window-size={width},900",
                     f"--user-data-dir={folder}/profile", "--dump-dom", page.as_uri()],
                    capture_output=True, text=True, timeout=60).stdout
                result = re.search(r"RESULT (\S.*) END</body>", shown)
                self.assertEqual(result and result[1], "111|011|111|101|111|110|111|010|000|111|Passo 4|true")

    def test_nothing_refers_to_files_of_the_project(self):
        """Only this folder's names, in the code and in the instructions."""
        outside = re.compile(r"_quarto|\.qmd|_generated|\bvideos?/|\bexamples/|\bfilters/|\bincludes/|\bscripts/|--bs-|class=\"bi ")
        for path in [*ROOT.glob("*.*"), *(PACKAGE / "recorder").rglob("*"), *WEB.iterdir()]:
            if path.suffix in {".py", ".js", ".css", ".html", ".md"} or path.name == "Containerfile":
                self.assertIsNone(outside.search(path.read_text(encoding="utf-8")), path)


if __name__ == "__main__":
    unittest.main()
