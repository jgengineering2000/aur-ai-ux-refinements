#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Jonathan George
"""textfix -- list spelling and grammar candidates in the prose of a repository's tracked files, and apply a
reviewed list of fixes.

Model. F = the tracked files of a repository R. Each f in F has a kind k(f) and a prose extractor P_k that returns
(line, masked) pairs: the text outside code (fences, inline code, URLs, link targets) for .md/.txt, the text nodes
for .html, the comments and docstrings for code. The masked text has the same length as the line, with every
non-prose character replaced by NUL, so a column in it is a column in the file. A candidate is (f, line, col, kind,
word, suggestion) where kind is `spell` (aspell en_US, first suggestion, word not in W_R) or one of the grammar
rules G. W_R = the lines of R/.textfix-words (terms, names, units; grammar phrases the project keeps). Paths
matching R/.textfix-ignore (fnmatch, one per line) are not read. A decision is (action, candidate, hash(line)) with
action in fix|word|except|ask; apply changes f[line][col:col+|word|] to suggestion only if action = fix, f was clean at
the start of the run, and hash(line) equals the hash at scan time.

    textfix.py scan  --repo DIR [--tsv FILE]        candidates on stdout, then a count per word; TSV skeleton to FILE
    textfix.py prose                                text on stdin, corrected text on stdout, candidates on stderr; no file is read or written
    textfix.py apply --repo DIR DECISIONS           apply `fix` rows; `word` (spelling only) extends .textfix-words;
                                                    `except` exempts one line in .textfix-except (a deliberate grammar case, or a proper name
                                                    or title keeping its own spelling), until the line changes
"""
import argparse, ast, difflib, fnmatch, hashlib, html.parser, io, json, logging, os, re, shutil, subprocess, sys, time, tokenize, urllib.parse, urllib.request

LOG = logging.getLogger('textfix')
MASK = '\x00'
MAX_BYTES = 3 * 1024 * 1024
C_LIKE = {'.rs', '.go', '.c', '.h', '.cc', '.cpp', '.hpp', '.js', '.ts', '.java', '.mjs'}
HASH_LIKE = {'.sh', '.bash', '.pl', '.pm', '.rb', '.toml', '.yaml', '.yml', '.mk'}
HASH_NAMES = {'Makefile', 'makefile'}
HTML_SKIP = {'script', 'style', 'code', 'pre', 'svg', 'textarea', 'kbd', 'samp', 'tt'}
INLINE_CODE = re.compile(r'(`+)(.+?)\1')
URL = re.compile(r'(?:https?|ftp|file)://\S+|<[^>\s][^>]*>|\]\([^)]*\)|^\s*\[[^\]]*\]:\s*\S+')


def sha(line):
    return hashlib.sha1(line.encode('utf-8', 'replace')).hexdigest()[:8]


def mask_span(s, a, b):
    return s[:a] + MASK * (b - a) + s[b:]


def mask_re(s, rx):
    return rx.sub(lambda m: MASK * len(m.group(0)), s)


def kind_of(name, text):
    base = os.path.basename(name)
    ext = os.path.splitext(base)[1].lower()
    if ext in ('.md', '.txt'):
        return 'text'
    if ext in ('.html', '.htm'):
        return 'html'
    if ext == '.py':
        return 'py'
    if ext in C_LIKE:
        return 'c'
    if ext in HASH_LIKE or base in HASH_NAMES:
        return 'hash'
    if ext == '':
        first = text.split('\n', 1)[0]
        if first.startswith('#!'):
            return 'py' if 'python' in first else 'hash'
    return None


def md_lines(text):
    out, fence = [], None
    for no, line in enumerate(text.split('\n'), 1):
        st = line.lstrip()
        m = re.match(r'(```+|~~~+)', st)
        if m:
            if fence is None:
                fence = m.group(1)[0]
            elif m.group(1)[0] == fence:
                fence = None
            continue
        if fence is not None or line.startswith('\t'):
            continue
        out.append((no, mask_re(mask_re(line, INLINE_CODE), URL)))
    return out


