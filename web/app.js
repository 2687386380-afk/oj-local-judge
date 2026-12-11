'use strict';

/* ==================== 基础工具 ==================== */

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];

function h(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, value);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return node;
}

async function api(path, options = {}) {
  const res = await fetch(path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, options));
  let data = {};
  try { data = await res.json(); } catch (e) { /* 没有 JSON 响应体 */ }
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function fmtDur(sec) {
  if (sec == null) return '—';
  sec = Math.max(0, Math.floor(sec));
  const pad = (n) => String(n).padStart(2, '0');
  return `${Math.floor(sec / 3600)}:${pad(Math.floor((sec % 3600) / 60))}:${pad(sec % 60)}`;
}

function fmtClock(ts) {
  const d = new Date(ts * 1000);
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} `
    + `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function fmtMs(seconds) {
  if (seconds == null) return '—';
  return Math.round(seconds * 1000) + ' ms';
}

const VCLASS = { AC: 'v-ac', WA: 'v-wa', TLE: 'v-tle', RE: 'v-re', CE: 'v-ce' };
const verdictClass = (v) => VCLASS[v] || 'v-none';

/* ==================== Markdown + 数学公式（纯 DOM，零 innerHTML） ==================== */

// web/math.js 挂在全局 OJMath 上；万一没加载成功就退化成纯文本，绝不报错
const MATH = (typeof OJMath === 'object' && OJMath) ? OJMath : null;

const PLACEHOLDER_RE = /\u0000(\d+)\u0000/g;

