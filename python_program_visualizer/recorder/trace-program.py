"""Run a Python program and record every step, for the visualizer.

Usage: python3 trace-program.py program.py [--inputs JSON] [--max-steps N]
                                [--detail expressions] [--files FOLDER]
                                [--every-picture N]

Prints the recording as JSON. The program is executed by Python itself, so its
behavior is always the real one. Two mechanisms observe it:

- The syntax tree receives calls to the `_viz_*` hooks below: before each
  statement, around conditions, at each loop round, and so on. Wrapping an
  expression in a call that returns its value does not change its meaning. The
  approach follows birdseye (https://github.com/alexmojaki/birdseye, MIT).
- sys.settrace reports calls, returns and exceptions.

A step says which line has just run, which one runs next, the frames with their
names, and the objects those names reach. It also has two captions in
Portuguese: `say`, about what has happened and what is true now, and `will`,
about what is going to happen. `will` is present in every step but the last.
"""

import argparse
import ast
import base64
import builtins
import contextlib
import functools
import gc
import inspect
import io
import json
import operator
import random
import opcode
import os
import re
import shutil
import sys
import tempfile
import types
import weakref
from collections import deque
from pathlib import Path

# Version of the recording's format, described in the README.md of the visualizer.
# web/visualizer.js reads only this one: change both when old recordings stop working.
FORMAT = 1
MAX_ITEMS = 40
MAX_TEXT = 200
SUSPENDS = {"YIELD_VALUE", "RESUME"}
RETURNS = {"RETURN_VALUE", "RETURN_CONST", "RETURN_GENERATOR"}
SIMPLE_OPERATIONS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
                     ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp)
QUIET_EXCEPTIONS = (StopIteration, StopAsyncIteration, GeneratorExit)
HOOKS = ("step", "test", "value", "iter", "round", "end", "mark", "tail", "comp", "item", "enter", "result")


COMPREHENSION_GOES_ON = "A compreensão vai continuar com o próximo item, se houver."


class StepLimit(BaseException):
    """The program needs more steps than allowed."""


class RecorderError(BaseException):
    """A defect in this script, as opposed to an error in the program."""


def guarded(function):
    """Keep a defect in the recorder from looking like an error in the program."""
    @functools.wraps(function)
    def wrapper(*arguments):
        try:
            return function(*arguments)
        except StepLimit:
            raise
        except Exception as error:
            raise RecorderError(f"{type(error).__name__}: {error}") from error
    return wrapper


# --- Instrumentation -------------------------------------------------------

def call(hook, index, *arguments):
    return ast.Call(ast.Name(f"_viz_{hook}", ast.Load()), [ast.Constant(index), *arguments], [])


def names_in(targets):
    """Names bound by assignment or loop targets, in order."""
    found = []
    for target in targets:
        for node in ast.walk(target):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id not in found:
                found.append(node.id)
    return found


class Instrumenter(ast.NodeTransformer):
    def __init__(self, detail):
        self.detail = detail
        self.skip = set()

    def hook(self, hook, node):
        return ast.copy_location(ast.Expr(call(hook, node._index)), node)

    def body(self, statements, before=()):
        result = list(before)
        for position, node in enumerate(statements):
            docstring = (position == 0 and not before and isinstance(node, ast.Expr)
                         and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str))
            future = isinstance(node, ast.ImportFrom) and node.module == "__future__"
            if not docstring and not future:
                result.append(self.hook("step", node))
                node = self.visit(node)
            result.append(node)
        return result

    def visit_Module(self, node):
        node.body = self.body(node.body)
        return node

    def fields(self, node, *names):
        """Transform expression fields; statement lists are handled apart."""
        for name in names:
            value = getattr(node, name)
            if isinstance(value, list):
                setattr(node, name, [self.visit(item) for item in value])
            elif value is not None:
                setattr(node, name, self.visit(value))

    def visit_FunctionDef(self, node):
        self.fields(node, "decorator_list")
        self.fields(node.args, "defaults")
        node.args.kw_defaults = [value and self.visit(value) for value in node.args.kw_defaults]
        node.body = self.body(node.body)
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        self.fields(node, "decorator_list", "bases", "keywords")
        node.body = self.body(node.body)
        return node

    def visit_Lambda(self, node):
        self.fields(node.args, "defaults")
        node.args.kw_defaults = [value and self.visit(value) for value in node.args.kw_defaults]
        self.fields(node, "body")
        return self.wrapped(node)

    def test(self, node, owner):
        self.skip.add(node._index)
        return ast.copy_location(call("test", owner._index, self.visit(node)), node)

    def visit_If(self, node):
        node.test = self.test(node.test, node)
        node.body = self.body(node.body)
        node.orelse = self.body(node.orelse)
        return node

    def visit_While(self, node):
        node.test = self.test(node.test, node)
        node.body = self.body(node.body) + [self.hook("tail", node)]
        node.orelse = self.body(node.orelse)
        return node

    def visit_For(self, node):
        self.skip.add(node.iter._index)
        node.iter = ast.copy_location(call("iter", node._index, self.visit(node.iter)), node.iter)
        node.target = self.visit(node.target)
        node.body = self.body(node.body, [self.hook("round", node)]) + [self.hook("tail", node)]
        node.orelse = self.body(node.orelse, [self.hook("end", node)])
        return node

    visit_AsyncFor = visit_For

    def visit_With(self, node):
        for item in node.items:
            item.context_expr = self.visit(item.context_expr)
        node.body = self.body(node.body, [self.hook("mark", node)]) + [self.hook("end", node)]
        return node

    visit_AsyncWith = visit_With

    def visit_Try(self, node):
        node.body = self.body(node.body)
        for handler in node.handlers:
            handler.body = self.body(handler.body, [self.hook("mark", handler)])
        node.orelse = self.body(node.orelse)
        if node.finalbody:
            node.finalbody = self.body(node.finalbody, [self.hook("end", node)])
        return node

    visit_TryStar = visit_Try

    def visit_Match(self, node):
        node.subject = self.visit(node.subject)
        for case in node.cases:
            if case.guard:
                case.guard = self.visit(case.guard)
            case.body = self.body(case.body, [ast.copy_location(
                ast.Expr(call("mark", case._index)), case.pattern)])
        return node

    def visit_Assert(self, node):
        node.test = self.test(node.test, node)
        return node

    def visit_AnnAssign(self, node):
        self.fields(node, "target", "value")
        return node

    def visit_TypeAlias(self, node):
        return node

    def visit_FormattedValue(self, node):
        self.fields(node, "value")
        if node.format_spec:
            for part in node.format_spec.values:
                if isinstance(part, ast.FormattedValue):
                    self.visit_FormattedValue(part)
        return node

    def visit_Call(self, node):
        self.skip.add(node.func._index)
        self.generic_visit(node)
        return self.wrapped(node)

    def comprehension(self, node):
        """Show each round: the names of the loop and what enters the result."""
        original = node._index
        names = names_in(generator.target for generator in node.generators)

        def seen():
            return ast.Dict([ast.Constant(name) for name in names],
                            [ast.Name(name, ast.Load()) for name in names])

        for generator in node.generators:
            generator.iter = self.visit(generator.iter)
            known = names_in([generator.target])
            generator.ifs = [ast.copy_location(
                call("item", original, ast.Constant(test._index),
                     ast.Dict([ast.Constant(n) for n in known], [ast.Name(n, ast.Load()) for n in known]),
                     self.visit(test)), test) for test in generator.ifs]
        if isinstance(node, ast.DictComp):
            node.key = ast.copy_location(call("result", original, ast.Constant("key"),
                                              call("enter", original, seen()), self.visit(node.key)), node.key)
            node.value = ast.copy_location(call("result", original, ast.Constant("value"),
                                                ast.Constant(None), self.visit(node.value)), node.value)
        else:
            node.elt = ast.copy_location(call("result", original, ast.Constant("item"),
                                              call("enter", original, seen()), self.visit(node.elt)), node.elt)
        return ast.copy_location(call("comp", original, call("comp", original), node), node)

    def wrapped(self, node):
        if self.detail and node._index not in self.skip:
            return ast.copy_location(call("value", node._index, node), node)
        return node

    def generic_visit(self, node):
        if isinstance(node, COMPREHENSIONS):
            return self.comprehension(node)
        super().generic_visit(node)
        plain = (ast.Name, ast.Constant, ast.Starred, ast.Slice, ast.FormattedValue)
        loaded = isinstance(getattr(node, "ctx", None), (ast.Load, type(None)))
        if isinstance(node, ast.expr) and loaded and not isinstance(node, plain):
            return self.wrapped(node)
        return node


def instrument(source, filename, detail=False):
    """Compile `source` with hooks. Returns the code and the original nodes."""
    original, changed = ast.parse(source, filename), ast.parse(source, filename)
    nodes = list(ast.walk(original))
    for index, (first, second) in enumerate(zip(nodes, ast.walk(changed))):
        first._index = second._index = index
    tree = ast.fix_missing_locations(Instrumenter(detail).visit(changed))
    return compile(tree, filename, "exec", dont_inherit=True), nodes


# --- Wording ---------------------------------------------------------------

TYPE_WORDS = {list: "a lista", tuple: "a tupla", dict: "o dicionário", set: "o conjunto"}


def is_user_class(kind):
    return isinstance(kind, type) and kind.__module__ == "__main__"


def shorten(text, limit=60):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def listed(numbers, most=8):
    """The numbers of a range; when there are too many, the first and the last ones."""
    if len(numbers) <= most:
        return joined(str(number) for number in numbers)
    return ", ".join(str(number) for number in numbers[:3]) + f", …, {numbers[-2]} e {numbers[-1]}"


