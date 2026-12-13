// Byte-accurate decoder for terminal input: printable UTF-8, control keys,
// CSI/SS3 cursor keys with modifiers, SGR mouse, bracketed paste, and the
// keyboard protocols terminals use to report modified keys.

const ESC = 0x1b;
const CSI_PARAM = /[0-9;:<=>?]/;
const CSI_FINAL = /[A-Za-z~]/;
const CSI_PREFIX = /^[?=]/;
const PASTE_START = "\x1b[200~";
const PASTE_END = "\x1b[201~";

export const ARROWS = { A: "up", B: "down", C: "right", D: "left", H: "home", F: "end" };

const MODIFIABLE = {
  A: "up", B: "down", C: "right", D: "left", H: "home", F: "end",
  P: "f1", Q: "f2", R: "f3", S: "f4",
};

/** CSI-u code points that name a key rather than a character. */
const CSI_U = {
  13: "enter", 27: "escape", 32: "space", 9: "tab",
  57344: "escape", 57345: "enter", 57348: "backspace", 57349: "backtab",
  57350: "left", 57351: "right", 57352: "up", 57353: "down",
  57356: "home", 57357: "end", 57358: "insert", 57359: "delete",
  57360: "pageup", 57361: "pagedown",
};

const CONTROL_NAMES = {
  0: "ctrl+space", 9: "tab", 13: "enter", 27: "escape", 127: "backspace", 8: "backspace",
};

/** Decode one modifier parameter (1 + bit flags) into a key name suffix. */
function modifierBits(value) {
  const bits = Math.max(0, (Number.parseInt(value, 10) || 1) - 1);
  return {
    shift: Boolean(bits & 1),
    alt: Boolean(bits & 2),
    ctrl: Boolean(bits & 4),
    meta: Boolean(bits & 8),
  };
}

function withModifiers(name, mods) {
  if (!name) return null;
  const suffix = [];
  if (mods.ctrl) suffix.push("ctrl");
  if (mods.alt) suffix.push("alt");
  if (mods.meta) suffix.push("meta");
  if (mods.shift) suffix.push("shift");
  return suffix.length ? `${suffix.join("+")}+${name}` : name;
}

function mouseEvent(bits, x, y, released) {
  const button = (bits & 0b11) + 1;
  const shift = Boolean(bits & 4);
  const dragging = Boolean(bits & 32);
  const wheel = Boolean(bits & 64);
  if (wheel) {
    const horizontal = Boolean(bits & 1);
    const up = !(bits & 2);
    let action;
    const verticalBit = Boolean(bits & 2);
    if (horizontal) action = verticalBit ? "wheel-right" : "wheel-left";
    else if (shift) action = verticalBit ? "wheel-shift-down" : "wheel-shift-up";
    else action = verticalBit ? "wheel-down" : "wheel-up";
    return { type: "mouse", action, x, y, button, shift };
  }
  if (released) return { type: "mouse", action: "release", x, y, button, shift };
  return { type: "mouse", action: dragging ? "drag" : "press", x, y, button, shift };
}

function decodeCsi(params, final) {
  if (final === "M" || final === "m") {
    const parts = params.slice(1).split(";");
    if (parts.length < 3) return null;
    const bits = Number.parseInt(parts[0], 10);
    const x = Number.parseInt(parts[1], 10);
    const y = Number.parseInt(parts[2], 10);
    if (Number.isNaN(bits) || Number.isNaN(x) || Number.isNaN(y)) return null;
    return mouseEvent(bits, x, y, final === "m");
  }
  if (final === "~") {
    const parts = params.split(";");
    const number = Number.parseInt(parts[0], 10);
    const mods = modifierBits(parts[1] ?? "1");
    if (number === 200) return { type: "paste-start" };
    if (number === 201) return { type: "paste-end" };
    if (number === 27 && parts.length >= 3) {
      // modifyOtherKeys: ESC [ 27 ; mods ; code ~
      const code = Number.parseInt(parts[2], 10);
      return namedKey(code, mods);
    }
    const named = { 1: "home", 2: "insert", 3: "delete", 4: "end", 5: "pageup", 6: "pagedown", 7: "home", 8: "end" };
    if (named[number]) return { type: "key", name: withModifiers(named[number], mods) };
    if (number >= 11 && number <= 15) return { type: "key", name: withModifiers(`f${number - 10}`, mods) };
    if (number >= 17 && number <= 24) return { type: "key", name: withModifiers(`f${number - 11}`, mods) };
    return null;
  }
  if (final === "u") {
    const parts = params.split(";");
    const code = Number.parseInt(parts[0], 10);
    const mods = modifierBits(parts[1] ?? "1");
    return namedKey(code, mods);
  }
  if (final === "Z") return { type: "key", name: "shift+tab" };
  const mods = modifierBits(params.split(";")[1] ?? "1");
  if (MODIFIABLE[final]) return { type: "key", name: withModifiers(MODIFIABLE[final], mods) };
  if (!params && ARROWS[final]) return { type: "key", name: ARROWS[final] };
  return null;
}

function namedKey(code, mods) {
  const name = CSI_U[code];
  if (name) return { type: "key", name: withModifiers(name, mods) };
  if (code >= 1 && code <= 26) return { type: "key", name: withModifiers(String.fromCharCode(code + 96).toLowerCase(), { ...mods, ctrl: true }) };
  if (code >= 32 && code < 0x110000) {
    const char = String.fromCodePoint(code);
    return { type: "key", name: withModifiers(char, mods) };
  }
  return null;
}