// 行内代码片段：整体受保护，里面的 $ 与 * 都不参与解析
function splitCodeSpans(text) {
  const src = String(text == null ? '' : text);
  const segs = [];
  const n = src.length;
  let buf = '';
  let i = 0;
  const flush = () => { if (buf) { segs.push({ type: 'text', value: buf }); buf = ''; } };
  while (i < n) {
    const c = src[i];
    if (c === '`') {
      let j = i + 1;
      while (j < n && src[j] !== '`' && src[j] !== '\n') j++;
      if (j < n && src[j] === '`') {
        flush();
        segs.push({ type: 'code', value: src.slice(i + 1, j) });
        i = j + 1;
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

function appendPlainText(parent, str) {
  const parts = String(str).split('\n');
  parts.forEach((part, idx) => {
    if (idx > 0) parent.append(document.createElement('br'));
    if (part) parent.append(document.createTextNode(part));
  });
}

function expandPlaceholders(parent, str, protectedNodes) {
  PLACEHOLDER_RE.lastIndex = 0;
  let last = 0;
  let m;
  while ((m = PLACEHOLDER_RE.exec(str)) !== null) {
    if (m.index > last) appendPlainText(parent, str.slice(last, m.index));
    const node = protectedNodes[Number(m[1])];
    if (node) parent.append(node);
    last = m.index + m[0].length;
  }
  if (last < str.length) appendPlainText(parent, str.slice(last));
}

const isSpaceCh = (ch) => ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r';

// 强调的收尾定界符：前面不能是空白，内容不能为空
function findEmphasisClose(str, from, marker) {
  let j = from;
  while (j < str.length) {
    const idx = str.indexOf(marker, j);
    if (idx === -1) return -1;
    if (idx === from) { j = idx + marker.length; continue; }
    if (isSpaceCh(str[idx - 1])) { j = idx + marker.length; continue; }
    return idx;
  }
  return -1;
}

// 只认 **粗体** 与 *斜体*；下划线一律不当作强调，避免误伤 a_b_c 这类变量名
function appendEmphasis(parent, str, protectedNodes) {
  let buf = '';
  let i = 0;
  const flush = () => {
    if (!buf) return;
    expandPlaceholders(parent, buf, protectedNodes);
    buf = '';
  };
  while (i < str.length) {
    if (str.startsWith('**', i) && i + 2 < str.length && !isSpaceCh(str[i + 2])) {
      const end = findEmphasisClose(str, i + 2, '**');
      if (end !== -1) {
        flush();
        const strong = document.createElement('strong');
        appendEmphasis(strong, str.slice(i + 2, end), protectedNodes);
        parent.append(strong);
        i = end + 2;
        continue;
      }
    }
    if (str[i] === '*' && i + 1 < str.length && !isSpaceCh(str[i + 1])) {
      const end = findEmphasisClose(str, i + 1, '*');
      if (end !== -1) {
        flush();
        const em = document.createElement('em');
        appendEmphasis(em, str.slice(i + 1, end), protectedNodes);
        parent.append(em);
        i = end + 1;
        continue;
      }
    }
    buf += str[i];
    i++;
  }
  flush();
}

// 一段文本 -> DOM 片段：代码片段与公式先抽成受保护节点，再在骨架串上解析强调
function buildInlineNodes(text) {
  const src = String(text == null ? '' : text);
  const protectedNodes = [];
  let skeleton = '';

  const protect = (node) => {
    protectedNodes.push(node);
    skeleton += '\u0000' + (protectedNodes.length - 1) + '\u0000';
  };

  for (const seg of splitCodeSpans(src)) {
    if (seg.type === 'code') {
      const code = document.createElement('code');
      code.textContent = seg.value;
      protect(code);
      continue;
    }
    if (!MATH) { skeleton += seg.value; continue; }
    for (const mseg of MATH.splitMath(seg.value)) {
      if (mseg.type === 'text') { skeleton += mseg.value; continue; }
      protect(MATH.renderMath(mseg.value, mseg.type === 'block'));
    }
  }

  const frag = document.createDocumentFragment();
  appendEmphasis(frag, skeleton, protectedNodes);
  return frag;
}

function buildTable(rows) {
  const parsed = rows.map((row) =>
    row.replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim()));
  const isSeparator = (row) => row.every((cell) => /^:?-{2,}:?$/.test(cell) || cell === '');
  let head = null;
  let body = parsed;
  if (parsed.length > 1 && isSeparator(parsed[1])) {
    head = parsed[0];
    body = parsed.slice(2);
  }

  const table = document.createElement('table');
  table.className = 'table';
  const cell = (tag, text) => {
    const td = document.createElement(tag);
    td.append(buildInlineNodes(text));
    return td;
  };

  if (head) {
    const thead = document.createElement('thead');
    const tr = document.createElement('tr');
    for (const c of head) tr.append(cell('th', c));
    thead.append(tr);
    table.append(thead);
  }
  const tbody = document.createElement('tbody');
  for (const r of body) {
    const tr = document.createElement('tr');
    for (const c of r) tr.append(cell('td', c));
    tbody.append(tr);
  }
  table.append(tbody);
  return table;
}

// 块级公式：整行以 $$ 或 \[ 开头，闭合定界符可以在同一行或后面的行
function readBlockMath(lines, i) {
  const line = lines[i].trim();
  let open = null;
  let close = null;
  if (line.startsWith('$$')) { open = '$$'; close = '$$'; }
  else if (line.startsWith('\\[')) { open = '\\['; close = '\\]'; }
  else return null;

  const rest = line.slice(open.length);
  const idx = rest.indexOf(close);
  if (idx !== -1) return { tex: rest.slice(0, idx), next: i + 1 };

  const buf = [rest];
  let j = i + 1;
  while (j < lines.length) {
    const k = lines[j].indexOf(close);
    if (k !== -1) { buf.push(lines[j].slice(0, k)); j++; break; }
    buf.push(lines[j]);
    j++;
  }
  return { tex: buf.join('\n'), next: j };
}

function renderMarkdown(md) {
  const frag = document.createDocumentFragment();
  const lines = String(md == null ? '' : md).replace(/\r\n/g, '\n').split('\n');
  let para = [];
  let listEl = null;
  let listTag = '';

  const flushPara = () => {
    if (!para.length) return;
    const p = document.createElement('p');
    p.append(buildInlineNodes(para.join('\n')));
    frag.append(p);
    para = [];
  };
  const closeList = () => { listEl = null; listTag = ''; };
  const openList = (tag) => {
    if (listEl && listTag === tag) return;
    closeList();
    listEl = document.createElement(tag);
    listTag = tag;
    frag.append(listEl);
  };

  let i = 0;
  while (i < lines.length) {
    const raw = lines[i];
    const trimmed = raw.trim();

    // 围栏代码块：正文走 textContent，绝不触发公式 / 强调解析
    const fence = trimmed.match(/^(`{3,})(.*)$/);
    if (fence) {
      flushPara();
      closeList();
      const body = [];
      i++;
      while (i < lines.length && !/^`{3,}/.test(lines[i].trim())) { body.push(lines[i]); i++; }
      if (i < lines.length) i++;
      const pre = document.createElement('pre');
      const code = document.createElement('code');
      const lang = fence[2].trim();
      if (lang) code.setAttribute('data-lang', lang);
      code.textContent = body.join('\n');
      pre.append(code);
      frag.append(pre);
      continue;
    }

    const block = readBlockMath(lines, i);
    if (block) {
      flushPara();
      closeList();
      if (MATH) frag.append(MATH.renderMath(block.tex, true));
      else frag.append(document.createTextNode(lines.slice(i, block.next).join('\n')));
      i = block.next;
      continue;
    }

    if (!trimmed) { flushPara(); closeList(); i++; continue; }

    const head = raw.match(/^(#{1,6})\s+(.*)$/);
    if (head) {
      flushPara();
      closeList();
      const hEl = document.createElement('h' + head[1].length);
      hEl.append(buildInlineNodes(head[2]));
      frag.append(hEl);
      i++;
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      flushPara();
      closeList();
      frag.append(document.createElement('hr'));
      i++;
      continue;
    }

    if (trimmed.startsWith('|')) {
      const rows = [];
      let j = i;
      while (j < lines.length && lines[j].trim().startsWith('|')) { rows.push(lines[j].trim()); j++; }
      flushPara();
      closeList();
      frag.append(buildTable(rows));
      i = j;
      continue;
    }

    const quote = raw.match(/^\s*>\s?(.*)$/);
    if (quote) {
      flushPara();
      closeList();
      const buf = [quote[1]];
      let j = i + 1;
      while (j < lines.length) {
        const more = lines[j].match(/^\s*>\s?(.*)$/);
        if (!more) break;
        buf.push(more[1]);
        j++;
      }
      const bq = document.createElement('blockquote');
      bq.append(buildInlineNodes(buf.join('\n')));
      frag.append(bq);
      i = j;
      continue;
    }

    const ul = raw.match(/^\s*[-*+]\s+(.*)$/);
    if (ul) {
      flushPara();
      openList('ul');
      const li = document.createElement('li');
      li.append(buildInlineNodes(ul[1]));
      listEl.append(li);
      i++;
      continue;
    }

    const ol = raw.match(/^\s*(\d+)[.)]\s+(.*)$/);
    if (ol) {
      flushPara();
      openList('ol');
      const li = document.createElement('li');
      li.append(buildInlineNodes(ol[2]));
      listEl.append(li);
      i++;
      continue;
    }

    para.push(raw.trimEnd());
    i++;
  }

  flushPara();
  closeList();
  return frag;
}

function renderMarkdownInto(target, md) {
  if (!target) return;
  target.textContent = '';
  target.append(renderMarkdown(md));
}

function setPlaceholder(target, text, cls) {
  if (!target) return;
  target.textContent = '';
  target.append(h('p', cls ? { class: cls } : {}, text));
}

/* ==================== 状态 ==================== */

const state = {
  mode: 'practice',
  problems: [],
  manualReasons: [],
  practicePid: null,
  practiceFilter: '',
  practiceCases: [],
  practiceSamples: [],
  practiceStatementRaw: '',
  practiceHistory: [],
  practiceBusy: false,
  contest: null,
  activePid: null,
  clockOffset: 0,
  submitting: false,
  finishing: false,
  timerId: null,
  reviewMarkdown: '',
  running: false,
  duipaiBusy: false,
  duipaiResult: null,
  duipaiLoaded: false,
  autoPair: true,
};

let practiceEditor = null;
let contestEditor = null;
const dpEditors = {};

function problemById(pid) {
  return state.problems.find((p) => p.id === pid) || null;
}

function currentEditor() {
  return state.mode === 'practice' ? practiceEditor : contestEditor;
}

/* ==================== 主题 ==================== */

function applyTheme(name) {
  document.documentElement.dataset.theme = name;
  $('#btn-theme').textContent = name === 'dark' ? '浅色' : '深色';
  try { localStorage.setItem('oj_theme', name); } catch (e) { /* 忽略 */ }
}

function initTheme() {
  let saved = 'dark';
  try { saved = localStorage.getItem('oj_theme') || 'dark'; } catch (e) { /* 忽略 */ }
  applyTheme(saved === 'light' ? 'light' : 'dark');
}

/* ==================== 全角标点检测 ==================== */

const FULLWIDTH_RE = /[\u3000\uFF01-\uFF5E\u2018\u2019\u201C\u201D\u2026\u2014\u3001-\u3011\u00B7]/g;

// 去掉注释与字符串/字符字面量（保留换行，保证行号不变）
function stripForScan(code) {
  let out = '';
  let i = 0;
  const n = code.length;
  while (i < n) {
    const c = code[i];
    const d = code[i + 1];
    if (c === '/' && d === '/') {
      const nl = code.indexOf('\n', i + 2);
      if (nl === -1) break;
      i = nl;
    } else if (c === '/' && d === '*') {
      const end = code.indexOf('*/', i + 2);
      const stop = end === -1 ? n : end + 2;
      for (let k = i; k < stop; k++) if (code[k] === '\n') out += '\n';
      i = stop;
    } else if (c === '"' || c === "'") {
      const quote = c;
      i++;
      while (i < n) {
        if (code[i] === '\\') { i += 2; continue; }
        if (code[i] === quote) { i++; break; }
        if (code[i] === '\n') { out += '\n'; i++; break; }
        i++;
      }
    } else {
      out += c;
      i++;
    }
  }
  return out;
}

function analyzeFullwidth(code) {
  const stripped = stripForScan(String(code || ''));
  const hits = [];
  FULLWIDTH_RE.lastIndex = 0;
  let m;
  while ((m = FULLWIDTH_RE.exec(stripped)) !== null) {
    const line = stripped.slice(0, m.index).split('\n').length;
    hits.push({ ch: m[0], line });
    if (hits.length > 500) break;
  }
  return hits;
}

const FULLWIDTH_SPECIAL = {
  '。': '.', '、': ',', '“': '"', '”': '"', '‘': "'", '’': "'",
  '《': '<', '》': '>', '【': '[', '】': ']', '…': '...', '—': '-',
  '·': '.', '　': ' ', '〃': '"',
};

function fixFullwidth(code) {
  return String(code).replace(FULLWIDTH_RE, (ch) => {
    const c = ch.codePointAt(0);
    if (c >= 0xFF01 && c <= 0xFF5E) return String.fromCharCode(c - 0xFEE0);
    return FULLWIDTH_SPECIAL[ch] ?? ch;
  });
}

function bindPunctChecker(editor, hintEl, btnEl) {
  let timer = null;
  const update = () => {
    const hits = analyzeFullwidth(editor.value);
    if (!hits.length) {
      hintEl.hidden = true;
      btnEl.hidden = true;
      hintEl.textContent = '';
      return;
    }
    const lines = [...new Set(hits.map((x) => x.line))].slice(0, 6);
    hintEl.textContent = `全角标点 ${hits.length} 处（行 ${lines.join('、')}）`;
    hintEl.hidden = false;
    btnEl.hidden = false;
  };
  editor.onPunctCheck = () => {
    clearTimeout(timer);
    timer = setTimeout(update, 250);
  };
  btnEl.addEventListener('click', () => {
    editor.setValue(fixFullwidth(editor.value));
    update();
  });
  update();
}

/* ==================== C++ 语法高亮（零依赖词法扫描） ==================== */

const CPP_KEYWORDS = new Set([
  'alignas', 'alignof', 'asm', 'auto', 'bool', 'break', 'case', 'catch', 'char', 'char8_t',
  'char16_t', 'char32_t', 'class', 'concept', 'const', 'consteval', 'constexpr', 'constinit',
  'const_cast', 'continue', 'co_await', 'co_return', 'co_yield', 'decltype', 'default', 'delete',
  'do', 'double', 'dynamic_cast', 'else', 'enum', 'explicit', 'export', 'extern', 'false', 'float',
  'for', 'friend', 'goto', 'if', 'inline', 'int', 'long', 'mutable', 'namespace', 'new', 'noexcept',
  'nullptr', 'operator', 'private', 'protected', 'public', 'register', 'reinterpret_cast',
  'requires', 'return', 'short', 'signed', 'sizeof', 'static', 'static_assert', 'static_cast',
  'struct', 'switch', 'template', 'this', 'thread_local', 'throw', 'true', 'try', 'typedef',
  'typeid', 'typename', 'union', 'unsigned', 'using', 'virtual', 'void', 'volatile', 'wchar_t',
  'while',
]);

const CPP_TYPES = new Set([
  'vector', 'string', 'string_view', 'map', 'set', 'multiset', 'multimap', 'unordered_map',
  'unordered_set', 'pair', 'tuple', 'queue', 'deque', 'stack', 'priority_queue', 'list', 'array',
  'bitset', 'size_t', 'ptrdiff_t', 'int8_t', 'int16_t', 'int32_t', 'int64_t', 'uint8_t', 'uint16_t',
  'uint32_t', 'uint64_t', 'ostream', 'istream', 'fstream', 'stringstream', 'ostringstream',
  'istringstream', 'ios', 'ios_base', 'iterator', 'FILE',
]);

const CPP_FUNCS = new Set([
  'sort', 'stable_sort', 'reverse', 'unique', 'lower_bound', 'upper_bound', 'binary_search',
  'find', 'find_if', 'count', 'count_if', 'max', 'min', 'max_element', 'min_element', 'swap',
  'fill', 'memset', 'memcpy', 'strcmp', 'strlen', 'strcpy', 'strcat', 'sprintf', 'snprintf',
  'printf', 'scanf', 'push_back', 'pop_back', 'emplace_back', 'emplace', 'insert', 'erase',
  'clear', 'begin', 'end', 'rbegin', 'rend', 'size', 'empty', 'front', 'back', 'top', 'push',
  'pop', 'make_pair', 'make_tuple', 'get', 'to_string', 'stoi', 'stoll', 'c_str', 'substr', 'at',
  'first', 'second', 'abs', 'sqrt', 'pow', 'gcd', 'lcm', 'accumulate', 'iota', 'puts', 'putchar',
  'getchar', 'cin', 'cout', 'endl',
]);

const CPP_HEADERS = new Set([
  'iostream', 'cstdio', 'cstdlib', 'cstring', 'cmath', 'algorithm', 'vector', 'string', 'map',
  'set', 'queue', 'stack', 'deque', 'utility', 'functional', 'numeric', 'iomanip', 'fstream',
  'sstream', 'climits', 'cstdint', 'cassert', 'ctime', 'bits/stdc++.h',
]);

const HL_LIMIT = 200000;
const IDENT_START = /[A-Za-z_]/;
const IDENT_PART = /[A-Za-z0-9_]/;
const isDigit = (ch) => ch >= '0' && ch <= '9';

// 返回 { segs, mask, words }：segs 拼接后必须与原文完全一致，mask 标记字符串/注释区（不参与括号配对）
function tokenizeCpp(code) {
  const n = code.length;
  if (n > HL_LIMIT) {
    return { segs: [{ t: code, c: '' }], mask: new Uint8Array(0), words: new Set() };
  }
  const segs = [];
  const mask = new Uint8Array(n);
  const words = new Set();
  let plain = '';
  let bol = true;
  let i = 0;

  const addPlain = (t) => {
    plain += t;
    if (/\S/.test(t)) bol = false;
    if (t.endsWith('\n')) bol = true;
  };
  const emit = (t, c) => {
    if (plain) { segs.push({ t: plain, c: '' }); plain = ''; }
    if (t) segs.push({ t, c });
    if (/\S/.test(t)) bol = false;
    if (t.endsWith('\n')) bol = true;
  };
  const mark = (from, to) => { for (let k = from; k < to; k++) mask[k] = 1; };

  while (i < n) {
    const c = code[i];
    const d = code[i + 1];

    if (c === '\n') { addPlain('\n'); i++; continue; }

    if (c === '/' && d === '/') {
      let j = code.indexOf('\n', i);
      if (j === -1) j = n;
      emit(code.slice(i, j), 'tok-com');
      mark(i, j);
      i = j;
      continue;
    }

    if (c === '/' && d === '*') {
      let j = code.indexOf('*/', i + 2);
      j = j === -1 ? n : j + 2;
      emit(code.slice(i, j), 'tok-com');
      mark(i, j);
      i = j;
      continue;
    }

    if (c === '"' || c === "'") {
      let j = i + 1;
      while (j < n) {
        if (code[j] === '\\') { j += 2; continue; }
        if (code[j] === c) { j++; break; }
        if (code[j] === '\n') break;
        j++;
      }
      if (j > n) j = n;
      emit(code.slice(i, j), c === '"' ? 'tok-str' : 'tok-chr');
      mark(i, j);
      i = j;
      continue;
    }

    if (c === '#' && bol) {
      let j = i + 1;
      while (j < n) {
        if (code[j] === '\\') {
          if (code[j + 1] === '\n') { j += 2; continue; }
          if (code[j + 1] === '\r' && code[j + 2] === '\n') { j += 3; continue; }
        }
        if (code[j] === '\n') break;
        j++;
      }
      emit(code.slice(i, j), 'tok-pp');
      i = j;
      continue;
    }

    if (isDigit(c) || (c === '.' && isDigit(d))) {
      let j = i;
      if (c === '0' && (d === 'x' || d === 'X')) {
        j = i + 2;
        while (j < n && /[0-9a-fA-F]/.test(code[j])) j++;
      } else {
        while (j < n && isDigit(code[j])) j++;
        if (code[j] === '.' && isDigit(code[j + 1])) {
          j++;
          while (j < n && isDigit(code[j])) j++;
        }
        if ((code[j] === 'e' || code[j] === 'E') && /[0-9+-]/.test(code[j + 1] || '')) {
          j += 2;
          while (j < n && isDigit(code[j])) j++;
        }
      }
      while (j < n && /[uUlLfF]/.test(code[j])) j++;
      emit(code.slice(i, j), 'tok-num');
      i = j;
      continue;
    }

    if (IDENT_START.test(c)) {
      let j = i + 1;
      while (j < n && IDENT_PART.test(code[j])) j++;
      const word = code.slice(i, j);
      if (word.length >= 2) words.add(word);
      let cls = '';
      if (CPP_KEYWORDS.has(word)) cls = 'tok-kw';
      else if (CPP_TYPES.has(word)) cls = 'tok-type';
      else if (CPP_FUNCS.has(word)) cls = 'tok-fn';
      emit(word, cls);
      i = j;
      continue;
    }

    let j = i + 1;
    while (j < n) {
      const e = code[j];
      if (e === '\n' || e === '"' || e === "'" || e === '/' || e === '#') break;
      if (IDENT_PART.test(e)) break;
      if (e === '.' && isDigit(code[j + 1])) break;
      j++;
    }
    addPlain(code.slice(i, j));
    i = j;
  }

  if (plain) segs.push({ t: plain, c: '' });
  return { segs, mask, words };
}

// 只用 textContent / DOM 节点构造，绝不拼 innerHTML
function paintHighlight(target, segs, pair) {
  const frag = document.createDocumentFragment();
  const marks = pair ? [pair[0], pair[1]].sort((a, b) => a - b) : null;
  let offset = 0;

  const put = (text, cls) => {
    if (!text) return;
    if (!cls) { frag.append(document.createTextNode(text)); return; }
    const span = document.createElement('span');
    span.className = cls;
    span.textContent = text;
    frag.append(span);
  };

  for (const seg of segs) {
    const start = offset;
    const end = offset + seg.t.length;
    offset = end;
    if (!marks || marks[1] < start || marks[0] >= end) { put(seg.t, seg.c); continue; }
    let cur = start;
    for (const p of marks) {
      if (p < start || p >= end) continue;
      if (p > cur) put(seg.t.slice(cur - start, p - start), seg.c);
      put(seg.t.slice(p - start, p - start + 1), (seg.c ? seg.c + ' ' : '') + 'tok-bm');
      cur = p + 1;
    }
    if (cur < end) put(seg.t.slice(cur - start), seg.c);
  }

  target.textContent = '';
  target.append(frag);
}

const BRACKET_OPEN = '([{';
const BRACKET_CLOSE = ')]}';

// 光标紧邻括号时返回 [开括号下标, 闭括号下标]，否则 null
function findBracketPair(code, mask, pos) {
  const scan = (idx) => {
    if (idx < 0 || idx >= code.length || mask[idx]) return null;
    const ch = code[idx];
    const oi = BRACKET_OPEN.indexOf(ch);
    const ci = BRACKET_CLOSE.indexOf(ch);
    if (oi >= 0) {
      let depth = 0;
      for (let k = idx; k < code.length; k++) {
        if (mask[k]) continue;
        if (code[k] === BRACKET_OPEN[oi]) depth++;
        else if (code[k] === BRACKET_CLOSE[oi]) { depth--; if (!depth) return [idx, k]; }
      }
      return null;
    }
    if (ci >= 0) {
      let depth = 0;
      for (let k = idx; k >= 0; k--) {
        if (mask[k]) continue;
        if (code[k] === BRACKET_CLOSE[ci]) depth++;
        else if (code[k] === BRACKET_OPEN[ci]) { depth--; if (!depth) return [k, idx]; }
      }
      return null;
    }
    return null;
  };
  return scan(pos - 1) || scan(pos);
}

/* ==================== 粘贴 / 复制 / 缩进规范化（纯函数，零 DOM 依赖） ==================== */

const INDENT_UNIT = '    ';
const ZERO_WIDTH_RE = /[\u200B\u200C\u200D\uFEFF]/g;
const UNICODE_SPACE_RE = /[\u00A0\u2002-\u200A]/g;
const LEADING_IDEOGRAPHIC_RE = /^[ \u3000]+/gm;

// 清洗脏空白：统一 \n、清零宽字符、NBSP / 各种 Unicode 空格转半角空格、Tab 展开成 4 个空格。
// \u3000（全角空格）只在行首缩进区转半角，避免破坏字符串字面量里的中文空格。
function sanitizeWhitespace(text) {
  let s = String(text == null ? '' : text);
  s = s.replace(/\r\n?/g, '\n');
  s = s.replace(ZERO_WIDTH_RE, '');
  s = s.replace(UNICODE_SPACE_RE, ' ');
  s = s.replace(/\t/g, INDENT_UNIT);
  s = s.replace(LEADING_IDEOGRAPHIC_RE, (m) => m.replace(/\u3000/g, ' '));
  return s;
}

// 复制到剪贴板前再清一遍：去行尾空格 + 结尾空行，AC 后直接粘到学校 OJ 不会错位
function cleanCodeForCopy(code) {
  return sanitizeWhitespace(code).replace(/[ ]+$/gm, '').replace(/\n+$/, '');
}

// 多行粘贴对齐：光标前全是空白时，剥掉粘贴块的公共最小缩进，
// 第 2 行起补齐当前行的 baseIndent，避免「第一行多缩进一次、后面行顶格 / 斜梯错位」。
function buildPasteText(raw, value, start) {
  const clean = sanitizeWhitespace(raw);
  if (!clean.includes('\n')) return clean;

  const lineStart = value.lastIndexOf('\n', start - 1) + 1;
  const before = value.slice(lineStart, start);
  if (!/^[ \t]*$/.test(before)) return clean;
  const baseIndent = before.replace(/\t/g, INDENT_UNIT);

  const lines = clean.split('\n');
  const meaningful = lines.filter((l) => l.trim() !== '');
  if (!meaningful.length) return clean;
  const commonIndent = Math.min(...meaningful.map((l) => (l.match(/^ */) || [''])[0].length));

  const stripped = lines.map((l) => (l.trim() === '' ? '' : l.slice(commonIndent)));
  return stripped[0]
    + stripped.slice(1).map((l) => (l === '' ? '\n' : '\n' + baseIndent + l)).join('');
}

const CPP_ACCESS_LABEL_RE = /^(?:public|private|protected)\s*:/;
const CPP_CASE_LABEL_RE = /^(?:case\b[^;]*|default)\s*:/;

// 把一行里的注释 / 字符串 / 字符字面量掩成空格，只留真正参与括号配对的代码
function maskCppLine(line, st) {
  let out = '';
  let i = 0;
  const n = line.length;
  while (i < n) {
    const c = line[i];
    const d = line[i + 1];
    if (st.block) {
      if (c === '*' && d === '/') { st.block = false; out += '  '; i += 2; continue; }
      out += ' '; i++; continue;
    }
    if (st.str) {
      if (c === '\\') { out += '  '; i += 2; continue; }
      if (c === st.str) { st.str = null; out += ' '; i++; continue; }
      out += ' '; i++; continue;
    }
    if (c === '/' && d === '/') { out += ' '.repeat(n - i); i = n; continue; }
    if (c === '/' && d === '*') { st.block = true; out += '  '; i += 2; continue; }
    if (c === '"' || c === "'") { st.str = c; out += ' '; i++; continue; }
    out += c; i++;
  }
  return out;
}

// 按 { } 深度把整段 C++ 代码重排成规范 4 空格缩进
function formatCppIndent(code) {
  const src = sanitizeWhitespace(code).replace(/[ ]+$/gm, '');
  const lines = src.split('\n');
  const out = [];
  const st = { block: false, str: null };
  let depth = 0;
  let ppContinue = false;

  for (const raw of lines) {
    const body = raw.replace(/^ +/, '');
    if (body === '') { out.push(''); ppContinue = false; continue; }

    const eff = maskCppLine(body, st);
    st.str = null;
    const effTrim = eff.trim();

    // 预处理指令（含 \ 续行）永远顶格，且不参与括号计数
    if (ppContinue || effTrim.startsWith('#')) {
      ppContinue = body.endsWith('\\');
      out.push(body);
      continue;
    }
    ppContinue = false;

    let k = 0;
    while (k < eff.length && eff[k] === ' ') k++;
    let leadClose = 0;
    while (k < eff.length && eff[k] === '}') {
      leadClose++;
      k++;
      while (k < eff.length && eff[k] === ' ') k++;
    }

    let indent = Math.max(0, depth - leadClose);
    if (leadClose === 0
      && (CPP_ACCESS_LABEL_RE.test(effTrim) || CPP_CASE_LABEL_RE.test(effTrim))) {
      indent = Math.max(0, indent - 1);
    }

    let opens = 0;
    let closes = 0;
    for (const ch of eff) {
      if (ch === '{') opens++;
      else if (ch === '}') closes++;
    }

    out.push(INDENT_UNIT.repeat(indent) + body);
    depth = Math.max(0, depth + opens - closes);
  }
  return out.join('\n');
}

/* ==================== 粘贴 / 复制 / 缩进规范化 结束 ==================== */

/* ==================== 智能补全数据 ==================== */

const SNIPPETS = [
  { label: 'main', desc: '主函数', body: 'int main() {\n    ^\n    return 0;\n}' },
  { label: 'fori', desc: 'for 循环（i）', body: 'for (int i = 0; i < n; i++) {\n    ^\n}' },
  { label: 'forj', desc: 'for 循环（j）', body: 'for (int j = 0; j < m; j++) {\n    ^\n}' },
  { label: 'inc', desc: '万能头 + using', body: '#include <bits/stdc++.h>\nusing namespace std;\n^' },
];

const AC_ITEMS = (() => {
  const items = [];
  for (const w of CPP_KEYWORDS) items.push({ label: w, kind: 'K', desc: '关键字', insert: w, cursor: null });
  for (const w of CPP_TYPES) items.push({ label: w, kind: 'T', desc: '类型 / STL', insert: w, cursor: null });
  for (const w of CPP_FUNCS) items.push({ label: w, kind: 'F', desc: '函数', insert: w, cursor: null });
  for (const w of CPP_HEADERS) items.push({ label: w, kind: 'H', desc: '头文件', insert: w, cursor: null });
  for (const s of SNIPPETS) {
    const at = s.body.indexOf('^');
    items.push({
      label: s.label,
      kind: 'S',
      desc: s.desc,
      insert: s.body.replace('^', ''),
      cursor: at === -1 ? null : at,
    });
  }
  return items;
})();

const TEMPLATES = {
  cpp: [
    '#include <iostream>',
    '#include <vector>',
    '#include <algorithm>',
    'using namespace std;',
    '',
    'int main() {',
    '    ios::sync_with_stdio(false);',
    '    cin.tie(nullptr);',
    '',
    '    return 0;',
    '}',
    '',
  ].join('\n'),
  py: [
    'import random',
    'import sys',
    '',
    '',
    'def main():',
    '    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1',
    '    random.seed(seed)',
    '    # 造一组输入并打印到标准输出',
    '    print(1)',
    '',
    '',
    'if __name__ == "__main__":',
    '    main()',
    '',
  ].join('\n'),
};

/* ==================== 自动配对（Auto-Close / Wrap / Overtype / Pair-Delete / Smart-Enter） ==================== */

const PAIR_OPEN = { '(': ')', '[': ']', '{': '}', '"': '"', "'": "'" };
const PAIR_CLOSE = new Set([')', ']', '}', '"', "'"]);

function autoPairEnabled() {
  return state.autoPair !== false;
}

function setAutoPair(on) {
  state.autoPair = !!on;
  try { localStorage.setItem('oj_autopair', on ? '1' : '0'); } catch (e) { /* 忽略 */ }
  for (const el of $$('.autopair-toggle')) {
    el.classList.toggle('on', !!on);
    el.textContent = on ? '自动配对：开' : '自动配对：关';
    el.setAttribute('aria-pressed', on ? 'true' : 'false');
  }
}

function handleAutoPair(e, ed) {
  if (e.ctrlKey || e.metaKey || e.altKey) return false;
  const ta = ed.ta;
  const key = e.key;
  const v = ta.value;
  const s = ta.selectionStart;
  const en = ta.selectionEnd;

  // 1) 选中一段文本后按开括号 / 引号：自动包裹选区
  if (s !== en && PAIR_OPEN[key]) {
    e.preventDefault();
    ed.replaceRange(s, en, key + v.slice(s, en) + PAIR_OPEN[key]);
    ta.setSelectionRange(s + 1, en + 1);
    ed.afterEdit();
    return true;
  }

  // 2) 开括号 / 引号自动补全
  if (PAIR_OPEN[key] && s === en) {
    const prev = v[s - 1] || '';
    const next = v[s] || '';
    const isQuote = key === '"' || key === "'";
    if (isQuote && IDENT_PART.test(prev)) return false;   // don't / it's 之类不误补
    if (isQuote && next === key) {
      e.preventDefault();
      ta.setSelectionRange(s + 1, s + 1);
      ed.afterEdit();
      return true;
    }
    e.preventDefault();
    ed.replaceRange(s, en, key + PAIR_OPEN[key]);
    ta.setSelectionRange(s + 1, s + 1);
    ed.afterEdit();
    return true;
  }

  // 3) 闭合符号 Overtype：光标紧贴同款闭合符时直接跳过
  if (PAIR_CLOSE.has(key) && s === en && v[s] === key) {
    e.preventDefault();
    ta.setSelectionRange(s + 1, s + 1);
    ed.afterEdit();
    return true;
  }

  // 4) 成对删除：空对中间按 Backspace
  if (key === 'Backspace' && s === en && s > 0) {
    const prev = v[s - 1];
    if (PAIR_OPEN[prev] && v[s] === PAIR_OPEN[prev]) {
      e.preventDefault();
      ed.replaceRange(s - 1, s + 1, '');
      ta.setSelectionRange(s - 1, s - 1);
      ed.afterEdit();
      return true;
    }
  }

  // 5) Smart Enter：{|} 展开成三行块
  if (key === 'Enter' && s === en && s > 0 && !e.shiftKey) {
    const prev = v[s - 1];
    if (PAIR_OPEN[prev] && v[s] === PAIR_OPEN[prev] && prev !== '"' && prev !== "'") {
      e.preventDefault();
      const ls = v.lastIndexOf('\n', s - 2) + 1;
      const indent = (v.slice(ls, s - 1).match(/^[ \t]*/) || [''])[0];
      ed.replaceRange(s, en, '\n' + indent + '    ' + '\n' + indent);
      const caret = s + 1 + indent.length + 4;
      ta.setSelectionRange(caret, caret);
      ed.afterEdit();
      return true;
    }
  }

  return false;
}

/* ==================== 智能补全浮层 ==================== */

let acMeasureEl = null;
let activeAc = null;

function measureWidth(text) {
  if (!acMeasureEl) {
    acMeasureEl = document.createElement('div');
    acMeasureEl.className = 'ac-measure';
    document.body.append(acMeasureEl);
  }
  acMeasureEl.textContent = text;
  return acMeasureEl.getBoundingClientRect().width;
}

class AutoComplete {
  constructor(editor) {
    this.ed = editor;
    this.el = $('#ac-popup');
    this.items = [];
    this.sel = 0;
    this.open = false;
    this.dismissed = false;
    this.prefix = '';
    this.start = -1;
    this.el.addEventListener('mousedown', (ev) => {
      if (activeAc !== this) return;
      const row = ev.target.closest('.ac-item');
      if (!row) return;
      ev.preventDefault();
      this.sel = Number(row.dataset.i);
      this.accept();
    });
  }

  isOpen() { return this.open; }

  close() {
    this.open = false;
    this.el.hidden = true;
    this.items = [];
  }

  dismiss() {
    this.dismissed = true;
    this.close();
  }

  move(delta) {
    if (!this.open) return;
    const n = this.items.length;
    if (!n) return;
    this.sel = (this.sel + delta + n) % n;
    this.paint();
  }

  update() {
    const ta = this.ed.ta;
    if (this.dismissed || document.activeElement !== ta) { this.close(); return; }
    if (ta.selectionStart !== ta.selectionEnd) { this.close(); return; }
    const v = ta.value;
    const s = ta.selectionStart;
    const lineStart = v.lastIndexOf('\n', s - 1) + 1;
    const m = /([A-Za-z_][A-Za-z0-9_]*)$/.exec(v.slice(lineStart, s));
    if (!m || m[1].length < 2) { this.close(); return; }
    const prefix = m[1];
    const start = s - prefix.length;
    if (this.open && start === this.start && prefix === this.prefix) return;

    const cands = this.ed.completionsFor(prefix);
    if (!cands.length) { this.close(); return; }
    this.prefix = prefix;
    this.start = start;
    this.items = cands;
    this.sel = 0;
    this.paint();
  }

  paint() {
    if (activeAc && activeAc !== this) activeAc.close();
    activeAc = this;
    this.el.textContent = '';
    this.items.forEach((it, i) => {
      this.el.append(h('div', {
        class: 'ac-item' + (i === this.sel ? ' sel' : ''),
        'data-i': String(i),
      },
      h('span', { class: 'ac-kind k-' + it.kind }, it.kind),
      h('span', { class: 'ac-label' }, it.label),
      h('span', { class: 'ac-desc' }, it.desc)));
    });
    this.el.hidden = false;
    this.open = true;
    const selEl = this.el.querySelector('.ac-item.sel');
    if (selEl && selEl.scrollIntoView) selEl.scrollIntoView({ block: 'nearest' });
    this.position();
  }

  position() {
    const ta = this.ed.ta;
    const v = ta.value;
    const s = ta.selectionStart;
    const lineStart = v.lastIndexOf('\n', s - 1) + 1;
    const lineIndex = v.slice(0, lineStart).split('\n').length - 1;
    const width = measureWidth(v.slice(lineStart, Math.max(lineStart, this.start)));
    const rect = ta.getBoundingClientRect();
    const left = Math.max(8, rect.left + ED_PAD_LEFT + width - ta.scrollLeft);
    let top = rect.top + ED_PAD_TOP + (lineIndex + 1) * LINE_H - ta.scrollTop;
    const box = this.el.getBoundingClientRect();
    if (top + box.height > window.innerHeight - 8) {
      top = Math.max(8, rect.top + ED_PAD_TOP + lineIndex * LINE_H - ta.scrollTop - box.height);
    }
    this.el.style.left = Math.round(left) + 'px';
    this.el.style.top = Math.round(top) + 'px';
  }

  accept() {
    const it = this.items[this.sel];
    if (!it) { this.close(); return; }
    const ta = this.ed.ta;
    const end = ta.selectionStart;
    const start = Math.min(this.start, end);
    this.ed.replaceRange(start, end, it.insert);
    const caret = it.cursor == null ? start + it.insert.length : start + it.cursor;
    ta.setSelectionRange(caret, caret);
    this.dismiss();
    this.ed.afterEdit();
  }
}

/* ==================== VS 风格代码编辑器 ==================== */

// 兜底值：实际行高 / 内边距以 textarea 的 computed style 为准，
// 这样改字号、缩放页面、高分屏都不会让高亮层和光标错位
const LINE_H = 21;
const ED_PAD_TOP = 8;
const ED_PAD_LEFT = 12;

class CodeEditor {
  constructor(opts) {
    this.ta = $(opts.textarea);
    this.gutter = $(opts.gutter);
    this.current = $(opts.current);
    this.hl = $(opts.highlight);
    this.tpl = opts.template || 'cpp';
    this.markers = {};
    this.onChange = opts.onChange || null;
    this.onRun = opts.onRun || null;
    this.onSubmit = opts.onSubmit || null;
    this.onSave = opts.onSave || null;
    this.onFormat = opts.onFormat || null;
    this.onPunctCheck = null;
    this.lineH = LINE_H;
    this.padTop = ED_PAD_TOP;
    this._lineCount = -1;
    this._tokCode = null;
    this._segs = [];
    this._mask = new Uint8Array(0);
    this._words = new Set();
    this._hlKey = null;
    this._programmatic = false;
    this.ac = new AutoComplete(this);
    this.measure();
    this.bind();
    this.refresh();
  }

  // 读取真实的行高与上内边距，供当前行高亮 / 行号 / 跳转复用
  measure() {
    if (!this.ta || typeof getComputedStyle !== 'function') return;
    const cs = getComputedStyle(this.ta);
    const lh = parseFloat(cs.lineHeight);
    const pt = parseFloat(cs.paddingTop);
    if (Number.isFinite(lh) && lh > 0) this.lineH = lh;
    if (Number.isFinite(pt) && pt >= 0) this.padTop = pt;
  }

  get value() { return this.ta.value; }

  setValue(text, silent) {
    this.ta.value = text == null ? '' : String(text);
    this.ta.scrollTop = 0;
    this.ta.scrollLeft = 0;
    this.refresh();
    if (!silent && this.onChange) this.onChange();
  }

  setMarkers(map) {
    this.markers = map || {};
    this.refresh();
  }

  bind() {
    const ta = this.ta;
    ta.addEventListener('scroll', () => this.syncScroll());
    ta.addEventListener('input', () => {
      if (this._programmatic) return;
      this.refresh();
      if (this.onChange) this.onChange();
      this.ac.dismissed = false;
      this.ac.update();
    });
    ta.addEventListener('keydown', (e) => this.onKeydown(e));
    ta.addEventListener('paste', (e) => this.onPaste(e));
    for (const ev of ['click', 'keyup', 'focus', 'select']) {
      ta.addEventListener(ev, () => {
        this.renderHighlight();
        this.updateCurrentLine();
      });
    }
    ta.addEventListener('keyup', () => this.ac.update());
    // 输入法组合期间：临时让 textarea 自己显示文字，隐藏高亮层，避免组合串不可见
    ta.addEventListener('compositionstart', () => this.setComposing(true));
    ta.addEventListener('compositionend', () => {
      this.setComposing(false);
      this.refresh();
      if (this.onChange) this.onChange();
    });
    ta.addEventListener('blur', () => {
      this.current.style.display = 'none';
      this.clearGutterCur();
      this.ac.close();
    });
  }

  setComposing(on) {
    this.ta.classList.toggle('composing', on);
    if (this.hl) this.hl.style.visibility = on ? 'hidden' : '';
  }

  refresh() {
    const lines = this.ta.value.split('\n').length;
    if (lines !== this._lineCount) {
      this._lineCount = lines;
      const frag = document.createDocumentFragment();
      for (let i = 1; i <= lines; i++) {
        const div = document.createElement('div');
        div.className = 'gutter-line';
        div.dataset.line = String(i);
        div.textContent = String(i);
        frag.append(div);
      }
      this.gutter.textContent = '';
      this.gutter.append(frag);
    }
    for (const el of this.gutter.children) {
      const n = Number(el.dataset.line);
      el.classList.toggle('marker-warn', this.markers[n] === 'warn');
      el.classList.toggle('marker-ce', this.markers[n] === 'ce');
    }
    this.renderHighlight();
    this.syncScroll();
  }

  renderHighlight() {
    if (!this.hl) return;
    const code = this.ta.value;
    if (code !== this._tokCode) {
      const tok = tokenizeCpp(code);
      this._tokCode = code;
      this._segs = tok.segs;
      this._mask = tok.mask;
      this._words = tok.words;
      this._hlKey = null;
    }
    const collapsed = this.ta.selectionStart === this.ta.selectionEnd;
    const pair = collapsed ? findBracketPair(code, this._mask, this.ta.selectionStart) : null;
    const key = pair ? pair[0] + ':' + pair[1] : '';
    if (key === this._hlKey) return;
    this._hlKey = key;
    paintHighlight(this.hl, this._segs, pair);
  }

  completionsFor(prefix) {
    const out = [];
    const seen = new Set();
    for (const it of AC_ITEMS) {
      if (it.label.length > prefix.length && it.label.startsWith(prefix)) {
        out.push(it);
        seen.add(it.label);
      }
    }
    for (const w of this._words) {
      if (w.length > prefix.length && w.startsWith(prefix) && !seen.has(w)) {
        out.push({ label: w, kind: 'V', desc: '当前文件', insert: w, cursor: null });
        seen.add(w);
      }
    }
    out.sort((a, b) => a.label.length - b.label.length || a.label.localeCompare(b.label));
    return out.slice(0, 12);
  }

  // 滚动偏移对齐到设备像素：textarea 自己会按设备像素取整，
  // 高亮层用 transform 平移时若停在半个像素上就会出现重影 / 光标错位
  syncScroll() {
    const ta = this.ta;
    const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;
    const sx = Math.round(ta.scrollLeft * dpr) / dpr;
    const sy = Math.round(ta.scrollTop * dpr) / dpr;
    this.gutter.style.transform = `translateY(${-sy}px)`;
    if (this.hl) this.hl.style.transform = `translate(${-sx}px, ${-sy}px)`;
    this.updateCurrentLine();
    if (this.ac && this.ac.isOpen()) this.ac.position();
  }

  updateCurrentLine() {
    const ta = this.ta;
    if (document.activeElement !== ta) {
      this.current.style.display = 'none';
      this.clearGutterCur();
      return;
    }
    const lineIndex = ta.value.slice(0, ta.selectionStart).split('\n').length - 1;
    this.current.style.display = 'block';
    this.current.style.top = (this.padTop + lineIndex * this.lineH - ta.scrollTop) + 'px';
    this.setGutterCur(lineIndex + 1);
  }

  clearGutterCur() {
    const cur = this.gutter.querySelector('.gutter-line.cur');
    if (cur) cur.classList.remove('cur');
  }

  setGutterCur(n) {
    this.clearGutterCur();
    const el = this.gutter.querySelector(`.gutter-line[data-line="${n}"]`);
    if (el) el.classList.add('cur');
  }

  onKeydown(e) {
    if (e.isComposing || e.keyCode === 229) return;
    const ac = this.ac;

    if (ac.isOpen()) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        ac.move(e.key === 'ArrowDown' ? 1 : -1);
        return;
      }
      if (e.key === 'Tab'
        || (e.key === 'Enter' && !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey)) {
        e.preventDefault();
        ac.accept();
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        ac.dismiss();
        return;
      }
    }

    const mod = e.ctrlKey || e.metaKey;

    if (mod && (e.key === '/' || e.code === 'Slash')) {
      e.preventDefault();
      this.toggleComment();
      return;
    }

    if (e.altKey && e.shiftKey && !mod
      && (e.code === 'KeyF' || e.key === 'F' || e.key === 'f')) {
      e.preventDefault();
      this.formatIndent();
      if (this.onFormat) this.onFormat();
      return;
    }

    if (e.altKey && !mod && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
      if (e.shiftKey) {
        if (e.key === 'ArrowDown') {
          e.preventDefault();
          this.duplicateLineDown();
          return;
        }
      } else {
        e.preventDefault();
        this.moveLines(e.key === 'ArrowUp' ? -1 : 1);
        return;
      }
    }

    if (autoPairEnabled() && handleAutoPair(e, this)) return;

    if (e.key === 'Tab') {
      e.preventDefault();
      this.handleTab(e.shiftKey);
      this.afterEdit();
      return;
    }
    if (e.key === 'Enter') {
      if (mod) {
        e.preventDefault();
        if (e.shiftKey) {
          if (this.onSubmit) this.onSubmit();
        } else if (this.onRun) {
          this.onRun();
        }
        return;
      }
      if (!e.shiftKey && !e.altKey) {
        e.preventDefault();
        this.insertNewline();
        this.afterEdit();
      }
      return;
    }
    if (mod && (e.key === 's' || e.key === 'S')) {
      e.preventDefault();
      if (this.onSave) this.onSave();
    }
  }

  afterEdit() {
    this.refresh();
    if (this.onChange) this.onChange();
  }

  // 优先走 execCommand('insertText')，保证 Ctrl+Z 原生撤销栈不被破坏
  replaceRange(start, end, text) {
    const ta = this.ta;
    if (document.activeElement !== ta) ta.focus();
    ta.setSelectionRange(start, end);
    this._programmatic = true;
    let ok = false;
    try { ok = document.execCommand('insertText', false, text); } catch (err) { ok = false; }
    if (!ok) ta.setRangeText(text, start, end, 'end');
    this._programmatic = false;
  }

  insertText(text) {
    const ta = this.ta;
    this.replaceRange(ta.selectionStart, ta.selectionEnd, text);
  }

  // 只取 text/plain：清洗脏空白 + 多行对齐后一次性写入，Ctrl+Z 一步撤销整次粘贴
  onPaste(e) {
    const cd = e.clipboardData;
    if (!cd || typeof cd.getData !== 'function') return;
    e.preventDefault();
    const raw = cd.getData('text/plain');
    if (!raw) return;
    const ta = this.ta;
    const text = buildPasteText(raw, ta.value, ta.selectionStart);
    this.replaceRange(ta.selectionStart, ta.selectionEnd, text);
    this.afterEdit();
  }

  // Shift+Alt+F：整篇按 { } 深度重排成规范 4 空格缩进
  formatIndent() {
    const ta = this.ta;
    const before = ta.value;
    const after = formatCppIndent(before);
    if (after === before) return false;
    const caret = Math.min(ta.selectionStart, after.length);
    this.replaceRange(0, before.length, after);
    ta.setSelectionRange(caret, caret);
    this.afterEdit();
    return true;
  }

  cleanCode() {
    return cleanCodeForCopy(this.ta.value);
  }

  insertNewline() {
    const ta = this.ta;
    const v = ta.value;
    const s = ta.selectionStart;
    const lineStart = v.lastIndexOf('\n', s - 1) + 1;
    const indent = (v.slice(lineStart, s).match(/^[ \t]*/) || [''])[0];
    this.replaceRange(ta.selectionStart, ta.selectionEnd, '\n' + indent);
  }

  // 当前行 / 选中多行的范围（选区止于行首时最后一行不算）
  blockRange() {
    const ta = this.ta;
    const v = ta.value;
    const s = ta.selectionStart;
    const e = ta.selectionEnd;
    const ls = v.lastIndexOf('\n', s - 1) + 1;
    let le = v.indexOf('\n', e);
    if (le === -1) le = v.length;
    if (e > s && e > ls && v[e - 1] === '\n') le = e - 1;
    return { ls, le, s, e };
  }

  toggleComment() {
    const ta = this.ta;
    const { ls, le, s, e } = this.blockRange();
    const lines = ta.value.slice(ls, le).split('\n');
    const meaningful = lines.filter((l) => l.trim() !== '');
    const minIndent = meaningful.length
      ? Math.min(...meaningful.map((l) => (l.match(/^ */) || [''])[0].length))
      : 0;
    const allCommented = meaningful.length > 0
      && meaningful.every((l) => l.slice(minIndent).startsWith('//'));

    const out = lines.map((l) => {
      if (l.trim() === '') return l;
      if (allCommented) {
        const at = l.indexOf('//', minIndent);
        if (at === -1) return l;
        const rest = l.slice(at + 2);
        return l.slice(0, at) + (rest.startsWith(' ') ? rest.slice(1) : rest);
      }
      return l.slice(0, minIndent) + '// ' + l.slice(minIndent);
    }).join('\n');

    this.replaceRange(ls, le, out);
    if (s === e) {
      const delta = out.split('\n')[0].length - lines[0].length;
      const caret = Math.max(ls, Math.min(ls + out.length, s + delta));
      ta.setSelectionRange(caret, caret);
    } else {
      ta.setSelectionRange(ls, ls + out.length);
    }
    this.afterEdit();
  }

  moveLines(dir) {
    const ta = this.ta;
    const v = ta.value;
    const { ls, le, s, e } = this.blockRange();
    const block = v.slice(ls, le);
    if (dir < 0) {
      if (ls === 0) return;
      const ps = v.lastIndexOf('\n', ls - 2) + 1;
      const prev = v.slice(ps, ls - 1);
      this.replaceRange(ps, le, block + '\n' + prev);
      const d = -(prev.length + 1);
      ta.setSelectionRange(s + d, e + d);
    } else {
      if (le >= v.length) return;
      let ne = v.indexOf('\n', le + 1);
      if (ne === -1) ne = v.length;
      const next = v.slice(le + 1, ne);
      this.replaceRange(ls, ne, next + '\n' + block);
      const d = next.length + 1;
      ta.setSelectionRange(s + d, e + d);
    }
    this.afterEdit();
  }

  duplicateLineDown() {
    const ta = this.ta;
    const { ls, le, s, e } = this.blockRange();
    const block = ta.value.slice(ls, le);
    this.replaceRange(ls, le, block + '\n' + block);
    const d = block.length + 1;
    ta.setSelectionRange(s + d, e + d);
    this.afterEdit();
  }

  insertTemplate() {
    const text = TEMPLATES[this.tpl] || TEMPLATES.cpp;
    if (this.ta.value.trim() !== '' && !confirm('编辑器里已有代码，确定用模板覆盖吗？')) return;
    this.setValue(text);
  }

  handleTab(shift) {
    const ta = this.ta;
    const v = ta.value;
    const s = ta.selectionStart;
    const e = ta.selectionEnd;

    if (!shift && s === e) {
      this.insertText('    ');
      return;
    }

    const ls = v.lastIndexOf('\n', s - 1) + 1;
    let le = v.indexOf('\n', e);
    if (le === -1) le = v.length;
    const lines = v.slice(ls, le).split('\n');

    if (!shift) {
      this.replaceRange(ls, le, lines.map((l) => '    ' + l).join('\n'));
      ta.selectionStart = Math.min(s + 4, ta.value.length);
      ta.selectionEnd = Math.min(e + 4 * lines.length, ta.value.length);
      return;
    }

    const cuts = [];
    const offsets = [];
    let off = 0;
    const newLines = lines.map((line) => {
      offsets.push(off);
      const lead = (line.match(/^ */) || [''])[0].length;
      const cut = Math.min(4, lead);
      cuts.push(cut);
      off += line.length + 1;
      return line.slice(cut);
    });
    this.replaceRange(ls, le, newLines.join('\n'));

    const remap = (pos) => {
      let shiftTotal = 0;
      for (let i = 0; i < lines.length; i++) {
        const lineStartAbs = ls + offsets[i];
        if (lineStartAbs >= pos) break;
        if (pos <= lineStartAbs + cuts[i]) return lineStartAbs - shiftTotal;
        shiftTotal += cuts[i];
      }
      return pos - shiftTotal;
    };
    ta.selectionStart = Math.max(ls, remap(s));
    ta.selectionEnd = Math.max(ls, remap(e));
  }

  jumpToLine(line) {
    const ta = this.ta;
    const v = ta.value;
    const total = v.split('\n').length;
    const idx = Math.min(Math.max(1, line), Math.max(1, total));
    let pos = 0;
    for (let i = 0; i < idx - 1; i++) {
      const nl = v.indexOf('\n', pos);
      if (nl === -1) break;
      pos = nl + 1;
    }
    ta.focus();
    ta.setSelectionRange(pos, pos);
    ta.scrollTop = Math.max(0, (idx - 1) * this.lineH + this.padTop - ta.clientHeight / 3);
    this.refresh();
  }
}

/* ==================== 视图切换 ==================== */

function show(view) {
  for (const id of ['practice', 'setup', 'contest', 'review', 'duipai']) {
    $('#view-' + id).hidden = id !== view;
  }
  $('#btn-finish').hidden = !(view === 'contest' && state.contest && state.contest.status === 'running');
  const showClock = view === 'contest' && state.mode === 'contest';
  $('#clock').hidden = !showClock;
  if (!showClock) {
    stopTimer();
    $('#clock').textContent = '--:--:--';
    $('#clock').classList.remove('urgent');
  }
}

async function setMode(mode) {
  state.mode = mode;
  try { localStorage.setItem('oj_mode', mode); } catch (e) { /* 忽略 */ }
  $('#btn-mode-practice').classList.toggle('active', mode === 'practice');
  $('#btn-mode-contest').classList.toggle('active', mode === 'contest');
  $('#btn-mode-duipai').classList.toggle('active', mode === 'duipai');

  if (mode === 'duipai') {
    await enterDuipai();
    return;
  }

  if (mode === 'practice') {
    show('practice');
    await enterPractice();
    return;
  }

  if (state.contest && state.contest.status === 'running') {
    enterContest();
    return;
  }
  if (state.contest && state.contest.status === 'finished') {
    await showReview('');
    return;
  }
  let savedId = null;
  try { savedId = localStorage.getItem('oj_contest_id'); } catch (e) { /* 忽略 */ }
  if (savedId && await openContest(savedId, true)) return;
  try { localStorage.removeItem('oj_contest_id'); } catch (e) { /* 忽略 */ }
  await loadSetup();
}

/* ==================== 评测结果渲染（洛谷风格） ==================== */

function stat(label, value) {
  return h('div', { class: 'stat' },
    h('span', { class: 'stat-label' }, label),
    h('span', { class: 'stat-value' }, String(value)));
}

function fold(title, text, open) {
  return h('details', { class: 'plain-fold', open: !!open },
    h('summary', {}, title),
    h('pre', {}, text === '' || text == null ? '（空）' : String(text)));
}

// 空白字符可视化：空格 -> ·，制表符 -> →\t，全部走 DOM 节点
function appendMarkedWs(parent, text) {
  const src = String(text == null ? '' : text);
  let buf = '';
  for (const ch of src) {
    if (ch === ' ' || ch === '\t') {
      if (buf) { parent.append(document.createTextNode(buf)); buf = ''; }
      parent.append(h('span', { class: 'ws' }, ch === ' ' ? '·' : '→\t'));
    } else {
      buf += ch;
    }
  }
  if (buf) parent.append(document.createTextNode(buf));
}

function lineCell(text) {
  const td = document.createElement('td');
  if (text == null) {
    td.append(h('span', { class: 'missing-line' }, '（缺少该行）'));
    return td;
  }
  appendMarkedWs(td, text);
  td.append(h('span', { class: 'eol' }, '¶'));
  return td;
}

function buildDiffView(t, opts = {}) {
  const d = t.diff;
  const expectedLabel = opts.expectedLabel || '期望输出';
  const actualLabel = opts.actualLabel || '实际输出';
  const wrap = h('div', { class: 'diff-box' });
  const checkbox = h('input', { type: 'checkbox' });
  checkbox.addEventListener('change', () => wrap.classList.toggle('show-ws', checkbox.checked));
  wrap.append(h('div', { class: 'diff-head' },
    h('span', {}, `首个差异在第 ${d.line} 行（前后各 ${d.radius == null ? 2 : d.radius} 行）`),
    h('label', {}, checkbox, '显示空白字符（空格 · / 制表符 → / 行尾 ¶）')));

  const table = h('table', { class: 'diff-table' },
    h('thead', {}, h('tr', {},
      h('th', {}, '行'), h('th', {}, expectedLabel), h('th', {}, actualLabel))));
  const tbody = h('tbody', {});
  const exp = d.expected_context || [];
  const act = d.actual_context || [];
  const n = Math.max(exp.length, act.length);
  for (let i = 0; i < n; i++) {
    const eRow = exp[i] || { n: null, text: null };
    const aRow = act[i] || { n: null, text: null };
    const lineNo = eRow.n != null ? eRow.n : aRow.n;
    const isFirst = lineNo === d.line;
    const same = eRow.text != null && aRow.text != null && eRow.text === aRow.text;
    const tr = h('tr', { class: (isFirst ? 'first-diff ' : '') + (same ? 'same-row' : '') });
    tr.append(h('td', { class: 'ln' }, String(lineNo == null ? '' : lineNo)));
    tr.append(lineCell(eRow.text));
    tr.append(lineCell(aRow.text));
    tbody.append(tr);
  }
  table.append(tbody);
  wrap.append(table);
  return wrap;
}

function buildDiffFallback(t) {
  const wrap = h('div', { class: 'diff-box' });
  const checkbox = h('input', { type: 'checkbox' });
  checkbox.addEventListener('change', () => wrap.classList.toggle('show-ws', checkbox.checked));
  wrap.append(h('div', { class: 'diff-head' },
    h('span', {}, `首个差异：第 ${t.line} 行`),
    h('label', {}, checkbox, '显示空白字符')));
  const tr = h('tr', { class: 'first-diff' });
  tr.append(h('td', { class: 'ln' }, String(t.line)));
  tr.append(lineCell(t.expected));
  tr.append(lineCell(t.actual));
  wrap.append(h('table', { class: 'diff-table' },
    h('thead', {}, h('tr', {}, h('th', {}, '行'), h('th', {}, '期望输出'), h('th', {}, '实际输出'))),
    h('tbody', {}, tr)));
  return wrap;
}

function buildCompilePre(text) {
  const pre = h('pre', { class: 'compile-output' });
  for (const line of String(text).split('\n')) {
    const div = h('div', { class: 'compile-line' });
    const re = /:(\d+):(\d+):/g;
    let last = 0;
    let m;
    while ((m = re.exec(line)) !== null) {
      div.append(document.createTextNode(line.slice(last, m.index)));
      const lineNo = Number(m[1]);
      div.append(h('button', {
        class: 'line-link',
        title: `跳转到第 ${lineNo} 行`,
        onclick: () => currentEditor().jumpToLine(lineNo),
      }, m[0]));
      last = m.index + m[0].length;
    }
    div.append(document.createTextNode(line.slice(last)));
    pre.append(div);
  }
  return pre;
}

function renderCompileSection(box, sub) {
  const ce = sub.verdict === 'CE';
  const text = String((ce ? sub.compile_output : (sub.compile_warnings || '')) || '').trim();
  if (!text) return;
  box.append(h('details', { class: 'compile-panel' + (ce ? ' ce' : ''), open: ce },
    h('summary', {}, ce ? '编译错误（CE）：点击行号跳转到编辑器' : '编译警告（-Wall -Wextra）'),
    buildCompilePre(text)));
}

function renderTestDetail(box, sub, t, full) {
  box.textContent = '';
  if (!t) return;
  box.append(h('div', { class: 'detail-head' },
    h('span', { class: 'badge ' + verdictClass(t.verdict) }, t.verdict),
    h('span', { class: 'meta' }, `测例 ${t.name || ''}`),
    h('span', { class: 'meta' }, `耗时 ${fmtMs(t.seconds)}`),
    h('span', { class: 'meta' }, `内存 ${t.peak_memory_kb == null ? '—' : t.peak_memory_kb + ' KB'}`),
    t.line != null ? h('span', { class: 'meta' }, `首个差异：第 ${t.line} 行`) : null));

  if (t.verdict === 'WA') {
    if (full && t.diff) box.append(buildDiffView(t));
    else if (full && t.line != null) box.append(buildDiffFallback(t));
    else if (!full) box.append(h('p', { class: 'muted small' }, '机试模式：不展示测例输入 / 期望输出，仅保留状态与性能信息。'));
  } else if (t.verdict === 'RE') {
    box.append(h('p', {}, `运行错误，退出码 ${t.returncode == null ? '—' : t.returncode}`));
    if (t.returncode == null) box.append(h('p', {}, `无法启动程序`));
    if (t.stderr) box.append(h('pre', { class: 'compile-output' }, t.stderr));
  } else if (t.verdict === 'TLE') {
    box.append(h('p', {}, `超过时间限制 ${sub.time_limit == null ? '?' : sub.time_limit} s`));
  }

  if (full) {
    if (t.input_preview != null) box.append(fold('输入预览', t.input_preview, t.verdict !== 'AC'));
    if (t.expected_preview != null) box.append(fold('期望输出预览', t.expected_preview, false));
    if (t.actual_preview != null) box.append(fold('实际输出预览', t.actual_preview, t.verdict !== 'AC'));
  }
}

function renderSubmission(box, sub, opts = {}) {
  const full = !!opts.full;
  box.textContent = '';
  setVerdictDot(box.id === 'result' ? 'contest' : 'practice', sub && sub.verdict ? sub.verdict : null);
  if (!sub) {
    box.append(h('p', { class: 'muted' }, '还没有提交。'));
    return;
  }
  const tests = sub.tests || [];
  let maxMs = null;
  for (const t of tests) {
    const ms = Math.round((t.seconds || 0) * 1000);
    if (maxMs == null || ms > maxMs) maxMs = ms;
  }
  box.append(h('div', { class: 'result-summary' },
    h('span', { class: 'verdict-big ' + verdictClass(sub.verdict) }, sub.verdict || '—'),
    h('div', { class: 'summary-stats' },
      stat('通过', `${sub.passed == null ? 0 : sub.passed}/${sub.total == null ? 0 : sub.total}`),
      stat('最大耗时', maxMs == null ? '—' : maxMs + ' ms'),
      stat('峰值内存', sub.peak_memory_kb == null ? '—' : sub.peak_memory_kb + ' KB'),
      sub.compile_seconds == null ? null : stat('编译', Number(sub.compile_seconds).toFixed(2) + ' s'))));

  renderCompileSection(box, sub);

  if (!tests.length) {
    box.append(h('p', { class: 'muted small' },
      sub.verdict === 'CE' ? '编译未通过，没有运行测例。' : '没有测例记录。'));
    return;
  }

  let firstFail = tests.findIndex((t) => t.verdict !== 'AC');
  let selected = firstFail >= 0 ? firstFail : 0;

  const matrix = h('div', { class: 'test-matrix' });
  const detail = h('div', { class: 'test-detail' });

  const paint = () => {
    [...matrix.children].forEach((chip, i) => chip.classList.toggle('selected', i === selected));
    renderTestDetail(detail, sub, tests[selected], full);
  };

  tests.forEach((t, i) => {
    matrix.append(h('button', {
      class: 'test-chip',
      title: t.name || '',
      onclick: () => { selected = i; paint(); },
    },
      h('span', { class: 'chip-idx' }, '#' + (i + 1)),
      h('span', { class: 'badge ' + verdictClass(t.verdict) }, t.verdict),
      h('span', { class: 'chip-meta' }, fmtMs(t.seconds)),
      h('span', { class: 'chip-meta' }, (t.peak_memory_kb == null ? '—' : t.peak_memory_kb) + ' KB')));
  });

  box.append(matrix, detail);
  paint();
}

function applyCompileMarkers(editor, sub) {
  if (!editor || !sub) return;
  const map = {};
  const source = [sub.compile_output || '', sub.compile_warnings || ''].join('\n');
  const re = /^(?:.*?):(\d+):(\d+):\s*(warning|error|fatal error)\b/gm;
  let m;
  while ((m = re.exec(source)) !== null) {
    const line = Number(m[1]);
    if (!line) continue;
    const kind = m[3] === 'warning' ? 'warn' : 'ce';
    if (map[line] !== 'ce') map[line] = kind;
  }
  editor.setMarkers(map);
}

/* ==================== 代码行级 Diff（纯函数 + 纯 DOM 渲染） ==================== */

const DIFF_DP_LIMIT = 4000000;   // 中间段走 LCS DP 的格子数上限，超出退化成整段替换
const DIFF_MAX_ROWS = 4000;      // 最多渲染多少行，超出只给提示
const DIFF_CONTEXT = 3;          // 「只看改动」时每处改动前后各保留几行

function diffSplitLines(text) {
  const norm = String(text == null ? '' : text).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const lines = norm.split('\n');
  if (lines.length && lines[lines.length - 1] === '') lines.pop();
  return lines;
}

// 行级 Diff：先剥掉公共前后缀，中间段用 LCS 还原最小改动序列。
// 返回 [{type: 'same'|'add'|'del', oldNo, newNo, text}]，行号从 1 开始，缺失为 null。
function diffLines(oldText, newText) {
  const a = diffSplitLines(oldText);
  const b = diffSplitLines(newText);
  const rows = [];
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) { endA--; endB--; }

  for (let i = 0; i < start; i++) {
    rows.push({ type: 'same', oldNo: i + 1, newNo: i + 1, text: a[i] });
  }

  const midA = a.slice(start, endA);
  const midB = b.slice(start, endB);
  if (midA.length && midB.length && midA.length * midB.length <= DIFF_DP_LIMIT) {
    const m = midA.length;
    const n = midB.length;
    const w = n + 1;
    const dp = new Int32Array((m + 1) * w);
    for (let i = m - 1; i >= 0; i--) {
      for (let j = n - 1; j >= 0; j--) {
        dp[i * w + j] = midA[i] === midB[j]
          ? dp[(i + 1) * w + j + 1] + 1
          : Math.max(dp[(i + 1) * w + j], dp[i * w + j + 1]);
      }
    }
    let i = 0;
    let j = 0;
    while (i < m && j < n) {
      if (midA[i] === midB[j]) {
        rows.push({ type: 'same', oldNo: start + i + 1, newNo: start + j + 1, text: midA[i] });
        i++; j++;
      } else if (dp[(i + 1) * w + j] >= dp[i * w + j + 1]) {
        rows.push({ type: 'del', oldNo: start + i + 1, newNo: null, text: midA[i] });
        i++;
      } else {
        rows.push({ type: 'add', oldNo: null, newNo: start + j + 1, text: midB[j] });
        j++;
      }
    }
    for (; i < m; i++) rows.push({ type: 'del', oldNo: start + i + 1, newNo: null, text: midA[i] });
    for (; j < n; j++) rows.push({ type: 'add', oldNo: null, newNo: start + j + 1, text: midB[j] });
  } else {
    for (let i = 0; i < midA.length; i++) {
      rows.push({ type: 'del', oldNo: start + i + 1, newNo: null, text: midA[i] });
    }
    for (let j = 0; j < midB.length; j++) {
      rows.push({ type: 'add', oldNo: null, newNo: start + j + 1, text: midB[j] });
    }
  }

  for (let i = 0; i < a.length - endA; i++) {
    rows.push({ type: 'same', oldNo: endA + i + 1, newNo: endB + i + 1, text: a[endA + i] });
  }
  return rows;
}

function diffStats(rows) {
  let added = 0;
  let removed = 0;
  let same = 0;
  for (const row of rows) {
    if (row.type === 'add') added++;
    else if (row.type === 'del') removed++;
    else same++;
  }
  return { added, removed, same };
}

// 只保留改动行及其上下文，被跳过的连续未改动行压成一条 gap 记录。
function diffFocusRows(rows, context) {
  const keep = new Array(rows.length).fill(false);
  for (let i = 0; i < rows.length; i++) {
    if (rows[i].type === 'same') continue;
    for (let k = Math.max(0, i - context); k <= Math.min(rows.length - 1, i + context); k++) {
      keep[k] = true;
    }
  }
  const out = [];
  let last = -1;
  for (let i = 0; i < rows.length; i++) {
    if (!keep[i]) continue;
    if (last >= 0 && i - last > 1) out.push({ type: 'gap', skipped: i - last - 1 });
    out.push(rows[i]);
    last = i;
  }
  return out;
}

// 纯 DOM 构造：只用 createElement + textContent，代码里的尖括号永远只是文本。
function buildCodeDiffView(opts) {
  const o = opts || {};
  const rows = diffLines(o.oldText, o.newText);
  const stats = diffStats(rows);

  const wrap = document.createElement('div');
  wrap.className = 'code-diff';

  const head = document.createElement('div');
  head.className = 'code-diff-head';
  const title = document.createElement('span');
  title.className = 'code-diff-title';
  title.textContent = (o.oldTitle || '旧版本') + ' → ' + (o.newTitle || '新版本');
  const stat = document.createElement('span');
  stat.className = 'code-diff-stat';
  stat.textContent = '+' + stats.added + ' / -' + stats.removed;
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'mini code-diff-toggle';

  const body = document.createElement('div');
  body.className = 'code-diff-body';

  let onlyChanges = o.onlyChanges !== false;
  const paint = () => {
    toggle.textContent = onlyChanges ? '显示全部' : '只看改动';
    body.textContent = '';
    if (!stats.added && !stats.removed) {
      const empty = document.createElement('p');
      empty.className = 'muted small';
      empty.textContent = '两份代码逐行完全一致。';
      body.append(empty);
      return;
    }
    const shown = onlyChanges ? diffFocusRows(rows, DIFF_CONTEXT) : rows;
    const table = document.createElement('table');
    table.className = 'code-diff-table';
    const thead = document.createElement('thead');
    const headRow = document.createElement('tr');
    for (const label of ['旧', '新', '', '代码']) {
      const th = document.createElement('th');
      th.textContent = label;
      headRow.append(th);
    }
    thead.append(headRow);
    const tbody = document.createElement('tbody');
    let rendered = 0;
    for (const row of shown) {
      if (rendered >= DIFF_MAX_ROWS) break;
      const tr = document.createElement('tr');
      if (row.type === 'gap') {
        tr.className = 'gap';
        const cell = document.createElement('td');
        cell.colSpan = 4;
        cell.textContent = '⋯ 省略 ' + row.skipped + ' 行未改动 ⋯';
        tr.append(cell);
      } else {
        tr.className = row.type;
        const oldNo = document.createElement('td');
        oldNo.className = 'ln';
        oldNo.textContent = row.oldNo == null ? '' : String(row.oldNo);
        const newNo = document.createElement('td');
        newNo.className = 'ln';
        newNo.textContent = row.newNo == null ? '' : String(row.newNo);
        const mark = document.createElement('td');
        mark.className = 'mk';
        mark.textContent = row.type === 'add' ? '+' : (row.type === 'del' ? '-' : ' ');
        const src = document.createElement('td');
        src.className = 'src';
        src.textContent = row.text;
        tr.append(oldNo, newNo, mark, src);
      }
      tbody.append(tr);
      rendered++;
    }
    table.append(thead, tbody);
    body.append(table);
    if (shown.length > rendered) {
      const note = document.createElement('p');
      note.className = 'muted small';
      note.textContent = '内容过长，只显示前 ' + rendered + ' 行。';
      body.append(note);
    }
  };

  toggle.addEventListener('click', () => { onlyChanges = !onlyChanges; paint(); });
  head.append(title, stat, toggle);
  wrap.append(head, body);
  paint();
  return wrap;
}

/* ==================== 代码行级 Diff 结束 ==================== */

/* ==================== 提交记录代码对比 ==================== */

let diffState = null;   // { sid, mode }：当前打开的对比

function previousSubmissionOf(sid) {
  const mine = state.practiceHistory.filter(
    (x) => x.problem_id === state.practicePid && x.id < sid);
  if (!mine.length) return null;
  return mine.reduce((a, b) => (a.id > b.id ? a : b));
}

async function fetchPracticeCode(sid) {
  const data = await api('/api/practice/submissions/' + sid);
  return { sub: data.submission, code: data.code || '' };
}

function closeCodeDiff() {
  diffState = null;
  const box = $('#code-diff');
  if (!box) return;
  box.hidden = true;
  box.textContent = '';
}

function renderCodeDiff(box, payload) {
  box.textContent = '';
  const prev = previousSubmissionOf(diffState.sid);
  box.append(
    h('div', { class: 'code-diff-actions' },
      h('span', { class: 'muted small' }, '对比基准：提交 #' + diffState.sid),
      h('span', { class: 'spacer' }),
      h('button', {
        class: 'mini' + (diffState.mode === 'editor' ? ' active' : ''),
        type: 'button',
        onclick: () => openCodeDiff(diffState.sid, 'editor'),
      }, '对比当前编辑器'),
      h('button', {
        class: 'mini' + (diffState.mode === 'prev' ? ' active' : ''),
        type: 'button',
        disabled: !prev,
        title: prev ? '' : '这次提交之前没有更早的提交',
        onclick: () => openCodeDiff(diffState.sid, 'prev'),
      }, '对比上一发提交'),
      h('button', { class: 'mini', type: 'button', onclick: closeCodeDiff }, '关闭')),
    buildCodeDiffView(payload));
}

// mode = 'editor'：历史提交 vs 当前编辑器；mode = 'prev'：上一发提交 vs 这次提交。
async function openCodeDiff(sid, mode) {
  const box = $('#code-diff');
  if (!box) return;
  const prev = mode === 'prev' ? previousSubmissionOf(sid) : null;
  if (mode === 'prev' && !prev) { alert('这次提交之前没有更早的提交可对比'); return; }

  box.hidden = false;
  box.textContent = '';
  box.append(h('p', { class: 'muted small' }, '正在读取代码…'));
  try {
    const clicked = await fetchPracticeCode(sid);
    let payload;
    if (mode === 'prev') {
      const older = await fetchPracticeCode(prev.id);
      payload = {
        oldText: older.code,
        oldTitle: `提交 #${older.sub.id}（${older.sub.verdict}）`,
        newText: clicked.code,
        newTitle: `提交 #${clicked.sub.id}（${clicked.sub.verdict}）`,
      };
    } else {
      payload = {
        oldText: clicked.code,
        oldTitle: `提交 #${clicked.sub.id}（${clicked.sub.verdict}）`,
        newText: practiceEditor ? practiceEditor.value : '',
        newTitle: '当前编辑器',
      };
    }
    diffState = { sid, mode };
    renderCodeDiff(box, payload);
  } catch (e) {
    box.textContent = '';
    box.append(h('p', { class: 'v-wa small' }, '读取代码失败：' + e.message));
  }
}

/* ==================== 编译选项（C++ 标准 / -O2） ==================== */

const CPP_STD_KEY = 'oj_cpp_std';
const CPP_OPT_KEY = 'oj_cpp_opt';
const CPP_STD_CHOICES = ['c++17', 'c++20'];

function readCompileOptions() {
  let std = 'c++17';
  let optimize = true;
  try {
    const savedStd = localStorage.getItem(CPP_STD_KEY);
    if (CPP_STD_CHOICES.includes(savedStd)) std = savedStd;
    if (localStorage.getItem(CPP_OPT_KEY) === '0') optimize = false;
  } catch (e) { /* 忽略 */ }
  return { std, optimize };
}

function syncCompileControls() {
  const { std, optimize } = readCompileOptions();
  for (const sel of $$('.cpp-std-select')) sel.value = std;
  for (const btn of $$('.cpp-opt-toggle')) {
    btn.classList.toggle('on', optimize);
    btn.textContent = optimize ? '-O2：开' : '-O2：关';
  }
}

function initCompileOptions() {
  syncCompileControls();
  for (const sel of $$('.cpp-std-select')) {
    sel.addEventListener('change', () => {
      writeStore(CPP_STD_KEY, CPP_STD_CHOICES.includes(sel.value) ? sel.value : 'c++17');
      syncCompileControls();
    });
  }
  for (const btn of $$('.cpp-opt-toggle')) {
    btn.addEventListener('click', () => {
      writeStore(CPP_OPT_KEY, readCompileOptions().optimize ? '0' : '1');
      syncCompileControls();
    });
  }
}

/* ==================== 自测运行 ==================== */

function renderRunResult(box, data) {
  box.textContent = '';
  const comp = data.compile || {};
  if (!comp.ok) {
    box.append(h('div', { class: 'run-head' },
      h('span', { class: 'badge v-ce' }, 'CE'),
      h('span', { class: 'muted small' }, `编译失败 · ${Number(comp.seconds || 0).toFixed(2)} s`)));
    box.append(buildCompilePre(comp.output || '（g++ 没有输出）'));
    return;
  }
  const run = data.run || null;
  const head = h('div', { class: 'run-head' });
  head.append(h('span', { class: 'badge v-ac' }, '编译通过'));
  if (comp.warnings && String(comp.warnings).trim()) {
    head.append(h('span', { class: 'muted small' }, '有编译警告'));
  }
  box.append(head);
  if (comp.warnings && String(comp.warnings).trim()) {
    box.append(h('details', { class: 'compile-panel' },
      h('summary', {}, '编译警告（-Wall -Wextra）'),
      buildCompilePre(comp.warnings)));
  }
  if (!run) return;

  const st = run.status === 'TLE' ? 'TLE'
    : (run.status === 'ERROR' || run.returncode !== 0) ? 'RE' : 'OK';
  box.append(h('div', { class: 'run-head' },
    h('span', { class: 'badge ' + (st === 'OK' ? 'v-ac' : verdictClass(st)) }, st),
    h('span', { class: 'muted small' },
      `退出码 ${run.returncode == null ? '—' : run.returncode} · ${fmtMs(run.seconds)} · `
      + `${run.peak_memory_kb == null ? '—' : run.peak_memory_kb} KB`)));
  box.append(fold('stdout' + (run.stdout_truncated ? '（超过 64KB 已截断）' : ''),
    run.stdout, st !== 'OK' || !run.stdout));
  if (run.stderr) {
    box.append(fold('stderr' + (run.stderr_truncated ? '（超过 64KB 已截断）' : ''),
      run.stderr, st !== 'OK'));
  }
}

async function runCustom(mode) {
  if (state.running) return;
  const ed = mode === 'practice' ? practiceEditor : contestEditor;
  const stdinEl = mode === 'practice' ? $('#stdin-practice') : $('#stdin-contest');
  const box = mode === 'practice' ? $('#run-result') : $('#run-result-contest');
  const btn = mode === 'practice' ? $('#btn-run') : $('#btn-run-contest');
  const code = ed.value;
  if (!code.trim()) { alert('代码是空的'); return; }

  focusResultTab(mode);

  let info = null;
  if (mode === 'practice') info = problemById(state.practicePid);
  else if (state.contest) info = state.contest.problems.find((p) => p.id === state.activePid);
  const tl = Math.max(2, (info && info.time_limit ? info.time_limit : 1) * 2);

  state.running = true;
  btn.disabled = true;
  box.textContent = '';
  box.append(h('p', { class: 'muted' }, '编译并运行中…'));
  try {
    const data = await api('/api/run_custom', {
      method: 'POST',
      body: JSON.stringify(Object.assign(
        { code, stdin: stdinEl.value, time_limit: tl }, readCompileOptions())),
    });
    renderRunResult(box, data);
  } catch (e) {
    box.textContent = '';
    box.append(h('p', { class: 'v-wa' }, '运行失败：' + e.message));
  } finally {
    state.running = false;
    btn.disabled = false;
  }
}

/* ==================== 草稿与保存提示 ==================== */

let draftTimer = null;
let saveHintTimer = null;

function flashSaveHint(text) {
  $('#save-hint').textContent = text;
  clearTimeout(saveHintTimer);
  saveHintTimer = setTimeout(() => { $('#save-hint').textContent = ''; }, 2200);
}

function practiceDraftKey(pid) {
  return 'oj_draft_' + pid;
}

function saveDraftNow(pid, silent) {
  if (!practiceEditor || !pid) return;
  try { localStorage.setItem(practiceDraftKey(pid), practiceEditor.value); } catch (e) { /* 忽略 */ }
  if (!silent) flashSaveHint('草稿已保存 ' + fmtClock(Date.now() / 1000).slice(11));
}

function contestCodeKey(pid) {
  return `oj_code_${state.contest.id}_${pid}`;
}

function saveContestDraft(silent) {
  if (!state.contest || !state.activePid || !contestEditor) return;
  try { localStorage.setItem(contestCodeKey(state.activePid), contestEditor.value); } catch (e) { /* 忽略 */ }
  if (!silent) flashSaveHint('草稿已保存 ' + fmtClock(Date.now() / 1000).slice(11));
}

function scheduleDraftSave() {
  clearTimeout(draftTimer);
  draftTimer = setTimeout(() => {
    if (state.mode === 'practice' && state.practicePid) saveDraftNow(state.practicePid, true);
    else if (state.mode === 'contest' && state.contest && state.activePid) saveContestDraft(true);
  }, 400);
}

/* ==================== 单题练习 ==================== */

async function loadProblems() {
  const data = await api('/api/problems');
  state.problems = data.problems || [];
  state.manualReasons = data.manual_reasons || [];
}

function renderPracticeList() {
  const box = $('#practice-problem-list');
  box.textContent = '';
  if (!state.problems.length) {
    box.append(h('p', { class: 'muted small' },
      'problems/ 下还没有题目，点右上角「新建题目」，或运行 new_problem.py。'));
    return;
  }
  const q = state.practiceFilter.trim().toLowerCase();
  const shown = q
    ? state.problems.filter((p) => p.id.toLowerCase().includes(q) || p.title.toLowerCase().includes(q))
    : state.problems;
  if (!shown.length) {
    box.append(h('p', { class: 'muted small' }, `没有匹配「${state.practiceFilter.trim()}」的题目。`));
    return;
  }
  for (const p of shown) {
    box.append(h('button', {
      class: 'plist-item' + (p.id === state.practicePid ? ' active' : ''),
      onclick: () => openPracticeProblem(p.id),
    },
      h('span', { class: 'plist-id' }, p.id),
      h('span', { class: 'plist-title' }, p.title),
      h('span', { class: 'plist-meta' }, `${p.tests} 例 · ${p.time_limit}s`)));
  }
}

const PROTECTED_PROBLEMS = new Set(['demo-apb', 'demo-sum']);

function syncDeleteButton() {
  const btn = $('#btn-delete-problem');
  const pid = state.practicePid;
  btn.hidden = !pid;
  if (!pid) return;
  const locked = PROTECTED_PROBLEMS.has(pid);
  btn.disabled = locked;
  btn.title = locked
    ? `内置演示题 ${pid} 不能删除（自测基线）`
    : '删除这道题目（题面 + 全部测例，不可恢复）';
}

async function deleteProblem() {
  const pid = state.practicePid;
  if (!pid || PROTECTED_PROBLEMS.has(pid)) return;
  const typed = prompt(
    `删除题目 ${pid} 会连同题面和全部测例一起删掉，且不可恢复。\n请输入题号 ${pid} 确认：`);
  if (typed == null) return;
  if (typed.trim() !== pid) { alert('题号不一致，已取消删除。'); return; }

  const index = state.problems.findIndex((p) => p.id === pid);
  try {
    await api('/api/problems/' + encodeURIComponent(pid), { method: 'DELETE' });
  } catch (e) {
    alert('删除失败：' + e.message);
    return;
  }
  try { localStorage.removeItem(practiceDraftKey(pid)); } catch (e) { /* 忽略 */ }
  state.practicePid = null;
  await loadProblems();
  renderPracticeList();
  const next = state.problems[index] || state.problems[index - 1] || null;
  flashSaveHint(`已删除题目 ${pid}`);
  if (next) {
    await openPracticeProblem(next.id);
  } else {
    try { localStorage.removeItem('oj_practice_pid'); } catch (e) { /* 忽略 */ }
    await enterPractice();
  }
}

async function enterPractice() {
  try {
    await loadProblems();
  } catch (e) {
    $('#practice-statement').textContent = '无法连接后端：' + e.message;
    return;
  }
  renderPracticeList();
  await loadPracticeHistory();
  let pid = state.practicePid;
  if (!pid || !problemById(pid)) {
    let saved = null;
    try { saved = localStorage.getItem('oj_practice_pid'); } catch (e) { /* 忽略 */ }
    pid = (saved && problemById(saved)) ? saved
      : (state.problems[0] ? state.problems[0].id : null);
  }
  if (pid) {
    await openPracticeProblem(pid);
  } else {
    state.practicePid = null;
    state.practiceStatementRaw = '';
    resetStatementPanels();
    syncDeleteButton();
    $('#practice-title').textContent = '题面';
    $('#practice-meta').textContent = '';
    setPlaceholder($('#practice-statement'), '还没有题目。用上方「新建题目」快速建一道。', 'muted');
    $('#practice-samples').textContent = '';
    $('#btn-fill-sample').disabled = true;
    renderPracticeHistory();
    renderSubmission($('#practice-result'), null, { full: true });
  }
}

async function openPracticeProblem(pid) {
  if (state.practicePid && state.practicePid !== pid) saveDraftNow(state.practicePid, true);
  state.practicePid = pid;
  try { localStorage.setItem('oj_practice_pid', pid); } catch (e) { /* 忽略 */ }
  renderPracticeList();
  resetStatementPanels();
  closeCodeDiff();
  state.practiceStatementRaw = '';

  const p = problemById(pid);
  $('#practice-title').textContent = p ? `${p.id} · ${p.title}` : pid;
  $('#practice-meta').textContent = p ? `${p.tests} 个测例 · 时限 ${p.time_limit}s` : '';
  syncDeleteButton();

  let draft = '';
  try { draft = localStorage.getItem(practiceDraftKey(pid)) || ''; } catch (e) { /* 忽略 */ }
  practiceEditor.setValue(draft, { silent: true });
  practiceEditor.setMarkers({});
  if (practiceEditor.onPunctCheck) practiceEditor.onPunctCheck();
  $('#run-result').textContent = '';
  $('#practice-statement').scrollTop = 0;
  setPlaceholder($('#practice-statement'), '题面加载中…', 'muted');
  $('#practice-samples').textContent = '';
  state.practiceSamples = [];
  $('#btn-fill-sample').disabled = true;

  try {
    const [st, sm] = await Promise.all([
      api('/api/problems/' + encodeURIComponent(pid) + '/statement'),
      api('/api/problems/' + encodeURIComponent(pid) + '/samples').catch(() => ({ samples: [] })),
    ]);
    if (state.practicePid !== pid) return;
    state.practiceStatementRaw = st.statement;
    renderMarkdownInto($('#practice-statement'), st.statement);
    state.practiceSamples = sm.samples || [];
    renderSamples();
    $('#btn-fill-sample').disabled = !state.practiceSamples.length;
  } catch (e) {
    if (state.practicePid === pid) {
      $('#practice-statement').textContent = '题面加载失败：' + e.message;
    }
  }

  await loadPracticeHistory();
  renderPracticeHistory();
  const latest = state.practiceHistory.find((x) => x.problem_id === pid);
  if (latest) await viewPracticeSubmission(latest.id, { quiet: true });
  else renderSubmission($('#practice-result'), null, { full: true });
}

async function copyText(text) {
  const value = String(text == null ? '' : text);
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(value);
      return true;
    }
  } catch (e) { /* 回退到 execCommand */ }
  const ta = document.createElement('textarea');
  ta.value = value;
  ta.setAttribute('readonly', '');
  ta.style.position = 'fixed';
  ta.style.top = '0';
  ta.style.opacity = '0';
  document.body.append(ta);
  ta.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  ta.remove();
  return ok;
}