def spell(value, depth=0):
    """Compact text of a value, without running code of the student's classes."""
    kind = type(value)
    if value is None or kind in (int, float, complex, bool, bytes):
        return repr(value)
    if kind is str:
        return repr(value) if "'" in value else f'"{value}"' if value.isprintable() else repr(value)
    if kind in (list, tuple, set, frozenset) and depth < 3:
        items = [spell(item, depth + 1) for item in list(value)[:MAX_ITEMS]]
        if kind is tuple:
            return "(" + ", ".join(items) + ("," if len(items) == 1 else "") + ")"
        if kind is list:
            return "[" + ", ".join(items) + "]"
        return "{" + ", ".join(items) + "}" if items else f"{kind.__name__}()"
    if kind is dict and depth < 3:
        return "{" + ", ".join(f"{spell(k, depth + 1)}: {spell(v, depth + 1)}"
                               for k, v in list(value.items())[:MAX_ITEMS]) + "}"
    if isinstance(value, types.FunctionType):
        return value.__name__
    if isinstance(value, type):
        return value.__name__
    if isinstance(value, types.ModuleType):
        return value.__name__
    if isinstance(value, BaseException):
        return kind.__name__
    if isinstance(value, (types.GeneratorType, types.CoroutineType, types.AsyncGeneratorType)):
        return f"{kind.__name__.replace('_', ' ')} {value.__name__}"
    if isinstance(value, property):
        return f"property {value.fget.__name__}" if value.fget else "property"
    if is_user_class(kind) or any(is_user_class(base) for base in kind.__mro__):
        return kind.__name__
    try:
        return re.sub(r" at 0x[0-9a-fA-F]+", "", repr(value))
    except Exception:
        return kind.__name__


def quote(value):
    if is_user_class(type(value)) and not isinstance(value, BaseException):
        return f"um objeto da classe `{type(value).__name__}`"
    return f"`{shorten(spell(value))}`"


def is_negative(node):
    """A negative number, such as -1, which Python reads as an operation."""
    return isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant)


def joined(parts):
    parts = list(parts)
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " e " + parts[-1]


# --- Recording -------------------------------------------------------------

class FrameState:
    """What the recorder remembers about a running (or suspended) frame."""

    def __init__(self, key, label, kind):
        self.key, self.label, self.kind = key, label, kind
        self.pending = None     # what the last statement did, not yet reported
        self.loops = []         # [node, iterable, round]
        self.values = []        # intermediate values: [node, value]
        self.comprehensions = []
        self.rounds = {}        # rounds of each `while`
        self.suspended = None   # weak reference to the generator, while it waits
        self.failed = None      # exception not handled yet
        self.closing = False    # an exception is ending a suspended frame
        self.line = None
        self.last_node = None   # statement of the last step
        self.announced = None   # statement about to run, and the step that says so


