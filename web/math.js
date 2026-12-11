/* ==================== OJ 数学公式渲染引擎 ====================
 * 纯 DOM 实现：零依赖、零外部资源、零 innerHTML。
 *
 * 设计目标：把学校 OJ 题面里常见的 LaTeX 片段（$...$ / \(...\) / $$...$$ / \[...\]）
 * 渲染成排版可读的 DOM，而不是把 `$S$`、`$1 \le |S| \le 1000$` 原样吐给用户。
 *
 * 对外接口（挂到全局 OJMath）：
 *   OJMath.SYMBOLS                     命令 -> Unicode 映射表
 *   OJMath.splitMath(text)             纯逻辑：把文本切成 text / inline / block 三类片段
 *   OJMath.renderMath(tex, display)    纯逻辑 + DOM：把一段 TeX 渲染成 <span class="math">
 *   OJMath.renderTextWithMath(text)    纯逻辑 + DOM：切分并渲染成 DocumentFragment
 *   OJMath.hasMath(text)               是否含可识别的公式定界符
 *
 * 安全性：只使用 document.createElement / createTextNode / append / textContent，
 * 任何来自题面的字符都不会被当成 HTML 解析。
 */
(function (global) {
  'use strict';

  /* ---------- 符号表 ---------- */

  const SYMBOLS = {
    // 比较与逻辑
    le: '≤', leq: '≤', ge: '≥', geq: '≥', ne: '≠', neq: '≠',
    approx: '≈', equiv: '≡', sim: '∼', simeq: '≃', cong: '≅',
    ll: '≪', gg: '≫',
    in: '∈', notin: '∉', ni: '∋',
    subset: '⊂', subseteq: '⊆', supset: '⊃', supseteq: '⊇',
    subsetneq: '⊊', supsetneq: '⊋',
    cup: '∪', cap: '∩', setminus: '∖',
    forall: '∀', exists: '∃', nexists: '∄',
    neg: '¬', lnot: '¬', land: '∧', wedge: '∧', lor: '∨', vee: '∨',
    perp: '⊥', parallel: '∥', propto: '∝',
    therefore: '∴', because: '∵',
    // 算术与省略号
    times: '×', cdot: '·', div: '÷', pm: '±', mp: '∓',
    ast: '∗', star: '⋆', circ: '∘', bullet: '∙',
    oplus: '⊕', ominus: '⊖', otimes: '⊗', odot: '⊙',
    infty: '∞', partial: '∂', nabla: '∇', emptyset: '∅', varnothing: '∅',
    ldots: '…', dots: '…', cdots: '⋯', vdots: '⋮', ddots: '⋱',
    to: '→', rightarrow: '→', leftarrow: '←', leftrightarrow: '↔',
    Rightarrow: '⇒', Leftarrow: '⇐', Leftrightarrow: '⇔',
    longrightarrow: '⟶', longleftarrow: '⟵', mapsto: '↦',
    uparrow: '↑', downarrow: '↓', updownarrow: '↕',
    angle: '∠', triangle: '△', square: '□', prime: '′', ell: 'ℓ',
    hbar: 'ℏ', Re: 'ℜ', Im: 'ℑ',
    // 取整与绝对值
    lfloor: '⌊', rfloor: '⌋', lceil: '⌈', rceil: '⌉',
    lbrace: '{', rbrace: '}', lbrack: '[', rbrack: ']',
    backslash: '\\', vert: '|', Vert: '‖',
    // 希腊字母（小写）
    alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ',
    epsilon: 'ε', varepsilon: 'ϵ', zeta: 'ζ', eta: 'η',
    theta: 'θ', vartheta: 'ϑ', iota: 'ι', kappa: 'κ',
    lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ',
    pi: 'π', varpi: 'ϖ', rho: 'ρ', varrho: 'ϱ',
    sigma: 'σ', varsigma: 'ς', tau: 'τ', upsilon: 'υ',
    phi: 'ϕ', varphi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω',
    // 希腊字母（大写）
    Alpha: 'Α', Beta: 'Β', Gamma: 'Γ', Delta: 'Δ', Epsilon: 'Ε', Zeta: 'Ζ',
    Eta: 'Η', Theta: 'Θ', Iota: 'Ι', Kappa: 'Κ', Lambda: 'Λ', Mu: 'Μ',
    Nu: 'Ν', Xi: 'Ξ', Omicron: 'Ο', Pi: 'Π', Rho: 'Ρ', Sigma: 'Σ',
    Tau: 'Τ', Upsilon: 'Υ', Phi: 'Φ', Chi: 'Χ', Psi: 'Ψ', Omega: 'Ω',
    // 大算子
    sum: '∑', prod: '∏', coprod: '∐',
    int: '∫', iint: '∬', iiint: '∭', oint: '∮',
    bigcup: '⋃', bigcap: '⋂', bigoplus: '⨁', bigotimes: '⨂',
    bigvee: '⋁', bigwedge: '⋀',
    // 转义单字符
    '{': '{', '}': '}', '|': '‖', '%': '%', '&': '&', '#': '#', '_': '_', '$': '$',
  };

  // 需要正体排版的函数名 / 运算符名
  const FUNCTIONS = new Set([
    'gcd', 'lcm', 'log', 'ln', 'lg', 'exp',
    'sin', 'cos', 'tan', 'cot', 'sec', 'csc',
    'arcsin', 'arccos', 'arctan', 'sinh', 'cosh', 'tanh',
    'det', 'dim', 'ker', 'arg', 'deg', 'Pr', 'hom', 'mod',
  ]);

  // 带上下限的大算子（块级公式里上下限排到上下方）
  const BIG_OPS = new Set([
    'sum', 'prod', 'coprod', 'int', 'iint', 'iiint', 'oint',
    'bigcup', 'bigcap', 'bigoplus', 'bigotimes', 'bigvee', 'bigwedge',
    'lim', 'limsup', 'liminf', 'max', 'min', 'sup', 'inf', 'argmax', 'argmin',
  ]);

  // 只影响排版、不产生内容
  const NOOP_COMMANDS = new Set([
    'displaystyle', 'textstyle', 'scriptstyle', 'scriptscriptstyle',
    'limits', 'nolimits', 'hspace', 'vspace', 'label', 'notag', 'nonumber',
    'begin', 'end', 'left', 'right',
  ]);

  // 定界符修饰：剥离后保留括号 / 竖线本身
  const DELIM_SIZERS = new Set([
    'left', 'right', 'big', 'Big', 'bigg', 'Bigg',
    'bigl', 'bigr', 'bigm', 'Bigl', 'Bigr', 'Bigm',
    'biggl', 'biggr', 'biggm', 'Biggl', 'Biggr', 'Biggm',
  ]);

  const SPACE_CLASS = {
    ',': 'math-space-thin',
    ';': 'math-space-med',
    ':': 'math-space-med',
    '!': 'math-space-neg',
    ' ': 'math-space-norm',
    quad: 'math-space-quad',
    qquad: 'math-space-qquad',
    enspace: 'math-space-med',
    thinspace: 'math-space-thin',
  };

  const TEXT_STYLE = {
    text: 'math-text', textrm: 'math-text', mbox: 'math-text',
    mathrm: 'math-rm', operatorname: 'math-rm',
    mathbf: 'math-bf', mathbb: 'math-bb', mathcal: 'math-cal',
    mathit: 'math-it', mathsf: 'math-sf', mathtt: 'math-tt',
    mathfrak: 'math-fr', mathscr: 'math-cal',
  };

  // \mathbb{...} 里能直接换成双线体 Unicode 的字母
  const BLACKBOARD = {
    A: '𝔸', B: '𝔹', C: 'ℂ', D: '𝔻', E: '𝔼', F: '𝔽', G: '𝔾', H: 'ℍ',
    I: '𝕀', J: '𝕁', K: '𝕂', L: '𝕃', M: '𝕄', N: 'ℕ', O: '𝕆', P: 'ℙ',
    Q: 'ℚ', R: 'ℝ', S: '𝕊', T: '𝕋', U: '𝕌', V: '𝕍', W: '𝕎', X: '𝕏',
    Y: '𝕐', Z: 'ℤ',
  };

  const ACCENTS = {
    hat: 'math-accent-hat', widehat: 'math-accent-hat',
    tilde: 'math-accent-tilde', widetilde: 'math-accent-tilde',
    vec: 'math-accent-vec', dot: 'math-accent-dot', ddot: 'math-accent-ddot',
    check: 'math-accent-hat', breve: 'math-accent-tilde',
  };

  const REL_CHARS = new Set([
    '=', '<', '>', '≤', '≥', '≠', '≈', '≡', '∼', '≃', '≅', '≪', '≫',
    '∈', '∉', '∋', '⊂', '⊆', '⊃', '⊇', '⊊', '⊋', '→', '←', '↔', '⇒', '⇐',
    '⇔', '↦', '⟶', '⟵', '∝', '⊥', '∥', '∴', '∵', '↑', '↓', '↕',
  ]);

  const BIN_CHARS = new Set([
    '+', '-', '±', '∓', '×', '÷', '·', '∗', '⋆', '∘', '∙',
    '∪', '∩', '∖', '⊕', '⊖', '⊗', '⊙', '∧', '∨', '⋃', '⋂', '⨁', '⨂',
  ]);

  const PUNCT_CHARS = new Set([',', ';', '!', ':']);

  const isDigit = (ch) => ch >= '0' && ch <= '9';

  /* ---------- 小工具 ---------- */

  function el(tag, cls, text) {
    const node = global.document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function textNode(str) {
    return global.document.createTextNode(str);
  }

  // 运算符 / 关系符 / 标点统一走这里，行内间距靠 CSS 类控制
  function spacedNode(str, hasPrev) {
    if (REL_CHARS.has(str)) return el('span', 'math-rel', str);
    if (BIN_CHARS.has(str) && hasPrev) return el('span', 'math-bin', str);
    if (PUNCT_CHARS.has(str)) return el('span', 'math-punct', str);
    return textNode(str);
  }

  function charNode(ch, hasPrev) {
    if ((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z')) {
      return el('span', 'math-var', ch);
    }
    return spacedNode(ch, hasPrev);
  }

  function numNode(str) {
    return el('span', 'math-digit', str);
  }

  /* ---------- 词法扫描 ---------- */

  function tokenize(tex) {
    const toks = [];
    const n = tex.length;
    let i = 0;
    while (i < n) {
      const c = tex[i];
      if (c === '\\') {
        const d = tex[i + 1];
        if (d === undefined) { toks.push({ t: 'char', v: '\\', s: i, e: i + 1 }); i += 1; continue; }
        if ((d >= 'a' && d <= 'z') || (d >= 'A' && d <= 'Z')) {
          let j = i + 2;
          while (j < n && ((tex[j] >= 'a' && tex[j] <= 'z') || (tex[j] >= 'A' && tex[j] <= 'Z'))) j++;
          toks.push({ t: 'cmd', v: tex.slice(i + 1, j), s: i, e: j });
          i = j;
          continue;
        }
        toks.push({ t: 'cmd', v: d, s: i, e: i + 2 });
        i += 2;
        continue;
      }
      if (c === '{') { toks.push({ t: 'open', s: i, e: i + 1 }); i++; continue; }
      if (c === '}') { toks.push({ t: 'close', s: i, e: i + 1 }); i++; continue; }
      if (c === '^') { toks.push({ t: 'sup', s: i, e: i + 1 }); i++; continue; }
      if (c === '_') { toks.push({ t: 'sub', s: i, e: i + 1 }); i++; continue; }
      if (c === ' ' || c === '\t' || c === '\n' || c === '\r') {
        let j = i + 1;
        while (j < n && (tex[j] === ' ' || tex[j] === '\t' || tex[j] === '\n' || tex[j] === '\r')) j++;
        toks.push({ t: 'space', s: i, e: j });
        i = j;
        continue;
      }
      toks.push({ t: 'char', v: c, s: i, e: i + 1 });
      i++;
    }
    return toks;
  }

  function skipSpace(toks, i) {
    while (i < toks.length && toks[i].t === 'space') i++;
    return i;
  }

  function findMatchingClose(toks, openIdx) {
    let depth = 0;
    for (let k = openIdx; k < toks.length; k++) {
      if (toks[k].t === 'open') depth++;
      else if (toks[k].t === 'close') { depth--; if (depth === 0) return k; }
    }
    return toks.length - 1;
  }

  /* ---------- 上下标 ---------- */

  function createScript(base, ctx) {
    const isOp = !!(base && base.classList && base.classList.contains('math-op'));
    const limits = !!(ctx && ctx.display && isOp);
    const wrap = el('span', limits ? 'math-limits' : 'math-script');
    wrap.__oj = { limits, base, sup: null, sub: null, holder: null };
    if (base) wrap.append(base);
    return wrap;
  }

  function addScript(wrap, kind, nodes) {
    const st = wrap.__oj;
    const script = el(kind === 'sup' ? 'sup' : 'sub');
    for (const nd of nodes) script.append(nd);
    if (kind === 'sup') st.sup = script; else st.sub = script;

    if (st.limits) {
      if (st.holder) st.holder.remove();
      st.holder = null;
      if (st.sup) wrap.insertBefore(st.sup, wrap.firstChild);
      if (st.sub) wrap.append(st.sub);
      return;
    }
    if (st.holder) st.holder.remove();
    if (st.sup && st.sub) {
      const box = el('span', 'math-msubsup');
      box.append(st.sup, st.sub);
      st.holder = box;
    } else {
      st.holder = st.sup || st.sub;
    }
    wrap.append(st.holder);
  }

  /* ---------- 语法解析 ---------- */

  function readArg(tex, toks, i, ctx) {
    i = skipSpace(toks, i);
    if (i >= toks.length) return { nodes: [], i, raw: '' };
    const tk = toks[i];
    if (tk.t === 'open') {
      const end = findMatchingClose(toks, i);
      const inner = parseSeq(tex, toks, i + 1, true, ctx);
      return { nodes: inner.nodes, i: Math.max(end, inner.i) + 1, raw: tex.slice(tk.e, toks[end].s) };
    }
    if (tk.t === 'cmd') {
      const r = handleCommand(tex, toks, i, ctx);
      return { nodes: r.nodes, i: r.i, raw: tex.slice(tk.s, tk.e) };
    }
    if (tk.t === 'char') {
      if (isDigit(tk.v)) {
        let j = i + 1;
        let text = tk.v;
        while (j < toks.length && toks[j].t === 'char' && /[0-9.]/.test(toks[j].v)) {
          text += toks[j].v;
          j++;
        }
        return { nodes: [numNode(text)], i: j, raw: text };
      }
      return { nodes: [charNode(tk.v, false)], i: i + 1, raw: tk.v };
    }
    return { nodes: [], i: i + 1, raw: '' };
  }

  // \sqrt[n]{x} 的可选参数：返回 { raw, i }
  function readOptionalBracket(tex, toks, i) {
    i = skipSpace(toks, i);
    if (i >= toks.length || toks[i].t !== 'char' || toks[i].v !== '[') return null;
    for (let k = i + 1; k < toks.length; k++) {
      if (toks[k].t === 'char' && toks[k].v === ']') {
        return { raw: tex.slice(toks[i].e, toks[k].s), i: k + 1 };
      }
    }
    return null;
  }

  function readDelimiter(tex, toks, i, ctx) {
    i = skipSpace(toks, i);
    if (i >= toks.length) return { node: null, i };
    const tk = toks[i];
    if (tk.t === 'char') {
      if (tk.v === '.') return { node: null, i: i + 1 };
      return { node: textNode(tk.v), i: i + 1 };
    }
    if (tk.t === 'open') return { node: textNode('{'), i: i + 1 };
    if (tk.t === 'close') return { node: textNode('}'), i: i + 1 };
    if (tk.t === 'cmd') {
      const r = handleCommand(tex, toks, i, ctx);
      return { node: r.nodes.length ? r.nodes[0] : null, i: r.i };
    }
    return { node: null, i: i + 1 };
  }

  function styledText(name, raw) {
    const cls = TEXT_STYLE[name] || 'math-rm';
    if (cls === 'math-bb') {
      const mapped = raw.length === 1 ? BLACKBOARD[raw] : null;
      if (mapped) return el('span', 'math-bb', mapped);
    }
    return el('span', cls, raw);
  }

  function handleCommand(tex, toks, i, ctx) {
    const name = toks[i].v;
    const hasPrev = !!(ctx && ctx.hasPrev);

    if (SPACE_CLASS[name]) {
      return { nodes: [el('span', SPACE_CLASS[name])], i: i + 1 };
    }

    if (name === 'frac' || name === 'dfrac' || name === 'tfrac') {
      const a = readArg(tex, toks, i + 1, ctx);
      const b = readArg(tex, toks, a.i, ctx);
      const box = el('span', 'math-frac' + (name === 'dfrac' ? ' math-frac-big' : ''));
      const num = el('span', 'math-num');
      for (const nd of a.nodes) num.append(nd);
      const den = el('span', 'math-den');
      for (const nd of b.nodes) den.append(nd);
      box.append(num, den);
      return { nodes: [box], i: b.i };
    }

    if (name === 'sqrt') {
      let cursor = i + 1;
      const opt = readOptionalBracket(tex, toks, cursor);
      let indexNodes = [];
      if (opt) {
        cursor = opt.i;
        const sub = parseSeq(tex, tokenize(opt.raw), 0, false, ctx);
        indexNodes = sub.nodes;
      }
      const arg = readArg(tex, toks, cursor, ctx);
      const box = el('span', 'math-sqrt');
      if (indexNodes.length) {
        const idx = el('span', 'math-sqrt-index');
        for (const nd of indexNodes) idx.append(nd);
        box.append(idx);
      }
      box.append(el('span', 'math-sqrt-sign', '√'));
      const body = el('span', 'math-sqrt-body');
      for (const nd of arg.nodes) body.append(nd);
      box.append(body);
      return { nodes: [box], i: arg.i };
    }

    if (TEXT_STYLE[name]) {
      i = skipSpace(toks, i + 1);
      if (i < toks.length && toks[i].t === 'open') {
        const end = findMatchingClose(toks, i);
        const raw = tex.slice(toks[i].e, toks[end].s);
        return { nodes: [styledText(name, raw)], i: end + 1 };
      }
      const arg = readArg(tex, toks, i, ctx);
      const span = el('span', TEXT_STYLE[name]);
      for (const nd of arg.nodes) span.append(nd);
      return { nodes: [span], i: arg.i };
    }

    if (name === 'overline' || name === 'bar') {
      const arg = readArg(tex, toks, i + 1, ctx);
      const span = el('span', 'math-overline');
      for (const nd of arg.nodes) span.append(nd);
      return { nodes: [span], i: arg.i };
    }

    if (name === 'underline') {
      const arg = readArg(tex, toks, i + 1, ctx);
      const span = el('span', 'math-underline');
      for (const nd of arg.nodes) span.append(nd);
      return { nodes: [span], i: arg.i };
    }

    if (ACCENTS[name]) {
      const arg = readArg(tex, toks, i + 1, ctx);
      const span = el('span', 'math-accent ' + ACCENTS[name]);
      for (const nd of arg.nodes) span.append(nd);
      return { nodes: [span], i: arg.i };
    }

    if (name === 'pmod') {
      const arg = readArg(tex, toks, i + 1, ctx);
      const span = el('span', 'math-pmod');
      span.append(textNode('(mod '));
      for (const nd of arg.nodes) span.append(nd);
      span.append(textNode(')'));
      return { nodes: [span], i: arg.i };
    }

    if (name === 'bmod' || name === 'mod') {
      return { nodes: [el('span', 'math-bmod', 'mod')], i: i + 1 };
    }

    if (DELIM_SIZERS.has(name)) {
      const d = readDelimiter(tex, toks, i + 1, ctx);
      if (!d.node) return { nodes: [], i: d.i };
      const sized = name !== 'left' && name !== 'right';
      return { nodes: [sized ? el('span', 'math-bigdelim', d.node.textContent) : d.node], i: d.i };
    }

    if (NOOP_COMMANDS.has(name)) {
      if (name === 'begin' || name === 'end' || name === 'hspace' || name === 'vspace' || name === 'label') {
        const arg = readArg(tex, toks, i + 1, ctx);
        return { nodes: [], i: arg.i };
      }
      return { nodes: [], i: i + 1 };
    }

    if (name === '\\') return { nodes: [], i: i + 1 };

    if (BIG_OPS.has(name)) {
      const sym = SYMBOLS[name];
      const node = sym ? el('span', 'math-op', sym) : el('span', 'math-op math-opname', name);
      return { nodes: [node], i: i + 1 };
    }

    if (FUNCTIONS.has(name)) {
      return { nodes: [el('span', 'math-opname', name)], i: i + 1 };
    }

    if (Object.prototype.hasOwnProperty.call(SYMBOLS, name)) {
      return { nodes: [spacedNode(SYMBOLS[name], hasPrev)], i: i + 1 };
    }

    // 认不出的命令原样保留，保证题面信息不丢
    return { nodes: [el('span', 'math-unknown', '\\' + name)], i: i + 1 };
  }

  function parseSeq(tex, toks, i, inGroup, ctx) {
    const out = [];
    const next = Object.assign({}, ctx);
    while (i < toks.length) {
      const tk = toks[i];
      if (tk.t === 'close') {
        if (inGroup) return { nodes: out, i };
        i++;
        continue;
      }
      if (tk.t === 'space') { i++; continue; }

      if (tk.t === 'open') {
        const end = findMatchingClose(toks, i);
        const inner = parseSeq(tex, toks, i + 1, true, next);
        const group = el('span', 'math-group');
        for (const nd of inner.nodes) group.append(nd);
        out.push(group);
        i = Math.max(end, inner.i) + 1;
        continue;
      }

      if (tk.t === 'sup' || tk.t === 'sub') {
        const base = out.length ? out.pop() : null;
        const arg = readArg(tex, toks, i + 1, next);
        const wrap = (base && base.__oj) ? base : createScript(base, next);
        addScript(wrap, tk.t, arg.nodes);
        out.push(wrap);
        i = arg.i;
        continue;
      }

      if (tk.t === 'cmd') {
        next.hasPrev = out.length > 0;
        const r = handleCommand(tex, toks, i, next);
        for (const nd of r.nodes) out.push(nd);
        i = r.i;
        continue;
      }

      if (isDigit(tk.v)) {
        let j = i + 1;
        let text = tk.v;
        while (j < toks.length && toks[j].t === 'char' && /[0-9.]/.test(toks[j].v)) {
          text += toks[j].v;
          j++;
        }
        out.push(numNode(text));
        i = j;
        continue;
      }

      out.push(charNode(tk.v, out.length > 0));
      i++;
    }
    return { nodes: out, i };
  }

  /* ---------- 渲染入口 ---------- */

  function renderMath(tex, display) {
    const source = String(tex == null ? '' : tex);
    const root = el('span', display ? 'math math-block' : 'math math-inline');
    let nodes = [];
    try {
      nodes = parseSeq(source, tokenize(source), 0, false, { display: !!display, hasPrev: false }).nodes;
    } catch (err) {
      root.className = 'math math-broken';
      root.textContent = source;
      return root;
    }
    if (!nodes.length) {
      root.textContent = ' ';
      return root;
    }
    for (const nd of nodes) root.append(nd);
    return root;
  }

  /* ---------- 纯逻辑切分：找出文本里的公式定界符 ---------- */

  // 行内 $...$ 的闭合位置；不合法返回 -1。
  // 规则：开定界符后不能是空白；闭定界符前不能是空白；闭定界符后不能紧跟数字
  // （这样 "costs $5 and $10"、孤立的 $ 都不会被误判成公式）。
  function findInlineClose(text, start) {
    const n = text.length;
    let j = start + 1;
    if (j >= n) return -1;
    const first = text[j];
    if (first === ' ' || first === '\t' || first === '\n' || first === '\r' || first === '$') return -1;
    let prev = first;
    j++;
    while (j < n) {
      const c = text[j];
      if (c === '\\') { prev = '\\'; j += 2; continue; }
      if (c === '\n' && text[j + 1] === '\n') return -1;
      if (c === '$') {
        if (prev === ' ' || prev === '\t' || prev === '\n' || prev === '\r') return -1;
        const after = text[j + 1];
        if (after !== undefined && isDigit(after)) return -1;
        return j;
      }
      prev = c;
      j++;
    }
    return -1;
  }

  // 把纯文本切成 [{ type: 'text' | 'inline' | 'block', value }]
  // 反引号代码片段整体跳过，里面的 $ 绝不参与公式解析。
  function splitMath(text) {
    const src = String(text == null ? '' : text);
    const segs = [];
    const n = src.length;
    let buf = '';
    let i = 0;

    const flush = () => {
      if (buf) { segs.push({ type: 'text', value: buf }); buf = ''; }
    };

    while (i < n) {
      const c = src[i];

      if (c === '`') {
        let j = i + 1;
        while (j < n && src[j] !== '`' && src[j] !== '\n') j++;
        if (j < n && src[j] === '`') {
          buf += src.slice(i, j + 1);
          i = j + 1;
          continue;
        }
        buf += c;
        i++;
        continue;
      }

      if (c === '\\' && src[i + 1] === '$') { buf += '\\$'; i += 2; continue; }

      if (c === '$' && src[i + 1] === '$') {
        const end = src.indexOf('$$', i + 2);
        if (end !== -1) {
          flush();
          segs.push({ type: 'block', value: src.slice(i + 2, end) });
          i = end + 2;
          continue;
        }
        buf += '$$';
        i += 2;
        continue;
      }

      if (c === '\\' && src[i + 1] === '[') {
        const end = src.indexOf('\\]', i + 2);
        if (end !== -1) {
          flush();
          segs.push({ type: 'block', value: src.slice(i + 2, end) });
          i = end + 2;
          continue;
        }
        buf += '\\[';
        i += 2;
        continue;
      }

      if (c === '\\' && src[i + 1] === '(') {
        const end = src.indexOf('\\)', i + 2);
        if (end !== -1) {
          flush();
          segs.push({ type: 'inline', value: src.slice(i + 2, end) });
          i = end + 2;
          continue;
        }
        buf += '\\(';
        i += 2;
        continue;
      }

      if (c === '$') {
        const close = findInlineClose(src, i);
        if (close !== -1) {
          flush();
          segs.push({ type: 'inline', value: src.slice(i + 1, close) });
          i = close + 1;
          continue;
        }
        buf += c;
        i++;
        continue;
      }

      buf += c;
      i++;
    }

    flush();
    return segs;
  }

  function hasMath(text) {
    return splitMath(text).some((seg) => seg.type !== 'text');
  }

  function renderTextWithMath(text) {
    const frag = global.document.createDocumentFragment();
    for (const seg of splitMath(text)) {
      if (seg.type === 'text') frag.append(textNode(seg.value));
      else frag.append(renderMath(seg.value, seg.type === 'block'));
    }
    return frag;
  }

  global.OJMath = {
    SYMBOLS,
    FUNCTIONS,
    BIG_OPS,
    tokenize,
    splitMath,
    hasMath,
    renderMath,
    renderTextWithMath,
  };
}(typeof window !== 'undefined' ? window : globalThis));