async function copyWithFeedback(btn, text, label) {
  const ok = await copyText(text);
  btn.textContent = ok ? '已复制' : '复制失败';
  btn.classList.toggle('copied', ok);
  setTimeout(() => {
    btn.textContent = label;
    btn.classList.remove('copied');
  }, 1200);
}

function sampleColumn(label, text) {
  const btn = h('button', { class: 'mini copy-btn', type: 'button' }, '复制');
  btn.addEventListener('click', () => copyWithFeedback(btn, text, '复制'));
  return h('div', { class: 'sample-col' },
    h('div', { class: 'sample-col-head' },
      h('span', { class: 'muted small' }, label),
      btn),
    h('pre', {}, text || '（空）'));
}

function renderSamples() {
  const box = $('#practice-samples');
  box.textContent = '';
  state.practiceSamples.forEach((s, i) => {
    box.append(h('div', { class: 'sample-card' },
      h('div', { class: 'sample-head' },
        `样例 ${i + 1}`,
        h('span', { class: 'spacer' }),
        h('button', {
          class: 'mini',
          type: 'button',
          onclick: () => {
            fillStdin(s.input);
            focusStdinTab('practice');
            flashSaveHint(`已填入样例 ${i + 1} 的输入`);
          },
        }, '填入自测')),
      h('div', { class: 'sample-grid' },
        sampleColumn('输入', s.input),
        sampleColumn('输出', s.output))));
  });
}