class Recorder:
    def __init__(self, source, filename, nodes, inputs, max_steps):
        self.pictures = None    # what the program draws; see program_pictures
        self.source, self.filename, self.nodes = source, filename, nodes
        self.lines = source.splitlines()
        self.inputs, self.max_steps = deque(inputs), max_steps
        self.steps, self.objects, self.object_index = [], [], {}
        self.numbers, self.alive = {}, []
        self.states, self.keys = {}, 0
        self.output, self.typed, self.length, self.typed_count = [], [], 0, 0
        self.reported = 0, 0    # output and inputs that previous steps already told
        self.active = False
        for statement in ast.walk(nodes[0]):
            for child in ast.iter_child_nodes(statement):
                child._parent = statement

    # Program output and input

    def write(self, text):
        self.output.append(text)
        self.length += len(text)

    def read(self, prompt=""):
        self.write(str(prompt))
        if not self.inputs:
            raise EOFError("EOF when reading a line")
        answer = self.inputs.popleft()
        self.typed.append([self.length, self.length + len(answer)])
        self.typed_count += 1
        self.write(answer + "\n")
        return answer

    # Objects

    def number(self, value):
        """Stable number of an object. Keeping it alive prevents id() reuse."""
        if id(value) not in self.numbers:
            self.numbers[id(value)] = len(self.numbers) + 1
            self.alive.append(value)
        return self.numbers[id(value)]

    def describe(self, value):
        """Description of an object and the objects it refers to."""
        kind = type(value)
        name = kind.__name__
        user = is_user_class(kind)

        def link(values):
            values = list(values)
            children.extend(values[:MAX_ITEMS])
            if len(values) > MAX_ITEMS:
                info["more"] = len(values) - MAX_ITEMS
            return [self.number(item) for item in values[:MAX_ITEMS]]

        def attributes(items):
            items = [(key, item) for key, item in items if not (key.startswith("__") and key.endswith("__"))]
            children.extend(item for _, item in items)
            return [[key, self.number(item)] for key, item in items]

        children, info = [], {"type": name}
        if isinstance(value, dict):
            pairs = list(dict.items(value))
            info["pairs"] = [list(pair) for pair in zip(link(k for k, _ in pairs), link(v for _, v in pairs))]
        elif isinstance(value, (list, tuple)):
            info["items"] = link((list if isinstance(value, list) else tuple).__iter__(value))
        elif isinstance(value, deque):
            info["items"] = link(value)
        elif isinstance(value, (set, frozenset)):
            info["members"] = link(value)
        elif isinstance(value, range) and max(abs(value.start), abs(value.stop), abs(value.step)) < 2 ** 53:
            # The browser works out the numbers: they may be millions.
            info["range"] = [value.start, value.stop, value.step, len(value)]
        elif isinstance(value, types.FunctionType):
            info["type"] = "function"
            try:
                signature = ", ".join(str(p).split(":")[0].split(" = ")[0].split("=")[0]
                                      for p in inspect.signature(value).parameters.values())
            except (TypeError, ValueError):
                signature = ""
            info["text"] = f"{value.__name__}({signature})"
            if value.__closure__:
                cells = []
                for free, cell in zip(value.__code__.co_freevars, value.__closure__):
                    try:
                        cells.append((free, cell.cell_contents))
                    except ValueError:
                        pass
                info["attributes"] = attributes(cells)
        elif isinstance(value, type):
            info["type"] = "class"
            info["text"] = value.__name__
            if is_user_class(value):
                bases = [base for base in value.__bases__ if base is not object]
                info["attributes"] = attributes(
                    (key, item) for key, item in list(vars(value).items())
                    if (not key.startswith("_") or key == "__init__" or isinstance(item, types.FunctionType))
                    if not isinstance(item, types.MemberDescriptorType))
                if bases:
                    children.extend(bases)
                    info["links"] = [["herda de", self.number(base)] for base in bases]
        elif isinstance(value, types.ModuleType):
            info["type"], info["text"] = "module", value.__name__
        elif isinstance(value, BaseException):
            info["text"] = shorten(", ".join(spell(item) for item in value.args), MAX_TEXT)
        elif isinstance(value, str):
            info["text"], info["string"] = shorten(str.__str__(value), MAX_TEXT), True
        elif not user:
            plain = kind in (int, float, complex, bool, bytes) or value is None
            info["text"] = shorten(spell(value), MAX_TEXT) if plain else shorten(" ".join(spell(value).split()))

        if user:
            found = []
            try:
                found = list(object.__getattribute__(value, "__dict__").items())
            except AttributeError:
                pass
            for owner in kind.__mro__:
                slots = owner.__dict__.get("__slots__", ()) if is_user_class(owner) else ()
                for slot in [slots] if isinstance(slots, str) else slots:
                    try:
                        found.append((slot, owner.__dict__[slot].__get__(value)))
                    except (AttributeError, KeyError):
                        pass
            info["attributes"] = attributes(found)
            children.append(kind)
            info["links"] = [["classe", self.number(kind)]]
        return info, children

    def store(self, info):
        text = json.dumps(info, ensure_ascii=False, sort_keys=True)
        if text not in self.object_index:
            self.object_index[text] = len(self.objects)
            self.objects.append(info)
        return self.object_index[text]

    # Frames

    def is_mine(self, frame):
        return frame.f_code.co_filename == self.filename and not frame.f_code.co_name.startswith("<generic")

    def state(self, frame):
        return self.states[frame]

    def visible(self, frame):
        """Names of a frame, in order, without Python's internal ones."""
        found = dict(frame.f_locals)
        return [(name, value) for name, value in found.items()
                if not name.startswith(("_viz_", ".")) and not (name.startswith("__") and name.endswith("__"))]

    def lookup(self, frame, name):
        found = frame.f_locals
        if name in found:
            return found[name]
        if self.is_local(frame, name):
            return inspect.Parameter.empty
        return frame.f_globals.get(name, inspect.Parameter.empty)

    @staticmethod
    def is_local(frame, name):
        """Whether a name belongs to the function, even before it is bound."""
        code = frame.f_code
        return bool(code.co_flags & inspect.CO_OPTIMIZED) and name in code.co_varnames + code.co_cellvars

    def snapshot(self, current):
        stack, frame = [], current
        while frame:
            if frame in self.states:
                stack.append(frame)
            frame = frame.f_back
        stack.reverse()
        self.forget_finished()
        waiting = [frame for frame, state in self.states.items() if state.suspended and frame not in stack]
        ordered = stack[:1] + waiting + stack[1:]
        frames, roots, marks = [], [], []
        for frame in ordered:
            state = self.states[frame]
            # Python runs a comprehension inside the frame and changes what the
            # frame reports meanwhile, so keep the names it had before.
            names = state.comprehensions[0]["outside"] if state.comprehensions else self.visible(frame)
            info = {"key": state.key, "label": state.label,
                    "names": [[name, self.number(value)] for name, value in names]}
            roots.extend(value for _, value in names)
            if state.suspended:
                info["suspended"] = True
            elif state.kind != "module" and (caller := self.caller_step(frame)):
                info["caller"] = self.states[caller].key
            if state.failed is not None:
                info["failed"] = self.number(state.failed)
                roots.append(state.failed)
            extra = []
            for node, iterable, position in state.loops:
                walked = self.iterated(node.iter, iterable, frame)
                if not isinstance(node.iter, ast.Name) and walked is iterable:
                    extra.append([self.text(node.iter), self.number(iterable)])
                    roots.append(iterable)
                marks.append([self.number(walked), position])
            for node, value in state.values:
                extra.append([self.text(node), self.number(value)])
                roots.append(value)
            if extra:
                info["values"] = extra
            frames.append(info)
            for number, scope in enumerate(state.comprehensions):
                roots.extend(scope["names"].values())
                roots.extend(scope["results"])
                frames.append({"key": f"{state.key}c{number}", "label": "compreensão",
                               "names": [[name, self.number(value)] for name, value in scope["names"].items()],
                               "results": [self.number(value) for value in scope["results"][-MAX_ITEMS:]]})
        heap, queue = {}, deque(roots)
        while queue and len(heap) < 300:
            value = queue.popleft()
            number = self.number(value)
            if number not in heap:
                info, children = self.describe(value)
                heap[number] = self.store(info)
                queue.extend(children)
        return {"frames": frames, "heap": heap, "marks": [mark for mark in marks if mark[0] in heap]}

    @staticmethod
    def generator(frame):
        """The generator or coroutine that owns a frame."""
        for value in gc.get_objects():
            if isinstance(value, (types.GeneratorType, types.CoroutineType, types.AsyncGeneratorType)):
                if frame in (getattr(value, name, None) for name in ("gi_frame", "cr_frame", "ag_frame")):
                    return weakref.ref(value)
        return None

    def forget_finished(self):
        """Drop suspended frames closed without an event, as by close()."""
        for frame, state in list(self.states.items()):
            if state.suspended:
                value = state.suspended()
                if value is None or not any(getattr(value, name, None) for name in ("gi_frame", "cr_frame", "ag_frame")):
                    del self.states[frame]

    def iterated(self, node, iterable, frame):
        """The collection a loop walks, seen through d.items() or enumerate(x)."""
        if isinstance(node, ast.Call):
            source = None
            if isinstance(node.func, ast.Attribute) and node.func.attr in ("items", "keys", "values"):
                source = node.func.value
            elif isinstance(node.func, ast.Name) and node.func.id == "enumerate" and node.args:
                source = node.args[0]
            if isinstance(source, ast.Name):
                found = self.lookup(frame, source.id)
                if found is not inspect.Parameter.empty:
                    return found
        return iterable

    # Steps

    def text(self, node, limit=60):
        found = ast.get_source_segment(self.source, node) or ast.unparse(node)
        if "\n" in found:
            found = re.sub(r"([(\[{])\s*\n\s*|,?\s*\n\s*([)\]}])", r"\1\2", found)
        return shorten(" ".join(found.split()), limit)

    def header(self, node):
        """First and last line of a statement, without the block below it."""
        if isinstance(node, ast.match_case):
            node = node.pattern
        first, last = node.lineno, node.end_lineno
        body = getattr(node, "body", None)
        if isinstance(body, list) and body:
            last = max(node.lineno, min(last, body[0].lineno - 1))
        if isinstance(node, ast.Match):
            last = max(node.lineno, node.cases[0].pattern.lineno - 1)
        return [first, last]

    def extent(self, node):
        """Lines a statement takes when it runs: a definition includes the whole body."""
        if isinstance(node, DEFINITIONS):
            return [min([node.lineno, *(item.lineno for item in node.decorator_list)]), node.end_lineno]
        return self.header(node)

    def add(self, frame, node, caption, kind, upcoming=None, will=None, **extra):
        if len(self.steps) >= self.max_steps:
            raise StepLimit(node.lineno if node is not None else 0)
        lines = self.header if kind == "call" else self.extent
        step = {"line": lines(node) if node is not None else None, "next": None,
                "say": caption, "will": "", "kind": kind, "out": self.length, **self.snapshot(frame), **extra}
        if self.pictures and (seen := self.pictures.now()):
            step["pictures"] = seen
        self.steps.append(step)
        self.last_state = self.state(frame)
        self.last_state.last_node = node
        self.reported = self.length, self.typed_count
        self.announce(frame, upcoming, will)

    def announce(self, frame, upcoming, will=None):
        """Say in the last step what is going to happen."""
        if self.steps and upcoming is not None:
            self.steps[-1]["next"] = self.extent(upcoming)
            state = self.state(frame)
            last, line = state.last_node, self.extent(upcoming)[0]
            repeats = will is not None and isinstance(upcoming, (ast.For, ast.AsyncFor, ast.While)) and last is not upcoming
            jump = "" if will is not None or state.failed is not None else self.leaving(last, upcoming)
            if self.is_plain(last):
                if repeats or jump:
                    self.foresee(state, f"voltar para a linha {line}" if repeats else f"pular para a linha {line}")
                jump = ""
            elif repeats and not isinstance(last, ast.Continue):
                jump = "Esta iteração terminou, e a execução volta ao início do laço. "
            self.steps[-1]["will"] = jump + (self.forecast(frame, upcoming) if will is None else will)
            if state.announced is None or state.announced[0] is not upcoming:
                state.announced = upcoming, self.steps[-1]

    def is_plain(self, node):
        """Whether a statement has no block of its own and does not jump by itself."""
        return isinstance(node, ast.stmt) and not hasattr(node, "body") and not isinstance(
            node, (ast.Break, ast.Continue, ast.Return, ast.Raise, ast.Match))

    def foresee(self, state, move):
        """Complete what was said before the last line of a block ran.

        The recorder only finds out that the block ended when the next line is
        known, so it goes back to the step that announced the last line.
        """
        if state.announced and state.announced[0] is state.last_node:
            state.announced[1]["will"] += f" Esta é a última linha do bloco, então depois a execução vai {move}."
            state.announced = None

    def flush(self, frame, upcoming=None, will=None):
        """Report what the previous statement did, now that it is complete."""
        state = self.state(frame)
        pending, state.pending = state.pending, None
        if pending:
            node, kind, data = pending
            state.values = []
            caption = self.explain(frame, node, kind, data)
            if caption:
                self.add(frame, node, caption, kind, upcoming, will)
                return
        self.announce(frame, upcoming, will)

    def leaving(self, node, upcoming):
        """Tell that a block ended and where the execution goes, or "" if none did."""
        if node is None or node is upcoming:
            return ""
        kept = set()
        while upcoming is not None:
            kept.add(upcoming)
            upcoming = getattr(upcoming, "_parent", None)
        path, left = [], []
        while node is not None and node not in kept and not isinstance(
                node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            path.append(node)
            if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While)):
                left.append(len(path))
            node = getattr(node, "_parent", None)
        if not left:
            return ""
        path = path[:left[-1]]
        block, inner = path[-1], path[0]
        where = f"depois do {self.block_name(block)}"
        if isinstance(block, ast.If) and not isinstance(inner, ast.If):
            return f"O bloco do `{self.branch(path)}` terminou, e a execução pula para {where}. "
        if isinstance(block, ast.If) and len(left) > 1 and not self.is_elif_of(inner, block):
            return f"O bloco do `{self.branch(path)}` terminou, e a execução pula para {where}. "
        return f"A execução pula para {where}. "

    def is_elif_of(self, node, block):
        while node is not block and self.keyword(node) == "elif":
            node = node._parent
        return node is block

    def block_name(self, block):
        if isinstance(block, ast.If):
            return f"`{self.whole_if(block)}`"
        return "laço `while`" if isinstance(block, ast.While) else "laço `for`"

    def finish(self):
        """The program ran out of lines: the execution reaches the blank last one."""
        last, state = self.steps[-1], self.last_state
        end = len(self.source.rstrip("\n").splitlines()) + 1
        if self.is_plain(state.last_node) and self.leaving(state.last_node, None):
            self.foresee(state, f"pular para a linha {end}")
        last.update(next=[end, end], will=f"A execução chegou à linha {end}. "
                    "Não há mais nada para executar, e o programa terminou.")

    def branch(self, path):
        """Which part of an `if` contains the innermost statement of the path."""
        block, inner = path[-1], path[-2]
        if inner in block.body:
            return self.keyword(block)
        if isinstance(inner, ast.If) and self.keyword(inner) == "elif":
            return self.branch(path[:-1]) if len(path) > 2 else "elif"
        return "else"

    def whole_if(self, node):
        """"if", "if/else", "if/elif" or "if/elif/else", as written in the program."""
        parts = ["if"]
        while len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If) and self.keyword(node.orelse[0]) == "elif":
            node = node.orelse[0]
            if "elif" not in parts:
                parts.append("elif")
        return "/".join(parts + ["else"] * bool(node.orelse))

    def leave_loops(self, state, node):
        """Forget loops that do not contain the statement about to run."""
        parents = set()
        while node is not None:
            parents.add(node)
            node = getattr(node, "_parent", None)
        state.loops = [loop for loop in state.loops if loop[0] in parents]

    # Hooks

    @guarded
    def step(self, index):
        frame, node = sys._getframe(2), self.nodes[index]
        state = self.state(frame)
        state.failed, state.closing = None, False
        state.comprehensions = []
        self.leave_loops(state, node)
        self.flush(frame, node)
        state.line = node.lineno
        state.rounds.pop(node, None)
        if isinstance(node, (ast.Break, ast.Continue)):
            self.add(frame, node, self.explain_statement(frame, node, {}, self.length, self.typed_count, None),
                     "statement", *self.after_jump(node))
            return
        before = {name: self.lookup(frame, name) for name in self.bound(node)}
        state.pending = (node, "statement", (before, self.length, self.typed_count, self.receiver(frame, node)))

    def bound(self, node):
        if isinstance(node, ast.Assign):
            return names_in(node.targets)
        if isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            return names_in([node.target])
        return []

    def receiver(self, frame, node):
        """For `name.method(...)`, the object and its description before the call."""
        if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute) and isinstance(node.value.func.value, ast.Name)):
            value = self.lookup(frame, node.value.func.value.id)
            if value is not inspect.Parameter.empty:
                return value, self.describe(value)[0]
        return None

    def test(self, index, value):
        passed = bool(value)  # may run the program's own code, and fail
        self.tested(index, passed)
        return passed

    @guarded
    def tested(self, index, passed):
        frame = sys._getframe(3)
        node, state = self.nodes[index], self.state(frame)
        rounds = 0
        if isinstance(node, ast.While):
            state.rounds[node] = rounds = state.rounds.get(node, 0) + 1
        state.pending = (node, "test", (passed, rounds))

    @guarded
    def iter(self, index, value):
        frame = sys._getframe(2)
        node, state = self.nodes[index], self.state(frame)
        state.loops.append([node, value, -1])
        return value

    @guarded
    def round(self, index):
        frame = sys._getframe(2)
        node, state = self.nodes[index], self.state(frame)
        self.leave_loops(state, node.body[0])
        state.loops[-1][2] += 1
        state.pending = (node, "round", state.loops[-1][2] + 1)

    @guarded
    def tail(self, index):
        """End of a round: report it before the loop's names change."""
        frame, node = sys._getframe(2), self.nodes[index]
        self.flush(frame, node, self.next_round(node))
        self.state(frame).line = node.lineno

    @guarded
    def end(self, index):
        frame = sys._getframe(2)
        node, state = self.nodes[index], self.state(frame)
        final = isinstance(node, (ast.Try, ast.TryStar))
        # A loop over an empty collection ends without any round.
        empty = any(loop[0] is node and loop[2] < 0 for loop in state.loops)
        # A loop that ends says so in its own step; until then the caption of the
        # previous round stands.
        if final:
            self.flush(frame, node.finalbody[0])
        else:
            self.flush(frame, node, None if empty else self.next_round(node) if isinstance(node, (ast.For, ast.AsyncFor)) else
                       "O bloco `with` vai terminar, e o recurso vai ser liberado.")
        state.failed = None
        if isinstance(node, (ast.For, ast.AsyncFor)):
            self.leave_loops(state, node)
            state.loops = [loop for loop in state.loops if loop[0] is not node]
        if not final:
            state.pending = (node, "end", "empty" if empty else None)
        elif self.steps:
            self.steps[-1]["will"] = "O bloco `finally` vai ser executado, como sempre acontece, com ou sem erro."

    @guarded
    def mark(self, index):
        frame = sys._getframe(2)
        node, state = self.nodes[index], self.state(frame)
        if isinstance(node, (ast.With, ast.AsyncWith, ast.match_case)):
            state.pending = None
        else:
            self.flush(frame, node)
        failed, state.failed = state.failed, None
        state.pending = (node, "mark", failed)

    @guarded
    def value(self, index, value):
        frame = sys._getframe(2)
        state = self.states.get(frame)
        node = self.nodes[index]
        if state is None or value is None and isinstance(node, ast.Call):
            return value
        inside = {id(child) for child in ast.walk(node)}
        state.values = [item for item in state.values if id(item[0]) not in inside] + [[node, value]]
        owner = node
        while not isinstance(owner, ast.stmt):
            owner = owner._parent
        self.add(frame, owner, f"`{self.text(node)}` resultou em {quote(value)}.", "value", owner,
                 self.after_value(node, owner),
                 focus=[node.lineno, self.column(node.lineno, node.col_offset),
                        node.end_lineno, self.column(node.end_lineno, node.end_col_offset)])
        return value

    def column(self, line, offset):
        return len(self.lines[line - 1].encode()[:offset].decode())

    # Comprehensions run inside the frame that contains them, so their names
    # are shown in a scope of their own.

    @guarded
    def comp(self, index, *arguments):
        state = self.states.get(sys._getframe(2))
        if state is None:
            return arguments[-1] if arguments else None
        if not arguments:
            outer = state.comprehensions
            outside = outer[0]["outside"] if outer else self.visible(sys._getframe(2))
            outer.append({"index": index, "names": {}, "results": [], "round": 0, "outside": outside})
            return None
        state.comprehensions = [scope for scope in state.comprehensions if scope["index"] != index]
        return arguments[-1]

    def scope(self, frame, index):
        state = self.states.get(frame)
        for scope in reversed(state.comprehensions if state else []):
            if scope["index"] == index:
                return scope
        return None

    @guarded
    def item(self, index, test, names, value):
        frame = sys._getframe(2)
        scope = self.scope(frame, index)
        passed = bool(value)
        if scope is not None and not passed:
            scope["names"].update(names)
            scope["round"] += 1
            node = self.owner(index)
            self.add(frame, node, f"{scope['round']}ª iteração da compreensão: {self.named(names)}. A condição "
                     f"`{self.text(self.nodes[test])}` é falsa, e o item ficou fora do resultado.", "comprehension",
                     node, COMPREHENSION_GOES_ON)
        return passed

    @guarded
    def enter(self, index, names):
        scope = self.scope(sys._getframe(2), index)
        if scope is not None:
            scope["names"].update(names)
            scope["round"] += 1

    @guarded
    def result(self, index, part, _, value):
        frame = sys._getframe(2)
        scope = self.scope(frame, index)
        if scope is None:
            return value
        if part == "key":
            scope["key"] = value
            return value
        node, shown = self.owner(index), quote(value)
        if part == "value":
            shown = f"`{shorten(spell(scope['key']))}: {shorten(spell(value))}`"
            scope["results"].append(scope["key"])
        scope["results"].append(value)
        self.add(frame, node, f"{scope['round']}ª iteração da compreensão: {self.named(scope['names'])}, e {shown} "
                 "entrou no resultado.", "comprehension", node, COMPREHENSION_GOES_ON)
        return value

    def named(self, names):
        return joined(f"`{name}` indica {quote(value)}" for name, value in names.items()) if names else "nova iteração"

    def owner(self, index):
        node = self.nodes[index]
        while not isinstance(node, ast.stmt):
            node = node._parent
        return node

    # Calls, returns and exceptions, reported by sys.settrace

    @guarded
    def trace(self, frame, event, argument):
        if not self.active or not self.is_mine(frame):
            return None
        frame.f_trace_lines = False
        if event == "call":
            self.on_call(frame)
        elif event == "return":
            self.on_return(frame, argument)
        elif event == "exception":
            self.on_exception(frame, argument[1])
        return self.trace

    def caller_step(self, frame):
        frame = frame.f_back
        while frame and frame not in self.states:
            frame = frame.f_back
        return frame

    def on_call(self, frame):
        code = frame.f_code
        if frame in self.states:
            state = self.states[frame]
            state.suspended = None
            who = f"de `{state.label}`" if "(" in state.label else f"da {state.label}"
            self.add(frame, self.at(state.line), f"A execução {who} continuou.", "resume",
                     self.at(state.line), f"A linha {state.line} vai continuar de onde parou.")
            return
        self.keys += 1
        if code.co_name == "<module>":
            self.states[frame] = state = FrameState(self.keys, "programa principal", "module")
            state.line = 1
            first = next((node for node in self.nodes[0].body), None)
            self.add(frame, None, "O programa ainda não executou nenhuma linha.", "start", first)
            return
        is_class = not code.co_flags & inspect.CO_OPTIMIZED
        arguments = inspect.getargs(code)
        names = arguments.args + [name for name in (arguments.varargs, arguments.varkw) if name]
        values = {name: frame.f_locals[name] for name in names if name in frame.f_locals}
        line = code.co_firstlineno
        if is_class:
            label, caption = f"classe {code.co_name}", f"O corpo da classe `{code.co_name}` começou a ser executado."
        elif code.co_name == "<genexpr>":
            label, caption = "expressão geradora", "A expressão geradora começou a ser executada."
        else:
            name = "lambda" if code.co_name == "<lambda>" else code.co_name
            shown = [self.brief(value) for name_, value in values.items() if name_ != "self"]
            label = f"{name}({shorten(', '.join(shown), 34)})"
            caption = f"A função `{name}` começou a ser executada em um contexto novo, com as variáveis dela."
            if values:
                caption += f" {self.parameters(values, self.definition(code))}"
        definition = self.definition(code)
        # The body of a generator only starts later, away from the call.
        if not is_class and not code.co_flags & (inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR):
            self.tell_call(frame, definition, name, names, values)
        self.states[frame] = state = FrameState(self.keys, label, "class" if is_class else "function")
        state.line = line
        body = getattr(definition, "body", None)
        first = body[0] if isinstance(body, list) else None
        if first is not None and ast.get_docstring(definition) and len(body) > 1:
            first = body[1]
        will = None
        if first is None and definition is not None:
            value = self.text(definition.elt if isinstance(definition, ast.GeneratorExp) else definition.body)
            will = f"A expressão `{value}` vai ser calculada."
        self.add(frame, definition, caption, "call", first if first is not None else definition, will)

    def tell_call(self, frame, definition, name, names, values):
        """A step of its own for the call: the arguments, before the line of the `def` receives them."""
        caller, line = self.caller_line(frame)
        if caller is None or definition is None or self.header(definition)[0] == self.header(line)[0]:
            return
        def code_of(call):
            value = self.called(caller, call.func)
            if isinstance(value, type):
                value = inspect.getattr_static(value, "__init__", None)
            return getattr(value, "__code__", None)

        matching = [call for call in self.program_calls(caller, line) if code_of(call) is frame.f_code]
        call = matching[0] if len({ast.dump(item) for item in matching}) == 1 else None
        # The pairs are only told when each argument clearly goes to one parameter.
        pairs = None
        if call is not None and not frame.f_code.co_flags & (inspect.CO_VARARGS | inspect.CO_VARKEYWORDS) and \
                not any(isinstance(item, ast.Starred) for item in call.args) and all(item.arg for item in call.keywords):
            # The object of a method is not written among the arguments.
            called = self.called(caller, call.func)
            owner = called if isinstance(called, type) else isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) \
                and not isinstance(self.lookup(caller, call.func.value.id), (type, types.ModuleType))
            implicit = names[:1] if owner else []
            pairs = [*zip(names[len(implicit):], call.args), *((item.arg, item.value) for item in call.keywords)]
        if not matching:
            said = f"A função `{name}` foi chamada enquanto a linha {line.lineno} era executada."
        elif call is None:
            said = f"A linha {line.lineno} chamou a função `{name}`."
        else:
            said = f"A linha {line.lineno} chamou `{self.text(call, 50)}`."
        if pairs:
            told = [quote(values[parameter]) if isinstance(node, ast.Constant) else
                    f"`{self.text(node, 40)}`, que vale {quote(values[parameter])}" if len(pairs) == 1 else
                    f"`{self.text(node, 40)}` ({quote(values[parameter])})" for parameter, node in pairs]
            said += f" O argumento é {told[0]}." if len(told) == 1 else f" Os argumentos são {joined(told)}."
        self.add(caller, line, said, "arguments")
        first = self.header(definition)[0]
        received = [f"`{parameter}`" for parameter, _ in pairs or []]
        if pairs is None:
            will = f"A linha {first} vai ligar os parâmetros aos argumentos." if names else f"A linha {first} vai iniciar a função."
        elif len(received) == 1:
            will = f"A linha {first} vai ligar o parâmetro {received[0]} a esse argumento."
        elif received:
            will = f"A linha {first} vai ligar os parâmetros {joined(received)} a esses argumentos."
        else:
            will = f"A linha {first} vai iniciar a função, sem receber argumentos."
        if pairs is not None and implicit:
            will += f" O parâmetro `{implicit[0]}` vai ser ligado ao objeto."
            received.append(f"`{implicit[0]}`")
        if pairs is not None and (default := [f"`{item}`" for item in names if f"`{item}`" not in received]):
            will += (f" O parâmetro {default[0]} vai ter o valor padrão." if len(default) == 1
                     else f" Os parâmetros {joined(default)} vão ter os valores padrão.")
        self.steps[-1].update(next=self.header(definition), will=will)

    @staticmethod
    def brief(value):
        """Argument as shown in the title of a frame, which is narrow."""
        text = spell(value)
        ends = {list: "[…]", tuple: "(…)", dict: "{…}", set: "{…}"}
        return ends[type(value)] if type(value) in ends and len(text) > 12 else shorten(text, 14)

    def parameters(self, values, definition):
        """The binding of parameters, which is the first thing a function does when it runs."""
        takes = getattr(definition, "args", None)
        # Default values, `self` and the tuple of `*args` are not arguments written in the call.
        direct = takes and not (takes.defaults or any(takes.kw_defaults) or takes.vararg or takes.kwarg) and "self" not in values
        if len(values) == 1:
            (name, value), = values.items()
            return f"O parâmetro `{name}` foi ligado a{'o argumento' if direct else ''} {quote(value)}."
        pairs = joined(f"`{name}` a {quote(value)}" for name, value in values.items())
        return f"Os parâmetros foram ligados{' aos argumentos' if direct else ''}: {pairs}."

    def definition(self, code):
        kinds = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda, ast.GeneratorExp)
        for node in self.nodes:
            if isinstance(node, kinds):
                first = min([node.lineno] + [item.lineno for item in getattr(node, "decorator_list", [])])
                name = getattr(node, "name", {ast.Lambda: "<lambda>", ast.GeneratorExp: "<genexpr>"}.get(type(node)))
                if first == code.co_firstlineno and name == code.co_name:
                    return node
        return None

    def at(self, line):
        return next((node for node in self.nodes if isinstance(node, ast.stmt) and node.lineno == line), None)

    def on_return(self, frame, value):
        state = self.states.get(frame)
        if state is None:
            return
        operation = opcode.opname[frame.f_code.co_code[frame.f_lasti]]
        node = state.pending[0] if state.pending else self.at(state.line)
        if operation in SUSPENDS and not state.closing:
            state.suspended = self.generator(frame)
            if frame.f_code.co_flags & inspect.CO_COROUTINE:
                caption = f"`{state.label}` chegou a um `await` e está suspensa."
            else:
                caption = f"`yield` entregou {quote(value)}, e `{state.label}` está suspensa."
                if frame.f_code.co_name == "<genexpr>":
                    caption = f"A expressão geradora entregou {quote(value)} e está suspensa."
                if frame.f_code.co_flags & inspect.CO_ASYNC_GENERATOR:
                    caption = f"`{state.label}` entregou um valor e está suspensa."
            caller, line = self.caller_line(frame)
            will = "Outra tarefa vai ser executada enquanto esta espera." if caller is None or \
                frame.f_code.co_flags & inspect.CO_COROUTINE else f"A execução vai voltar para a linha {line.lineno}."
            self.add(frame, node, caption, "yield")
            self.steps[-1]["will"] = will
            if caller is not None:
                self.steps[-1]["next"] = self.header(line)
            return
        if operation not in RETURNS:
            # Leaving because of an exception.
            if state.failed is not None and state.kind != "module" and self.steps:
                self.steps[-1]["will"] = "Esta chamada vai ser encerrada, e a exceção vai subir para quem chamou."
            del self.states[frame]
            return
        if state.kind == "module":
            self.flush(frame)
            return
        explicit = isinstance(node, ast.Return) and state.pending
        if explicit or frame.f_code.co_name == "<lambda>":
            node = node if explicit else self.definition(frame.f_code)
            expression = node.value if explicit else node.body
            if expression is None or isinstance(expression, (ast.Constant, ast.Name)):
                caption = f"O valor de retorno de `{state.label}` foi {quote(value)}."
            else:
                caption = f"Em `{state.label}`, `{self.text(expression)}` resultou em {quote(value)}."
            state.pending, state.values = None, []
            self.leave(frame, node, caption, value)
        elif state.kind == "class":
            self.flush(frame)
            self.steps[-1]["will"] = "O corpo da classe vai terminar, e a classe vai ficar pronta."
        else:
            self.flush(frame)
            generator = frame.f_code.co_flags & (inspect.CO_GENERATOR | inspect.CO_ASYNC_GENERATOR)
            if self.steps[-1]["will"] == "":
                self.steps[-1]["will"] = ("" if self.is_plain(state.last_node) else self.leaving(state.last_node, None)) + (
                    "Não há mais linhas: o gerador vai terminar." if generator else
                                          "A função vai terminar, porque não há mais linhas para executar.")
            self.leave(frame, node, "O gerador chegou ao fim e não tem mais valores." if generator
                       else "O objeto foi preparado, e `__init__` chegou ao fim." if frame.f_code.co_name == "__init__"
                       else f"A chamada `{state.label}` chegou ao fim sem um `return`, então o valor de retorno dela foi `None`.", value)
        del self.states[frame]

    def caller_line(self, frame):
        """The running statement that called this frame, if it is in the program."""
        caller = self.caller_step(frame)
        if caller is None:
            return None, None
        pending = self.states[caller].pending
        node = pending[0] if pending else self.at(self.states[caller].line)
        return (caller, node) if node is not None else (None, None)

    def leave(self, frame, node, caption, value):
        """Last step of a call: the value goes back to the line that called."""
        caller, line = self.caller_line(frame)
        self.add(frame, node, caption, "return", result=self.number(value))
        self.reach(value)
        generator = frame.f_code.co_flags & (inspect.CO_GENERATOR | inspect.CO_ASYNC_GENERATOR)
        step = self.steps[-1]
        if caller is None:
            step["will"] = "O contexto desta chamada vai desaparecer."
            return
        step["next"] = self.header(line)
        if generator or frame.f_code.co_name == "__init__":
            step["will"] = f"A execução vai voltar para a linha {line.lineno}."
        else:
            # Named like the frames, with their arguments: in a recursion, "the function" could be any of them.
            receiver = self.states[caller].label
            place = f"a chamada `{receiver}`, na linha {line.lineno}" if "(" in receiver else f"a linha {line.lineno}"
            step["will"] = f"A chamada `{self.states[frame].label}` retorna {quote(value)} para {place}{self.remainder(caller, line, frame, value)}."

    def substitution(self, frame, line, returning, returned):
        """" `n * f(1)`, que é igual a `n * 1`, que é igual a `2 * 1`", for a calculation with a single call.

        Empty when the calculation has anything but numbers, texts, names and operators.
        """
        label = self.states[returning].label
        # A function that changes variables of others could make the values shown here wrong.
        if "…" in label or any(isinstance(item, (ast.Global, ast.Nonlocal)) for item in ast.walk(self.nodes[0])):
            return ""

        def write(node, call, values):
            if isinstance(node, ast.Call):
                if getattr(self.called(frame, node.func), "__code__", None) is not returning.f_code:
                    raise ValueError
                return ast.Name(call)
            if isinstance(node, ast.BinOp):
                return ast.BinOp(write(node.left, call, values), node.op, write(node.right, call, values))
            if isinstance(node, ast.UnaryOp):
                return ast.UnaryOp(node.op, write(node.operand, call, values))
            if isinstance(node, ast.Name):
                return ast.Name(operand(self.simple_value(frame, node, {}))) if values else node
            if isinstance(node, ast.Constant):
                return ast.Name(self.text(node))
            raise ValueError

        def operand(value):
            if type(value) not in (int, float, str, bool):
                raise ValueError
            return f"({spell(value)})" if spell(value).startswith("-") else spell(value)

        try:
            steps = [ast.unparse(write(line.value, *how)) for how in
                     ((label, False), (operand(returned), False), (operand(returned), True))]
        except ValueError:
            return ""
        return ", que é igual a ".join(f"`{step}`" for step in dict.fromkeys(steps)) if max(map(len, steps)) <= 60 else ""

    def remainder(self, frame, line, returning, returned):
        """What a line still has to do when a function it called returns."""
        code = returning.f_code
        value = getattr(line, "value", None)
        if isinstance(line, (ast.With, ast.AsyncWith, ast.For, ast.AsyncFor)):
            return ""
        calls = self.program_calls(frame, line)
        same = [i for i, call in enumerate(calls)
                if getattr(self.called(frame, call.func), "__code__", None) is code]
        if len(calls) > 1 or self.is_conditional(line):
            if len(same) != 1 or self.is_conditional(line):
                return ", que vai continuar o cálculo"
            if same[0] < len(calls) - 1:
                return f", que em seguida vai chamar `{self.text(calls[same[0] + 1], 50)}`"
        if isinstance(line, ast.Return):
            return "" if isinstance(value, ast.Call) else ", que vai terminar de calcular " + \
                ((len(calls) == 1 and self.substitution(frame, line, returning, returned)) or f"`{self.text(value)}`")
        if isinstance(line, ast.Assign) and isinstance(line.targets[0], ast.Name):
            name = line.targets[0].id
            return f", e esse valor vai ser atribuído à variável `{name}`" if isinstance(value, ast.Call) and \
                self.program_calls(frame, value)[-1:] == [value] else f", que vai terminar o cálculo de `{name}`" + \
                (f": {shown}" if len(calls) == 1 and (shown := self.substitution(frame, line, returning, returned)) else "")
        if self.calls_builtin(line, "print"):
            return ", que vai usar esse valor no `print`"
        return ""

    # Captions about what is going to happen

    def program_calls(self, frame, node):
        """Calls to functions and classes of the program, in the order they run.

        Calls that may not happen, as in `a() and b()`, are left out.
        """
        found = []

        def visit(item):
            if isinstance(item, (ast.Lambda, ast.stmt, ast.GeneratorExp, *COMPREHENSIONS)) and item is not node:
                return
            children = ast.iter_child_nodes(item)
            if isinstance(item, ast.BoolOp):
                children = item.values[:1]
            elif isinstance(item, ast.IfExp):
                children = [item.test]
            for child in children:
                visit(child)
            if isinstance(item, ast.Call) and self.is_program_function(frame, item.func):
                found.append(item)

        if isinstance(node, (ast.If, ast.While)):
            node = node.test
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            node = node.iter
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return found
        visit(node)
        return found

    @staticmethod
    def is_conditional(node):
        return any(isinstance(item, (ast.BoolOp, ast.IfExp)) for item in ast.walk(node))

    def called(self, frame, function):
        """The function or class that a call refers to, when it is easy to tell."""
        value = None
        if isinstance(function, ast.Name):
            value = self.lookup(frame, function.id)
        elif isinstance(function, ast.Attribute) and isinstance(function.value, ast.Name):
            owner = self.lookup(frame, function.value.id)
            value = inspect.getattr_static(owner, function.attr, None)
        return value

    def is_program_function(self, frame, function):
        value = self.called(frame, function)
        if isinstance(value, types.FunctionType):
            return value.__code__.co_filename == self.filename
        return is_user_class(value)

    def call_phrase(self, frame, calls):
        """"chamar `a()` e depois `b()`", with the verb that suits each call."""
        parts, last = [], None
        for call in calls[:3]:
            value = self.called(frame, call.func)
            verb = "chamar"
            if isinstance(value, type):
                verb = "criar um objeto com"
            elif isinstance(value, types.FunctionType) and inspect.isgeneratorfunction(value):
                verb = "criar um gerador com"
            parts.append(("" if verb == last else verb + " ") + f"`{self.text(call, 50)}`")
            last = verb
        return " e depois ".join(parts) if len(parts) < 3 else ", depois ".join(parts)

    @staticmethod
    def calls_builtin(node, name):
        return (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name) and node.value.func.id == name)

    def used_names(self, frame, nodes):
        names = []
        for node in nodes:
            for item in ast.walk(node):
                if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load) and item.id not in names:
                    value = self.lookup(frame, item.id)
                    if value is not inspect.Parameter.empty and not callable(value):
                        names.append(item.id)
        return names

    def next_round(self, node):
        if isinstance(node, ast.While):
            return f"A linha {node.lineno} vai testar de novo a condição `{self.text(node.test)}`."
        if self.calls_range(node.iter):
            return f"A linha {node.lineno} vai buscar o próximo número de `{self.text(node.iter, 40)}`, se houver."
        return f"A linha {node.lineno} vai buscar o próximo item, se houver."

    def after_jump(self, node):
        loop = node._parent
        while not isinstance(loop, (ast.For, ast.AsyncFor, ast.While)):
            loop = loop._parent
        if isinstance(node, ast.Continue):
            return loop, self.next_round(loop)
        return None, None

    def after_value(self, node, owner):
        whole = getattr(owner, "value", None)
        if node is whole and isinstance(owner, ast.Assign) and isinstance(owner.targets[0], ast.Name):
            return f"Esse resultado vai ser atribuído à variável `{owner.targets[0].id}`."
        if node is whole and isinstance(owner, ast.Return):
            return "A função vai retornar esse resultado."
        return f"A linha {owner.lineno} vai continuar o cálculo."

    def forecast(self, frame, node):
        """What a statement is going to do, before it runs."""
        first, last = self.extent(node)
        line = f"A linha {first} vai "
        if isinstance(node, DEFINITIONS) and last > first:
            line = f"As linhas {first} {'e' if last == first + 1 else 'a'} {last} vão "
        calls = self.program_calls(frame, node)
        if isinstance(node, (ast.With, ast.AsyncWith, ast.Raise)):
            calls = []
        first = self.call_phrase(frame, calls) if calls else ""
        action = self.action(frame, node, calls)
        with_values = self.with_values(frame, node, calls)
        if first and action:
            return f"{line}{first} e {action}.{with_values}"
        return f"{line}{first or action}.{with_values}"

    def with_values(self, frame, node, calls):
        """" Como `n` é `3`, a chamada vai ser `fatorial(2)`.", when that is certain before the line runs."""
        # The first call of the main program may change what the next ones receive.
        if not calls or len(calls) > 1 and self.states[frame].kind == "module" or \
                any(isinstance(item, ast.NamedExpr) for item in ast.walk(node)):
            return ""
        shown, used = [], {}
        for call in calls:
            try:
                if not isinstance(self.called(frame, call.func), types.FunctionType):
                    return ""
                parts = [spell(self.simple_value(frame, item, used)) for item in call.args]
                parts += [f"{item.arg}={spell(self.simple_value(frame, item.value, used))}" for item in call.keywords if item.arg]
            except (ValueError, ArithmeticError, TypeError):
                return ""
            if len(parts) < len(call.args) + len(call.keywords):
                return ""
            shown.append(f"`{self.text(call.func)}({', '.join(parts)})`")
        if not used or any(len(item) > 60 for item in shown):
            return ""
        known = joined(f"`{name}` é {quote(value)}" for name, value in used.items())
        return f" Como {known}, " + (f"a chamada vai ser {shown[0]}." if len(shown) == 1 else f"as chamadas vão ser {joined(shown)}.")

    def calls_range(self, node):
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "range"

    def known_range(self, frame, node):
        """The object that `range(...)` is going to return, or None when that is not certain yet."""
        if self.lookup(frame, "range") not in (range, inspect.Parameter.empty):
            return None
        try:
            return range(*(self.simple_value(frame, argument, {}) for argument in node.args))
        except Exception:
            return None

    def simple_value(self, frame, node, used):
        """Value of an argument made of numbers, texts and names. Nothing of the program runs."""
        if isinstance(node, ast.Constant):
            value = node.value
        elif isinstance(node, ast.Name):
            value = used[node.id] = self.lookup(frame, node.id)
        elif isinstance(node, ast.BinOp) and type(node.op) in SIMPLE_OPERATIONS:
            value = SIMPLE_OPERATIONS[type(node.op)](self.simple_value(frame, node.left, used), self.simple_value(frame, node.right, used))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            value = -self.simple_value(frame, node.operand, used)
        else:
            raise ValueError
        # Lists and other objects that can change are left out: the function gets the same object, not a copy.
        if type(value) not in (int, float, str, bool) or type(value) is str and len(value) > 40:
            raise ValueError
        return value

    def action(self, frame, node, calls):
        """The verb phrase that follows "A linha N vai ...". May be empty after a call."""
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            return self.binding_action(frame, node, calls)
        if self.calls_builtin(node, "print"):
            arguments = node.value.args
            if calls:
                return "exibir o resultado" if len(calls) == 1 else "exibir os resultados"
            if not arguments:
                return "exibir uma linha em branco" if self.in_blank_line() else "terminar a linha que está sendo exibida"
            if len(arguments) == 1 and isinstance(arguments[0], ast.Constant):
                return f"exibir `{self.text(arguments[0])}`"
            names = self.used_names(frame, arguments)
            if len(arguments) == 1 and isinstance(arguments[0], ast.Name):
                return f"exibir o valor de `{arguments[0].id}`"
            if len(arguments) == 1 and not isinstance(arguments[0], (ast.Name, ast.JoinedStr)):
                return f"exibir o resultado de `{self.text(arguments[0], 50)}`"
            if not names:
                return "exibir uma mensagem"
            only_names = all(isinstance(argument, ast.Name) for argument in arguments)
            return "exibir " + ("" if only_names else "uma mensagem com ") + ("o valor de " if len(names) == 1 else "os valores de ") + joined(f"`{n}`" for n in names)
        if isinstance(node, ast.Expr):
            if calls:
                return ""
            if isinstance(node.value, ast.Yield):
                return "entregar um valor com `yield` e suspender a função"
            if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute):
                return f"executar o método `{node.value.func.attr}`, em `{self.text(node.value, 50)}`"
            return f"executar `{self.text(node.value, 50)}`"
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return f"definir a função `{node.name}`, sem executar o corpo dela"
        if isinstance(node, ast.ClassDef):
            return f"definir a classe `{node.name}`"
        if isinstance(node, ast.Return):
            if node.value is None:
                return "encerrar a função"
            if isinstance(node.value, ast.Constant):
                return f"encerrar a função e retornar {quote(node.value.value)}"
            if isinstance(node.value, ast.Name):
                return f"encerrar a função e retornar o valor de `{node.value.id}`"
            if calls and isinstance(node.value, ast.Call):
                return "retornar o resultado"
            return f"calcular `{self.text(node.value, 50)}` para retornar o resultado"
        if isinstance(node, (ast.If, ast.While)):
            return ("usar o resultado na condição " if calls else "testar a condição ") + f"`{self.text(node.test, 50)}`"
        if isinstance(node, (ast.For, ast.AsyncFor)):
            found = names_in([node.target])
            names = joined(f"`{name}`" for name in found) if found else "o alvo"
            if len(found) > 1:
                return f"começar um laço, em que {names} vão indicar as partes de um item de `{self.text(node.iter, 40)}` por vez"
            if self.calls_range(node.iter):
                numbers = self.known_range(frame, node.iter)
                shown = f"`{self.text(node.iter, 40)}`"
                if numbers is None:
                    return f"começar um laço, em que {names} vai indicar um número de {shown} por vez"
                if not numbers:
                    return f"começar um laço, mas {shown} não produz nenhum número"
                if len(numbers) == 1:
                    return f"começar um laço, em que {names} vai indicar o único número de {shown}: {numbers[0]}"
                return f"começar um laço, em que {names} vai indicar, um por vez, os números de {shown}: {listed(numbers)}"
            return f"começar um laço, em que {names} vai indicar um item de `{self.text(node.iter, 40)}` por vez"
        if isinstance(node, ast.Match):
            return f"comparar `{self.text(node.subject, 40)}` com cada `case`"
        if isinstance(node, (ast.Try, ast.TryStar)):
            return "começar um bloco `try`"
        if isinstance(node, ast.ExceptHandler):
            return f"tratar a exceção com `except {self.text(node.type)}`" if node.type else "tratar a exceção com `except`"
        if isinstance(node, (ast.With, ast.AsyncWith)):
            return f"abrir um bloco `with` com {joined(f'`{self.text(i.context_expr, 40)}`' for i in node.items)}"
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return f"carregar {'o módulo' if len(node.names) == 1 or isinstance(node, ast.ImportFrom) else 'os módulos'} " + (
                f"`{node.module}`" if isinstance(node, ast.ImportFrom) else joined(f"`{a.name}`" for a in node.names))
        if isinstance(node, ast.Raise):
            return "lançar uma exceção"
        if isinstance(node, ast.Assert):
            return f"verificar se `{self.text(node.test, 50)}` é verdadeiro"
        if isinstance(node, ast.Delete):
            return f"remover {joined(f'`{self.text(t)}`' for t in node.targets)}"
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            return f"avisar que {joined(f'`{n}`' for n in node.names)} vem de fora desta função"
        if isinstance(node, ast.Break):
            return "encerrar o laço"
        if isinstance(node, ast.Continue):
            return "pular para a próxima iteração do laço"
        if isinstance(node, ast.Pass):
            return "passar adiante sem fazer nada"
        return f"executar `{self.text(node, 50)}`"

    def binding_action(self, frame, node, calls):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        names = names_in(targets)
        if node.value is None:
            return f"anotar o tipo esperado de `{self.text(node.target)}`"
        if names:
            where = ("à variável " if len(names) == 1 else "às variáveis ") + joined(f"`{name}`" for name in names)
        else:
            where = f"a `{self.text(targets[0])}`"

        def assign(what):
            return f"atribuir {what} {where}"

        value = node.value
        asks = [item for item in ast.walk(value) if isinstance(item, ast.Call)
                and isinstance(item.func, ast.Name) and item.func.id == "input"]
        if asks:
            if value is asks[0]:
                return f"pedir um valor ao usuário e {assign('o texto digitado')}"
            if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.args[:1] == asks[:1]:
                return f"pedir um valor ao usuário, converter o texto com `{value.func.id}` e {assign('o resultado')}"
            methods, inner = [], value
            while isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute) and not inner.args:
                methods.insert(0, f"`{inner.func.attr}`")
                inner = inner.func.value
            if inner is asks[0]:
                return f"pedir um valor ao usuário, aplicar {joined(methods)} ao texto e {assign('o resultado')}"
            return f"pedir um valor ao usuário e {assign(f'o resultado de `{self.text(value, 40)}`')}"
        if calls:
            return assign("o resultado")
        if isinstance(node, ast.AugAssign):
            right = self.text(value, 30)
            if isinstance(value, (ast.BinOp, ast.BoolOp, ast.Compare, ast.IfExp)):
                right = f"({right})"
            return f"calcular `{self.text(node.target)} {self.operator(node)} {right}` e atualizar `{self.text(node.target)}`"
        if isinstance(value, ast.Name) and any(isinstance(target, (ast.Tuple, ast.List)) for target in targets):
            return assign(f"os itens de `{value.id}`")
        if isinstance(value, ast.Name):
            return assign(f"o mesmo objeto de `{value.id}`")
        spread = any(isinstance(target, (ast.Tuple, ast.List)) for target in targets)
        if not spread and (is_negative(value) or isinstance(
                value, (ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.JoinedStr))):
            kinds = {ast.List: "uma lista", ast.Tuple: "uma tupla", ast.Dict: "um dicionário",
                     ast.Set: "um conjunto", ast.JoinedStr: "um texto montado com a f-string"}
            word = "o texto" if isinstance(value, ast.Constant) and isinstance(value.value, str) else "o valor"
            return assign(kinds.get(type(value), f"{word} `{self.text(value, 40)}`"))
        if spread:
            return assign(f"os valores de `{self.text(value, 40)}`")
        if isinstance(value, ast.Lambda):
            return f"criar uma função com `lambda`, sem executá-la, e atribuí-la {where}"
        return f"calcular `{self.text(value, 45)}` e {assign('o resultado')}"

    def reach(self, value):
        """Include a returned object, and what it refers to, in the last step."""
        heap, queue = self.steps[-1]["heap"], deque([value])
        while queue and len(heap) < 300:
            item = queue.popleft()
            if self.number(item) not in heap:
                info, children = self.describe(item)
                heap[self.number(item)] = self.store(info)
                queue.extend(children)

    def on_exception(self, frame, error):
        state = self.states.get(frame)
        if state is not None:
            state.closing = not isinstance(error, (StopIteration, StopAsyncIteration))
        if state is None or isinstance(error, (StepLimit, RecorderError, *QUIET_EXCEPTIONS)):
            return
        if state.failed is error:
            return
        came_up = any(step.get("error") == self.number(error) for step in self.steps)
        node = state.pending[0] if state.pending else self.at(state.line)
        state.pending, state.values, state.comprehensions = None, [], []
        state.failed = error
        name = type(error).__name__
        if came_up:
            caption = f"A exceção `{name}` chegou à linha {node.lineno}, que fez a chamada." if node else \
                f"A exceção `{name}` chegou a quem fez a chamada."
        elif isinstance(node, ast.Raise):
            caption = f"`raise` lançou a exceção `{name}`."
        else:
            detail = shorten(", ".join(str(item) for item in error.args), 80) if not is_user_class(type(error)) else ""
            caption = f"A linha {node.lineno} causou a exceção `{name}`" + (f": {detail}." if detail else ".")
        self.add(frame, node, caption, "exception", error=self.number(error))
        self.steps[-1]["will"] = "O Python vai procurar um `except` que trate essa exceção."

    # Captions of completed statements

    def explain(self, frame, node, kind, data):
        if kind == "test":
            return self.explain_test(node, *data)
        if kind == "round":
            values = {name: self.lookup(frame, name) for name in names_in([node.target])}
            values = {name: value for name, value in values.items() if value is not inspect.Parameter.empty}
            return f"{data}ª iteração do laço: " + joined(
                f"`{name}` agora indica {quote(value)}" for name, value in values.items()) + "."
        if kind == "end":
            if isinstance(node, (ast.For, ast.AsyncFor)):
                if data == "empty":
                    shown = f"`{self.text(node.iter, 40)}`"
                    return (f"{shown} não produziu nenhum número" if self.calls_range(node.iter) else f"Não há itens em {shown}") + (
                        ", e o laço `for` terminou sem executar o bloco.")
                if self.calls_range(node.iter):
                    return f"Não há mais números em `{self.text(node.iter, 40)}`, e o laço `for` terminou."
                return "Não há mais itens, e o laço `for` terminou."
            if isinstance(node, (ast.With, ast.AsyncWith)):
                return "O bloco `with` terminou, e o recurso foi liberado."
            return ""
        if kind == "mark":
            if isinstance(node, (ast.With, ast.AsyncWith)):
                names = names_in(item.optional_vars for item in node.items if item.optional_vars)
                start = "O bloco `with` começou"
                return f"{start}, e {self.named({n: self.lookup(frame, n) for n in names})}." if names else f"{start}."
            if isinstance(node, ast.match_case):
                return f"O valor combinou com `case {self.text(node.pattern)}`."
            caught = f"`except {self.text(node.type)}`" if node.type else "O `except`"
            text = f"{caught} capturou a exceção."
            return text + (f" A variável `{node.name}` está ligada a ela." if node.name else "")
        return self.explain_statement(frame, node, *data)

    def keyword(self, node):
        line = self.source.splitlines()[node.lineno - 1].encode()[node.col_offset:]
        return "elif" if line.startswith(b"elif") else "if"

    def in_blank_line(self):
        """Whether the next `print()` shows a blank line, or only ends the current one."""
        shown = "".join(self.output)
        return not shown or shown.endswith("\n")

    def explain_test(self, node, passed, rounds):
        condition = f"A condição `{self.text(node.test)}` é {'verdadeira' if passed else 'falsa'}"
        if isinstance(node, ast.While):
            if passed:
                return f"{rounds}ª iteração do laço: a condição `{self.text(node.test)}` é verdadeira."
            return f"{condition}, e o laço `while` terminou."
        if isinstance(node, ast.Assert):
            return f"{condition}."
        if passed:
            return f"{condition}, então o bloco do `{self.keyword(node)}` vai ser executado."
        if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
            return f"{condition}, então falta testar a próxima."
        return f"{condition}, então " + ("o bloco do `else` vai ser executado." if node.orelse else f"o bloco do `{self.keyword(node)}` não vai ser executado.")

    def explain_statement(self, frame, node, before, length, typed, receiver):
        said = []
        # What a function called by this statement did was told in its own steps.
        length, typed = max(length, self.reported[0]), max(typed, self.reported[1])
        if self.typed_count > typed:
            answers = ["".join(self.output)[start:end] for start, end in self.typed[typed:]]
            if any(answers):
                said.append(f"O usuário digitou {joined(f'`{answer}`' if answer else 'nada' for answer in answers)}.")
            else:
                said.append("O usuário apertou Enter sem digitar nada.")
        news = self.pictures.news() if self.pictures else []
        printed = "" if self.typed_count > typed else "".join(self.output)[length:].rstrip("\n")
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            said.extend(self.explain_binding(frame, node, before))
        elif isinstance(node, ast.Expr):
            if printed:
                said.append(f"O programa exibiu `{shorten(' / '.join(line.strip() for line in printed.splitlines()), 90)}`.")
            elif news:
                pass
            elif receiver and self.describe(receiver[0])[0] != receiver[1]:
                name, method = node.value.func.value.id, node.value.func.attr
                said.append(f"O método `{method}` modificou o objeto. A variável `{name}` continua ligada ao mesmo objeto.")
            elif isinstance(node.value, ast.Call) and self.length == length:
                said.append(f"A chamada `{self.text(node.value)}` terminou.")
            elif self.length > length and not said:
                started = "".join(self.output)[:length]
                blank = not started or started.endswith("\n")
                said.append("O programa exibiu uma linha em branco." if blank else
                            "A linha terminou. O que for exibido agora vai aparecer na linha de baixo.")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            said.append(f"A função `{node.name}` foi definida, mas ainda não foi executada. O corpo dela só é executado quando a função é chamada.")
        elif isinstance(node, ast.ClassDef):
            said.append(f"A classe `{node.name}` foi definida e já pode ser usada.")
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [(alias.asname or alias.name).split(".")[0] for alias in node.names]
            said.append(f"O módulo foi carregado, e {joined(f'`{name}`' for name in names)} "
                        + ("pode ser usado." if len(names) == 1 else "podem ser usados."))
        elif isinstance(node, ast.Delete):
            said.append(f"`del` removeu {joined(f'`{self.text(target)}`' for target in node.targets)}.")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            where = "do programa principal" if isinstance(node, ast.Global) else "da função de fora"
            said.append(f"Nesta função, {joined(f'`{name}`' for name in node.names)} " + ("indica a variável" if len(node.names) == 1 else "indicam as variáveis") + f" {where}.")
        elif isinstance(node, ast.Break):
            said.append("`break` encerrou o laço.")
        elif isinstance(node, ast.Continue):
            said.append("`continue` interrompeu esta iteração do laço.")
        elif isinstance(node, ast.Match):
            said.append("Nenhum `case` combinou com o valor.")
        elif isinstance(node, ast.Raise):
            said.append("`raise` lançou de novo a mesma exceção.")
        elif isinstance(node, ast.Pass):
            said.append("`pass` não fez nada.")
        elif type(node).__name__ == "TypeAlias":
            said.append(f"Um tipo foi atribuído à variável `{self.text(node.name)}`.")
        return " ".join(said + news)

    @staticmethod
    def tell_assignment(name, value, source):
        shown = quote(value)
        if not shown.startswith("`"):
            return f"A variável `{name}` recebeu {shown}{source}."
        word = "texto" if isinstance(value, str) else "valor"
        return f"O {word} {shown}{source}{',' if source else ''} foi atribuído à variável `{name}`."

    def explain_binding(self, frame, node, before):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if node.value is None:
            return [f"A anotação informa o tipo esperado de `{self.text(node.target)}`."]
        source = ""
        if not is_negative(node.value) and not isinstance(
                node.value, (ast.Constant, ast.Name, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.JoinedStr)):
            shown = self.text(node.value, 40)
            if isinstance(node, ast.AugAssign) and isinstance(node.value, (ast.BinOp, ast.BoolOp, ast.Compare, ast.IfExp)):
                shown = f"({shown})"
            if isinstance(node, ast.AugAssign):
                shown = f"{self.text(node.target)} {self.operator(node)} {shown}"
            source = f", resultado de `{shown}`"
        elif isinstance(node, ast.AugAssign):
            source = f", resultado de `{self.text(node.target)} {self.operator(node)} {self.text(node.value, 40)}`"
        said, names = [], list(before)
        plain = all(isinstance(target, ast.Name) for target in targets)
        if len(names) == 1 and plain:
            name, value = names[0], self.lookup(frame, names[0])
            old = before[name]
            if isinstance(node.value, ast.Lambda) and isinstance(node, ast.Assign):
                said.append(f"Uma função foi atribuída à variável `{name}`. Ela só é executada quando é chamada.")
            elif isinstance(node.value, ast.Name) and isinstance(node, ast.Assign):
                said.append(f"A variável `{name}` agora está ligada ao mesmo objeto de `{node.value.id}`: {quote(value)}.")
            elif old is inspect.Parameter.empty:
                said.append(self.tell_assignment(name, value, source))
                if self.is_local(frame, name) and name in frame.f_globals:
                    said.append(f"É uma variável desta função: a `{name}` do programa principal não mudou.")
            elif old is value and isinstance(node, ast.AugAssign) and type(value) in TYPE_WORDS:
                said.append(f"O próprio objeto foi modificado. A variável `{name}` continua ligada a ele.")
            elif old is value:
                said.append(f"A variável `{name}` continua ligada a {quote(value)}{source}.")
            else:
                said.append(f"A variável `{name}` passou a indicar outro objeto: {quote(value)}{source}.")
        elif names:
            pairs = [f"{quote(self.lookup(frame, name))} à variável `{name}`" for name in names]
            said.append(f"Os valores foram atribuídos: {joined(pairs)}.")
        for target in targets:
            for part in target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]:
                if isinstance(part, (ast.Subscript, ast.Attribute)):
                    what = "item" if isinstance(part, ast.Subscript) else "atributo"
                    said.append(f"O {what} `{self.text(part)}` recebeu um valor{source}. "
                                "O objeto modificado continua sendo o mesmo.")
        return said

    def operator(self, node):
        symbols = {"Add": "+", "Sub": "-", "Mult": "*", "Div": "/", "FloorDiv": "//", "Mod": "%", "Pow": "**",
                   "MatMult": "@", "BitAnd": "&", "BitOr": "|", "BitXor": "^", "LShift": "<<", "RShift": ">>"}
        return symbols[type(node.op).__name__]