/** SS3 sequences: ESC O A, ESC O P, ... plus xterm modifier codes. */
function decodeSs3(body) {
  const final = body[0];
  if (MODIFIABLE[final] && body.length === 1) return { type: "key", name: MODIFIABLE[final] };
  if (body.length >= 2 && body[1] === ";") {
    const mods = modifierBits(body.slice(2));
    if (MODIFIABLE[final]) return { type: "key", name: withModifiers(MODIFIABLE[final], mods) };
  }
  return null;
}

export class KeyDecoder {
  constructor() {
    this.pending = "";
    this.paste = null;
    this.spill = null;
  }

  /** Feed raw bytes or text; returns the events that are complete so far. */
  push(chunk) {
    if (Buffer.isBuffer(chunk) || chunk instanceof Uint8Array) {
      const bytes = Buffer.concat([this.spill || Buffer.alloc(0), Buffer.from(chunk)]);
      const whole = Buffer.from(bytes);
      this.spill = null;
      this.pending += whole.toString("utf8");
      return this.drain();
    }
    this.pending += String(chunk ?? "");
    return this.drain();
  }

  drain() {
    const events = [];
    for (;;) {
      if (this.paste !== null) {
        const end = this.pending.indexOf(PASTE_END);
        if (end < 0) {
          this.paste += this.pending;
          this.pending = "";
          return events;
        }
        this.paste += this.pending.slice(0, end);
        this.pending = this.pending.slice(end + PASTE_END.length);
        events.push({ type: "paste", text: this.paste });
        this.paste = null;
        continue;
      }
      if (!this.pending) return events;
      const step = this.step();
      if (!step) return events;
      if (step.kind === "paste-start") {
        this.paste = "";
        this.pending = this.pending.slice(step.size);
        continue;
      }
      events.push(step.event);
      this.pending = this.pending.slice(step.size);
    }
  }

  /** Decode one leading unit, or null when more bytes are needed. */
  step() {
    const text = this.pending;
    const code = text.charCodeAt(0);
    if (code === ESC) return this.escapeStep(text);
    if (code < 32 || code === 127) {
      const name = CONTROL_NAMES[code];
      if (name === "ctrl+space") return { kind: "key", size: 1, event: { type: "key", name: "ctrl+space" } };
      if (name === "backspace") return { kind: "key", size: 1, event: { type: "key", name: "backspace" } };
      if (name === "tab") return { kind: "key", size: 1, event: { type: "key", name: "tab" } };
      if (name === "enter") return { kind: "key", size: 1, event: { type: "key", name: "enter" } };
      if (name === "escape") return { kind: "key", size: 1, event: { type: "key", name: "escape" } };
      if (code >= 1 && code <= 26) {
        return { kind: "key", size: 1, event: { type: "key", name: `ctrl+${String.fromCharCode(code + 96)}` } };
      }
      return { kind: "key", size: 1, event: { type: "key", name: `ctrl+${code}` } };
    }
    const unit = text.codePointAt(0);
    const char = String.fromCodePoint(unit);
    if (text.length < char.length) return null;
    return { kind: "key", size: char.length, event: { type: "key", name: char } };
  }

  escapeStep(text) {
    if (text.length === 1) return { kind: "key", size: 1, event: { type: "key", name: "escape" } };
    if (text.startsWith(PASTE_START)) return { kind: "paste-start", size: PASTE_START.length };
    const second = text[1];
    if (second === "[") return this.csiStep(text);
    if (second === "O") {
      if (text.length < 3) return null;
      // Chrome and Windows Terminal report Alt+<key> as ESC O <key> or ESC O <mod> <key>.
      if (text.length >= 4 && text[2] === "1" && text[3] === ";") return null;
      const event = decodeSs3(text.slice(2, 4).replace(/[^A-Za-z0-9;]/g, ""));
      if (event) return { kind: "key", size: 3, event };
      return { kind: "key", size: 2, event: { type: "key", name: "escape" } };
    }
    // Alt + character arrives as ESC followed by the character.
    const unit = text.codePointAt(1);
    const char = String.fromCodePoint(unit);
    if (text.length < 1 + char.length) return null;
    return { kind: "key", size: 1 + char.length, event: { type: "key", name: `alt+${char}` } };
  }

  csiStep(text) {
    let index = 2;
    while (index < text.length && CSI_PARAM.test(text[index])) index += 1;
    if (index >= text.length) return null;
    const final = text[index];
    if (!CSI_FINAL.test(final)) {
      return { kind: "key", size: index + 1, event: { type: "key", name: "escape" } };
    }
    const params = text.slice(2, index);
    const event = decodeCsi(params, final);
    if (!event) return { kind: "key", size: index + 1, event: { type: "key", name: "escape" } };
    if (event.type === "paste-start") return { kind: "paste-start", size: index + 1 };
    if (event.type === "paste-end") return { kind: "key", size: index + 1, event: { type: "key", name: "escape" } };
    return { kind: "key", size: index + 1, event };
  }
}

/** Convenience for callers that hold a whole buffer. */
export function decode(input) {
  return new KeyDecoder().push(input);
}