function fillStdin(text) {
  $('#stdin-practice').value = text == null ? '' : text;
}

async function loadPracticeHistory() {
  try {
    const data = await api('/api/practice/history');
    state.practiceHistory = data.history || [];
  } catch (e) {
    state.practiceHistory = [];
  }
}

function renderPracticeHistory() {
  const box = $('#practice-history');
  box.textContent = '';
  const mine = state.practiceHistory.filter((x) => x.problem_id === state.practicePid);
  if (!mine.length) {
    box.append(h('p', { class: 'muted small' }, '这道题还没有练习提交。'));
    return;
  }
  const rows = mine.map((x) => h('tr', {
    class: 'clickable',
    onclick: () => viewPracticeSubmission(x.id),
  },
    h('td', {}, '#' + x.id),
    h('td', {}, fmtClock(x.time)),
    h('td', {}, h('span', { class: 'badge ' + verdictClass(x.verdict) }, x.verdict)),
    h('td', {}, `${x.passed}/${x.total}`),
    h('td', {}, x.max_ms == null ? '—' : x.max_ms + ' ms'),
    h('td', {}, x.peak_memory_kb == null ? '—' : x.peak_memory_kb + ' KB'),
    h('td', {}, h('button', {
      class: 'link',
      title: '和当前编辑器里的代码做行级对比',
      onclick: (ev) => { ev.stopPropagation(); openCodeDiff(x.id, 'editor'); },
    }, '对比'),
    h('button', {
      class: 'link',
      onclick: (ev) => { ev.stopPropagation(); viewPracticeCode(x.id); },
    }, '代码'))));
  box.append(h('table', { class: 'table' },
    h('thead', {}, h('tr', {}, ['#', '时间', '结果', '测例', '最大耗时', '峰值内存', ''].map((t) => h('th', { text: t })))),
    h('tbody', {}, rows)));
}