def c_comments(text):
    """Comments of C-like code: a small state machine over strings, chars, // and /* */."""
    lines = text.split('\n')
    out = []
    in_block = False
    in_str = None  # closing delimiter of a multi-line string: '"' or raw terminator
    for no, line in enumerate(lines, 1):
        masked = [MASK] * len(line)
        i, n = 0, len(line)
        while i < n:
            if in_block:
                j = line.find('*/', i)
                end = n if j < 0 else j
                masked[i:end] = line[i:end]
                if j < 0:
                    i = n
                else:
                    in_block = False
                    i = j + 2
                continue
            if in_str is not None:
                j = line.find(in_str, i)
                if in_str == '"':
                    k = i
                    while k < n and line[k] != '"':
                        k += 2 if line[k] == '\\' else 1
                    j = k if k < n else -1
                    in_str = None if j >= 0 else '"'
                    i = n if j < 0 else j + 1
                else:
                    if j < 0:
                        i = n
                    else:
                        i = j + len(in_str)
                        in_str = None
                continue
            c = line[i]
            two = line[i:i + 2]
            if two == '//':
                masked[i + 2:] = line[i + 2:]
                break
            if two == '/*':
                in_block = True
                i += 2
                continue
            m = re.match(r'r(#*)"', line[i:]) if c == 'r' and (i == 0 or not (line[i - 1].isalnum() or line[i - 1] == '_')) else None
            if m:
                in_str = '"' + m.group(1)
                i += m.end()
                continue
            if c == '"':
                in_str = '"'
                i += 1
                continue
            if c == "'":
                m = re.match(r"'(?:\\.[^']*|[^\\'])'", line[i:])
                i += m.end() if m else 1
                continue
            i += 1
        out.append((no, mask_re(''.join(masked), INLINE_CODE)))
    return out


def hash_comments(text):
    out = []
    for no, line in enumerate(text.split('\n'), 1):
        if no == 1 and line.startswith('#!'):
            continue
        q, i, n, found = None, 0, len(line), None
        while i < n:
            c = line[i]
            if q:
                if c == '\\' and q == '"':
                    i += 1
                elif c == q:
                    q = None
            elif c in '"\'':
                q = c
            elif c == '#' and (i == 0 or line[i - 1].isspace()):
                found = i
                break
            i += 1
        if found is not None:
            out.append((no, mask_re(MASK * (found + 1) + line[found + 1:], INLINE_CODE)))
    return out


def py_prose(text):
    out = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                no, col = tok.start
                out[no] = MASK * (col + 1) + tok.string[1:]
        tree = ast.parse(text)
    except (tokenize.TokenError, SyntaxError, IndentationError, ValueError) as e:
        LOG.warning('python parse failed, comments up to the failure kept: %s', e)
        tree = None
    lines = text.split('\n')
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    for no in range(first.lineno, first.end_lineno + 1):
                        out[no] = lines[no - 1]
    res = []
    for no in sorted(out):
        s = out[no]
        if no == first_doc_start(out, no):
            pass
        res.append((no, mask_re(s, INLINE_CODE)))
    return res


def first_doc_start(out, no):
    return None


