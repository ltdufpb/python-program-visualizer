"""Tests for the program recorder. Run in the root folder: python3 -m unittest discover tests

Each program in tests/syntax/ covers a group of constructs; together they use
every node of Python's grammar.
"""

import ast
import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "python_program_visualizer"
PROGRAMS = sorted((ROOT / "tests" / "syntax").glob("*.py"))
spec = importlib.util.spec_from_file_location("trace_program", PACKAGE / "recorder" / "trace-program.py")
tracer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tracer)

# Not produced by programs: abstract groups, other parsing modes and old names.
NOT_IN_PROGRAMS = {
    "Expression", "Interactive", "FunctionType", "TypeIgnore", "Suite", "Param", "AugLoad", "AugStore", "Index",
    "ExtSlice", "Num", "Str", "Bytes", "NameConstant", "Ellipsis", "_ast_Ellipsis", "AST",
}


def captions(name, **options):
    recording = tracer.record(ROOT / "tests" / "syntax" / f"{name}.py", max_steps=2000, **options)
    return [step["say"] for step in recording["steps"]], recording


def record_source(source, **options):
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "program.py"
        path.write_text(source, encoding="utf-8")
        return tracer.record(path, **options)


def names(recording, step, frame=-1):
    """What each name refers to, as text, in one step."""
    data = recording["steps"][step]
    return {name: recording["objects"][data["heap"][number]].get("text")
            for name, number in data["frames"][frame]["names"]}


class Syntax(unittest.TestCase):
    def test_every_grammar_node_is_covered(self):
        used = {type(node).__name__ for path in PROGRAMS
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))}
        concrete = {name for name, kind in vars(ast).items()
                    if isinstance(kind, type) and issubclass(kind, ast.AST) and not kind.__subclasses__()}
        self.assertEqual(concrete - used - NOT_IN_PROGRAMS, set())

    def test_behavior_is_unchanged(self):
        for path in PROGRAMS:
            real = subprocess.run([sys.executable, str(path)], capture_output=True, text=True, timeout=20)
            for detail in (False, True):
                with self.subTest(program=path.name, detail=detail):
                    recording = tracer.record(path, max_steps=5000, detail=detail)
                    self.assertEqual(recording["output"], real.stdout)
                    self.assertNotIn("failure", recording)
                    self.assertEqual(real.returncode, 0, real.stderr)

    def test_every_reference_is_recorded(self):
        for path in PROGRAMS:
            for number, step in enumerate(tracer.record(path, max_steps=5000, detail=True)["steps"]):
                known = set(step["heap"])
                for frame in step["frames"]:
                    used = [n for _, n in frame["names"] + frame.get("values", [])] + frame.get("results", [])
                    self.assertLessEqual(set(used), known, f"{path.name}, step {number}")

    def test_captions(self):
        expected = {
            "atribuicao": ["`b` agora está ligada ao mesmo objeto de `a`", "O próprio objeto foi modificado", "`del` removeu"],
            "decisao": ["combinou com `case [x, *outros]`", "Nenhum `case`", "bloco do `else` vai ser executado"],
            "lacos": ["`continue` interrompeu", "`break` encerrou", "o laço `while` terminou", "Não há mais itens"],
            "colecoes": ["O método `append` modificou o objeto", "O item `lista[0]` recebeu"],
            "compreensoes": ["ficou fora do resultado", "entrou no resultado"],
            "funcoes": ["A função `soma` começou a ser executada", "sem um `return`", "`total` indica a variável da função de fora"],
            "recursao": ["A função `fatorial` começou a ser executada em um contexto novo, com as variáveis dela. O parâmetro `n` foi ligado ao argumento `1`.", "resultou em `720`"],
            "classes": ["A classe `Conta` foi definida", "O atributo `self.saldo` recebeu", "`__init__` chegou ao fim"],
            "excecoes": ["causou a exceção `ZeroDivisionError`", "que fez a chamada", "`raise` lançou", "capturou a exceção"],
            "contexto": ["O bloco `with` começou", "o recurso foi liberado"],
            "geradores": ["`yield` entregou `0`", "A execução de `", "continuou.", "não tem mais valores", "chegou a um `await`"],
            "modulos_tipos": ["O módulo foi carregado"],
        }
        for name, fragments in expected.items():
            said = "\n".join(captions(name)[0])
            for fragment in fragments:
                with self.subTest(program=name, fragment=fragment):
                    self.assertIn(fragment, said)

    def test_student_classes_are_not_executed_by_the_recorder(self):
        self.assertNotIn("repr chamado", captions("classes")[1]["output"])