async function viewPracticeSubmission(sid, opts = {}) {
  try {
    const data = await api('/api/practice/submissions/' + sid);
    const sub = data.submission;
    if (sub.problem_id !== state.practicePid) return;
    if (!opts.quiet) focusResultTab('practice');
    renderSubmission($('#practice-result'), sub, { full: true });
  } catch (e) {
    if (!opts.quiet) alert('读取失败：' + e.message);
  }
}

async function viewPracticeCode(sid) {
  try {
    const data = await api('/api/practice/submissions/' + sid);
    showCodeModal(`练习提交 #${sid} · ${data.submission.verdict} · ${fmtClock(data.submission.time)}`, data.code);
  } catch (e) {
    alert('读取失败：' + e.message);
  }
}

async function practiceSubmit() {
  if (state.practiceBusy) return;
  if (!state.practicePid) { alert('先选一道题'); return; }
  const code = practiceEditor.value;
  if (!code.trim()) { alert('代码是空的'); return; }
  state.practiceBusy = true;
  $('#btn-submit-practice').disabled = true;
  focusResultTab('practice');
  $('#practice-result').textContent = '';
  $('#practice-result').append(h('p', { class: 'muted' }, '评测中（编译 + 运行全部测例）…'));
  try {
    const data = await api('/api/practice/submit', {
      method: 'POST',
      body: JSON.stringify(Object.assign(
        { problem_id: state.practicePid, code }, readCompileOptions())),
    });
    saveDraftNow(state.practicePid, true);
    applyCompileMarkers(practiceEditor, data.submission);
    renderSubmission($('#practice-result'), data.submission, { full: true });
    await loadPracticeHistory();
    renderPracticeHistory();
  } catch (e) {
    alert('提交失败：' + e.message);
    renderSubmission($('#practice-result'), null, { full: true });
  } finally {
    state.practiceBusy = false;
    $('#btn-submit-practice').disabled = false;
  }
}

/* ---------- 新建题目 ---------- */

function openNewProblemForm() {
  $('#new-problem-form').hidden = false;
  if (!$('#np-samples').children.length) addSampleRow();
  $('#np-id').focus();
}

function addSampleRow() {
  const row = h('div', { class: 'np-sample' });
  row.append(
    h('textarea', { class: 'np-in', placeholder: '样例输入', spellcheck: 'false' }),
    h('textarea', { class: 'np-out', placeholder: '样例输出（必填）', spellcheck: 'false' }),
    h('button', { class: 'mini np-del', onclick: () => row.remove() }, '删除'));
  $('#np-samples').append(row);
}

async function createProblem() {
  const id = $('#np-id').value.trim();
  if (!id) { alert('请填题号'); return; }
  const samples = $$('#np-samples .np-sample').map((row) => ({
    input: row.querySelector('.np-in').value,
    output: row.querySelector('.np-out').value,
  })).filter((s) => s.output.trim());
  const tl = $('#np-time-limit').value;
  $('#np-create').disabled = true;
  try {
    await api('/api/problems', {
      method: 'POST',
      body: JSON.stringify({
        id,
        statement: $('#np-statement').value,
        samples,
        time_limit: tl ? parseFloat(tl) : null,
      }),
    });
    $('#new-problem-form').hidden = true;
    $('#np-id').value = '';
    $('#np-statement').value = '';
    $('#np-samples').textContent = '';
    $('#np-time-limit').value = '';
    await loadProblems();
    await openPracticeProblem(id);
    flashSaveHint('题目 ' + id + ' 已创建');
  } catch (e) {
    alert('创建失败：' + e.message);
  } finally {
    $('#np-create').disabled = false;
  }
}

/* ---------- 二次编辑题面 / 管理测例（仅单题练习） ---------- */

let statementPreviewOn = false;

function setStatementPreview(on) {
  statementPreviewOn = !!on;
  const preview = $('#statement-preview');
  const editor = $('#statement-text');
  if (!preview || !editor) return;
  preview.hidden = !statementPreviewOn;
  $('#btn-stmt-edit').classList.toggle('active', !statementPreviewOn);
  $('#btn-stmt-preview').classList.toggle('active', statementPreviewOn);
  if (statementPreviewOn) renderMarkdownInto(preview, editor.value);
  else preview.textContent = '';
}

let npPreviewOn = false;

function setNewProblemPreview(on) {
  npPreviewOn = !!on;
  const preview = $('#np-preview');
  const editor = $('#np-statement');
  if (!preview || !editor) return;
  preview.hidden = !npPreviewOn;
  $('#np-preview-toggle').classList.toggle('on', npPreviewOn);
  if (npPreviewOn) renderMarkdownInto(preview, editor.value);
  else preview.textContent = '';
}

function resetStatementPanels() {
  $('#statement-editor').hidden = true;
  $('#practice-statement').hidden = false;
  $('#case-manager').hidden = true;
  caseEditing = null;
  setStatementPreview(false);
}

function cancelEditStatement() {
  setStatementPreview(false);
  $('#statement-editor').hidden = true;
  $('#practice-statement').hidden = false;
}

function startEditStatement() {
  if (!state.practicePid) { alert('先选一道题'); return; }
  $('#case-manager').hidden = true;
  $('#statement-text').value = state.practiceStatementRaw || '';
  $('#statement-editor').hidden = false;
  $('#practice-statement').hidden = true;
  setStatementPreview(false);
  $('#statement-text').focus();
}

