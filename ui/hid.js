/* LocalKVM keyboard tables: browser KeyboardEvent.code -> USB HID usage (page 0x07),
   modifier bits, and text -> key steps for typing on the target with a given layout. */
'use strict';

(function (global) {
  const USAGE = {
    Enter: 0x28, Escape: 0x29, Backspace: 0x2a, Tab: 0x2b, Space: 0x2c, Minus: 0x2d, Equal: 0x2e,
    BracketLeft: 0x2f, BracketRight: 0x30, Backslash: 0x31, IntlHash: 0x32, Semicolon: 0x33,
    Quote: 0x34, Backquote: 0x35, Comma: 0x36, Period: 0x37, Slash: 0x38, CapsLock: 0x39,
    PrintScreen: 0x46, ScrollLock: 0x47, Pause: 0x48, Insert: 0x49, Home: 0x4a, PageUp: 0x4b,
    Delete: 0x4c, End: 0x4d, PageDown: 0x4e, ArrowRight: 0x4f, ArrowLeft: 0x50, ArrowDown: 0x51,
    ArrowUp: 0x52, NumLock: 0x53, NumpadDivide: 0x54, NumpadMultiply: 0x55, NumpadSubtract: 0x56,
    NumpadAdd: 0x57, NumpadEnter: 0x58, Numpad0: 0x62, NumpadDecimal: 0x63, IntlBackslash: 0x64,
    ContextMenu: 0x65, Power: 0x66, NumpadEqual: 0x67, Help: 0x75, NumpadComma: 0x85,
    IntlRo: 0x87, KanaMode: 0x88, IntlYen: 0x89, Convert: 0x8a, NonConvert: 0x8b,
    Lang1: 0x90, Lang2: 0x91,
  };
  for (let i = 0; i < 26; i++) USAGE['Key' + String.fromCharCode(65 + i)] = 0x04 + i;
  for (let i = 1; i <= 9; i++) USAGE['Digit' + i] = 0x1e + i - 1;
  USAGE.Digit0 = 0x27;
  for (let i = 1; i <= 12; i++) USAGE['F' + i] = 0x3a + i - 1;
  for (let i = 13; i <= 24; i++) USAGE['F' + i] = 0x68 + i - 13;
  for (let i = 1; i <= 9; i++) USAGE['Numpad' + i] = 0x59 + i - 1;

  const MOD = {
    ControlLeft: 0x01, ShiftLeft: 0x02, AltLeft: 0x04, MetaLeft: 0x08,
    ControlRight: 0x10, ShiftRight: 0x20, AltRight: 0x40, MetaRight: 0x80,
  };
  const M = { LCTRL: 0x01, LSHIFT: 0x02, LALT: 0x04, LGUI: 0x08, RCTRL: 0x10, RSHIFT: 0x20, RALT: 0x40, RGUI: 0x80 };

  function normalizeCode(code) {
    if (code === 'OSLeft') return 'MetaLeft';
    if (code === 'OSRight') return 'MetaRight';
    return code;
  }

  // ---- text layouts: char -> [code, shift, altgr] or a dead-key sequence --------------------
  function base(map) {
    for (let i = 0; i < 26; i++) {
      const lower = String.fromCharCode(97 + i);
      if (!(lower in map)) map[lower] = ['Key' + lower.toUpperCase(), 0, 0];
      if (!(lower.toUpperCase() in map)) map[lower.toUpperCase()] = ['Key' + lower.toUpperCase(), 1, 0];
    }
    map[' '] = ['Space', 0, 0];
    map['\n'] = ['Enter', 0, 0];
    map['\t'] = ['Tab', 0, 0];
    return map;
  }

  const US = base({});
  '1234567890'.split('').forEach((c, i) => { US[c] = ['Digit' + c, 0, 0]; US['!@#$%^&*()'[i]] = ['Digit' + c, 1, 0]; });
  [['-', '_', 'Minus'], ['=', '+', 'Equal'], ['[', '{', 'BracketLeft'], [']', '}', 'BracketRight'],
    ['\\', '|', 'Backslash'], [';', ':', 'Semicolon'], ["'", '"', 'Quote'], ['`', '~', 'Backquote'],
    [',', '<', 'Comma'], ['.', '>', 'Period'], ['/', '?', 'Slash']].forEach(([a, b, code]) => {
    US[a] = [code, 0, 0]; US[b] = [code, 1, 0];
  });

  // French AZERTY (Windows "French (France)").
  const FR = {};
  const frLetters = { a: 'KeyQ', z: 'KeyW', q: 'KeyA', w: 'KeyZ', m: 'Semicolon' };
  for (let i = 0; i < 26; i++) {
    const c = String.fromCharCode(97 + i);
    const code = frLetters[c] || 'Key' + c.toUpperCase();
    FR[c] = [code, 0, 0];
    FR[c.toUpperCase()] = [code, 1, 0];
  }
  base(FR);
  const frRow = [['&', '1', null], ['é', '2', '~'], ['"', '3', '#'], ["'", '4', '{'], ['(', '5', '['],
    ['-', '6', '|'], ['è', '7', '`'], ['_', '8', '\\'], ['ç', '9', '^'], ['à', '0', '@']];
  frRow.forEach(([plain, shifted, altgr], i) => {
    const code = 'Digit' + ((i + 1) % 10);
    FR[plain] = [code, 0, 0];
    FR[shifted] = [code, 1, 0];
    if (altgr && altgr !== '~' && altgr !== '`') FR[altgr] = [code, 0, 1]; // ~ and ` are dead keys
  });
  Object.assign(FR, {
    ')': ['Minus', 0, 0], '°': ['Minus', 1, 0], ']': ['Minus', 0, 1],
    '=': ['Equal', 0, 0], '+': ['Equal', 1, 0], '}': ['Equal', 0, 1],
    '$': ['BracketRight', 0, 0], '£': ['BracketRight', 1, 0], '¤': ['BracketRight', 0, 1],
    'ù': ['Quote', 0, 0], '%': ['Quote', 1, 0],
    '*': ['Backslash', 0, 0], 'µ': ['Backslash', 1, 0],
    '<': ['IntlBackslash', 0, 0], '>': ['IntlBackslash', 1, 0],
    ',': ['KeyM', 0, 0], '?': ['KeyM', 1, 0],
    ';': ['Comma', 0, 0], '.': ['Comma', 1, 0],
    ':': ['Period', 0, 0], '/': ['Period', 1, 0],
    '!': ['Slash', 0, 0], '§': ['Slash', 1, 0],
    '²': ['Backquote', 0, 0], '€': ['KeyE', 0, 1],
  });
  // Dead keys: the accent, then the letter (or Space for the accent on its own).
  const DEAD = { circ: ['BracketLeft', 0, 0], trema: ['BracketLeft', 1, 0], tilde: ['Digit2', 0, 1], grave: ['Digit7', 0, 1] };
  const frDead = {
    '¨': ['trema', ' '], '~': ['tilde', ' '], '`': ['grave', ' '],
    'â': ['circ', 'a'], 'ê': ['circ', 'e'], 'î': ['circ', 'i'], 'ô': ['circ', 'o'], 'û': ['circ', 'u'],
    'Â': ['circ', 'A'], 'Ê': ['circ', 'E'], 'Î': ['circ', 'I'], 'Ô': ['circ', 'O'], 'Û': ['circ', 'U'],
    'ä': ['trema', 'a'], 'ë': ['trema', 'e'], 'ï': ['trema', 'i'], 'ö': ['trema', 'o'], 'ü': ['trema', 'u'],
    'ÿ': ['trema', 'y'], 'Ä': ['trema', 'A'], 'Ë': ['trema', 'E'], 'Ï': ['trema', 'I'], 'Ö': ['trema', 'O'],
    'Ü': ['trema', 'U'], 'ã': ['tilde', 'a'], 'õ': ['tilde', 'o'], 'ñ': ['tilde', 'n'], 'Ã': ['tilde', 'A'],
    'Õ': ['tilde', 'O'], 'Ñ': ['tilde', 'N'], 'ì': ['grave', 'i'], 'ò': ['grave', 'o'], 'À': ['grave', 'A'],
    'È': ['grave', 'E'], 'Ì': ['grave', 'I'], 'Ò': ['grave', 'O'], 'Ù': ['grave', 'U'],
  };
  for (const [ch, [dead, letter]] of Object.entries(frDead)) FR[ch] = { dead: DEAD[dead], then: FR[letter] };

  const LAYOUTS = { us: US, fr: FR };

  function pressOf(entry) {
    const [code, shift, altgr] = entry;
    return [(shift ? M.LSHIFT : 0) | (altgr ? M.RALT : 0), USAGE[code]];
  }

  const SPEEDS = { fast: [6, 4], normal: [14, 10], careful: [35, 25] };

  /** Text -> {steps: [[mods, [usage], holdMs], ...], skipped: [chars], chars: n}. */
  function textToSteps(text, layoutName, speedName) {
    const layout = LAYOUTS[layoutName] || US;
    const [hold, gap] = SPEEDS[speedName] || SPEEDS.normal;
    const steps = [];
    const skipped = [];
    let typed = 0;
    const press = ([mods, usage]) => {
      steps.push([mods, [usage], hold]);
      steps.push([0, [], gap]);
    };
    for (const ch of text.replace(/\r\n?/g, '\n')) {
      const entry = layout[ch];
      if (!entry) { if (!skipped.includes(ch)) skipped.push(ch); continue; }
      if (Array.isArray(entry)) press(pressOf(entry));
      else { press(pressOf(entry.dead)); press(pressOf(entry.then)); }
      typed++;
    }
    return { steps, skipped, chars: typed };
  }

  // ---- shortcuts sent from the Keys menu ----------------------------------------------------
  const U = USAGE;
  const tap = (mods, usage, hold = 70) => [[mods, usage ? [usage] : [], hold], [0, [], 0]];
  const SHORTCUTS = {
    cad: { label: 'Ctrl+Alt+Del', steps: tap(M.LCTRL | M.LALT, U.Delete, 90) },
    win: { label: 'Windows key', steps: tap(M.LGUI, 0, 70) },
    alttab: { label: 'Alt+Tab', steps: [[M.LALT, [U.Tab], 70], [M.LALT, [], 260], [0, [], 0]] },
    altf4: { label: 'Alt+F4', steps: tap(M.LALT, U.F4) },
    winl: { label: 'Lock (Win+L)', steps: tap(M.LGUI, U.KeyL) },
    winr: { label: 'Run (Win+R)', steps: tap(M.LGUI, U.KeyR) },
    wind: { label: 'Show desktop (Win+D)', steps: tap(M.LGUI, U.KeyD) },
    wine: { label: 'File Explorer (Win+E)', steps: tap(M.LGUI, U.KeyE) },
    taskmgr: { label: 'Task Manager (Ctrl+Shift+Esc)', steps: tap(M.LCTRL | M.LSHIFT, U.Escape) },
    snip: { label: 'Snip (Win+Shift+S)', steps: tap(M.LGUI | M.LSHIFT, U.KeyS) },
    prtsc: { label: 'Print Screen', steps: tap(0, U.PrintScreen) },
    esc: { label: 'Esc', steps: tap(0, U.Escape) },
  };

  global.LKVM_HID = { USAGE, MOD, M, LAYOUTS, SHORTCUTS, normalizeCode, textToSteps };
})(typeof window !== 'undefined' ? window : globalThis);