class _Html(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.lines = [], []

    def handle_starttag(self, tag, attrs):
        if tag not in ('br', 'img', 'meta', 'link', 'hr', 'input'):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack and self.stack.pop() != tag:
                pass

    def handle_data(self, data):
        if any(t in HTML_SKIP for t in self.stack):
            return
        no = self.getpos()[0]
        for k, ln in enumerate(data.split('\n')):
            self.lines.append((no + k, mask_re(mask_re(ln, INLINE_CODE), URL)))


def html_lines(text):
    p = _Html()
    p.feed(text)
    p.close()
    return p.lines


def prose_lines(name, text):
    k = kind_of(name, text)
    if k == 'text':
        return md_lines(text) if name.lower().endswith('.md') else [(n, mask_re(l, URL)) for n, l in enumerate(text.split('\n'), 1)]
    if k == 'html':
        return html_lines(text)
    if k == 'py':
        return py_prose(text)
    if k == 'c':
        return c_comments(text)
    if k == 'hash':
        return hash_comments(text)
    return []


# ---- words -------------------------------------------------------------------------------------------------

STRIP = '.,;:!?"\'()[]{}<>*_-—–‘’“”'
BAD_CHUNK = re.compile(r'[/\\_=@#$%&+~^|:()\[\]{}<>*\x00]|\d|\w\.\w')


def chunk_words(masked):
    """(col, word) for each spell-checkable word of a masked line."""
    out = []
    for m in re.finditer(r'\S+', masked):
        raw = m.group(0)
        core = raw.strip(STRIP)
        if not core or BAD_CHUNK.search(core):
            continue
        if raw.startswith('--') or (raw.startswith('-') and len(raw) > 1 and raw[1].isalpha()):
            continue
        start = m.start() + raw.index(core)
        for p in re.finditer(r"[A-Za-z][A-Za-z']*", core):
            w = p.group(0).strip("'")
            if len(w) < 3 or w.isupper() or re.search(r'[a-z][A-Z]', w):
                continue
            out.append((start + p.start(), w))
    return out


def load_list(repo, name):
    p = os.path.join(repo, name)
    if not os.path.exists(p):
        return []
    with open(p, encoding='utf-8') as f:
        return [l.strip() for l in f if l.strip() and not l.startswith('#')]


def aspell_suggest(ws):
    """{word: first suggestion} for the words aspell rejects."""
    if not ws:
        return {}
    data = '\n'.join(sorted(ws)) + '\n'
    r = subprocess.run(['aspell', 'list', '-l', 'en_US'], input=data, capture_output=True, text=True, check=True)
    bad = sorted(set(r.stdout.split()))
    if not bad:
        return {}
    r = subprocess.run(['aspell', '-a', '-l', 'en_US'], input=''.join('^' + w + '\n' for w in bad),
                       capture_output=True, text=True, check=True)
    res, it = {}, iter(bad)
    for ln in r.stdout.split('\n')[1:]:
        if not ln:
            continue
        w = next(it, None)
        if w is None:
            break
        if ln.startswith('&'):
            res[w] = ln.split(':', 1)[1].split(',')[0].strip()
        elif ln.startswith('#'):
            res[w] = '?'
        else:
            LOG.warning('aspell answered %r for %r; treated as a hit with no suggestion', ln, w)
            res[w] = '?'
    return res


# ---- grammar -----------------------------------------------------------------------------------------------

W = r"[A-Za-z]+(?:'[A-Za-z]+)?"
CONSONANT_SOUND = ('unit', 'uniq', 'union', 'unif', 'univ', 'unic', 'unil', 'unis', 'unipo', 'unimo', 'unidi', 'unix', 'use', 'usu', 'uti', 'uri', 'url', 'utf', 'usb', 'uuid', 'eu', 'one', 'once', 'ubiq', 'ura', 'ure', 'ute', 'usa')
SILENT_H = ('hour', 'honest', 'honor', 'honour', 'heir')
A_STOP = {'along', 'only', 'about', 'against', 'also', 'unless', 'off', 'over', 'under', 'upon', 'after', 'above', 'across', 'among', 'around', 'always', 'and', 'are', 'any', 'as', 'at', 'is', 'in', 'if', 'of', 'on', 'to', 'it', 'its', 'or', 'out', 'our', 'into', 'onto', 'else', 'each', 'all', 'but'}
ITS_BEFORE_CONTRACTION = ('a', 'an', 'the', 'not', 'been')
ITS_NOUN = ('own', 'value', 'name', 'size', 'type', 'parent', 'children', 'contents', 'owner', 'purpose', 'length', 'width', 'height', 'path')
THAN_BEFORE = ('more', 'less', 'better', 'worse', 'larger', 'smaller', 'greater', 'fewer', 'higher', 'lower', 'bigger', 'faster', 'slower', 'rather', 'other', 'older', 'newer', 'longer', 'shorter')
HYPHEN_PHRASES = ['well known', 'real world', 'single threaded', 'multi threaded', 'case insensitive', 'case sensitive',
                  'read only', 'write only', 'full resolution', 'high level', 'low level', 'high resolution',
                  'low resolution', 'up to date', 'long running', 'short lived', 'long lived', 'user facing',
                  'first class', 'owner stated']
HY_PREV = {'a', 'an', 'the', 'this', 'that', 'each', 'every', 'any', 'our', 'its', 'their', 'no', 'of', 'for', 'in', 'with', 'by', 'and', 'or'}
HY_NEXT_STOP = {'only', 'entirely', 'after', 'before', 'during', 'since', 'until', 'because', 'while', 'where', 'here', 'there', 'also', 'even', 'still', 'just', 'all', 'now', 'once', 'is', 'are', 'was', 'were', 'be', 'been', 'and', 'or', 'to', 'in', 'on', 'at', 'of', 'for', 'the', 'a', 'an',
                'by', 'with', 'it', 'as', 'that', 'which', 'from', 'when', 'if', 'but', 'then', 'only', 'so', 'this', 'these',
                'those', 'than', 'too', 'not', 'will', 'can', 'may', 'must', 'does', 'do', 'has', 'have', 'had', 'we', 'you',
                'they', 'he', 'she', 'i'}


def _isw(s, i):
    return i >= 0 and i < len(s) and (s[i].isalnum() or s[i] in "_'-")


def _rx(pat, flags=re.I):
    return re.compile(pat, flags)


_DOUBLED = _rx(r'\b(' + W + r')\s+\1\b')
_ARTICLE = _rx(r'\b(an?)\s+(' + W + r')\b')
# (needle that must occur in the lowercased line, kind, compiled pattern); the needle is a cheap pre-filter.
_RULES = [
    ('its ', 'its_a', _rx(r"\b[Ii]ts\s+(" + '|'.join(ITS_BEFORE_CONTRACTION) + r")\b", 0)),
    ("it's", 'its_b', _rx(r"\bit's\s+(" + '|'.join(ITS_NOUN) + r")\b")),
    ('then', 'then', _rx(r'\b(' + '|'.join(THAN_BEFORE) + r')\s+then\b')),
    ('loose', 'loose_a', _rx(r"\b(to|will|would|could|can|might|must|should|never|won't|cannot)\s+loose\b")),
    ('lose', 'loose_b', _rx(r'\b(is|are|too|very|become|becomes)\s+lose\b')),
    ('their ', 'there_a', _rx(r'\btheir\s+(is|are|was|were)\b')),
    (' as ', 'asas', _rx(r'\b(a)\s+(\w+)\s+as\s+(?:possible|practical|necessary|reasonable|feasible)\b')),
    ('own', 'there_b', _rx(r"\b(there|they're)\s+(own|respective|selves)\b")),
    ('respective', 'there_b', _rx(r"\b(there|they're)\s+(own|respective|selves)\b")),
    ('selves', 'there_b', _rx(r"\b(there|they're)\s+(own|respective|selves)\b")),
    (' of', 'couldof', _rx(r'\b(could|would|should|must|might)\s+of\b(?!\s+course)')),
]
_HYPHEN = [(ph.split()[0], ph, _rx(r'\b(' + W + r')\s+(' + r'\s+'.join(ph.split()) + r')\s+(' + W + r')\b'))
           for ph in HYPHEN_PHRASES]


def grammar(masked):
    """[(col, end, kind, word, suggestion)] for one masked line."""
    out = []
    lower = masked.lower()

    def add(m_start, m_end, kind, word, sug):
        out.append((m_start, m_end, kind, word, sug))

    def whole(m):
        return not _isw(masked, m.start() - 1) and not _isw(masked, m.end())

    if len(lower) < 5:
        return out
    for m in _DOUBLED.finditer(masked):
        a, b = m.group(0).split()[0], m.group(0).split()[-1]
        if a != b or not re.fullmatch(r'\S+ \S+', m.group(0)):
            continue  # "or OR", "See see": different case; "solve   solve": aligned columns; neither is a slip
        if whole(m) and m.group(1).lower() not in ('had', 'that') and len(m.group(1)) >= 2 and m.group(1).isalpha():
            add(m.start(), m.end(), 'doubled', m.group(0), m.group(1))
    if ' a' in lower or 'a ' in lower:
        for m in _ARTICLE.finditer(masked):
            if not whole(m) or m.group(1) not in ('a', 'an', 'A', 'An'):
                continue
            art, nxt = m.group(1), m.group(2)
            nl = nxt.lower()
            before = masked[:m.start()].rstrip()
            if art[0] == 'A':
                continue  # a capital A is a label far more often than an article ("Deliverable A item", "A against B")
            if nxt.isupper() or len(nxt) < 3 or nl in A_STOP:
                continue
            starts_vowel = nl[0] in 'aeiou' and not nl.startswith(CONSONANT_SOUND)
            starts_vowel = starts_vowel or nl.startswith(SILENT_H)
            if art.lower() == 'a' and starts_vowel:
                sug = 'an' + masked[m.end(1):m.end()]
                add(m.start(), m.end(), 'article', m.group(0), sug)
            elif art.lower() == 'an' and not starts_vowel and not nxt[0].isupper():
                sug = 'a' + masked[m.end(1):m.end()]
                add(m.start(), m.end(), 'article', m.group(0), sug)
    for needle, tag, rx in _RULES:
        if needle not in lower:
            continue
        for m in rx.finditer(masked):
            if not whole(m):
                continue
            g = m.group(0)
            if tag == 'its_a':
                add(m.start(), m.end(), 'its', g, "it's" + masked[m.start() + 3:m.end()])
            elif tag == 'its_b':
                add(m.start(), m.end(), 'its', g, 'its' + masked[m.start() + 4:m.end()])
            elif tag == 'then':
                add(m.start(), m.end(), 'then', g, m.group(1) + ' than')
            elif tag == 'loose_a':
                add(m.start(), m.end(), 'loose', g, m.group(1) + ' lose')
            elif tag == 'loose_b':
                add(m.start(), m.end(), 'loose', g, m.group(1) + ' loose')
            elif tag == 'there_a':
                add(m.start(), m.end(), 'there', g, 'there ' + m.group(1))
            elif tag == 'there_b':
                add(m.start(), m.end(), 'there', g, 'their ' + m.group(2))
            elif tag == 'asas':
                add(m.start(), m.start(2) + len(m.group(2)) + 3 + 0, 'asas', masked[m.start():m.end(2) + 3], 'as ' + m.group(2) + ' as')
            elif tag == 'couldof':
                add(m.start(), m.end(), 'couldof', g, m.group(1) + ' have')
    for first, ph, rx in _HYPHEN:
        if first not in lower:
            continue
        for m in rx.finditer(masked):
            if m.group(1).lower() in HY_PREV and m.group(3).lower() not in HY_NEXT_STOP and not m.group(3).lower().endswith('ly'):
                add(m.start(2), m.end(2), 'hyphen', m.group(2), re.sub(r'\s+', '-', m.group(2)))
    return sorted(set(out))


# ---- optional LanguageTool backend ---------------------------------------------------------------------------

LT_CLI_NAMES = ('languagetool-commandline', 'languagetool')


def lt_discover():
    """The optional LanguageTool backend, found at run time, never required: ('cli', path), ('http', url) or None.
    A command on PATH, or a server already listening on localhost whose URL is in TEXTFIX_LT_URL. textfix starts no
    server, so it owns none to stop."""
    for n in LT_CLI_NAMES:
        p = shutil.which(n)
        if p:
            return ('cli', p)
    url = os.environ.get('TEXTFIX_LT_URL', '')
    if re.match(r'http://(localhost|127\.0\.0\.1)(:\d+)?(/|$)', url):
        return ('http', url.rstrip('/'))
    return None


def lt_matches(backend, text):
    """LanguageTool's matches for `text`: [{offset, length, replacement, category}]."""
    kind, where = backend
    if kind == 'cli':
        r = subprocess.run([where, '-l', 'en-US', '--json', '-'], input=text, capture_output=True, text=True, timeout=1800)
        if r.returncode != 0:
            raise RuntimeError('%s exited %d: %s' % (where, r.returncode, r.stderr.strip()[:200]))
        raw = r.stdout
    else:
        body = urllib.parse.urlencode({'language': 'en-US', 'text': text}).encode()
        with urllib.request.urlopen(where + '/v2/check', body, timeout=1800) as resp:
            raw = resp.read().decode('utf-8')
    out = []
    for m in json.loads(raw).get('matches', []):
        reps = m.get('replacements') or []
        out.append({'offset': m['offset'], 'length': m['length'], 'replacement': reps[0]['value'] if reps else '?',
                    'category': (m.get('rule') or {}).get('category', {}).get('id', '')})
    return out


def lt_candidates(backend, lines):
    """lines: [(file, line number, masked text)] -> raw candidate tuples like grammar rule hits (kind `lt`)."""
    text, starts = '', []
    for name, no, masked in lines:
        starts.append(len(text))
        text += masked.replace(MASK, ' ') + '\n'
    import bisect
    out = []
    for m in lt_matches(backend, text):
        if m['category'] == 'TYPOS':
            continue
        i = bisect.bisect_right(starts, m['offset']) - 1
        name, no, masked = lines[i]
        col = m['offset'] - starts[i]
        word = masked[col:col + m['length']]
        if len(word) != m['length'] or '\n' in word or MASK in word:
            continue
        out.append((name, no, col, 'lt', word, m['replacement']))
    return out


# ---- scan --------------------------------------------------------------------------------------------------

def tracked(repo):
    r = subprocess.run(['git', '-C', repo, 'ls-files', '-z'], capture_output=True, check=True)
    return [p.decode('utf-8', 'surrogateescape') for p in r.stdout.split(b'\0') if p]


def scan_repo(repo):
    t0 = time.time()
    backend = lt_discover()
    LOG.info('grammar backend: rules%s', ' + LanguageTool (%s: %s)' % backend if backend else ' only (no LanguageTool found)')
    lt_lines, reallines = [], {}
    wl = {w.lower() for w in load_list(repo, '.textfix-words')}
    ignore = load_list(repo, '.textfix-ignore')
    excepts = {tuple(l.split('\t')) for l in load_list(repo, '.textfix-except')}
    raw, skipped, nfiles = [], 0, 0
    for name in tracked(repo):
        if any(fnmatch.fnmatch(name, pat) for pat in ignore):
            continue
        path = os.path.join(repo, name)
        try:
            if not os.path.isfile(path) or os.path.islink(path):
                continue
            if os.path.getsize(path) > MAX_BYTES:
                LOG.warning('skip %s: larger than %d bytes', name, MAX_BYTES)
                skipped += 1
                continue
            with open(path, encoding='utf-8') as f:
                text = f.read()
        except (UnicodeDecodeError, OSError) as e:
            LOG.debug('skip %s: %s', name, e)
            skipped += 1
            continue
        if kind_of(name, text) is None:
            continue
        nfiles += 1
        real = text.split('\n')
        is_html = kind_of(name, text) == 'html'
        for no, masked in prose_lines(name, text):
            if no > len(real):
                continue
            line = real[no - 1]
            if backend:
                lt_lines.append((name, no, masked))
                reallines[(name, no)] = line
            for col, w in chunk_words(masked):
                raw.append((name, no, col, 'spell', w, line, is_html))
            for col, end, kind, word, sug in grammar(masked):
                raw.append((name, no, col, kind, word, line, is_html, sug))
    lt_extra = []
    if backend and lt_lines:
        try:
            lt_extra = lt_candidates(backend, lt_lines)
        except Exception as e:  # noqa: BLE001 -- optional backend: log the route taken and carry on with the rules
            LOG.error('LanguageTool backend %s failed (%s: %s); continuing on the rule set alone', backend, type(e).__name__, e)
    for c in lt_extra:
        raw.append((c[0], c[1], c[2], 'lt', c[4], reallines[(c[0], c[1])], False, c[5]))
    # an article is judged only before a real word: "an mtime" names a thing spoken by its letters
    nxt_words = {r[4].split()[1] for r in raw if r[3] == 'article'}
    sug = aspell_suggest({r[4] for r in raw if r[3] == 'spell' and r[4].lower() not in wl} | nxt_words)
    raw = [r for r in raw if r[3] != 'article' or r[4].split()[1] not in sug]
    out, seen, occ, pending = [], set(), {}, {}
    for r in raw:
        name, no, col, kind, word, line, is_html = r[:7]
        if kind == 'spell':
            if word.lower() in wl or word.lower().removesuffix("'s") in wl or word not in sug:
                continue
            if (name, str(no), sha(line), kind, word) in excepts:
                continue
            s = sug[word]
        else:
            if word.lower() in wl or (name, str(no), sha(line), kind, word) in excepts:
                continue
            s = r[7]
        if is_html:
            nth = occ.get((name, no, word), 0)
            occ[(name, no, word)] = nth + 1
            ms = list(re.finditer(r'(?<![\w-])' + re.escape(word) + r'(?![\w-])', line))
            if nth >= len(ms):
                continue
            col = ms[nth].start()
        if kind == 'spell':
            m = is_mention(line, col, word, s)
            if m is True:
                kind = 'mention'
            elif m:
                pending[(name, no, col)] = m[1]
        key = (name, no, col, kind, word)
        if key in seen:
            continue
        seen.add(key)
        out.append({'file': name, 'line': no, 'col': col, 'kind': kind, 'word': word, 'suggestion': s, 'hash': sha(line)})
    resolve_code_mentions(repo, out, pending)
    out.sort(key=lambda c: (c['file'], c['line'], c['col']))
    LOG.info('scan %s: %d files read, %d unreadable or oversized, %d candidates, %.1fs', os.path.basename(repo),
             nfiles, skipped, len(out), time.time() - t0)
    return out


def cmd_scan(a):
    cands = scan_repo(a.repo)
    counts = {}
    for c in cands:
        print('%s:%d: %s: %s -> %s' % (c['file'], c['line'], c['kind'], c['word'], c['suggestion']))
        counts[c['word']] = counts.get(c['word'], 0) + 1
    print('# counts per word')
    for w, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        print('# %6d  %s' % (n, w))
    if a.tsv:
        with open(a.tsv, 'w', encoding='utf-8') as f:
            f.write('# action\tfile\tline\tcol\tkind\tword\tsuggestion\thash\n')
            for c in cands:
                f.write('\t'.join(['', c['file'], str(c['line']), str(c['col']), c['kind'], c['word'], c['suggestion'], c['hash']]) + '\n')
    return 0


# ---- apply -------------------------------------------------------------------------------------------------

def dirty_paths(repo):
    r = subprocess.run(['git', '-C', repo, 'status', '--porcelain=v1', '-z'], capture_output=True, check=True)
    parts, out, i = r.stdout.decode('utf-8', 'surrogateescape').split('\0'), set(), 0
    while i < len(parts):
        e = parts[i]
        if len(e) > 3:
            out.add(e[3:])
            if e[0] in 'RC':
                i += 1
                out.add(parts[i])
        i += 1
    return out


def read_decisions(path):
    rows = []
    with open(path, encoding='utf-8') as f:
        for n, ln in enumerate(f, 1):
            ln = ln.rstrip('\n')
            if not ln or ln.startswith('#'):
                continue
            p = ln.split('\t')
            if len(p) < 8:
                LOG.error('decisions %s:%d: %d columns, need 8; row ignored', path, n, len(p))
                continue
            rows.append({'action': p[0], 'file': p[1], 'line': int(p[2]), 'col': int(p[3]), 'kind': p[4], 'word': p[5],
                         'suggestion': p[6], 'hash': p[7], 'row': n})
    return rows


NAMING_CUE = re.compile(r'\b(refus\w*|renam\w*|spell\w*|spelt|british|american|versus|vs|not|instead|rather than|called|named?s?|flags?|labell?ed|labels?)\b|->|\u2192|=>|["`\u201c]', re.I)
CODE_EXT = ('.rs', '.py', '.sh', '.js', '.ts', '.toml', '.json', '.c', '.h', '.cpp', '.css', '.yml', '.yaml')


def is_mention(line, col, word, sug):
    """A spelling that is NAMED rather than used: respelling it would change the meaning.
    True when (a) the word is part of a flag (--x), a mode value (=) ; (b) the line also holds the near spelling of the
    same word (a contrast); (c) it is quoted or backticked alone. Returns ('code', token) when the word is joined by
    - _ . / to other characters: a mention only if that token occurs in tracked code (resolved after the scan)."""
    end = col + len(word)
    before = line[col - 1] if col else ''
    after = line[end] if end < len(line) else ''
    after2 = line[end + 1] if end + 1 < len(line) else ''
    if before == '=' or after == '=':
        return True
    if before == '-' and ((col >= 2 and line[col - 2] == '-') or col < 2 or not line[col - 2].isalnum()):
        return True
    if len(word) >= 5 and sug and ' ' not in sug and difflib.SequenceMatcher(None, word.lower(), sug.lower()).ratio() >= 0.8:
        for om in re.finditer(r'(?<![\w-])' + re.escape(sug) + r'(?![\w-])', line, re.I):
            lo, hi = sorted((om.start(), col))
            if hi - lo <= 80 and NAMING_CUE.search(line[max(0, lo - 12):hi + len(word) + 12]):
                return True
    if before and before in '"`\'\u201c' and after and after in '"`\'\u201d':
        return True
    joined_l = before in '-_./' and before and col >= 2 and line[col - 2].isalnum()
    joined_r = after in '-_./' and after and (after2.isalnum() or (after2 != '' and after2 in '-_'))
    if joined_l or joined_r:
        lo, hi = col, end
        while lo > 0 and re.match(r'[\w.\-/]', line[lo - 1]):
            lo -= 1
        while hi < len(line) and re.match(r'[\w.\-/]', line[hi]):
            hi += 1
        return ('code', line[lo:hi].strip('.-/_').lower())
    return False


def code_part(ln):
    """A code line without its comment: a token that occurs only in a comment is prose, not a name in code."""
    st = ln.lstrip()
    if st.startswith(('//', '#', '*', '/*', '<!--', ';')):
        return ''
    return re.split(r'\s(?://|#)\s', ln, maxsplit=1)[0]


def code_name(token, text):
    """Does `token` occur in code as a name rather than as prose in a string or docstring? A token holding _ . or / is
    always a name; a hyphenated one only when it stands right after or before a quote, `=` or `--` (a flag or a mode value),
    so a prose compound such as one in a help string does not count."""
    if re.search(r'[_./]', token):
        return True
    return re.search(r'(?:["\'`=]|--)' + re.escape(token) + r'(?![\w-])|(?<![\w-])' + re.escape(token) + r'["\'`=]', text) is not None


def resolve_code_mentions(repo, out, pending):
    """pending: {(file, line, col): token}. Marks the rows whose token occurs in a tracked code file as mentions."""
    want = set(pending.values())
    if not want:
        return
    found = set()
    files = subprocess.run(['git', '-C', repo, 'ls-files'], capture_output=True, text=True).stdout.split('\n')
    tokre = re.compile(r'[\w][\w.\-/]*[\w]|[\w]')
    for name in files:
        if not name.endswith(CODE_EXT) or name.startswith('third_party/'):
            continue
        try:
            with open(os.path.join(repo, name), encoding='utf-8', errors='replace') as f:
                text = '\n'.join(code_part(ln) for ln in f.read().lower().split('\n'))
        except OSError:
            continue
        for w in want - found:
            if w in text and code_name(w, text):
                found.add(w)
        if found == want:
            break
    for c in out:
        t = pending.get((c['file'], c['line'], c['col']))
        if t is not None and t in found and c['kind'] == 'spell':
            c['kind'] = 'mention'


def cmd_apply(a):
    t0 = time.time()
    rows = read_decisions(a.decisions)
    dirty = dirty_paths(a.repo)
    fixes = [r for r in rows if r['action'] == 'fix' and r['kind'] != 'mention']
    refused, changed, done, touched = set(), 0, 0, []
    byfile = {}
    for r in fixes:
        byfile.setdefault(r['file'], []).append(r)
    for name, rs in sorted(byfile.items()):
        if name in dirty:
            LOG.error('refused %s: uncommitted changes this run did not make; %d fix rows skipped', name, len(rs))
            refused.add(name)
            continue
        path = os.path.join(a.repo, name)
        if not os.access(path, os.W_OK):
            LOG.error('refused %s: write-protected (protected means preserved; mode not changed); %d fix rows skipped', name, len(rs))
            refused.add(name)
            continue
        with open(path, encoding='utf-8', newline='') as f:
            lines = f.read().split('\n')
        edited = False
        # verify every row on a line against the scan-time text first, then edit from the right
        for ln_no in sorted({r['line'] for r in rs}):
            group = sorted([r for r in rs if r['line'] == ln_no], key=lambda r: -r['col'])
            i = ln_no - 1
            if not (0 <= i < len(lines)) or any(sha(lines[i]) != r['hash'] for r in group):
                for r in group:
                    LOG.error('%s:%d: line changed since the scan (row %d, %r -> %r); not touched', name, ln_no, r['row'], r['word'], r['suggestion'])
                    changed += 1
                continue
            new = lines[i]
            for r in group:
                if new[r['col']:r['col'] + len(r['word'])] != r['word'] or not r['suggestion'] or r['suggestion'] == '?':
                    LOG.error('%s:%d:%d: text %r is not at the column or no suggestion (%r); not touched', name, ln_no, r['col'], r['word'], r['suggestion'])
                    changed += 1
                    continue
                new = new[:r['col']] + r['suggestion'] + new[r['col'] + len(r['word']):]
                done += 1
            if new != lines[i]:
                lines[i] = new
                edited = True
        if edited:
            with open(path, 'w', encoding='utf-8', newline='') as f:
                f.write('\n'.join(lines))
            touched.append(name)
    refused_rows = 0
    for r in rows:
        if r['action'] == 'fix' and r['kind'] == 'mention':
            LOG.error('%s:%d: fix row for a mention (%r) refused: the spelling is named, not used; respelling changes the meaning', r['file'], r['line'], r['word'])
            refused_rows += 1
        if r['action'] == 'word' and r['kind'] != 'spell':
            LOG.error('%s:%d: %r row for a %s candidate (%r) refused: `word` is for spelling only (a grammar phrase would be '
                      'exempt everywhere); `except` exempts one line', r['file'], r['line'], r['action'], r['kind'], r['word'])
            refused_rows += 1
    rows = [r for r in rows if not (r['action'] == 'word' and r['kind'] != 'spell')]
    exc = sorted({'\t'.join([r['file'], str(r['line']), r['hash'], r['kind'], r['word']]) for r in rows if r['action'] == 'except'})
    if exc:
        have = load_list(a.repo, '.textfix-except')
        with open(os.path.join(a.repo, '.textfix-except'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(sorted(set(have) | set(exc))) + '\n')
    added = sorted({r['word'].lower() for r in rows if r['action'] == 'word'})
    if added:
        have = load_list(a.repo, '.textfix-words')
        merged = sorted(set(have) | set(added), key=str.lower)
        with open(os.path.join(a.repo, '.textfix-words'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(merged) + '\n')
    if touched:
        sys.stdout.write(subprocess.run(['git', '-C', a.repo, 'diff', '--stat', '--', *touched], capture_output=True, text=True).stdout)
    print('applied %d replacements in %d files; %d words added; %d rows refused for a changed line; skipped dirty or protected files: %s'
          % (done, len(touched), len(added), changed, ', '.join(sorted(refused)) or 'none'))
    LOG.info('apply %s: %d replacements, %d files, %d words, %d changed-line refusals, %d dirty files, %.1fs',
             os.path.basename(a.repo), done, len(touched), len(added), changed, len(refused), time.time() - t0)
    return 3 if (refused or changed or refused_rows) else 0


def prose_fix(text):
    """(corrected text, [(kind, word, suggestion)]): the spelling and grammar candidates of text applied, first suggestion each, line
    by line, in memory; no file is read or written. A real-word slip no rule or backend sees is left as typed."""
    out, cands = [], []
    backend = lt_discover()
    for ln in text.split('\n'):
        edits = []
        for col, w in chunk_words(ln):
            edits.append((col, col + len(w), 'spell', w))
        sug = aspell_suggest({e[3] for e in edits if e[2] == 'spell'})
        edits = [(a, b, k, w, sug[w]) for a, b, k, w in edits if w in sug and sug[w] != '?']
        edits += [(a, b, k, w, s) for a, b, k, w, s in grammar(ln)]
        if backend:
            for c in lt_candidates(backend, [('prose', 1, ln)]):
                cands.append(('lt', c[4], c[5]))
        taken, res = [], ln
        for a, b, k, w, s in sorted(edits, key=lambda e: -e[0]):
            if any(a < tb and ta < b for ta, tb in taken):
                continue
            taken.append((a, b))
            if ln[a:b][:1].isupper() and s[:1].islower():
                s = s[0].upper() + s[1:]
            res = res[:a] + s + res[b:]
            cands.append((k, w, s))
        out.append(res)
    return '\n'.join(out), cands


def cmd_prose(a):
    text = sys.stdin.read()
    fixed, cands = prose_fix(text)
    sys.stdout.write(fixed)
    for k, w, s in cands:
        print('textfix prose: %s %r -> %r' % (k, w, s), file=sys.stderr)
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog='textfix.py', description=__doc__.split('\n\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('scan')
    s.add_argument('--repo', required=True)
    s.add_argument('--tsv')
    sub.add_parser('prose')
    s = sub.add_parser('apply')
    s.add_argument('--repo', required=True)
    s.add_argument('decisions')
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING if a.cmd == 'prose' else logging.INFO, stream=sys.stderr, format='textfix %(levelname)s %(message)s')
    if a.cmd == 'prose':
        return cmd_prose(a)
    if not os.path.isdir(os.path.join(a.repo, '.git')) and not os.path.isfile(os.path.join(a.repo, '.git')):
        print('textfix: %s is not a git repository' % a.repo, file=sys.stderr)
        return 2
    return cmd_scan(a) if a.cmd == 'scan' else cmd_apply(a)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