async function saveStatement() {
  const pid = state.practicePid;
  if (!pid) return;
  const text = $('#statement-text').value;
  if (!text.trim()) { alert('题面不能为空'); return; }
  const btn = $('#btn-statement-save');
  btn.disabled = true;
  try {
    const data = await api(`/api/problems/${encodeURIComponent(pid)}/statement`, {
      method: 'PUT',
      body: JSON.stringify({ statement: text }),
    });
    state.practiceStatementRaw = data.statement;
    renderMarkdownInto($('#practice-statement'), data.statement);
    const p = problemById(pid);
    if (p) p.title = data.title;
    $('#practice-title').textContent = `${data.id} · ${data.title}`;
    cancelEditStatement();
    renderPracticeList();
    flashSaveHint('题面已保存');
  } catch (e) {
    alert('保存失败：' + e.message);
  } finally {
    btn.disabled = false;
  }
}

function syncProblemCount(pid, tests) {
  const p = problemById(pid);
  if (!p) return;
  p.tests = tests;
  renderPracticeList();
  if (state.practicePid === pid) {
    $('#practice-meta').textContent = `${p.tests} 个测例 · 时限 ${p.time_limit}s`;
  }
}

let caseEditing = null;   // { name, input, output }：正在就地编辑的测例

async function loadCases() {
  const pid = state.practicePid;
  if (!pid) return;
  const box = $('#case-list');
  try {
    const data = await api(`/api/problems/${encodeURIComponent(pid)}/cases`);
    if (state.practicePid !== pid) return;
    state.practiceCases = data.cases || [];
    renderCaseList(state.practiceCases);
  } catch (e) {
    box.textContent = '';
    box.append(h('p', { class: 'v-wa small' }, '读取测例失败：' + e.message));
  }
}

function buildCaseEditor(c) {
  const taIn = h('textarea', { class: 'case-edit-in', spellcheck: 'false' });
  const taOut = h('textarea', { class: 'case-edit-out', spellcheck: 'false' });
  taIn.value = caseEditing.input;
  taOut.value = caseEditing.output;
  const saveBtn = h('button', { class: 'mini primary' }, '保存');
  saveBtn.addEventListener('click', () => saveCaseEdit(c.name, taIn.value, taOut.value, saveBtn));
  return h('div', { class: 'case-row case-editing' },
    h('div', { class: 'case-item' },
      h('div', { class: 'case-edit-head' }, `编辑测例 ${c.name}`),
      h('div', { class: 'case-io' },
        h('div', {}, h('div', { class: 'muted small' }, '输入'), taIn),
        h('div', {}, h('div', { class: 'muted small' }, '期望输出'), taOut))),
    saveBtn,
    h('button', { class: 'mini', onclick: cancelEditCase }, '取消'));
}

function renderCaseList(cases) {
  const box = $('#case-list');
  box.textContent = '';
  $('#case-count').textContent = `${cases.length} 组`;
  if (!cases.length) {
    box.append(h('p', { class: 'muted small' }, '这道题还没有测例。'));
    return;
  }
  for (const c of cases) {
    if (caseEditing && caseEditing.name === c.name) {
      box.append(buildCaseEditor(c));
      continue;
    }
    box.append(h('div', { class: 'case-row' },
      h('details', { class: 'case-item' },
        h('summary', {}, `测例 ${c.name}`),
        h('div', { class: 'case-io' },
          h('div', {},
            h('div', { class: 'muted small' }, '输入'),
            h('pre', {}, c.input_preview || '（空）')),
          h('div', {},
            h('div', { class: 'muted small' }, '期望输出'),
            h('pre', {}, c.output_preview || '（空）')))),
      h('button', { class: 'mini', onclick: () => startEditCase(c.name) }, '编辑'),
      h('button', { class: 'mini danger', onclick: () => deleteCase(c.name) }, '删除')));
  }
}

async function startEditCase(name) {
  const pid = state.practicePid;
  if (!pid) return;
  let data;
  try {
    data = await api(
      `/api/problems/${encodeURIComponent(pid)}/cases/${encodeURIComponent(name)}`);
  } catch (e) {
    alert('读取测例失败：' + e.message);
    return;
  }
  if (state.practicePid !== pid) return;
  caseEditing = { name, input: data.input || '', output: data.output || '' };
  renderCaseList(state.practiceCases);
  const ta = $('#case-list .case-edit-in');
  if (ta) ta.focus();
}

function cancelEditCase() {
  caseEditing = null;
  renderCaseList(state.practiceCases);
}

async function saveCaseEdit(name, input, output, btn) {
  const pid = state.practicePid;
  if (!pid) return;
  if (!input.trim() && !output.trim()) { alert('输入和期望输出不能同时为空'); return; }
  btn.disabled = true;
  try {
    await api(`/api/problems/${encodeURIComponent(pid)}/cases/${encodeURIComponent(name)}`, {
      method: 'PUT',
      body: JSON.stringify({ input, output }),
    });
    caseEditing = null;
    await loadCases();
    flashSaveHint(`已保存测例 ${name}`);
  } catch (e) {
    alert('保存失败：' + e.message);
    btn.disabled = false;
  }
}

async function openCaseManager() {
  if (!state.practicePid) { alert('先选一道题'); return; }
  cancelEditStatement();
  caseEditing = null;
  $('#case-manager').hidden = false;
  await loadCases();
}

async function addCaseFromPanel() {
  const pid = state.practicePid;
  if (!pid) { alert('先选一道题'); return; }
  const input = $('#case-new-in').value;
  const output = $('#case-new-out').value;
  if (!input.trim() && !output.trim()) { alert('输入和期望输出不能同时为空'); return; }
  const btn = $('#btn-case-add');
  btn.disabled = true;
  try {
    const data = await api(`/api/problems/${encodeURIComponent(pid)}/add_case`, {
      method: 'POST',
      body: JSON.stringify({ input, output }),
    });
    $('#case-new-in').value = '';
    $('#case-new-out').value = '';
    syncProblemCount(pid, data.problem.tests);
    await loadCases();
    flashSaveHint(`已新增测例 ${data.case.name}`);
  } catch (e) {
    alert('新增失败：' + e.message);
  } finally {
    btn.disabled = false;
  }
}

async function batchImportCases() {
  const pid = state.practicePid;
  if (!pid) { alert('先选一道题'); return; }
  const text = $('#case-batch-text').value;
  if (!text.trim()) { alert('先粘贴要导入的测例'); return; }
  const btn = $('#btn-case-batch');
  btn.disabled = true;
  try {
    const data = await api(`/api/problems/${encodeURIComponent(pid)}/cases/batch`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    });
    $('#case-batch-text').value = '';
    syncProblemCount(pid, data.problem.tests);
    await loadCases();
    flashSaveHint(`已批量导入 ${data.created} 组测例`);
  } catch (e) {
    alert('批量导入失败：' + e.message);
  } finally {
    btn.disabled = false;
  }
}

async function deleteCase(name) {
  const pid = state.practicePid;
  if (!pid) return;
  if (!confirm(`确定删除测例 ${name}（${name}.in / ${name}.out）？`)) return;
  caseEditing = null;
  try {
    const data = await api(
      `/api/problems/${encodeURIComponent(pid)}/cases/${encodeURIComponent(name)}`,
      { method: 'DELETE' });
    syncProblemCount(pid, data.remaining);
    await loadCases();
    flashSaveHint(`已删除测例 ${name}`);
  } catch (e) {
    alert('删除失败：' + e.message);
  }
}

/* ==================== 可视化对拍实验室 ==================== */

const DP_KEYS = ['my', 'brute', 'gen'];
const DP_STORE = { my: 'oj_dp_my', brute: 'oj_dp_brute', gen: 'oj_dp_gen' };
let dpSaveTimer = null;

function initDuipaiEditors() {
  for (const key of DP_KEYS) {
    dpEditors[key] = new CodeEditor({
      textarea: `#code-dp-${key}`,
      gutter: `#gutter-dp-${key}`,
      current: `#curline-dp-${key}`,
      highlight: `#hl-dp-${key}`,
      template: key === 'gen' ? 'py' : 'cpp',
      onChange: () => scheduleDuipaiSave(),
      onSave: () => saveDuipaiDraft(false),
    });
  }
}

function saveDuipaiDraft(silent) {
  for (const key of DP_KEYS) {
    try { localStorage.setItem(DP_STORE[key], dpEditors[key].value); } catch (e) { /* 忽略 */ }
  }
  try {
    localStorage.setItem('oj_dp_opts', JSON.stringify({
      count: $('#dp-count').value,
      tl: $('#dp-tl').value,
      seed: $('#dp-seed').value,
    }));
  } catch (e) { /* 忽略 */ }
  if (!silent) flashSaveHint('对拍草稿已保存 ' + fmtClock(Date.now() / 1000).slice(11));
}

function scheduleDuipaiSave() {
  clearTimeout(dpSaveTimer);
  dpSaveTimer = setTimeout(() => saveDuipaiDraft(true), 400);
}

function loadDuipaiDraft() {
  for (const key of DP_KEYS) {
    let text = '';
    try { text = localStorage.getItem(DP_STORE[key]) || ''; } catch (e) { /* 忽略 */ }
    dpEditors[key].setValue(text, true);
  }
  try {
    const opts = JSON.parse(localStorage.getItem('oj_dp_opts') || '{}');
    if (opts.count) $('#dp-count').value = opts.count;
    if (opts.tl) $('#dp-tl').value = opts.tl;
    if (opts.seed) $('#dp-seed').value = opts.seed;
  } catch (e) { /* 忽略 */ }
}

function renderDuipaiProblems() {
  const sel = $('#dp-problem');
  const prev = sel.value;
  sel.textContent = '';
  if (!state.problems.length) {
    sel.append(h('option', { value: '' }, '（problems/ 下没有题目）'));
    return;
  }
  for (const p of state.problems) {
    sel.append(h('option', { value: p.id }, `${p.id} · ${p.tests} 例`));
  }
  if (prev && state.problems.some((p) => p.id === prev)) sel.value = prev;
}

async function enterDuipai() {
  show('duipai');
  try {
    if (!state.problems.length) await loadProblems();
  } catch (e) {
    $('#dp-result').textContent = '无法连接后端：' + e.message;
    return;
  }
  renderDuipaiProblems();
  if (!state.duipaiLoaded) {
    loadDuipaiDraft();
    state.duipaiLoaded = true;
  }
  renderDuipaiResult(state.duipaiResult);
}

async function loadDuipaiDemo() {
  try {
    const data = await api('/api/duipai/demo');
    dpEditors.my.setValue(data.my_code);
    dpEditors.brute.setValue(data.brute_code);
    dpEditors.gen.setValue(data.gen_code);
    $('#dp-count').value = 50;
    $('#dp-tl').value = 2;
    $('#dp-seed').value = 20260101;
    if (data.problem_id && state.problems.some((p) => p.id === data.problem_id)) {
      $('#dp-problem').value = data.problem_id;
    }
    saveDuipaiDraft(true);
    state.duipaiResult = null;
    renderDuipaiResult(null);
    flashSaveHint('已载入 demo-sum 示例');
  } catch (e) {
    alert('载入示例失败：' + e.message);
  }
}

async function runDuipai() {
  if (state.duipaiBusy) return;
  const my = dpEditors.my.value;
  const brute = dpEditors.brute.value;
  const gen = dpEditors.gen.value;
  if (!my.trim() || !brute.trim() || !gen.trim()) {
    alert('三份代码都要填：我的程序 / 暴力对照 / 数据生成器');
    return;
  }
  const count = parseInt($('#dp-count').value, 10);
  const tl = parseFloat($('#dp-tl').value);
  const seed = parseInt($('#dp-seed').value, 10);
  if (!(count >= 1 && count <= 200)) { alert('组数必须在 1 到 200 之间'); return; }
  if (!(tl > 0)) { alert('单次时限必须大于 0'); return; }
  if (!Number.isFinite(seed)) { alert('起始种子必须是整数'); return; }

  state.duipaiBusy = true;
  const btn = $('#btn-dp-run');
  const box = $('#dp-result');
  btn.disabled = true;
  box.textContent = '';
  box.append(h('p', { class: 'muted' }, '编译两份程序并逐组对拍中…'));
  try {
    const data = await api('/api/duipai/run', {
      method: 'POST',
      body: JSON.stringify(Object.assign(
        { my_code: my, brute_code: brute, gen_code: gen, count, time_limit: tl, seed },
        readCompileOptions())),
    });
    state.duipaiResult = data;
    renderDuipaiResult(data);
  } catch (e) {
    state.duipaiResult = null;
    box.textContent = '';
    box.append(h('p', { class: 'v-wa' }, '对拍失败：' + e.message));
  } finally {
    state.duipaiBusy = false;
    btn.disabled = false;
  }
}

function dpStatusBadge(status, returncode) {
  const bad = status === 'TLE' || status === 'ERROR' || returncode !== 0;
  const label = status === 'TLE' ? 'TLE' : (bad ? 'RE' : 'OK');
  return h('span', { class: 'badge ' + (bad ? verdictClass(label) : 'v-ac') }, label);
}

function renderDuipaiResult(data) {
  const box = $('#dp-result');
  box.textContent = '';
  if (!data) {
    box.append(h('p', { class: 'muted' },
      '还没有对拍记录。填好三份代码后点「开始对拍」，或先点「一键载入 demo-sum 示例」。'));
    return;
  }

  const comp = data.compile || {};
  for (const [key, label] of [['my', '我的程序'], ['brute', '暴力对照']]) {
    const c = comp[key];
    if (c && !c.ok) {
      box.append(h('div', { class: 'run-head' },
        h('span', { class: 'badge v-ce' }, 'CE'),
        h('span', { class: 'muted small' }, `${label}编译失败 · ${Number(c.seconds || 0).toFixed(2)} s`)));
      box.append(h('pre', { class: 'compile-output' }, c.output || '（g++ 没有输出）'));
    }
  }
  if (data.stage === 'compile') return;

  const found = !!data.found;
  const headline = found ? '抓到反例' : (data.stopped === 'timeout' ? '超时中止' : '全部一致');
  box.append(h('div', { class: 'result-summary' },
    h('span', { class: 'verdict-big ' + (found ? 'v-wa' : 'v-ac') }, headline),
    h('div', { class: 'summary-stats' },
      stat('总组数', data.count),
      stat('已跑', data.ran),
      stat('通过', data.passed),
      stat('跳过', data.skipped),
      stat('耗时', Number(data.seconds || 0).toFixed(2) + ' s'))));

  if (data.stopped === 'timeout') {
    box.append(h('p', { class: 'v-tle' }, '整场对拍超过 180 秒，已提前停止（剩余组数未跑）。'));
  }

  const rounds = data.rounds || [];
  if (rounds.length) {
    const strip = h('div', { class: 'test-matrix' });
    for (const r of rounds) {
      strip.append(h('div', { class: 'test-chip', title: r.reason || '' },
        h('span', { class: 'chip-idx' }, '#' + r.i),
        h('span', { class: 'badge ' + (r.verdict === 'SKIP' ? 'v-none' : verdictClass(r.verdict)) },
          r.verdict === 'SKIP' ? '跳过' : r.verdict),
        h('span', { class: 'chip-meta' }, 'seed ' + r.seed),
        h('span', { class: 'chip-meta' }, fmtMs(r.seconds))));
    }
    box.append(strip);
  }

  if (found && data.counterexample) renderCounterexample(box, data.counterexample);
}

function renderCounterexample(box, ce) {
  box.append(h('div', { class: 'detail-head' },
    h('span', { class: 'badge ' + verdictClass(ce.verdict) }, ce.verdict),
    h('span', { class: 'meta' }, ce.reason || ''),
    h('span', { class: 'meta' }, `第 ${ce.iteration} 组 · 种子 ${ce.seed}`),
    h('span', { class: 'meta' }, `我的程序 ${fmtMs(ce.my_seconds)} · 暴力 ${fmtMs(ce.brute_seconds)}`)));

  const action = h('div', { class: 'dp-action' });
  if (ce.case) {
    const btn = h('button', {
      class: 'primary',
      onclick: () => addCaseToProblem(ce, btn),
    }, '一键把这组反例加入当前题目的测试集');
    action.append(btn);
    action.append(h('span', { class: 'muted small' },
      '标准答案取暴力程序的输出，沉淀后可直接用「单题练习」回归验证。'));
  } else {
    action.append(h('span', { class: 'muted small' }, '反例超过 1MB，无法自动沉淀成测例。'));
  }
  box.append(action);

  box.append(fold('反例输入' + (ce.input_truncated ? '（超过 64KB 已截断）' : ''), ce.input, true));

  if (ce.diff_context) {
    box.append(buildDiffView({
      diff: {
        line: ce.diff_context.line,
        radius: ce.diff_context.radius,
        expected_context: ce.diff_context.brute_context,
        actual_context: ce.diff_context.my_context,
      },
    }, { expectedLabel: '暴力输出（标准答案）', actualLabel: '我的输出' }));
  }

  const io = h('div', { class: 'dp-io' });
  for (const [label, out, err, rc, status] of [
    ['我的程序', ce.my_output, ce.my_stderr, ce.my_returncode, ce.my_status],
    ['暴力对照', ce.brute_output, ce.brute_stderr, ce.brute_returncode, ce.brute_status],
  ]) {
    io.append(h('div', { class: 'dp-io-col' },
      h('div', { class: 'detail-head' },
        h('span', { class: 'meta' }, label),
        dpStatusBadge(status, rc),
        h('span', { class: 'meta' }, `退出码 ${rc == null ? '—' : rc}`)),
      fold('stdout', out, false),
      err ? fold('stderr', err, true) : null));
  }
  box.append(io);
}

async function addCaseToProblem(ce, btn) {
  const pid = $('#dp-problem').value;
  if (!pid) { alert('先在「反例沉淀到」里选一道题'); return; }
  btn.disabled = true;
  try {
    const data = await api(`/api/problems/${encodeURIComponent(pid)}/add_case`, {
      method: 'POST',
      body: JSON.stringify({ input: ce.case.input, output: ce.case.output }),
    });
    btn.replaceWith(h('span', { class: 'v-ac' },
      `已加入 ${data.problem.id} 的测例 ${data.case.name}（该题现有 ${data.problem.tests} 组测例）`));
    await loadProblems();
    renderDuipaiProblems();
    renderPracticeList();
    flashSaveHint('反例已沉淀为测例');
  } catch (e) {
    btn.disabled = false;
    alert('加入失败：' + e.message);
  }
}

/* ==================== 机试复盘仪表盘（纯 SVG） ==================== */

const SVG_NS = 'http://www.w3.org/2000/svg';
const VERDICTS = ['AC', 'WA', 'TLE', 'RE', 'CE'];
const DOT_CLASS = { AC: 'ac', WA: 'wa', TLE: 'tle', RE: 're', CE: 'ce' };

function svgEl(tag, attrs, ...kids) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === false || value == null) continue;
    node.setAttribute(key, String(value));
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    node.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return node;
}

function contestSpan(contest, subs) {
  const planned = Math.max(0, (contest.end_time || 0) - (contest.start_time || 0));
  const last = subs.length ? Math.max(...subs.map((s) => s.offset_seconds || 0)) : 0;
  return Math.max(planned, last, 60);
}

function fmtSpan(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  return s < 60 ? `${s}s` : `${Math.round(s / 60)}′`;
}

function laneStats(contest) {
  const subs = contest.submissions || [];
  return (contest.problem_ids || []).map((pid) => {
    const mine = subs.filter((s) => s.problem_id === pid);
    if (!mine.length) return { pid, mine, stall: 0, first: 0, settle: 0 };
    const first = mine[0].offset_seconds || 0;
    const ac = mine.find((s) => s.verdict === 'AC');
    const settle = ac ? (ac.offset_seconds || 0) : (mine[mine.length - 1].offset_seconds || 0);
    return { pid, mine, first, settle, stall: Math.max(0, settle - first), ac: !!ac };
  });
}