class Screen(io.TextIOBase):
    def __init__(self, recorder):
        self.recorder = recorder

    def writable(self):
        return True

    def write(self, text):
        self.recorder.write(text)
        return len(text)


def record(path, inputs=(), max_steps=300, detail=False, pictures=None):
    source = Path(path).read_text(encoding="utf-8")
    filename = str(path)
    code, nodes = instrument(source, filename, detail)
    recorder = Recorder(source, filename, nodes, inputs, max_steps)
    recorder.pictures = pictures and pictures(nodes[0])
    module = types.ModuleType("__main__")
    module.__file__ = filename
    saved = sys.stdout, builtins.input, sys.modules["__main__"], sys.argv
    for name in HOOKS:
        setattr(builtins, f"_viz_{name}", getattr(recorder, name))
    sys.stdout, builtins.input = Screen(recorder), recorder.read
    sys.modules["__main__"], sys.argv = module, [filename]
    sys.path.insert(0, str(Path(path).resolve().parent))
    failure = limit = None
    left = False
    recorder.active = True
    sys.settrace(recorder.trace)
    try:
        exec(code, module.__dict__)
    except StepLimit as reached:
        limit = reached.args[0]
    except RecorderError:
        raise
    except SystemExit:
        left = True
    except BaseException as error:
        failure = error
    finally:
        sys.settrace(None)
        recorder.active = False
        sys.stdout, builtins.input, sys.modules["__main__"], sys.argv = saved
        sys.path.pop(0)
    if recorder.pictures and recorder.pictures.every is not None and recorder.steps:
        with contextlib.suppress(Exception):    # the window may be gone
            if seen := recorder.pictures.now(last=True):
                recorder.steps[-1]["pictures"] = seen
    result = {"format": FORMAT, "program": Path(path).name, "source": source.rstrip("\n") + "\n", "steps": recorder.steps,
              "objects": recorder.objects, "output": "".join(recorder.output), "typed": recorder.typed}
    if recorder.pictures and recorder.pictures.kept:
        result["pictures"] = [{**item, "data": base64.b64encode(item["data"]).decode()} for item in recorder.pictures.kept]
    if limit is not None:
        result["limit"] = limit
    if failure is not None:
        result["failure"] = type(failure).__name__
        if recorder.steps:
            handled = any(isinstance(item, ast.ExceptHandler) for item in ast.walk(ast.parse(source)))
            recorder.steps[-1]["say"] += (
                " Nenhum `except` tratou a exceção, e o programa parou." if handled else " O programa parou por causa do erro.")
            recorder.steps[-1].update(will="", next=None)
    elif recorder.steps and limit is None and not left:
        recorder.finish()
    elif recorder.steps and limit is None:
        recorder.steps[-1]["say"] += " O programa terminou."
        recorder.steps[-1].update(will="", next=None)
    return result


