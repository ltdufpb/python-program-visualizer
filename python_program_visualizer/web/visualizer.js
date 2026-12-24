/* Step-by-step program visualizer.

   recorder/trace-program.py records a program; this file draws the recording,
   with ProgramVisualizer.show(host, recording). It needs only visualizer.css.
   Names are on the left and objects on the right, always joined by
   arrows: numbers, texts and lists are all drawn the same way, as objects.

   A recording has `steps` and `objects` (each distinct object state is stored
   once). A step has: line/next (lines just executed and about to run), say
   (caption about what happened), will (caption about what comes next), frames,
   each one with caller (key of the frame it goes back to when it ends),
   heap (object number -> index in `objects`), marks (item a loop is at), out
   (how much of the output exists), pictures (indexes in the `pictures` of the
   recording: open windows and saved files). README.md describes it all. */
(function () {
  "use strict";

  // The format of the recordings this file can draw (see trace-program.py).
  const FORMAT = 1;
  const TYPES = { function: "função", class: "classe", module: "módulo", NoneType: "None" };
  const FRAMES_SHOWN = 4;
  const GUTTER = 20;
  // Colours that tell the pairs of a highlighted dictionary apart.
  const HUES = 5;
  // A range with more numbers than this is shortened.
  const RANGE_SHOWN = 12;
  const SVG = "http://www.w3.org/2000/svg";

  // From Bootstrap Icons (MIT, see LICENSE).
  const ICONS = {
    "skip-start-fill": "M4 4Q4 3.79 4.13 3.65Q4.27 3.52 4.48 3.52Q4.69 3.52 4.85 3.65Q5.01 3.79 5.01 4V7.25L11.25 3.63Q11.68 3.36 12.08 3.6Q12.48 3.84 12.48 4.32V11.68Q12.48 12.16 12.08 12.4Q11.68 12.64 11.25 12.37L5.01 8.75V12Q5.01 12.21 4.85 12.35Q4.69 12.48 4.48 12.48Q4.27 12.48 4.13 12.35Q4 12.21 4 12Z",
    "caret-left-fill": "M3.84 8.75 9.33 13.55Q9.65 13.81 10.05 13.79Q10.45 13.76 10.72 13.49Q10.99 13.23 10.99 12.8V3.2Q10.99 2.93 10.83 2.67Q10.67 2.4 10.4 2.29Q10.13 2.19 9.84 2.21Q9.55 2.24 9.33 2.45L3.84 7.25Q3.52 7.52 3.52 8Q3.52 8.48 3.84 8.75Z",
    "caret-right-fill": "M12.16 8.75 6.67 13.55Q6.35 13.81 5.95 13.79Q5.55 13.76 5.28 13.49Q5.01 13.23 5.01 12.8V3.2Q5.01 2.93 5.17 2.67Q5.33 2.4 5.6 2.29Q5.87 2.19 6.16 2.21Q6.45 2.24 6.67 2.45L12.16 7.25Q12.48 7.52 12.48 8Q12.48 8.48 12.16 8.75Z",
    "skip-end-fill": "M12.48 4Q12.48 3.79 12.35 3.65Q12.21 3.52 12 3.52Q11.79 3.52 11.65 3.65Q11.52 3.79 11.52 4V7.25L5.23 3.63Q4.8 3.36 4.4 3.6Q4 3.84 4 4.32V11.68Q4 12.16 4.4 12.4Q4.8 12.64 5.23 12.37L11.52 8.75V12Q11.52 12.21 11.65 12.35Q11.79 12.48 12 12.48Q12.21 12.48 12.35 12.35Q12.48 12.21 12.48 12Z",
    "arrows-fullscreen": "M5.81 10.19Q5.71 10.03 5.49 10.03Q5.28 10.03 5.12 10.19L1.01 14.29V11.52Q1.01 11.31 0.88 11.15Q0.75 10.99 0.53 10.99Q0.32 10.99 0.16 11.15Q0 11.31 0 11.52V15.47Q0 15.68 0.16 15.84Q0.32 16 0.53 16H4.48Q4.69 16 4.85 15.84Q5.01 15.68 5.01 15.47Q5.01 15.25 4.85 15.12Q4.69 14.99 4.48 14.99H1.71L5.81 10.88Q5.97 10.72 5.97 10.51Q5.97 10.29 5.81 10.19ZM10.19 10.19Q10.29 10.03 10.51 10.03Q10.72 10.03 10.88 10.19L14.99 14.29V11.52Q14.99 11.31 15.12 11.15Q15.25 10.99 15.47 10.99Q15.68 10.99 15.84 11.15Q16 11.31 16 11.52V15.47Q16 15.68 15.84 15.84Q15.68 16 15.47 16H11.52Q11.31 16 11.15 15.84Q10.99 15.68 10.99 15.47Q10.99 15.25 11.15 15.12Q11.31 14.99 11.52 14.99H14.29L10.19 10.88Q10.03 10.72 10.03 10.51Q10.03 10.29 10.19 10.19ZM10.19 5.81Q10.29 5.97 10.51 5.97Q10.72 5.97 10.88 5.81L14.99 1.71V4.48Q14.99 4.69 15.12 4.85Q15.25 5.01 15.47 5.01Q15.68 5.01 15.84 4.85Q16 4.69 16 4.48V0.53Q16 0.32 15.84 0.16Q15.68 0 15.47 0H11.52Q11.31 0 11.15 0.16Q10.99 0.32 10.99 0.53Q10.99 0.75 11.15 0.88Q11.31 1.01 11.52 1.01H14.29L10.19 5.12Q10.03 5.28 10.03 5.49Q10.03 5.71 10.19 5.81ZM5.81 5.81Q5.71 5.97 5.49 5.97Q5.28 5.97 5.12 5.81L1.01 1.71V4.48Q1.01 4.69 0.88 4.85Q0.75 5.01 0.53 5.01Q0.32 5.01 0.16 4.85Q0 4.69 0 4.48V0.53Q0 0.32 0.16 0.16Q0.32 0 0.53 0H4.48Q4.69 0 4.85 0.16Q5.01 0.32 5.01 0.53Q5.01 0.75 4.85 0.88Q4.69 1.01 4.48 1.01H1.71L5.81 5.12Q5.97 5.28 5.97 5.49Q5.97 5.71 5.81 5.81Z",
    "fullscreen-exit": "M5.49 0Q5.71 0 5.87 0.13Q6.03 0.27 6.03 0.48V4.48Q6.03 5.12 5.57 5.55Q5.12 5.97 4.48 5.97H0.48Q0.27 5.97 0.13 5.84Q0 5.71 0 5.49Q0 5.28 0.13 5.15Q0.27 5.01 0.48 5.01H4.48Q4.69 5.01 4.85 4.85Q5.01 4.69 5.01 4.48V0.48Q5.01 0.27 5.15 0.13Q5.28 0 5.49 0ZM10.51 0Q10.72 0 10.85 0.13Q10.99 0.27 10.99 0.48V4.48Q10.99 4.69 11.15 4.85Q11.31 5.01 11.52 5.01H15.52Q15.73 5.01 15.87 5.15Q16 5.28 16 5.49Q16 5.71 15.87 5.87Q15.73 6.03 15.52 6.03H11.52Q10.88 6.03 10.45 5.57Q10.03 5.12 10.03 4.48V0.48Q10.03 0.27 10.16 0.13Q10.29 0 10.51 0ZM0 10.51Q0 10.29 0.13 10.13Q0.27 9.97 0.48 9.97H4.48Q5.12 9.97 5.55 10.43Q5.97 10.88 5.97 11.52V15.52Q6.03 15.73 5.87 15.87Q5.71 16 5.49 16Q5.28 16 5.15 15.87Q5.01 15.73 5.01 15.52V11.52Q5.01 11.31 4.85 11.15Q4.69 10.99 4.48 10.99H0.48Q0.27 10.99 0.13 10.85Q0 10.72 0 10.51ZM10.03 11.52Q9.97 10.88 10.43 10.45Q10.88 10.03 11.52 10.03H15.52Q15.73 9.97 15.87 10.13Q16 10.29 16 10.51Q16 10.72 15.87 10.85Q15.73 10.99 15.52 10.99H11.52Q11.31 10.99 11.15 11.15Q10.99 11.31 10.99 11.52V15.52Q10.99 15.73 10.85 15.87Q10.72 16 10.51 16Q10.29 16 10.13 15.87Q9.97 15.73 9.97 15.52Z",
  };

  function make(tag, className, content) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (content instanceof Node) element.append(content);
    else if (content !== undefined) element.textContent = content;
    return element;
  }

  // Captions mark code with `backticks`.
  function withCode(text) {
    const parts = document.createDocumentFragment();
    text.split("`").forEach((part, index) => {
      if (part) parts.append(index % 2 ? make("code", "", part) : part);
    });
    return parts;
  }

  function icon(name) {
    const drawing = document.createElementNS(SVG, "svg");
    drawing.setAttribute("class", "viz-icon");
    drawing.setAttribute("viewBox", "0 0 16 16");
    drawing.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(SVG, "path");
    path.setAttribute("d", ICONS[name]);
    drawing.append(path);
    return drawing;
  }

  function references(info) {
    return [
      ...(info.items || []), ...(info.members || []), ...(info.pairs || []).flat(),
      ...(info.attributes || []).map((pair) => pair[1]), ...(info.links || []).map((pair) => pair[1]),
    ];
  }

  class Visualizer {
    constructor(host, recording, lines) {
      this.host = host;
      this.recording = recording;
      this.position = 0;
      this.tallest = 0;
      this.expanded = false;
      this.frames = new Map();
      this.objects = new Map();
      this.arrows = new Map();
      this.build(lines);
      this.columns = this.countColumns();
      this.calls = this.recording.steps.some((step) => step.frames.some((frame) => frame.caller));
      new ResizeObserver(() => this.resized()).observe(this.root);
      this.resized();
    }

    // --- Structure

    build(lines) {
      const root = this.root = make("div", "viz");
      root.tabIndex = -1;
      root.setAttribute("role", "group");
      root.setAttribute("aria-label", `Execução passo a passo de ${this.recording.program}`);

      this.code = make("div", "viz-code");
      this.lines = this.sourceLines(lines).map((line, index) => {
        const row = make("div", "viz-line");
        row.dataset.line = index + 1;
        row.append(make("span", "viz-number", String(index + 1)), line);
        this.code.append(row);
        return row;
      });

      this.state = make("div", "viz-state");
      // Arrows that leave a name pass behind the objects; arrows that leave an
      // item start inside its collection, so they are drawn in front.
      [this.behind, this.front] = ["viz-behind", "viz-front"].map((layer) => {
        const wires = document.createElementNS(SVG, "svg");
        wires.setAttribute("class", `viz-wires ${layer}`);
        wires.setAttribute("aria-hidden", "true");
        return wires;
      });
      this.behind.innerHTML =
        '<defs><marker id="viz-tip" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" ' +
        'orient="auto-start-reverse" markerUnits="userSpaceOnUse"><path d="M0 0L8 4L0 8z" fill="context-stroke"/></marker></defs>';
      this.hint = make("div", "viz-hint");
      this.state.append(this.behind, this.front, this.hint);
      const pick = (event) => {
        // A row stands for itself; any other part of a card, for the whole card.
        const row = event.target.closest("[data-pick]");
        const object = event.target.closest(".viz-object");
        const title = event.target.closest(".viz-frame")?.querySelector(".viz-title");
        const id = row ? row.dataset.pick : object ? `object/${object.dataset.object}` : title?.dataset.pick;
        if (id) this.pick(id);
        return id;
      };
      this.state.addEventListener("click", pick);
      this.state.addEventListener("keydown", (event) => {
        if ((event.key === "Enter" || event.key === " ") && pick(event)) event.preventDefault();
      });

      const output = this.output = make("div", "viz-output");
      this.heading = make("div", "viz-label", "Saída do programa");
      output.append(this.heading);
      this.screen = make("pre", "viz-screen");
      output.append(this.screen);
      // What the program shows in windows or saves in files.
      this.gallery = make("div", "viz-gallery");
      this.pictures = (this.recording.pictures || []).map(({ src, name }) => {
        const figure = make("figure", "viz-picture");
        const image = make("img");
        image.src = src;
        image.alt = name ? `Imagem do arquivo ${name}` : "Janela aberta pelo programa";
        figure.append(make("figcaption", "viz-label", name ? `Arquivo ${name}` : "Janela do programa"), image);
        return figure;
      });
      if (this.pictures.length) {
        output.append(this.gallery);
        root.classList.add("viz-draws");
      }

      this.caption = make("div", "viz-caption");
      this.caption.setAttribute("aria-live", "polite");

      const bar = make("div", "viz-bar");
      const button = (name, label, action) => {
        const element = make("button", "viz-button");
        element.type = "button";
        element.append(icon(name));
        element.title = label;
        element.setAttribute("aria-label", label);
        element.addEventListener("click", action);
        bar.append(element);
        return element;
      };
      this.first = button("skip-start-fill", "Voltar ao início", () => this.show(0));
      this.previous = button("caret-left-fill", "Passo anterior", () => this.show(this.position - 1));
      this.slider = make("input", "viz-slider");
      this.slider.type = "range";
      this.slider.min = 1;
      this.slider.max = this.recording.steps.length;
      this.slider.setAttribute("aria-label", "Passo da execução");
      this.slider.addEventListener("input", () => this.show(this.slider.value - 1));
      bar.append(this.slider);
      this.next = button("caret-right-fill", "Próximo passo", () => this.show(this.position + 1));
      this.next.classList.add("viz-main");
      this.last = button("skip-end-fill", "Ir para o fim", () => this.show(this.recording.steps.length - 1));
      this.count = make("span", "viz-count");
      this.full = button("arrows-fullscreen", "Tela cheia", () => this.toggleFull());

      const controls = make("div", "viz-controls");
      // Each panel can be hidden, to give its place to the others.
      const panels = make("div", "viz-panels");
      panels.setAttribute("role", "group");
      panels.setAttribute("aria-label", "Partes visíveis");
      for (const [panel, name] of [["code", "Código"], ["state", "Variáveis"], ["output", "Saída"]]) {
        const toggle = make("button", "viz-toggle", name);
        toggle.type = "button";
        toggle.dataset.panel = panel;
        toggle.addEventListener("click", () => this.togglePanel(toggle));
        this.describe(toggle, true);
        panels.append(toggle);
      }
      const status = make("div", "viz-status");
      status.append(this.count, panels);
      controls.append(this.caption, status, bar);
      const program = make("div", "viz-program");
      program.append(this.code, output);
      root.append(program, this.state, controls);
      root.addEventListener("keydown", (event) => this.key(event));
      this.host.append(root);
    }

    sourceLines(colored) {
      const plain = this.recording.source.split("\n");
      return plain.map((text, index) => {
        const line = make("span", "viz-text");
        if (colored.length === plain.length) line.append(...colored[index].cloneNode(true).childNodes);
        else line.textContent = text;
        return line;
      });
    }

    key(event) {
      if (event.target === this.slider && event.key.startsWith("Arrow")) return;
      const last = this.recording.steps.length - 1;
      const moves = { ArrowRight: this.position + 1, ArrowLeft: this.position - 1, Home: 0, End: last };
      if (event.key in moves) {
        this.show(moves[event.key]);
        event.preventDefault();
      } else if (event.key === "Escape" && this.root.classList.contains("viz-full")) {
        this.toggleFull();
      }
    }

    toggleFull() {
      const on = this.root.classList.toggle("viz-full");
      document.documentElement.classList.toggle("viz-locked", on);
      const label = on ? "Sair da tela cheia" : "Tela cheia";
      this.full.title = label;
      this.full.setAttribute("aria-label", label);
      this.full.replaceChildren(icon(on ? "fullscreen-exit" : "arrows-fullscreen"));
      this.tallest = 0;
      this.draw(false);
      this.root.focus({ preventScroll: true });
    }

    describe(toggle, shown) {
      toggle.setAttribute("aria-pressed", shown);
      toggle.title = `${shown ? "Ocultar" : "Mostrar"} ${toggle.textContent.toLowerCase()}`;
    }

    // The choice stays from step to step.
    togglePanel(toggle) {
      const { panel } = toggle.dataset;
      const hidden = this.root.classList.toggle(`viz-no-${panel}`);
      this.describe(toggle, !hidden);
      if (panel === "state") this.stateless = hidden;
      this.tallest = 0;
      this.draw(false);
    }

    resized() {
      const width = this.root.clientWidth;
      if (!width || width === this.width) return;
      this.width = width;
      this.root.classList.toggle("viz-wide", width >= 720);
      this.tallest = 0;
      this.draw(false);
    }

    // --- Navigation

    show(position) {
      const target = Math.max(0, Math.min(this.recording.steps.length - 1, Number(position)));
      if (target === this.position) return;
      const forward = target === this.position + 1;
      this.position = target;
      this.draw(forward);
    }

    info(step, number) {
      return this.recording.objects[step.heap[number]];
    }

    draw(forward) {
      const { steps } = this.recording;
      const step = steps[this.position];
      const before = this.position > 0 ? steps[this.position - 1] : null;
      this.drawCode(step);
      this.drawOutput(step);
      const parts = [make("p", "viz-say"), make("p", "viz-will")];
      parts[0].append(withCode(step.say));
      parts[1].append(withCode(step.will));
      this.caption.replaceChildren(...parts.filter((part) => part.textContent));
      // The program counter: the line that is going to run, highlighted in the code.
      const pointer = step.next ? `linha ${step.next[0]}` : this.position === steps.length - 1 ? "fim" : "";
      this.count.textContent = `Passo ${this.position + 1} de ${steps.length}`
        + (pointer && ` · Apontador de programa: ${pointer}`);
      this.slider.value = this.position + 1;
      this.slider.setAttribute("aria-valuetext", this.count.textContent);
      this.first.disabled = this.previous.disabled = this.position === 0;
      this.last.disabled = this.next.disabled = this.position === steps.length - 1;
      if (this.stateless) return;       // hidden, it has no size to be drawn with
      this.root.classList.toggle("viz-moving", forward);
      // Rows are made again at each step: the focus goes to the new one.
      const focused = this.state.contains(document.activeElement) && document.activeElement.dataset.pick;
      this.drawState(step, before);
      if (focused) {
        const row = [...this.state.querySelectorAll("[data-pick]")].find((item) => item.dataset.pick === focused);
        (row || this.root).focus({ preventScroll: true });
      }
      this.reveal(forward);
    }

    // In full screen, scrolls to what changed in this step, if it is hidden
    // below the controls or behind the code.
    reveal(smooth) {
      const { root, state, code } = this;
      if (!root.classList.contains("viz-full")) return;
      const changed = this.wires.filter((wire) => wire.changed);
      let cards = changed.map((wire) => this.objects.get(wire.target)).filter(Boolean);
      cards.push(...changed.map((wire) => wire.card), ...state.querySelectorAll(".viz-modified"));
      if (!cards.length) cards = [...state.querySelectorAll(".viz-current")];
      if (!cards.length) return;
      const wide = root.classList.contains("viz-wide");
      // What stays at the top: the code or, without it, what the program draws.
      const fixed = code.offsetHeight || (root.classList.contains("viz-draws") ? this.output.offsetHeight : 0);
      const top = (wide ? 0 : fixed) + 8;
      const room = root.clientHeight - this.caption.parentElement.offsetHeight - top - 8;
      const origin = state.getBoundingClientRect().top - root.getBoundingClientRect().top + root.scrollTop - top;
      const ends = (list) => [
        origin + Math.min(...list.map((card) => card.spot.y)),
        origin + Math.max(...list.map((card) => card.spot.y + card.offsetHeight)),
      ];
      let [start, end] = ends(cards);
      // Too far apart to be seen together: the object matters more.
      if (end - start > room) [start, end] = ends(cards.slice(0, 1));
      let target = root.scrollTop;
      if (end > target + room) target = end - room;
      if (start < target) target = start;
      // Close to the beginning, shows the beginning.
      if (end <= room) target = 0;
      const still = !smooth || matchMedia("(prefers-reduced-motion: reduce)").matches;
      root.scrollTo({ top: Math.max(0, target), behavior: still ? "instant" : "smooth" });
    }

    // --- Code and output

    drawCode(step) {
      const inside = (range, line) => range && line >= range[0] && line <= range[1];
      this.lines.forEach((row, index) => {
        row.classList.toggle("viz-done", Boolean(inside(step.line, index + 1)));
        row.classList.toggle("viz-next", Boolean(inside(step.next, index + 1)));
      });
      this.code.querySelectorAll(".viz-focus").forEach((mark) => mark.remove());
      if (step.focus && step.focus[0] === step.focus[2]) {
        const [line, start, , end] = step.focus;
        const mark = make("span", "viz-focus");
        mark.style.left = `${start}ch`;
        mark.style.width = `${end - start}ch`;
        this.lines[line - 1].lastChild.append(mark);
      }
      const row = this.lines[(step.next || step.line || [1])[0] - 1];
      const { code } = this;
      if (row.offsetTop < code.scrollTop + 24) {
        code.scrollTop = Math.max(0, row.offsetTop - 24);
      } else if (row.offsetTop + row.offsetHeight > code.scrollTop + code.clientHeight - 24) {
        code.scrollTop = row.offsetTop + row.offsetHeight - code.clientHeight + 24;
      }
    }

    drawOutput(step) {
      const { output, typed } = this.recording;
      // Positions count characters, not UTF-16 units.
      const characters = this.characters ??= [...output];
      const parts = [];
      let at = 0;
      for (const [start, end] of typed) {
        if (start >= step.out) break;
        parts.push(characters.slice(at, start).join(""), make("b", "terminal-input", characters.slice(start, end).join("")));
        at = end;
      }
      parts.push(characters.slice(at, step.out).join(""));
      this.screen.replaceChildren(...parts);
      this.screen.scrollTop = this.screen.scrollHeight;
      const shown = (step.pictures || []).map((index) => this.pictures[index]);
      if (shown.length !== this.gallery.children.length || shown.some((item, index) => item !== this.gallery.children[index])) {
        this.gallery.replaceChildren(...shown);
      }
      // A program that only draws has no text to show.
      this.screen.hidden = this.heading.hidden = shown.length > 0 && !output;
    }

    // --- State: frames, objects and arrows

    depths(step, frames) {
      const depth = new Map();
      const visit = (number, level, path) => {
        if (path.includes(number) || !(number in step.heap)) return;
        if (depth.has(number) && depth.get(number) >= level) return;
        depth.set(number, level);
        for (const child of references(this.info(step, number))) visit(child, level + 1, [...path, number]);
      };
      for (const frame of frames) for (const number of this.roots(frame)) visit(number, 0, []);
      return depth;
    }

    roots(frame) {
      return [
        ...frame.names.map((pair) => pair[1]), ...(frame.values || []).map((pair) => pair[1]),
        ...(frame.results || []), ...(frame.failed ? [frame.failed] : []), ...(frame.result ? [frame.result] : []),
      ];
    }

    // The number of columns is the same in every step, so nothing jumps.
    countColumns() {
      let most = 0;
      for (const step of this.recording.steps) {
        for (const level of this.depths(step, this.framesOf(step)).values()) most = Math.max(most, level);
      }
      return most + 1;
    }

    framesOf(step) {
      const frames = step.frames.map((frame) => ({ ...frame }));
      const running = frames.filter((frame) => !frame.suspended && !String(frame.key).includes("c"));
      const current = running[running.length - 1];
      if (current) {
        current.current = true;
        if (step.result) current.result = step.result;
        // The call ends in this step: shows the frame it goes back to.
        const caller = step.result && frames.find((frame) => frame.key === current.caller);
        if (caller) caller.destination = current.returning = true;
      }
      return frames;
    }

    drawState(step, before) {
      let frames = this.framesOf(step);
      let hidden = 0;
      if (frames.length > FRAMES_SHOWN && !this.expanded) {
        hidden = frames.length - FRAMES_SHOWN + 1;
        frames = [frames[0], { key: "hidden", hidden }, ...frames.slice(hidden + 1)];
      }
      const shown = frames.filter((frame) => !frame.hidden);
      const depth = this.depths(step, shown);
      const marks = new Map(step.marks);
      const wires = [];

      this.sync(this.frames, frames.map((frame) => frame.key), "viz-frame", (element, key, index) =>
        this.fillFrame(element, frames[index], before, wires));
      this.sync(this.objects, [...depth.keys()], "viz-object", (element, number) =>
        this.fillObject(element, number, step, before, marks.get(number), wires));

      this.place(frames, depth, wires);
      this.drawWires(wires, frames);
      this.wires = wires;
      this.step = step;
      this.drawPicked();
    }

    // --- Highlight: one variable, one row of a collection, one object or one
    // --- frame, and what is linked to it

    pick(id) {
      this.picked = this.picked === id ? null : id;
      this.drawPicked();
    }

    // The choice stays from step to step. In a step that does not have that
    // variable, everything is shown as usual.
    drawPicked() {
      const place = [...this.frames.keys()].find((key) => this.picked === `frame/${key}`);
      const chosen = this.wires.filter((wire) =>
        wire.pick === this.picked || (place !== undefined && wire.card === this.frames.get(place)));
      const own = [...this.objects.keys()].find((number) => this.picked === `object/${number}`);
      const active = chosen.length > 0 || own !== undefined || place !== undefined;
      const reached = new Set();
      const visit = (number) => {
        if (reached.has(number) || !(number in this.step.heap)) return;
        reached.add(number);
        references(this.info(this.step, number)).forEach(visit);
      };
      chosen.forEach((wire) => visit(wire.target));

      const lit = new Set(chosen);
      // From an object, also the way back: collections and variables that lead to it.
      const leading = own === undefined ? [] : [own];
      for (const number of leading) {
        for (const wire of this.wires.filter((item) => item.target === number)) {
          lit.add(wire);
          const holder = Number(wire.card.dataset.object);
          if (holder && !leading.includes(holder)) leading.push(holder);
          // The key and the value of a pair are shown together.
          for (const other of this.wires) {
            if (other.row !== wire.row || other === wire) continue;
            lit.add(other);
            visit(other.target);
          }
        }
      }
      if (own !== undefined) visit(own);
      for (const wire of this.wires) if (reached.has(Number(wire.card.dataset.object))) lit.add(wire);
      const rows = new Set([...lit].map((wire) => wire.row));
      const cards = new Set([...lit].map((wire) => wire.card));
      for (const wire of this.wires) {
        wire.row.classList.toggle("viz-dim", active && !rows.has(wire.row));
        wire.row.setAttribute("aria-pressed", String(active && wire.pick === this.picked));
      }
      for (const [number, element] of this.objects) {
        element.classList.toggle("viz-dim", active && !reached.has(Number(number)) && !cards.has(element));
        element.classList.toggle("viz-picked", number === own);
        element.querySelector(".viz-type").setAttribute("aria-pressed", String(number === own));
      }
      for (const [key, element] of this.frames) {
        element.classList.toggle("viz-picked", key === place);
        element.querySelector(".viz-title")?.setAttribute("aria-pressed", String(key === place));
      }
      const paths = new Set([...lit].map((wire) => wire.id));
      for (const [id, path] of this.arrows) path.classList.toggle("viz-dim", active && !paths.has(id));

      this.state.querySelectorAll("[data-hue]").forEach((item) => delete item.dataset.hue);
      const pairs = active ? [...lit].filter((wire) => wire.pair !== undefined) : [];
      for (const wire of pairs) {
        const hue = wire.pair % HUES;
        const path = this.arrows.get(wire.id);
        wire.row.dataset.hue = hue;
        if (path) path.dataset.hue = hue;
        // An object that belongs to several pairs keeps the usual border.
        const shared = pairs.some((other) => other.target === wire.target && other.row !== wire.row);
        const target = this.objects.get(wire.target);
        if (target && !shared) target.dataset.hue = hue;
      }

      const verb = matchMedia("(hover: hover)").matches ? "Clique" : "Toque";
      this.hint.textContent = active ? `${verb} de novo no destaque para mostrar tudo.`
        : `${verb} em um contexto, variável ou objeto para destacar.`;
    }

    // Keeps one element per key, so that CSS can animate what moves.
    sync(kept, keys, className, fill) {
      const wanted = new Set(keys);
      for (const [key, element] of kept) {
        if (!wanted.has(key)) {
          element.remove();
          kept.delete(key);
        }
      }
      keys.forEach((key, index) => {
        let element = kept.get(key);
        const isNew = !element;
        if (isNew) {
          element = make("div", className);
          kept.set(key, element);
          this.state.append(element);
        }
        element.classList.toggle("viz-new", isNew);
        fill(element, key, index);
      });
    }

    row(className, label, id, target, options = {}) {
      const row = make("div", `viz-row ${className}`);
      const text = make("span", "viz-key", label);
      const dot = make("span", "viz-dot");
      row.append(text, dot);
      if (options.changed) row.classList.add("viz-changed");
      if (options.marked) row.classList.add("viz-marked");
      const pick = options.pick || id;
      row.dataset.pick = pick;
      row.tabIndex = 0;
      row.setAttribute("role", "button");
      row.title = "Destacar";
      options.wires.push({ id, pick, row, dot, target, changed: options.changed, quiet: options.quiet });
      return row;
    }

    fillFrame(element, frame, before, wires) {
      if (frame.hidden) {
        const button = make("button", "viz-more", `mais ${frame.hidden} chamadas`);
        button.type = "button";
        button.addEventListener("click", () => {
          this.expanded = true;
          this.draw(false);
        });
        element.replaceChildren(button);
        return;
      }
      const old = before && before.frames.find((item) => item.key === frame.key);
      const known = new Map(old ? old.names : []);
      const quiet = !frame.current && !String(frame.key).includes("c");
      const title = make("div", "viz-title", frame.label);
      title.dataset.pick = `frame/${frame.key}`;
      title.tabIndex = 0;
      title.setAttribute("role", "button");
      title.title = "Destacar as variáveis deste contexto";
      const rows = [title];
      element.classList.toggle("viz-current", Boolean(frame.current));
      element.classList.toggle("viz-suspended", Boolean(frame.suspended));
      element.classList.toggle("viz-destination", Boolean(frame.destination));
      element.dataset.frame = frame.label;
      if (frame.suspended) title.append(make("small", "", " suspensa"));
      for (const [name, target] of frame.names) {
        const changed = Boolean(before) && known.get(name) !== target;
        const row = this.row("viz-name", name, `${frame.key}/${name}`, target, { wires, changed, quiet });
        row.dataset.name = name;
        rows.push(row);
      }
      (frame.values || []).forEach(([text, target], index) =>
        rows.push(this.row("viz-value", text, `${frame.key}/value${index}`, target,
          // Another expression may take this place in the next steps.
          { wires, quiet, pick: `${frame.key}/value${index}/${text}` })));
      (frame.results || []).forEach((target, index) =>
        rows.push(this.row("viz-value", index ? "" : "resultado", `${frame.key}/result${index}`, target,
          { wires, quiet: true, pick: `${frame.key}/result${index}/${target}` })));
      if (frame.failed) rows.push(this.row("viz-failed", "exceção", `${frame.key}/failed`, frame.failed, { wires, changed: true }));
      if (frame.result) rows.push(this.row("viz-result", "retorno", `${frame.key}/return`, frame.result, { wires, changed: true }));
      if (rows.length === 1) rows.push(make("div", "viz-empty", "nenhuma variável"));
      element.replaceChildren(...rows);
    }

    fillObject(element, number, step, before, marked, wires) {
      const info = this.info(step, number);
      const old = before && number in before.heap ? this.info(before, number) : null;
      const changed = Boolean(old) && before.heap[number] !== step.heap[number];
      element.dataset.object = number;
      element.classList.toggle("viz-modified", changed);
      const type = make("div", "viz-type", TYPES[info.type] || info.type);
      type.dataset.pick = `object/${number}`;
      type.tabIndex = 0;
      type.setAttribute("role", "button");
      const parts = [type];
      const add = (list, was, label) => (list || []).forEach((target, index) => {
        parts.push(this.row("viz-item", label(index), `${number}/${index}`, target, {
          wires, marked: marked === index, quiet: true, changed: changed && (!was || was[index] !== target),
        }));
        parts[parts.length - 1].dataset.item = index;
      });

      if (info.string) parts.push(this.string(info.text, marked));
      else if (info.text !== undefined) parts.push(make("div", "viz-content", info.text));
      if (info.range) parts.push(...this.range(info.range, marked));
      add(info.items, old && old.items, (index) => String(index));
      add(info.members, old && old.members, () => "");
      if (info.pairs && info.pairs.length) {
        const header = make("div", "viz-row viz-pair viz-pair-header");
        header.append(make("span", "viz-key", "chave"), make("span", "viz-key", "valor"));
        parts.push(header);
      }
      (info.pairs || []).forEach(([key, value], index) => {
        const was = old && old.pairs && old.pairs[index];
        const isNew = changed && (!was || was[1] !== value);
        const pick = `${number}/pair${index}`;
        const row = this.row("viz-pair", "", `${number}/k${index}`, key, { wires, pick, quiet: true, marked: marked === index });
        const other = this.row("viz-pair", "", `${number}/v${index}`, value, { wires, pick, quiet: true, changed: isNew });
        row.append(...other.childNodes);
        row.setAttribute("aria-label", `par ${index + 1}: chave e valor`);
        wires[wires.length - 1].row = row;
        wires.slice(-2).forEach((wire) => { wire.pair = index; });
        wires[wires.length - 1].value = true;
        row.classList.toggle("viz-changed", isNew);
        row.dataset.item = index;
        parts.push(row);
      });
      const knownNames = new Map((old && old.attributes) || []);
      for (const [name, target] of info.attributes || []) {
        const row = this.row("viz-name", name, `${number}/.${name}`, target,
          { wires, quiet: true, changed: changed && knownNames.get(name) !== target });
        row.dataset.name = name;
        parts.push(row);
      }
      (info.links || []).forEach(([label, target]) =>
        parts.push(this.row("viz-link", label, `${number}/~${label}${target}`, target, { wires, quiet: true })));
      if (info.more) parts.push(make("div", "viz-empty", `mais ${info.more}`));
      const collection = info.items || info.members || info.pairs;
      if (collection && !collection.length) parts.push(make("div", "viz-empty", "vazio"));
      element.replaceChildren(...parts);
    }

    string(text, marked) {
      const content = make("div", "viz-content");
      if (marked === undefined || marked < 0) {
        content.textContent = `"${text}"`;
        return content;
      }
      const characters = [...text];
      content.append('"' + characters.slice(0, marked).join(""), make("mark", "", characters[marked] || ""),
        characters.slice(marked + 1).join("") + '"');
      return content;
    }

    // The numbers that a range produces, with the current one of the loop in
    // evidence, and the three values that define them. A long range shows its
    // beginning, its end and the surroundings of the current number.
    range([start, stop, step, count], marked) {
      const numbers = make("div", "viz-numbers");
      const wanted = count <= RANGE_SHOWN ? [...Array(count).keys()]
        : [0, 1, 2, marked - 1, marked, marked + 1, count - 2, count - 1];
      const indexes = [...new Set(wanted)].filter((index) => index >= 0 && index < count).sort((a, b) => a - b);
      indexes.forEach((index, order) => {
        if (order && index > indexes[order - 1] + 1) numbers.append(make("span", "", "…"));
        numbers.append(make("span", index === marked ? "viz-number-now" : "viz-number-in", String(start + index * step)));
      });
      if (!count) numbers.append(make("span", "viz-empty", "nenhum número"));
      const limits = make("div", "viz-limits");
      for (const [label, value] of [["início", start], ["fim", stop], ["passo", step]]) {
        const line = make("div", "", `${label} `);
        line.append(make("b", "", String(value)));
        if (label === "fim") line.append(" (não entra)");
        limits.append(line);
      }
      return [numbers, limits];
    }

    // Frames form the left column. Objects go to columns by depth, each one as
    // close as possible to the height of the first arrow that reaches it.
    place(frames, depth, wires) {
      const width = this.state.clientWidth;
      const wide = width >= 520;
      const columns = Math.min(this.columns, wide ? 3 : 2);
      const gap = wide ? 52 : 28;
      const left = Math.round(Math.min(230, Math.max(114, width * (columns > 1 ? 0.3 : 0.42))));
      // Room on the left for the arrows from each frame to the call it made.
      const gutter = this.calls ? GUTTER : 0;
      const each = Math.floor(Math.min(210, (width - gutter - left - gap * columns - 2) / columns));

      let top = 0;
      for (const frame of frames) {
        const element = this.frames.get(frame.key);
        element.style.width = `${left}px`;
        this.move(element, gutter, top);
        top += element.offsetHeight + 10;
      }
      let bottom = top;

      const sources = new Map();
      for (const wire of wires) {
        wire.card = wire.dot.closest(".viz-frame, .viz-object");
        if (!sources.has(wire.target)) sources.set(wire.target, []);
        sources.get(wire.target).push(wire);
      }
      for (let column = 0; column < columns; column++) {
        const members = [...depth.keys()].filter((number) => Math.min(depth.get(number), columns - 1) === column);
        const wish = (number) => {
          let ready = (sources.get(number) || []).filter((wire) => wire.card.spot);
          // Items stay beside their collection even when a name also refers to them.
          const owned = ready.filter((wire) => wire.card.classList.contains("viz-object"));
          if (owned.length) ready = owned;
          const best = ready.length ? Math.min(...ready.map((wire) => this.dotAt(wire).y)) : 0;
          return best - 13;
        };
        // Objects of the last column may be reached only from the same column.
        const waiting = new Set(members);
        members.forEach((number) => { this.objects.get(number).spot = null; });
        let cursor = 0;
        while (waiting.size) {
          const ready = [...waiting].filter((n) => (sources.get(n) || []).some((wire) => wire.card.spot));
          const pool = (ready.length ? ready : [...waiting]).map((number) => [wish(number), number]);
          const [y, number] = pool.reduce((a, b) => (b[0] < a[0] ? b : a));
          const element = this.objects.get(number);
          element.style.maxWidth = `${each}px`;
          element.style.minWidth = `${Math.min(each, element.querySelector(".viz-pair") ? 104 : 64)}px`;
          const place = Math.max(cursor, y);
          this.move(element, gutter + left + gap + column * (each + gap), place);
          cursor = place + element.offsetHeight + 8;
          waiting.delete(number);
        }
        bottom = Math.max(bottom, cursor);
      }
      this.tallest = Math.max(this.tallest, bottom);
      this.state.style.height = `${this.tallest + 4 + this.hint.offsetHeight}px`;
      this.hint.style.top = `${this.tallest}px`;
    }

    move(element, x, y) {
      element.spot = { x, y: Math.round(y) };
      element.style.transform = `translate(${x}px, ${Math.round(y)}px)`;
    }

    dotAt(wire) {
      const { dot, card } = wire;
      return {
        x: card.spot.x + dot.offsetLeft + dot.offsetWidth / 2,
        y: card.spot.y + dot.offsetTop + dot.offsetHeight / 2,
      };
    }

    // Usually a simple curve. When it would pass behind another object, such as a
    // list between a name and one of its items, the arrow goes around it instead
    // and arrives at a lower point of the target, away from the item's arrow.
    route(from, source, target, lanes) {
      const to = { x: target.spot.x - 1, y: target.spot.y + 13 };
      const bend = Math.max(18, Math.min(60, Math.abs(to.x - from.x) / 2));
      const curve = `M${from.x} ${from.y}C${from.x + bend} ${from.y} ${to.x - bend} ${to.y} ${to.x} ${to.y}`;
      const start = source.spot.x + source.offsetWidth;
      const between = [...this.objects.values()].filter((card) =>
        card !== source && card !== target && card.spot.x > start && card.spot.x + card.offsetWidth < to.x);
      const touches = (x, y, margin) => between.some(({ spot, offsetWidth, offsetHeight }) =>
        x > spot.x - margin && x < spot.x + offsetWidth + margin && y > spot.y - margin && y < spot.y + offsetHeight + margin);
      const blocked = Array.from({ length: 41 }, (_, index) => index / 40).some((t) => {
        const near = 3 * (1 - t) * t;
        const x = (1 - t) ** 3 * from.x + near * ((1 - t) * (from.x + bend) + t * (to.x - bend)) + t ** 3 * to.x;
        const y = (1 - t) ** 2 * (1 + 2 * t) * from.y + t ** 2 * (3 - 2 * t) * to.y;
        return touches(x, y, 2);
      });
      if (!blocked) return curve;

      to.y = target.spot.y + target.offsetHeight - 13;
      const inside = (y) => between.some((card) => y > card.spot.y - 3 && y < card.spot.y + card.offsetHeight + 3);
      // Free heights: right above or right below each object in the way.
      const free = between.flatMap(({ spot, offsetHeight }) => [spot.y - 4, spot.y + offsetHeight + 4]).filter((y) =>
        y >= 0 && !inside(y));
      const cost = (y) => Math.abs(from.y - y) + Math.abs(to.y - y);
      const lane = free.reduce((best, y) => (cost(y) < cost(best) ? y : best));
      const others = lanes.get(lane) || 0;
      lanes.set(lane, others + 1);
      const shift = Math.min(others, 3) * 4;
      // Arrows on the same lane stay side by side, where there is room for it.
      const y = [lane + shift, lane - shift].find((one) => one >= 0 && !inside(one)) ?? lane;
      // Each arrow also has its own vertical stretch, as far as the space allows.
      const order = ([...lanes.values()].reduce((sum, count) => sum + count, 0) - 1) % 4;
      const room = to.x - Math.max(...between.map((card) => card.spot.x + card.offsetWidth));
      const left = Math.min(...between.map((card) => card.spot.x)) - 10 - order * 4;
      const right = to.x - 14 - order * Math.max(1, Math.min(4, (room - 18) / 3));
      return this.rounded([[from.x, from.y], [left, from.y], [left, y], [right, y], [right, to.y], [to.x, to.y]]);
    }

    // Path through the points, with round corners. It always has the same
    // commands, so that CSS can animate from one route to another.
    rounded(points) {
      let data = `M${points[0]}`;
      for (let index = 1; index < points.length - 1; index++) {
        const [before, corner, after] = points.slice(index - 1, index + 2);
        const toward = (point) => {
          const length = Math.hypot(point[0] - corner[0], point[1] - corner[1]) || 1;
          const radius = Math.min(8, length / 2);
          return corner.map((value, axis) => value + ((point[axis] - value) * radius) / length);
        };
        data += `L${toward(before)}Q${corner} ${toward(after)}`;
      }
      return `${data}L${points[points.length - 1]}`;
    }

    // From a frame, by the left, to the call it has made and waits for.
    routeToCall(frame, frames) {
      const own = this.frames.get(frame.key).spot;
      const found = frames.find((item) => item.key === frame.caller) || frames.find((item) => item.hidden);
      const caller = this.frames.get(found.key);
      const from = caller.spot.y + caller.offsetHeight - 11, to = own.y + 12;
      return `M${own.x} ${from}C${own.x - 21} ${from} ${own.x - 21} ${to} ${own.x - 1} ${to}`;
    }

    drawWires(wires, frames) {
      const wanted = new Set();
      const lanes = new Map();
      for (const wire of wires) {
        const target = this.objects.get(wire.target);
        if (!target) continue;
        const from = this.dotAt(wire);
        if (wire.card.classList.contains("viz-frame")) from.x = wire.card.spot.x + wire.card.offsetWidth;
        const data = this.route(from, wire.card, target, lanes);
        let path = this.arrows.get(wire.id);
        if (!path) {
          path = document.createElementNS(SVG, "path");
          path.setAttribute("marker-end", "url(#viz-tip)");
          (wire.card.classList.contains("viz-frame") ? this.behind : this.front).append(path);
          this.arrows.set(wire.id, path);
        }
        path.setAttribute("d", data);
        path.style.d = `path("${data}")`;
        path.setAttribute("class", wire.changed ? "viz-wire viz-changed" : wire.quiet ? "viz-wire viz-quiet" : "viz-wire");
        path.classList.toggle("viz-dotted", Boolean(wire.value));
        wanted.add(wire.id);
      }
      for (const frame of frames) {
        // The collapsed calls were called, in the end, by the first frame.
        const caller = frame.hidden ? frames[0].key : frame.caller;
        if (!caller) continue;
        const id = `${frame.key}//caller`;
        let path = this.arrows.get(id);
        if (!path) {
          path = document.createElementNS(SVG, "path");
          path.setAttribute("marker-end", "url(#viz-tip)");
          this.behind.append(path);
          this.arrows.set(id, path);
        }
        const data = this.routeToCall({ key: frame.key, caller }, frames);
        path.setAttribute("d", data);
        path.style.d = `path("${data}")`;
        path.setAttribute("class", frame.current ? "viz-wire" : "viz-wire viz-quiet");
        wanted.add(id);
      }
      for (const [id, path] of this.arrows) {
        if (!wanted.has(id)) {
          path.remove();
          this.arrows.delete(id);
        }
      }
    }
  }

  window.ProgramVisualizer = {
    /* Draws a recording at the end of `host` and returns its Visualizer. With
       `lines`, elements with the lines of the program, already coloured, these
       are shown instead of the plain text. */
    show(host, recording, { lines = [] } = {}) {
      if (recording.format !== FORMAT) throw new Error(`recording format ${recording.format}, expected ${FORMAT}`);
      return new Visualizer(host, recording, lines);
    },
  };
})();