function buildTimelineSvg(contest, lanes) {
  const W = 980, LEFT = 132, RIGHT = 118, TOP = 44, LANE = 46, AXIS = 30;
  const subs = contest.submissions || [];
  const span = contestSpan(contest, subs);
  const plotW = W - LEFT - RIGHT;
  const H = TOP + lanes.length * LANE + AXIS;
  const x = (sec) => LEFT + (Math.min(Math.max(sec, 0), span) / span) * plotW;

  const root = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`, class: 'rv-svg', role: 'img',
    'aria-label': '机试提交时间轴',
  });

  const legend = svgEl('g', {});
  VERDICTS.forEach((v, i) => {
    const lx = LEFT + i * 74;
    legend.append(svgEl('circle', { cx: lx, cy: 14, r: 5, class: 'rv-dot ' + DOT_CLASS[v] }));
    legend.append(svgEl('text', { x: lx + 10, y: 18, class: 'rv-tick-text' }, v));
  });
  legend.append(svgEl('text', { x: W - 8, y: 18, class: 'rv-tick-text', 'text-anchor': 'end' },
    '横轴：比赛第几分钟'));
  root.append(legend);

  const totalMin = Math.ceil(span / 60);
  const step = totalMin <= 12 ? 1 : totalMin <= 30 ? 5 : totalMin <= 90 ? 10
    : totalMin <= 240 ? 30 : 60;
  for (let m = 0; m <= totalMin; m += step) {
    const px = x(m * 60);
    root.append(svgEl('line', { x1: px, y1: TOP - 10, x2: px, y2: H - AXIS, class: 'rv-grid' }));
    root.append(svgEl('text', { x: px, y: H - AXIS + 18, class: 'rv-tick-text', 'text-anchor': 'middle' },
      `${m}′`));
  }

  const worst = lanes.reduce((acc, l) => (l.mine.length && (!acc || l.stall > acc.stall) ? l : acc), null);

  lanes.forEach((lane, idx) => {
    const cy = TOP + idx * LANE + LANE / 2;
    root.append(svgEl('text', { x: 8, y: cy + 4, class: 'rv-label' }, lane.pid));
    root.append(svgEl('line', { x1: LEFT, y1: cy, x2: LEFT + plotW, y2: cy, class: 'rv-lane' }));
    if (!lane.mine.length) {
      root.append(svgEl('text', { x: LEFT + 8, y: cy + 4, class: 'rv-tick-text' }, '未提交'));
      return;
    }
    root.append(svgEl('rect', {
      x: x(lane.first), y: cy - 10, rx: 4,
      width: Math.max(2, x(lane.settle) - x(lane.first)), height: 20,
      class: 'rv-span',
    }));
    for (const s of lane.mine) {
      const dot = svgEl('circle', {
        cx: x(s.offset_seconds || 0), cy, r: 6,
        class: 'rv-dot ' + (DOT_CLASS[s.verdict] || 'none'),
      });
      dot.append(svgEl('title', {},
        `提交 #${s.id} · ${s.verdict} · 第 ${Math.floor((s.offset_seconds || 0) / 60)} 分钟 · `
        + `${s.passed}/${s.total} 测例`));
      root.append(dot);
    }
    const isWorst = worst === lane && lane.stall > 0;
    root.append(svgEl('text', {
      x: LEFT + plotW + 10, y: cy + 4,
      class: isWorst ? 'rv-stuck' : 'rv-tick-text',
    }, `${lane.mine.length} 次 · 卡 ${fmtSpan(lane.stall)}${isWorst ? ' ← 最久' : ''}`));
  });

  return root;
}

function buildBarPanel(x0, title, rows, total, classOf) {
  const BAR_W = 210, LABEL_W = 128, ROW = 24;
  const g = svgEl('g', {});
  g.append(svgEl('text', { x: x0, y: 14, class: 'rv-title' }, title));
  const max = Math.max(1, ...rows.map((r) => r[1]));
  rows.forEach(([label, count], i) => {
    const y = 28 + i * ROW;
    g.append(svgEl('text', { x: x0, y: y + 13, class: 'rv-label' }, label));
    g.append(svgEl('rect', {
      x: x0 + LABEL_W, y: y + 2, rx: 3,
      width: count ? Math.max(3, (count / max) * BAR_W) : 0, height: 14,
      class: 'rv-bar ' + classOf(label),
    }));
    const pct = total ? `（${Math.round((count / total) * 100)}%）` : '';
    g.append(svgEl('text', { x: x0 + LABEL_W + BAR_W + 8, y: y + 13, class: 'rv-tick-text' },
      `${count} 次${pct}`));
  });
  return g;
}

function buildDistributionSvg(subs) {
  const counts = {};
  for (const v of VERDICTS) counts[v] = 0;
  for (const s of subs) counts[s.verdict] = (counts[s.verdict] || 0) + 1;
  const verdictRows = VERDICTS.map((v) => [v, counts[v]]);

  const reasons = {};
  for (const s of subs) {
    if (s.verdict === 'AC') continue;
    const key = s.manual_reason ? `${s.manual_reason}（手动）` : (s.auto_reason || '未标注');
    reasons[key] = (reasons[key] || 0) + 1;
  }
  const reasonRows = Object.entries(reasons)
    .sort((a, b) => (b[1] - a[1]) || a[0].localeCompare(b[0]))
    .slice(0, 6);
  const failed = subs.filter((s) => s.verdict !== 'AC').length;

  const W = 980;
  const rows = Math.max(verdictRows.length, reasonRows.length, 1);
  const H = 28 + rows * 24 + 10;
  const root = svgEl('svg', {
    viewBox: `0 0 ${W} ${H}`, class: 'rv-svg', role: 'img',
    'aria-label': '结果与错因分布',
  });
  root.append(buildBarPanel(0, '结果分布', verdictRows, subs.length,
    (label) => DOT_CLASS[label] || 'none'));
  root.append(buildBarPanel(500, '错因分布（手动标注优先）',
    reasonRows.length ? reasonRows : [['（没有失败提交）', 0]], failed,
    () => 'reason'));
  return { svg: root, reasonRows, failed };
}

function renderReviewDashboard(contest) {
  const box = $('#review-dashboard');
  if (!box) return;
  box.textContent = '';
  if (!contest) return;
  const subs = contest.submissions || [];
  const lanes = laneStats(contest);

  const timeline = h('div', { class: 'rv-card' },
    h('h3', {}, '机试提交时间轴'),
    h('p', { class: 'muted small' },
      '每个点是一次提交：绿 AC / 红 WA / 橙 TLE / 紫 RE / 黄 CE；'
      + '色带是这道题从首次提交到首次 AC（未 AC 则到最后一次提交）的卡壳时长。'),
    buildTimelineSvg(contest, lanes));

  const dist = buildDistributionSvg(subs);
  const worst = lanes.reduce((acc, l) => (l.mine.length && (!acc || l.stall > acc.stall) ? l : acc), null);
  const notes = [];
  if (worst && worst.stall > 0) {
    notes.push(`卡最久：${worst.pid}（${fmtSpan(worst.stall)} 没出 AC）`);
  }
  if (dist.reasonRows.length) {
    notes.push(`头号错因：${dist.reasonRows[0][0]}（${dist.reasonRows[0][1]} 次）`);
  }
  if (notes.length) timeline.append(h('p', { class: 'rv-note' }, notes.join(' · ')));

  box.append(timeline);
  box.append(h('div', { class: 'rv-card' },
    h('h3', {}, '结果与错因分布'),
    h('p', { class: 'muted small' }, '左边是每次提交的结果类型，右边是失败提交的错因（手动标注优先于自动判定）。'),
    dist.svg));
}

/* ==================== 机试模式 ==================== */

function renderProblems() {
  const box = $('#problem-list');
  box.textContent = '';
  if (!state.problems.length) {
    box.append(h('p', { class: 'muted' },
      'problems/ 下还没有题目，先到「单题练习」新建，或运行 python new_problem.py <题号>'));
  }
  for (const p of state.problems) {
    const input = h('input', { type: 'checkbox', value: p.id });
    input.addEventListener('change', updatePickCount);
    box.append(h('label', { class: 'prob-card' },
      input,
      h('div', { class: 'prob-main' },
        h('div', { class: 'prob-id' }, p.id),
        h('div', { class: 'prob-title' }, p.title)),
      h('div', { class: 'prob-meta' }, `${p.tests} 个测例 · 时限 ${p.time_limit}s`)));
  }
  updatePickCount();
}

function updatePickCount() {
  const n = $$('#problem-list input:checked').length;
  $('#pick-count').textContent = n === 3 ? '已选 3 题（标准配置）'
    : `已选 ${n} 题${n < 3 ? '（标准机试为 3 题）' : ''}`;
}

function renderContests(list) {
  const box = $('#contest-list');
  box.textContent = '';
  if (!list.length) {
    box.append(h('p', { class: 'muted' }, '还没有比赛记录。'));
    return;
  }
  const rows = list.map((c) => {
    const running = c.status === 'running';
    const allAc = c.ac_count === c.problem_ids.length;
    return h('tr', {},
      h('td', {}, c.id),
      h('td', {}, fmtClock(c.start_time)),
      h('td', {}, h('span', { class: 'badge ' + (running ? 'v-tle' : (allAc ? 'v-ac' : 'v-wa')) },
        running ? '进行中' : '已结束')),
      h('td', {}, `${c.ac_count}/${c.problem_ids.length}`),
      h('td', {}, String(c.submissions)),
      h('td', {}, h('button', { class: 'link', onclick: () => openContest(c.id) },
        running ? '继续' : '查看复盘')));
  });
  box.append(h('table', { class: 'table' },
    h('thead', {}, h('tr', {}, ['编号', '开始时间', '状态', '通过', '提交', ''].map((t) => h('th', { text: t })))),
    h('tbody', {}, rows)));
}

async function loadSetup() {
  try {
    const [p, c] = await Promise.all([api('/api/problems'), api('/api/contests')]);
    state.problems = p.problems || [];
    state.manualReasons = p.manual_reasons || [];
    renderProblems();
    renderContests(c.contests || []);
  } catch (e) {
    alert('无法连接后端：' + e.message);
  }
  show('setup');
}

async function startContest() {
  const ids = $$('#problem-list input:checked').map((i) => i.value);
  if (!ids.length) return alert('至少选择 1 道题');
  const minutes = parseFloat($('#duration').value);
  if (!(minutes > 0)) return alert('请输入有效的时长（分钟）');
  $('#btn-start').disabled = true;
  try {
    const data = await api('/api/contests', {
      method: 'POST',
      body: JSON.stringify({ problem_ids: ids, duration_minutes: minutes }),
    });
    setContest(data.contest);
    state.activePid = state.contest.problem_ids[0];
    enterContest();
  } catch (e) {
    alert('开始失败：' + e.message);
  } finally {
    $('#btn-start').disabled = false;
  }
}

function setContest(c) {
  state.contest = c;
  state.clockOffset = c.server_now - Date.now() / 1000;
  try { localStorage.setItem('oj_contest_id', c.id); } catch (e) { /* 忽略 */ }
}

async function openContest(id, quiet = false) {
  try {
    const data = await api('/api/contests/' + encodeURIComponent(id));
    setContest(data.contest);
    if (!state.contest.problem_ids.includes(state.activePid)) {
      state.activePid = state.contest.problem_ids[0];
    }
    if (state.contest.status === 'running') enterContest();
    else await showReview('');
    return true;
  } catch (e) {
    if (!quiet) alert('打开失败：' + e.message);
    return false;
  }
}

function enterContest() {
  show('contest');
  renderTabs();
  renderActive();
  startTimer();
}

function renderTabs() {
  const nav = $('#tabs');
  nav.textContent = '';
  for (const p of state.contest.problems) {
    const s = state.contest.summary[p.id];
    const label = s.ac ? 'AC' : (s.submissions ? s.final_verdict : '未提交');
    nav.append(h('button', {
      class: 'tab' + (p.id === state.activePid ? ' active' : ''),
      onclick: () => switchProblem(p.id),
    },
      h('span', { class: 'tab-id' }, p.id),
      h('span', { class: 'badge ' + verdictClass(s.ac ? 'AC' : s.final_verdict) }, label),
      h('span', { class: 'tab-count' }, `${s.submissions} 次提交`)));
  }
}

function switchProblem(pid) {
  if (pid === state.activePid) return;
  saveContestDraft(true);
  state.activePid = pid;
  renderTabs();
  renderActive();
}

async function renderActive() {
  const pid = state.activePid;
  const info = state.contest.problems.find((p) => p.id === pid);
  $('#active-title').textContent = info
    ? `${info.id} · ${info.title} · 时限 ${info.time_limit}s` : pid;

  let draft = '';
  try { draft = localStorage.getItem(contestCodeKey(pid)) || ''; } catch (e) { /* 忽略 */ }
  contestEditor.setValue(draft, { silent: true });
  contestEditor.setMarkers({});
  if (contestEditor.onPunctCheck) contestEditor.onPunctCheck();

  const running = state.contest.status === 'running';
  $('#btn-submit').disabled = !running;
  contestEditor.ta.readOnly = !running;
  $('#run-result-contest').textContent = '';
  $('#statement').scrollTop = 0;
  renderHistory();
  renderSubmission($('#result'), latestSubmission(pid), { full: false });
  setPlaceholder($('#statement'), '题面加载中…', 'muted');
  try {
    const data = await api(`/api/problems/${encodeURIComponent(pid)}/statement`);
    if (state.activePid === pid) renderMarkdownInto($('#statement'), data.statement);
  } catch (e) {
    if (state.activePid === pid) $('#statement').textContent = '题面加载失败：' + e.message;
  }
}

function latestSubmission(pid) {
  if (!state.contest) return null;
  const mine = state.contest.submissions.filter((s) => s.problem_id === pid);
  return mine.length ? mine[mine.length - 1] : null;
}

function renderHistory() {
  const box = $('#history');
  box.textContent = '';
  const mine = state.contest.submissions.filter((s) => s.problem_id === state.activePid);
  if (!mine.length) {
    box.append(h('p', { class: 'muted' }, '暂无提交。'));
    return;
  }
  const rows = mine.slice().reverse().map((s) => {
    const select = h('select', { class: 'reason-select' },
      h('option', { value: '' }, `自动：${s.auto_reason || '—'}`),
      state.manualReasons.map((r) => {
        const opt = h('option', { value: r }, r);
        if (s.manual_reason === r) opt.selected = true;
        return opt;
      }));
    if (s.verdict === 'AC') {
      select.disabled = true;
    } else {
      select.addEventListener('change', () => tagSubmission(s.id, select.value));
    }
    return h('tr', {},
      h('td', {}, '#' + s.id),
      h('td', {}, fmtDur(s.offset_seconds)),
      h('td', {}, h('span', { class: 'badge ' + verdictClass(s.verdict) }, s.verdict)),
      h('td', {}, `${s.passed}/${s.total}`),
      h('td', {}, select),
      h('td', {}, h('button', { class: 'link', onclick: () => viewCode(s.id) }, '查看代码')));
  });
  box.append(h('table', { class: 'table' },
    h('thead', {}, h('tr', {}, ['#', '时间', '结果', '测例', '原因', ''].map((t) => h('th', { text: t })))),
    h('tbody', {}, rows)));
}

async function contestSubmit() {
  if (state.submitting || !state.contest) return;
  if (state.contest.status !== 'running') { alert('比赛已结束，不能再提交'); return; }
  const pid = state.activePid;
  const code = contestEditor.value;
  if (!code.trim()) { alert('代码是空的'); return; }
  state.submitting = true;
  $('#btn-submit').disabled = true;
  focusResultTab('contest');
  saveContestDraft(true);
  $('#result').textContent = '';
  $('#result').append(h('p', { class: 'muted' }, '评测中…'));
  try {
    const data = await api(`/api/contests/${encodeURIComponent(state.contest.id)}/submit`, {
      method: 'POST',
      body: JSON.stringify(Object.assign({ problem_id: pid, code }, readCompileOptions())),
    });
    setContest(data.contest);
    applyCompileMarkers(contestEditor, data.submission);
    renderTabs();
    renderHistory();
    renderSubmission($('#result'), data.submission, { full: false });
  } catch (e) {
    alert('提交失败：' + e.message);
    try {
      const fresh = await api('/api/contests/' + encodeURIComponent(state.contest.id));
      setContest(fresh.contest);
      if (state.contest.status !== 'running') {
        state.submitting = false;
        await showReview('比赛已结束。');
        return;
      }
      renderTabs();
      renderHistory();
      renderSubmission($('#result'), latestSubmission(pid), { full: false });
    } catch (e2) { /* 保持现状 */ }
  } finally {
    state.submitting = false;
    $('#btn-submit').disabled = !state.contest || state.contest.status !== 'running';
  }
}

async function tagSubmission(sid, reason) {
  try {
    const data = await api(`/api/contests/${encodeURIComponent(state.contest.id)}/tag`, {
      method: 'POST',
      body: JSON.stringify({ submission_id: sid, reason: reason || null }),
    });
    setContest(data.contest);
    renderHistory();
  } catch (e) {
    alert('标注失败：' + e.message);
  }
}

async function viewCode(sid) {
  try {
    const data = await api(`/api/contests/${encodeURIComponent(state.contest.id)}/submissions/${sid}`);
    showCodeModal(
      `提交 #${sid} · ${data.submission.verdict} · ${fmtDur(data.submission.offset_seconds)}`,
      data.code);
  } catch (e) {
    alert('读取失败：' + e.message);
  }
}

function showCodeModal(title, code) {
  $('#modal-title').textContent = title;
  $('#modal-code').textContent = code;
  $('#modal').hidden = false;
}

/* ==================== 计时与结束 ==================== */

function serverNow() {
  return Date.now() / 1000 + state.clockOffset;
}

function stopTimer() {
  if (state.timerId) {
    clearInterval(state.timerId);
    state.timerId = null;
  }
}

function startTimer() {
  stopTimer();
  tick();
  state.timerId = setInterval(tick, 1000);
}

function tick() {
  if (!state.contest) return;
  const remain = state.contest.end_time - serverNow();
  if (remain <= 0) {
    $('#clock').textContent = '0:00:00';
    $('#clock').classList.add('urgent');
    if (state.contest.status === 'running' && !state.finishing) {
      state.finishing = true;
      finishContest('时间到，已自动结束并生成复盘。');
    }
    return;
  }
  $('#clock').textContent = fmtDur(remain);
  $('#clock').classList.toggle('urgent', remain <= 300);
}

async function finishContest(note) {
  stopTimer();
  try {
    await api(`/api/contests/${encodeURIComponent(state.contest.id)}/finish`, {
      method: 'POST', body: '{}',
    });
  } catch (e) {
    alert('结束失败：' + e.message);
  } finally {
    state.finishing = false;
  }
  await showReview(note || '');
}

async function showReview(note) {
  stopTimer();
  try {
    const data = await api(`/api/contests/${encodeURIComponent(state.contest.id)}/review`);
    setContest(data.contest);
    state.reviewMarkdown = data.markdown || '';
    const reviewBox = $('#review');
    reviewBox.textContent = '';
    if (note) reviewBox.append(h('p', { class: 'v-tle' }, note));
    reviewBox.append(renderMarkdown(state.reviewMarkdown || '（没有复盘内容）'));
    $('#review-path').textContent = data.path ? '已保存到 ' + data.path : '';
    renderReviewDashboard(state.contest);
  } catch (e) {
    alert('读取复盘失败：' + e.message);
  }
  show('review');
}