class Behavior(unittest.TestCase):
    def test_state_matches_the_caption_at_the_end_of_a_round(self):
        recording = record_source("for x in [1, 2]:\n    print(x)\n")
        shown = [names(recording, i)["x"] for i, step in enumerate(recording["steps"]) if "exibiu" in step["say"]]
        self.assertEqual(shown, ["1", "2"])

    def test_one_object_two_names(self):
        frame = record_source("a = [1]\nb = a\nc = [1]\n")["steps"][-1]["frames"][0]
        a, b, c = (number for _, number in frame["names"])
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_wording_of_single_statements(self):
        cases = {
            "p = (1, 2)\na, b = p\n": "os itens de `p`",
            "if 0:\n    pass\nelif 1:\n    pass\n": "o bloco do `elif` vai ser executado",
            "print(1, end=' ')\nprint()\nprint()\n": "A linha terminou.",
            "a = input()\n": "apertou Enter sem digitar nada",
            "a = input().strip().lower()\n": "aplicar `strip` e `lower` ao texto",
            "f = lambda x: x\n": "criar uma função com `lambda`",
            "print(n)\n": "exibir o valor de `n`",
            "x = max(\n    1,\n    2,\n)\n": "`max(1, 2)`",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                steps = record_source(source, inputs=[""])["steps"]
                self.assertIn(expected, "\n".join(step["say"] + step["will"] for step in steps))

    def test_the_end_of_a_block_is_announced_before_its_last_line_runs(self):
        ends = " Esta é a última linha do bloco, então depois a execução vai "
        cases = {
            "if 1:\n    a = 1\nelse:\n    a = 2\nb = 3\n": "A linha 2 vai atribuir o valor `1` à variável `a`." + ends + "pular para a linha 5.",
            "if 1:\n    a = 1\nelse:\n    a = 2\n": "A linha 2 vai atribuir o valor `1` à variável `a`." + ends + "pular para a linha 5.",
            "for a in [1]:\n    b = 2\n": "A linha 2 vai atribuir o valor `2` à variável `b`." + ends + "voltar para a linha 1.",
            "a = 1\nwhile a:\n    a = 0\n": "A linha 3 vai atribuir o valor `0` à variável `a`." + ends + "voltar para a linha 2.",
            "for a in [1]:\n    if a:\n        b = 2\n": "A linha 3 vai atribuir o valor `2` à variável `b`." + ends + "voltar para a linha 1.",
            "if 0:\n    a = 1\nb = 3\n": "A execução pula para depois do `if`. A linha 3 vai",
            "while 1:\n    if 1:\n        break\nb = 3\n": "A execução pula para depois do laço `while`. A linha 4 vai",
            "for a in [1]:\n    if 0:\n        b = a\n": "Esta iteração terminou, e a execução volta ao início do laço. A linha 1 vai",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                said = "\n".join(step["will"] for step in record_source(source)["steps"])
                self.assertEqual(said.count(expected), 1, said)

    def test_an_error_does_not_announce_the_end_of_the_block(self):
        steps = record_source("try:\n    if 1:\n        a = 1 / 0\nexcept ZeroDivisionError:\n    pass\n")["steps"]
        self.assertNotIn("última linha", steps[1]["will"])

    def test_every_program_ends_at_the_blank_last_line(self):
        for source, end in {"if 1:\n    a = 1\nelse:\n    a = 2\n": 5, "if 0:\n    a = 1\n": 3, "for a in [1]:\n    pass\n": 3, "a = 1\nb = 2\n": 3}.items():
            with self.subTest(source=source):
                last = record_source(source)["steps"][-1]
                self.assertEqual(last["next"], [end, end])
                self.assertEqual(last["will"], f"A execução chegou à linha {end}. Não há mais nada para executar, e o programa terminou.")

    def test_step_limit_stops_infinite_loops(self):
        for source in ("while True:\n    pass\n", "while True:\n    try:\n        pass\n    except Exception:\n        pass\n"):
            recording = record_source(source, max_steps=25)
            self.assertEqual(len(recording["steps"]), 25)
            self.assertIn("limit", recording)

    def test_step_limit_cannot_be_caught_by_the_program(self):
        recording = record_source("n = 0\nwhile True:\n    try:\n        n += 1\n    except:\n        n = 0\n", max_steps=25)
        self.assertIn("limit", recording)

    def test_uncaught_error_is_the_last_step(self):
        recording = record_source("a = 1\nprint(b)\n")
        self.assertEqual(recording["failure"], "NameError")
        self.assertIn("O programa parou", recording["steps"][-1]["say"])

    def test_closed_generator_leaves_the_screen(self):
        recording = record_source("def g():\n    yield 1\nx = g()\nnext(x)\nx.close()\ny = 1\n")
        frames = [[frame["label"] for frame in step["frames"]] for step in recording["steps"]]
        self.assertIn(["programa principal", "g()"], frames)
        self.assertEqual(frames[-1], ["programa principal"])

    def test_every_step_but_the_last_says_what_comes_next(self):
        paths = sorted((ROOT / "tests/syntax").glob("*.py"))
        for path in paths:
            with self.subTest(path.name):
                *steps, last = record_source(path.read_text(), max_steps=2000)["steps"]
                self.assertEqual([i for i, step in enumerate(steps, 1) if not step["will"]], [])
                if last["next"]:
                    self.assertIn("o programa terminou", last["will"])
                else:
                    self.assertEqual(last["will"], "")

    def test_a_local_name_does_not_rebind_the_global_one(self):
        said = [step["say"] for step in record_source("x = 1\ndef f():\n    x = 2\n    x = 3\nf()\n")["steps"]]
        self.assertIn("O valor `2` foi atribuído à variável `x`. É uma variável desta função: a `x` do programa principal não mudou.", said)
        self.assertIn("A variável `x` passou a indicar outro objeto: `3`.", said)

    def test_output_and_inputs_of_a_called_function_are_told_once(self):
        source = "def f():\n    n = input()\n    print(n)\n    return n\nf()\nx = f()\nprint(f(), 'fim')\n"
        said = [step["say"] for step in record_source(source, inputs=["a", "b", "c"])["steps"]]
        for text in ("O usuário digitou `a`", "O programa exibiu `a`", "O usuário digitou `b`", "O programa exibiu `b`",
                     "O programa exibiu `c`.", "O programa exibiu `c fim`"):
            self.assertEqual(sum(text in caption for caption in said), 1, text)
        self.assertIn("A chamada `f()` terminou.", said)

    def test_a_range_tells_the_numbers_that_it_produces(self):
        cases = {
            "range(5)": ([0, 5, 1, 5], "os números de `range(5)`: 0, 1, 2, 3 e 4."),
            "range(1, n)": ([1, 4, 1, 3], "os números de `range(1, n)`: 1, 2 e 3."),
            "range(10, 0, -4)": ([10, 0, -4, 3], "os números de `range(10, 0, -4)`: 10, 6 e 2."),
            "range(1000)": ([0, 1000, 1, 1000], "os números de `range(1000)`: 0, 1, 2, …, 998 e 999."),
            "range(1)": ([0, 1, 1, 1], "o único número de `range(1)`: 0."),
            "range(4, n)": ([4, 4, 1, 0], "mas `range(4, n)` não produz nenhum número."),
            "range(int('3'))": ([0, 3, 1, 3], "um número de `range(int('3'))` por vez."),
        }
        for call, (values, caption) in cases.items():
            with self.subTest(call=call):
                recording = record_source(f"n = 4\nfor i in {call}:\n    break\n")
                self.assertTrue(recording["steps"][1]["will"].endswith(caption), recording["steps"][1]["will"])
                if values[3]:
                    self.assertIn({"type": "range", "range": values}, recording["objects"])
        recording = record_source("for i in range(2):\n    print(i)\n")
        empty = [step["say"] for step in record_source("n = 4\nfor i in range(4, n):\n    print(i)\n")["steps"]]
        self.assertIn("`range(4, n)` não produziu nenhum número, e o laço `for` terminou sem executar o bloco.", empty)
        self.assertIn("Não há mais números em `range(2)`, e o laço `for` terminou.",
                      " ".join(step["say"] for step in recording["steps"]))

    def test_calls_are_announced_before_they_happen(self):
        source = "def f(x):\n    return x + 1\ndef g(x):\n    return x\na = g(f(1))\nb = f(1) > 5 and g(2)\n"
        steps = record_source(source)["steps"]
        self.assertEqual(steps[0]["will"], "As linhas 1 e 2 vão definir a função `f`, sem executar o corpo dela.")
        self.assertEqual((steps[0]["next"], steps[1]["line"]), ([1, 2], [1, 2]))
        self.assertEqual(steps[2]["will"], "A linha 5 vai chamar `f(1)` e depois `g(f(1))` e atribuir o resultado à variável `a`.")
        returns = [step["will"] for step in steps if step["kind"] == "return"]
        self.assertEqual(returns[0], "A chamada `f(1)` retorna `2` para a linha 5, que em seguida vai chamar `g(f(1))`.")
        self.assertEqual(returns[1], "A chamada `g(2)` retorna `2` para a linha 5, e esse valor vai ser atribuído à variável `a`.")
        steps = record_source("def f(n):\n    if n == 0:\n        return 1\n    return n * f(n - 1)\nprint(f(2))\n")["steps"]
        self.assertEqual([step["say"] for step in steps if step["kind"] == "return"], [
            "O valor de retorno de `f(0)` foi `1`.", "Em `f(1)`, `n * f(n - 1)` resultou em `1`.", "Em `f(2)`, `n * f(n - 1)` resultou em `2`."])
        self.assertEqual([step["will"] for step in steps if step["kind"] == "return"], [
            "A chamada `f(0)` retorna `1` para a chamada `f(1)`, na linha 4, que vai terminar de calcular `n * f(0)`, que é igual a `n * 1`, que é igual a `1 * 1`.",
            "A chamada `f(1)` retorna `1` para a chamada `f(2)`, na linha 4, que vai terminar de calcular `n * f(1)`, que é igual a `n * 1`, que é igual a `2 * 1`.",
            "A chamada `f(2)` retorna `2` para a linha 5, que vai usar esse valor no `print`."])
        # g(2) never happens, so it must not be announced.
        self.assertFalse([step for step in steps if "chamar `g(2)`" in step["will"]])

    def test_each_call_says_who_called_it(self):
        source = "def f(n):\n    if n == 0:\n        return 0\n    return n + f(n - 1)\ndef g():\n    return f(1)\ng()\n"
        steps = record_source(source)["steps"]
        deepest = max(steps, key=lambda step: len(step["frames"]))["frames"]
        self.assertEqual([frame["label"] for frame in deepest], ["programa principal", "g()", "f(1)", "f(0)"])
        self.assertNotIn("caller", deepest[0])
        self.assertEqual([frame["caller"] for frame in deepest[1:]], [frame["key"] for frame in deepest[:-1]])

    def test_a_call_goes_through_the_line_of_the_def(self):
        steps = record_source("def f(a, b=2):\n    return a + b\nx = 5\nprint(f(x))\nprint(f(1, x))\n"
                              "class C:\n    def m(self, n):\n        return n\nc = C()\nc.m(3)\n"
                              "print(sorted([1], key=f))\n")["steps"]
        calls = [(step, steps[index + 1]) for index, step in enumerate(steps) if step["kind"] == "arguments"]
        self.assertEqual([(step["line"], step["next"], following["line"]) for step, following in calls],
                         [([4, 4], [1, 1], [1, 1]), ([5, 5], [1, 1], [1, 1]), ([10, 10], [7, 7], [7, 7]), ([11, 11], [1, 1], [1, 1])])
        self.assertEqual([step["say"] for step, _ in calls], [
            "A linha 4 chamou `f(x)`. O argumento é `x`, que vale `5`.",
            "A linha 5 chamou `f(1, x)`. Os argumentos são `1` e `x` (`5`).",
            "A linha 10 chamou `c.m(3)`. O argumento é `3`.",
            "A função `f` foi chamada enquanto a linha 11 era executada."])
        self.assertEqual(calls[0][0]["will"], "A linha 1 vai ligar o parâmetro `a` a esse argumento. O parâmetro `b` vai ter o valor padrão.")
        self.assertEqual(calls[2][0]["will"], "A linha 7 vai ligar o parâmetro `n` a esse argumento. O parâmetro `self` vai ser ligado ao objeto.")

    def test_a_call_is_shown_with_its_values(self):
        def wills(source):
            return [step["will"].partition(" Como ")[2] for step in record_source(source)["steps"] if " Como " in step["will"]]
        self.assertEqual(wills("def f(n):\n    if n < 2:\n        return n\n    return f(n - 1) + f(n - 2)\nx = 2\nprint(f(x))\n"),
                         ["`x` é `2`, a chamada vai ser `f(2)`.", "`n` é `2`, as chamadas vão ser `f(1)` e `f(0)`."])
        # Nothing to replace, a list (the function gets the same object) and a value that is not known yet.
        self.assertEqual(wills("def f(a):\n    return a\nf(1)\nx = [1]\nf(x)\ny = 1\nf(f(y))\nf(len(x))\n"), [])

    def test_saved_pictures_appear_in_their_step(self):
        import os
        import tempfile
        sys.path.insert(0, str(PACKAGE / "recorder"))
        from program_pictures import Pictures
        source = ("a = 1\ndef save(data):\n    with open('b.png', 'wb') as file:\n        file.write(data)\n"
                  "save(b'one')\nsave(b'two')\nimport os\nos.remove('b.png')\n")
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as folder:
            os.chdir(folder)
            try:
                recording = record_source(source, pictures=lambda nodes: Pictures(folder, nodes))
            finally:
                os.chdir(before)
        self.assertEqual([item["name"] for item in recording["pictures"]], ["b.png", "b.png"])
        seen = [step.get("pictures") for step in recording["steps"]]
        self.assertEqual([item for index, item in enumerate(seen) if index == 0 or item != seen[index - 1]],
                         [None, [0], [1], None])
        self.assertEqual(sum("O programa salvou o arquivo `b.png`." in step["say"] for step in recording["steps"]), 2)

    def test_the_program_finds_the_files_it_received(self):
        with tempfile.TemporaryDirectory() as folder:
            files = Path(folder) / "files"
            files.mkdir()
            (files / "data.txt").write_text("7", encoding="utf-8")
            (files / "photo.png").write_bytes(b"received")
            program = Path(folder) / "program.py"
            program.write_text("print(open('data.txt').read())\nopen('data.txt', 'w').close()\n", encoding="utf-8")
            run = subprocess.run([sys.executable, str(PACKAGE / "recorder/trace-program.py"), str(program), "--files", str(files)],
                                 capture_output=True, text=True, check=True)
            recording = json.loads(run.stdout)
            self.assertEqual(recording["output"], "7\n")
            self.assertNotIn("pictures", recording)     # the photo was received, not made
            self.assertEqual((files / "data.txt").read_text(encoding="utf-8"), "7")     # it is a copy

    def test_names_remain_visible_during_a_comprehension(self):
        for source in ("a = 1\nb = [n + a for n in [5]]\n",
                       "def f():\n    a = 1\n    return [n + a for n in [5]]\nf()\n"):
            step = next(s for s in record_source(source)["steps"] if s["kind"] == "comprehension")
            outer, scope = step["frames"][-2:]
            self.assertEqual([name for name, _ in outer["names"]], ["a"])
            self.assertEqual([name for name, _ in scope["names"]], ["n"])

    def test_inputs(self):
        recording = record_source('n = int(input("N: "))\nprint(n)\n', inputs=["7"])
        self.assertEqual(recording["output"], "N: 7\n7\n")
        self.assertEqual(recording["typed"], [[3, 4]])

    def test_local_and_global_names(self):
        recording = record_source("x = 1\ndef f():\n    x = 2\n    return x\nf()\n")
        step = next(i for i, s in enumerate(recording["steps"]) if s["kind"] == "return")
        self.assertEqual((names(recording, step, 0)["x"], names(recording, step, 1)["x"]), ("1", "2"))


class PythonOwnTests(unittest.TestCase):
    """Python's grammar tests must still pass when instrumented."""

    def test_grammar(self):
        folder = Path(ast.__file__).parent / "test"
        for name in ("test_grammar", "test_patma", "test_generators", "test_with", "test_listcomps", "test_fstring", "test_unpack_ex"):
            path = folder / f"{name}.py"
            if not path.exists():
                self.skipTest("this Python does not include its own tests")
            # These tests create files in the current folder.
            with self.subTest(module=name), tempfile.TemporaryDirectory() as empty:
                run = subprocess.run([sys.executable, "-c", RUN_INSTRUMENTED, str(PACKAGE), str(path), name],
                                     capture_output=True, text=True, timeout=60, cwd=empty)
                self.assertEqual(run.returncode, 0, run.stderr[-3000:])


RUN_INSTRUMENTED = """
import builtins, importlib.util, sys, types, unittest
root, path, name = sys.argv[1:]
spec = importlib.util.spec_from_file_location("trace_program", root + "/recorder/trace-program.py")
tracer = importlib.util.module_from_spec(spec); spec.loader.exec_module(tracer)
def last(*arguments):
    return arguments[-1] if arguments else None
for hook in tracer.HOOKS:
    setattr(builtins, "_viz_" + hook, last)
code, _ = tracer.instrument(open(path, encoding="utf-8").read(), path, True)
module = types.ModuleType("test." + name); module.__file__ = path; module.__package__ = "test"
sys.modules["test." + name] = module
exec(code, module.__dict__)
suite = unittest.defaultTestLoader.loadTestsFromModule(module)
result = unittest.TextTestRunner(verbosity=0).run(suite)
sys.exit(not result.wasSuccessful())
"""


if __name__ == "__main__":
    unittest.main()
