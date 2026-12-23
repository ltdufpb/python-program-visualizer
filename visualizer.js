/* Step-by-step program visualizer.

   scripts/build-traces.py records each marked program; this file draws the
   recording. Names are on the left and objects on the right, always joined by
   arrows: numbers, texts and lists are all drawn the same way, as objects.

   A recording has `steps` and `objects` (each distinct object state is stored
   once). A step has: line/next (lines just executed and about to run), say
   (caption about what happened), will (caption about what comes next), frames,
   each one with caller (key of the frame it goes back to when it ends),
   heap (object number -> index in `objects`), marks (item a loop is at), out
   (how much of the output exists), pictures (indexes in the `pictures` of the
   recording: open windows and saved files). See trace-program.py. */
(function () {
  "use strict";

  const TYPES = { function: "função", class: "classe", module: "módulo", NoneType: "None" };
  const FRAMES_SHOWN = 4;
  const GUTTER = 20;
  // Colours that tell the pairs of a highlighted dictionary apart.
  const HUES = 5;
  // A range with more numbers than this is shortened.
  const RANGE_SHOWN = 12;
  const SVG = "http://www.w3.org/2000/svg";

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

  function references(info) {
    return [
      ...(info.items || []), ...(info.members || []), ...(info.pairs || []).flat(),
      ...(info.attributes || []).map((pair) => pair[1]), ...(info.links || []).map((pair) => pair[1]),
    ];
  }

  class Visualizer {
    constructor(host, recording) {
      this.host = host;
      this.recording = recording;
      this.position = 0;
      this.tallest = 0;
      this.expanded = false;
      this.frames = new Map();
      this.objects = new Map();
      this.arrows = new Map();
      this.build();
      this.columns = this.countColumns();
      this.calls = this.recording.steps.some((step) => step.frames.some((frame) => frame.caller));
      new ResizeObserver(() => this.resized()).observe(this.root);
      this.resized();
    }

    // --- Structure

    build() {
      const root = this.root = make("div", "viz");
      root.tabIndex = -1;
      root.setAttribute("role", "group");
      root.setAttribute("aria-label", `Execução passo a passo de ${this.recording.program}`);

      this.code = make("div", "viz-code");
      this.lines = this.sourceLines().map((line, index) => {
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

      const output = make("div", "viz-output");
      output.append(make("div", "viz-label", "Saída do programa"));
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
      if (this.pictures.length) output.append(this.gallery);

      this.caption = make("div", "viz-caption");
      this.caption.setAttribute("aria-live", "polite");

      const bar = make("div", "viz-bar");
      const button = (icon, label, action) => {
        const element = make("button", "viz-button");
        element.type = "button";
        element.innerHTML = `<i class="bi bi-${icon}" aria-hidden="true"></i>`;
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
      controls.append(this.caption, this.count, bar);
      const program = make("div", "viz-program");
      program.append(this.code, output);
      root.append(program, this.state, controls);
      root.addEventListener("keydown", (event) => this.key(event));
      this.host.append(root);
    }

    // Reuses the highlighted lines of the program, which is above the sample run.
    sourceLines() {
      let colored = [];
      for (let block = this.host.previousElementSibling; block && !colored.length; block = block.previousElementSibling) {
        colored = [...block.querySelectorAll("pre code > span[id]")];
      }
      const plain = this.recording.source.split("\n");
      return plain.map((text, index) => {
        const line = make("span", "viz-text");
        if (colored.length === plain.length) {
          line.innerHTML = colored[index].innerHTML;
          line.querySelectorAll("a").forEach((anchor) => anchor.remove());
        } else {
          line.textContent = text;
        }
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
      this.full.firstChild.className = on ? "bi bi-fullscreen-exit" : "bi bi-arrows-fullscreen";
      this.tallest = 0;
      this.draw(false);
      this.root.focus({ preventScroll: true });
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
      const top = (wide ? 0 : code.offsetHeight) + 8;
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
      this.screen.hidden = shown.length > 0 && !output;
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

  function load(source) {
    return new Promise((resolve, reject) => {
      const script = make("script");
      script.src = source;
      script.onload = resolve;
      script.onerror = reject;
      document.head.append(script);
    });
  }

  function open(host, button) {
    if (host.visualizer) {
      const hide = !host.visualizer.root.hidden;
      host.visualizer.root.hidden = hide;
      button.setAttribute("aria-expanded", String(!hide));
      button.lastChild.textContent = hide ? "Ver passo a passo" : "Fechar passo a passo";
      return Promise.resolve(host.visualizer);
    }
    button.disabled = true;
    return load(host.dataset.source).then(() => {
      host.visualizer = new Visualizer(host, window.programTraces[host.dataset.program]);
      button.setAttribute("aria-expanded", "true");
      button.lastChild.textContent = "Fechar passo a passo";
      return host.visualizer;
    }).catch(() => {
      button.lastChild.textContent = "Não foi possível abrir. Tentar de novo";
    }).finally(() => {
      button.disabled = false;
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll(".program-visualizer").forEach((host) => {
      const button = make("button", "viz-open");
      button.type = "button";
      button.setAttribute("aria-expanded", "false");
      button.innerHTML = '<i class="bi bi-play-circle" aria-hidden="true"></i> <span>Ver passo a passo</span>';
      button.addEventListener("click", () => open(host, button));
      host.prepend(button);
      host.openVisualizer = () => open(host, button);
    });
  });
})();