function downloadReview() {
  const blob = new Blob([state.reviewMarkdown], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = h('a', { href: url, download: `review_${state.contest ? state.contest.id : 'contest'}.md` });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ==================== 分栏拖拽 / 底部控制台 / 分屏模式 / 快捷键 ==================== */

function readStore(key, fallback) {
  try {
    const v = localStorage.getItem(key);
    return v == null ? fallback : v;
  } catch (e) {
    return fallback;
  }
}

function writeStore(key, value) {
  try { localStorage.setItem(key, String(value)); } catch (e) { /* 忽略 */ }
}

function dropStore(key) {
  try { localStorage.removeItem(key); } catch (e) { /* 忽略 */ }
}

const NARROW_MAX = 1100;
const LAYOUT_KEY = 'oj_layout';
const LAYOUTS = ['all', 'focus', 'statement'];
const CONSOLE_TABS = ['stdin', 'result', 'history'];
const DEFAULT_EDITOR_RATIO = 0.45;

const isNarrow = () => window.innerWidth <= NARROW_MAX;

function allEditors() {
  return [practiceEditor, contestEditor,
    dpEditors.my, dpEditors.brute, dpEditors.gen].filter(Boolean);
}

// 拖拽分隔条、折叠题面、切 Tab 之后都要重新量一次行高并同步覆盖层
function remeasureEditors() {
  for (const ed of allEditors()) { ed.measure(); ed.refresh(); }
}

function syncTopbarHeight() {
  const bar = document.querySelector('.topbar');
  if (!bar) return;
  document.documentElement.style.setProperty('--topbar-h', bar.offsetHeight + 'px');
}

function initEditorResizeObserver() {
  if (typeof ResizeObserver !== 'function') return;
  const ro = new ResizeObserver(() => remeasureEditors());
  for (const el of $$('.editor')) ro.observe(el);
}

/* ---------- 左右分隔条（题面 | 编码区） ---------- */

function initSplitter(containerSel, splitterSel, storageKey) {
  const container = $(containerSel);
  const splitter = $(splitterSel);
  if (!container || !splitter) return;

  const apply = (pct) => {
    container.style.gridTemplateColumns = `minmax(0, ${pct}fr) 6px minmax(0, ${100 - pct}fr)`;
  };
  const saved = parseFloat(readStore(storageKey, ''));
  if (saved >= 20 && saved <= 80) apply(saved);

  let dragging = false;
  let lastPct = null;
  splitter.addEventListener('mousedown', (e) => {
    dragging = true;
    e.preventDefault();
    splitter.classList.add('dragging');
    document.body.style.cursor = 'col-resize';
  });
  window.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const rect = container.getBoundingClientRect();
    if (!rect.width) return;
    lastPct = Math.min(75, Math.max(25, ((e.clientX - rect.left) / rect.width) * 100));
    apply(lastPct);
    remeasureEditors();
  });
  window.addEventListener('mouseup', () => {
    if (!dragging) return;
    dragging = false;
    splitter.classList.remove('dragging');
    document.body.style.cursor = '';
    if (lastPct != null) writeStore(storageKey, Math.round(lastPct));
    remeasureEditors();
  });
  splitter.addEventListener('dblclick', () => {
    container.style.gridTemplateColumns = '';
    dropStore(storageKey);
    remeasureEditors();
  });
}

/* ---------- 上下分隔条（编辑器 | 底部控制台） ---------- */

// 代码区高度按「占编码区高度的比例」存，窗口变矮 / 半屏时不用重新拖
function initRowResizer(scope) {
  const work = $('#' + scope + '-work');
  const bar = $('#' + scope + '-hsplitter');
  if (!work || !bar) return;

  const key = 'oj_editor_ratio_' + scope;
  const editor = work.querySelector('.editor');
  const total = () => work.getBoundingClientRect().height || (window.innerHeight - 90);
  const clampPx = (px) => {
    const t = total();
    return Math.round(Math.max(140, Math.min(px, Math.max(140, t - 180))));
  };

  let ratio = parseFloat(readStore(key, ''));
  if (!Number.isFinite(ratio) || ratio < 0.2 || ratio > 0.85) ratio = DEFAULT_EDITOR_RATIO;

  const applyRatio = () => work.style.setProperty('--editor-h', clampPx(ratio * total()) + 'px');
  applyRatio();
  if (typeof ResizeObserver === 'function') new ResizeObserver(applyRatio).observe(work);
  window.addEventListener('resize', applyRatio);

  let dragging = false;
  let startY = 0;
  let startH = 0;
  bar.addEventListener('mousedown', (e) => {
    dragging = true;
    startY = e.clientY;
    startH = editor ? editor.getBoundingClientRect().height : ratio * total();
    bar.classList.add('dragging');
    document.body.style.cursor = 'row-resize';
    e.preventDefault();
  });
  window.addEventListener('mousemove', (e) => {
    if (!dragging) return;
    const t = total();
    if (!t) return;
    ratio = Math.min(0.85, Math.max(0.2, (startH + (e.clientY - startY)) / t));
    applyRatio();
    remeasureEditors();
  });
  window.addEventListener('mouseup', () => {
    if (!dragging) return;
    dragging = false;
    bar.classList.remove('dragging');
    document.body.style.cursor = '';
    writeStore(key, ratio.toFixed(3));
    remeasureEditors();
  });
  bar.addEventListener('dblclick', () => {
    ratio = DEFAULT_EDITOR_RATIO;
    dropStore(key);
    applyRatio();
    remeasureEditors();
  });
}

/* ---------- 底部控制台：Tab + 折叠 + 判题徽章 ---------- */

function consoleOf(scope) { return $('#' + scope + '-console'); }

function setConsoleTab(scope, tab, silent) {
  if (!CONSOLE_TABS.includes(tab)) return;
  const box = consoleOf(scope);
  if (!box) return;
  for (const btn of box.querySelectorAll('.console-tab')) {
    const on = btn.dataset.tab === tab;
    btn.classList.toggle('active', on);
    btn.setAttribute('aria-selected', on ? 'true' : 'false');
  }
  for (const pane of box.querySelectorAll('.console-pane')) {
    pane.hidden = pane.dataset.pane !== tab;
  }
  if (!silent) writeStore('oj_console_tab_' + scope, tab);
  remeasureEditors();
}

function setConsoleCollapsed(scope, collapsed, silent) {
  const box = consoleOf(scope);
  if (!box) return;
  const on = !!collapsed;
  box.classList.toggle('collapsed', on);
  const work = box.closest('.pane--work');
  if (work) work.classList.toggle('console-collapsed', on);
  const btn = box.querySelector('.console-toggle');
  if (btn) {
    btn.textContent = on ? '展开' : '折叠';
    btn.setAttribute('aria-expanded', on ? 'false' : 'true');
  }
  if (!silent) writeStore('oj_console_collapsed_' + scope, on ? '1' : '0');
  remeasureEditors();
}

function toggleConsole(scope) {
  const box = consoleOf(scope);
  if (!box) return;
  setConsoleCollapsed(scope, !box.classList.contains('collapsed'));
}

// 自测运行 / 提交评测时自动展开并切到「评测结果」，免得再手动往下滚
function focusResultTab(scope) {
  setConsoleCollapsed(scope, false);
  setConsoleTab(scope, 'result');
}

// 填入样例时把控制台切回「自测输入」，否则用户看不到数据已经填好
function focusStdinTab(scope) {
  setConsoleCollapsed(scope, false);
  setConsoleTab(scope, 'stdin');
}

function setVerdictDot(scope, verdict) {
  const dot = $('#' + scope + '-verdict-dot');
  if (!dot) return;
  dot.hidden = !verdict;
  dot.className = 'verdict-dot' + (verdict ? ' ' + verdictClass(verdict) : '');
  dot.title = verdict ? '最近一次判题：' + verdict : '';
}

function initConsoles() {
  for (const box of $$('.console')) {
    const scope = box.dataset.scope;
    if (!scope) continue;
    setConsoleCollapsed(scope, readStore('oj_console_collapsed_' + scope, '0') === '1', true);
    const saved = readStore('oj_console_tab_' + scope, 'stdin');
    setConsoleTab(scope, CONSOLE_TABS.includes(saved) ? saved : 'stdin', true);
    for (const btn of box.querySelectorAll('.console-tab')) {
      btn.addEventListener('click', () => setConsoleTab(scope, btn.dataset.tab));
    }
    const toggle = box.querySelector('.console-toggle');
    if (toggle) toggle.addEventListener('click', () => toggleConsole(scope));
  }
}

/* ---------- 分屏模式：all / focus（专注写码）/ statement（仅看题面） ---------- */

let layoutPinned = false;

function currentLayout() {
  const el = $('#practice-split');
  return (el && el.dataset.layout) || 'all';
}

function applyLayout(mode) {
  if (!LAYOUTS.includes(mode)) mode = 'all';
  for (const el of $$('.split')) el.dataset.layout = mode;
  const label = mode === 'focus' ? '展开题面' : (mode === 'statement' ? '去写代码' : '收起题面');
  const tip = mode === 'focus' ? 'Alt+Z 显示题面'
    : (mode === 'statement' ? 'Alt+Z 回到写码' : 'Alt+Z 专注写码（隐藏题面）');
  for (const btn of $$('.stmt-toggle')) {
    btn.textContent = label;
    btn.title = tip;
  }
  for (const btn of $$('.layout-btn')) {
    btn.classList.toggle('active', btn.dataset.layout === mode);
  }
  remeasureEditors();
}

function setLayout(mode, silent) {
  applyLayout(mode);
  if (!silent) {
    layoutPinned = true;
    writeStore(LAYOUT_KEY, mode);
  }
}

function toggleFocusLayout() {
  setLayout(currentLayout() === 'focus' ? 'all' : 'focus');
}

function initLayout() {
  for (const btn of $$('.stmt-toggle')) btn.addEventListener('click', toggleFocusLayout);
  for (const btn of $$('.layout-btn')) {
    btn.addEventListener('click', () => setLayout(btn.dataset.layout));
  }
  const saved = readStore(LAYOUT_KEY, '');
  layoutPinned = LAYOUTS.includes(saved);
  setLayout(layoutPinned ? saved : (isNarrow() ? 'focus' : 'all'), true);
  syncTopbarHeight();
  window.addEventListener('resize', () => {
    syncTopbarHeight();
    if (!layoutPinned) applyLayout(isNarrow() ? 'focus' : 'all');
  });
}

/* ---------- 快捷键提示气泡 ---------- */

function initShortcutHints() {
  const closeAll = () => {
    for (const wrap of $$('.shortcut-hint.open')) wrap.classList.remove('open');
  };
  for (const wrap of $$('.shortcut-hint')) {
    const btn = wrap.querySelector('.shortcut-btn');
    if (!btn) continue;
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const open = wrap.classList.toggle('open');
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  }
  document.addEventListener('click', (e) => {
    for (const wrap of $$('.shortcut-hint.open')) {
      if (!wrap.contains(e.target)) wrap.classList.remove('open');
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeAll();
  });
}

/* ---------- 免挪鼠标快捷键 ---------- */

function activeScope() {
  if (state.mode === 'practice' && !$('#view-practice').hidden) return 'practice';
  if (state.mode === 'contest' && !$('#view-contest').hidden) return 'contest';
  return null;
}

function triggerRun(scope) {
  if (scope === 'contest') runCustom('contest');
  else runCustom('practice');
}

function triggerSubmit(scope) {
  if (scope === 'contest') contestSubmit();
  else practiceSubmit();
}

let lastHotkeyAt = 0;

function initHotkeys() {
  window.addEventListener('keydown', (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    const scope = activeScope();
    if (!scope) return;
    const mod = e.ctrlKey || e.metaKey;
    const code = e.code || '';
    const inCode = !!(e.target && e.target.closest && e.target.closest('.code-area'));

    if (e.altKey && !mod && !e.shiftKey) {
      if (code === 'KeyZ' || e.key === 'z' || e.key === 'Z') {
        e.preventDefault();
        toggleFocusLayout();
        return;
      }
      if (code === 'KeyJ' || e.key === 'j' || e.key === 'J') {
        e.preventDefault();
        toggleConsole(scope);
        return;
      }
      const digit = /^Digit[123]$/.test(code) ? code.slice(5) : (/^[123]$/.test(e.key) ? e.key : '');
      if (digit) {
        e.preventDefault();
        setConsoleCollapsed(scope, false);
        setConsoleTab(scope, CONSOLE_TABS[Number(digit) - 1]);
      }
      return;
    }

    if (e.altKey && e.shiftKey && !mod && (code === 'KeyF' || e.key === 'F' || e.key === 'f')) {
      if (inCode) return;
      e.preventDefault();
      const ed = scope === 'contest' ? contestEditor : practiceEditor;
      if (ed) {
        ed.formatIndent();
        flashSaveHint('已整理缩进');
      }
      return;
    }

    if (!mod || e.altKey) return;
    if (e.key !== 'Enter' && code !== 'Enter' && code !== 'NumpadEnter') return;
    // 编辑器自己已经处理过 Ctrl(+Shift)+Enter，避免重复触发
    if (inCode) return;
    e.preventDefault();
    const now = Date.now();
    if (now - lastHotkeyAt < 250) return;
    lastHotkeyAt = now;
    if (e.shiftKey) triggerSubmit(scope);
    else triggerRun(scope);
  });
}

/* ==================== 文件导入 ==================== */

function importFileTo(editor, input) {
  const file = input.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => editor.setValue(String(reader.result));
  reader.readAsText(file);
  input.value = '';
}

/* ==================== 启动 ==================== */

window.addEventListener('DOMContentLoaded', async () => {
  initTheme();
  try { setAutoPair(localStorage.getItem('oj_autopair') !== '0'); } catch (e) { setAutoPair(true); }

  practiceEditor = new CodeEditor({
    textarea: '#code-practice',
    gutter: '#gutter-practice',
    current: '#curline-practice',
    highlight: '#hl-practice',
    template: 'cpp',
    onChange: () => {
      scheduleDraftSave();
      if (practiceEditor.onPunctCheck) practiceEditor.onPunctCheck();
    },
    onRun: () => runCustom('practice'),
    onSubmit: () => practiceSubmit(),
    onSave: () => { if (state.practicePid) saveDraftNow(state.practicePid, false); },
    onFormat: () => flashSaveHint('已整理缩进'),
  });
  contestEditor = new CodeEditor({
    textarea: '#code-contest',
    gutter: '#gutter-contest',
    current: '#curline-contest',
    highlight: '#hl-contest',
    template: 'cpp',
    onChange: () => {
      scheduleDraftSave();
      if (contestEditor.onPunctCheck) contestEditor.onPunctCheck();
    },
    onRun: () => runCustom('contest'),
    onSubmit: () => contestSubmit(),
    onSave: () => saveContestDraft(false),
    onFormat: () => flashSaveHint('已整理缩进'),
  });
  bindPunctChecker(practiceEditor, $('#punct-hint'), $('#btn-fix-punct'));
  bindPunctChecker(contestEditor, $('#punct-hint-contest'), $('#btn-fix-punct-contest'));
  initDuipaiEditors();

  // 编辑器工具栏：模板 / 自动配对开关
  const tplButtons = [
    ['#btn-tpl-practice', practiceEditor],
    ['#btn-tpl-contest', contestEditor],
    ['#btn-tpl-dp-my', dpEditors.my],
    ['#btn-tpl-dp-brute', dpEditors.brute],
    ['#btn-tpl-dp-gen', dpEditors.gen],
  ];
  for (const [sel, editor] of tplButtons) {
    $(sel).addEventListener('click', () => editor.insertTemplate());
  }

  // 整理缩进 / 复制代码
  for (const [sel, editor] of [['#btn-format-practice', practiceEditor],
    ['#btn-format-contest', contestEditor]]) {
    $(sel).addEventListener('click', () => {
      editor.formatIndent();
      flashSaveHint('已整理缩进');
    });
  }
  for (const [sel, editor] of [['#btn-copy-practice', practiceEditor],
    ['#btn-copy-contest', contestEditor]]) {
    const btn = $(sel);
    btn.addEventListener('click', () => copyWithFeedback(btn, editor.cleanCode(), '复制代码'));
  }
  for (const el of $$('.autopair-toggle')) {
    el.addEventListener('click', () => setAutoPair(!autoPairEnabled()));
  }

  // 顶栏
  $('#btn-mode-practice').addEventListener('click', () => setMode('practice'));
  $('#btn-mode-contest').addEventListener('click', () => setMode('contest'));
  $('#btn-mode-duipai').addEventListener('click', () => setMode('duipai'));
  $('#btn-theme').addEventListener('click', () => {
    applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  });
  $('#btn-finish').addEventListener('click', () => {
    if (state.contest && confirm('确定结束比赛并生成复盘？')) finishContest('');
  });

  // 练习模式
  $('#btn-run').addEventListener('click', () => runCustom('practice'));
  $('#btn-submit-practice').addEventListener('click', practiceSubmit);
  $('#btn-fill-sample').addEventListener('click', () => {
    if (state.practiceSamples.length) {
      fillStdin(state.practiceSamples[0].input);
      focusStdinTab('practice');
      flashSaveHint('已填入样例 1 的输入');
    }
  });
  $('#btn-clear-stdin').addEventListener('click', () => { $('#stdin-practice').value = ''; });
  $('#file-input-practice').addEventListener('change', (e) => importFileTo(practiceEditor, e.target));
  $('#btn-refresh-problems').addEventListener('click', async () => {
    await loadProblems();
    renderPracticeList();
    if (state.practicePid) await openPracticeProblem(state.practicePid);
  });
  $('#btn-new-problem').addEventListener('click', openNewProblemForm);
  $('#problem-search').addEventListener('input', (e) => {
    state.practiceFilter = e.target.value;
    renderPracticeList();
  });
  $('#problem-search').addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    e.preventDefault();
    e.target.value = '';
    state.practiceFilter = '';
    renderPracticeList();
  });
  $('#btn-delete-problem').addEventListener('click', deleteProblem);
  $('#np-add-sample').addEventListener('click', addSampleRow);
  $('#np-create').addEventListener('click', createProblem);
  $('#np-cancel').addEventListener('click', () => { $('#new-problem-form').hidden = true; });
  $('#np-preview-toggle').addEventListener('click', () => setNewProblemPreview(!npPreviewOn));
  $('#np-statement').addEventListener('input', () => { if (npPreviewOn) setNewProblemPreview(true); });

  // 题面二次编辑 / 测例管理
  $('#btn-edit-statement').addEventListener('click', startEditStatement);
  $('#btn-statement-save').addEventListener('click', saveStatement);
  $('#btn-statement-cancel').addEventListener('click', cancelEditStatement);
  $('#btn-stmt-edit').addEventListener('click', () => setStatementPreview(false));
  $('#btn-stmt-preview').addEventListener('click', () => setStatementPreview(true));
  $('#statement-text').addEventListener('input', () => { if (statementPreviewOn) setStatementPreview(true); });
  $('#statement-text').addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      saveStatement();
    }
  });
  $('#btn-manage-cases').addEventListener('click', openCaseManager);
  $('#btn-case-refresh').addEventListener('click', loadCases);
  $('#btn-case-close').addEventListener('click', () => { $('#case-manager').hidden = true; });
  $('#btn-case-add').addEventListener('click', addCaseFromPanel);
  $('#btn-case-batch').addEventListener('click', batchImportCases);

  // 机试模式
  $('#btn-start').addEventListener('click', startContest);
  $('#btn-submit').addEventListener('click', contestSubmit);
  $('#btn-run-contest').addEventListener('click', () => runCustom('contest'));
  $('#btn-clear-stdin-contest').addEventListener('click', () => { $('#stdin-contest').value = ''; });
  $('#file-input').addEventListener('change', (e) => importFileTo(contestEditor, e.target));

  // 可视化对拍
  $('#btn-dp-run').addEventListener('click', runDuipai);
  $('#btn-dp-demo').addEventListener('click', loadDuipaiDemo);
  for (const id of ['#dp-count', '#dp-tl', '#dp-seed']) {
    $(id).addEventListener('change', () => saveDuipaiDraft(true));
  }

  // 复盘
  $('#btn-back').addEventListener('click', () => {
    try { localStorage.removeItem('oj_contest_id'); } catch (e) { /* 忽略 */ }
    state.contest = null;
    state.activePid = null;
    loadSetup();
  });
  $('#btn-download').addEventListener('click', downloadReview);

  // 弹窗
  $('#modal-close').addEventListener('click', () => { $('#modal').hidden = true; });
  $('#modal').addEventListener('click', (e) => {
    if (e.target === $('#modal')) $('#modal').hidden = true;
  });

  initSplitter('#practice-split', '#practice-splitter', 'oj_split_practice');
  initSplitter('#contest-split', '#contest-splitter', 'oj_split_contest');
  initRowResizer('practice');
  initRowResizer('contest');
  initConsoles();
  initLayout();
  initCompileOptions();
  initShortcutHints();
  initHotkeys();
  initEditorResizeObserver();

  // 窗口缩放 / 浏览器字号变化 / 字体加载完成后重新量一次行高，保证覆盖层与光标对齐
  const remeasure = remeasureEditors;
  window.addEventListener('resize', remeasure);
  if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
    document.fonts.ready.then(remeasure).catch(() => { /* 忽略 */ });
  }

  let mode = 'practice';
  try { mode = localStorage.getItem('oj_mode') || 'practice'; } catch (e) { /* 忽略 */ }
  await setMode(['practice', 'contest', 'duipai'].includes(mode) ? mode : 'practice');
});