def main():
    parser = argparse.ArgumentParser(description="Record the steps of a Python program.")
    parser.add_argument("program")
    parser.add_argument("--inputs", default="[]", help="JSON list with what the user types")
    parser.add_argument("--max-steps", type=int, default=300)
    parser.add_argument("--detail", choices=["expressions"])
    parser.add_argument("--random-seed", type=int, help="always draw the same random numbers")
    parser.add_argument("--files", help="folder with files the program can open; it gets a copy of them")
    parser.add_argument("--every-picture", type=int, metavar="N",
                        help="after N pictures, see drawings at intervals and not at every step")
    options = parser.parse_args()
    if options.random_seed is not None:
        random.seed(options.random_seed)
    from program_pictures import Pictures
    program = Path(options.program).resolve()
    # What the program saves goes to a folder of its own.
    folder = tempfile.mkdtemp()
    if options.files:
        shutil.copytree(options.files, folder, dirs_exist_ok=True)
    os.chdir(folder)
    result = record(program, json.loads(options.inputs), options.max_steps, bool(options.detail),
                    lambda nodes: Pictures(folder, nodes, options.every_picture))
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    sys.stdout.flush()
    # Leave at once: a program may have left threads or loops behind.
    os._exit(0)


if __name__ == "__main__":
    main()
