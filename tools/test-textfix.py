#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Jonathan George
"""test-textfix -- executable decision table for textfix.py. HERMETIC: each case builds a throwaway git repository
under a temp directory.

    python3 tools/test-textfix.py
"""
import importlib.util, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, 'textfix.py')
spec = importlib.util.spec_from_file_location('textfix', TOOL)
TF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(TF)


def words(kind_name, text):
    """The prose words the extractor keeps for one file."""
    out = []
    for _no, masked in TF.prose_lines(kind_name, text):
        out.append(masked.replace('\x00', ' '))
    return ' '.join(out)


class Extraction(unittest.TestCase):
    def test_markdown_skips_fences_inline_code_urls(self):
        text = "prose one\n```\nfenced slip\n```\nuse `inlinecode` and https://example.org/pathx here\n[label](http://x.y/z) tail\n"
        got = words('a.md', text)
        self.assertIn('prose one', got)
        for gone in ('fenced', 'inlinecode', 'pathx', 'x.y'):
            self.assertNotIn(gone, got)
        self.assertIn('label', got)
        self.assertIn('tail', got)

    def test_text_keeps_everything(self):
        self.assertIn('plain words', words('a.txt', 'plain words\n'))

    def test_html_text_nodes_only(self):
        text = '<html><body><p class="klass">visible text</p><script>var scriptword = 1;</script><code>codeword</code></body></html>'
        got = words('a.html', text)
        self.assertIn('visible text', got)
        for gone in ('klass', 'scriptword', 'codeword'):
            self.assertNotIn(gone, got)

    def test_rust_comments_not_strings_or_identifiers(self):
        text = 'let stringvar = "string literal"; // a trailing comment\n/* block\ncomment */ let ident = 1;\nlet lt: &\'a str = "x // not comment";\n/// doc line\n'
        got = words('a.rs', text)
        for want in ('trailing comment', 'block', 'comment', 'doc line'):
            self.assertIn(want, got)
        for gone in ('stringvar', 'string literal', 'ident', 'not comment'):
            self.assertNotIn(gone, got)

    def test_python_comments_and_docstrings_not_strings(self):
        text = '"""module doc"""\nx = "string value"  # trailing note\ndef f():\n    """func doc\n    more doc"""\n    return "returned string"\n'
        got = words('a.py', text)
        for want in ('module doc', 'trailing note', 'func doc', 'more doc'):
            self.assertIn(want, got)
        for gone in ('string value', 'returned string'):
            self.assertNotIn(gone, got)

    def test_shell_hash_comments_not_quoted_hash(self):
        text = '#!/bin/sh\necho "not # a comment" # real comment\nx=$#\n'
        got = words('a.sh', text)
        self.assertIn('real comment', got)
        self.assertNotIn('not', got)

    def test_unknown_kind_has_no_prose(self):
        self.assertEqual(TF.prose_lines('a.json', '{"a": "teh"}'), [])


def spell(tmp, files, wordlist=None, ignore=None):
    repo = make_repo(tmp, files)
    if wordlist is not None:
        write(repo, '.textfix-words', wordlist)
    if ignore is not None:
        write(repo, '.textfix-ignore', ignore)
    git(repo, 'add', '-A')
    git(repo, 'commit', '-qm', 'x')
    return repo


def git(repo, *a):
    return subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', *a], check=True,
                          capture_output=True, text=True).stdout


def write(repo, name, text):
    p = os.path.join(repo, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w') as f:
        f.write(text)


def make_repo(tmp, files):
    repo = os.path.join(tmp, 'r')
    os.makedirs(repo, exist_ok=True)
    subprocess.run(['git', 'init', '-q', repo], check=True)
    for n, t in files.items():
        write(repo, n, t)
    return repo


class Spelling(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)

    def cands(self, repo):
        return TF.scan_repo(repo)

    def test_misspelling_found_with_suggestion(self):
        repo = spell(self.t.name, {'a.md': 'This has a teh slip.\n'})
        c = [x for x in self.cands(repo) if x['kind'] == 'spell']
        self.assertEqual([(x['file'], x['line'], x['word'], x['suggestion']) for x in c], [('a.md', 1, 'teh', 'the')])

    def test_word_list_hit_suppresses(self):
        repo = spell(self.t.name, {'a.md': 'The zorblax unit.\n'}, wordlist='zorblax\n')
        self.assertEqual(self.cands(repo), [])

    def test_unlisted_term_is_reported(self):
        repo = spell(self.t.name, {'a.md': 'The zorblax unit.\n'})
        self.assertEqual([x['word'] for x in self.cands(repo)], ['zorblax'])

    def test_identifiers_paths_acronyms_ignored(self):
        repo = spell(self.t.name, {'a.md': 'call foo_bar and fooBar in src/zorblax.rs with HTTPX and x2y.\n'})
        self.assertEqual(self.cands(repo), [])

    def test_article_before_a_non_word_is_not_a_slip(self):
        repo = spell(self.t.name, {'a.md': 'Check an mtime and an xattr and a image.\n'})
        got = [(x['kind'], x['word']) for x in self.cands(repo) if x['kind'] == 'article']
        self.assertEqual(got, [('article', 'a image')])

    def test_ignore_file_skips_path(self):
        repo = spell(self.t.name, {'a.md': 'teh\n', 'keep/b.md': 'teh\n'}, ignore='keep/*\n')
        self.assertEqual([x['file'] for x in self.cands(repo)], ['a.md'])


# (text, kind, word, suggestion) hits, and near misses that must produce no grammar candidate.
HITS = [
    ('we want to to go', 'doubled', 'to to', 'to'),
    ('this is a apple', 'article', 'a apple', 'an apple'),
    ('this is an banana', 'article', 'an banana', 'a banana'),
    ('say its a fact', 'its', 'its a', "it's a"),
    ('and it\'s own value', 'its', "it's own", 'its own'),
    ('bigger then that', 'then', 'bigger then', 'bigger than'),
    ('we will loose data', 'loose', 'will loose', 'will lose'),
    ('the fit is lose', 'loose', 'is lose', 'is loose'),
    ('their is a problem', 'there', 'their is', 'there is'),
    ('there own value', 'there', 'there own', 'their own'),
    ('it could of failed', 'couldof', 'could of', 'could have'),
    ('the well known fact', 'hyphen', 'well known', 'well-known'),
    ('getting a close as possible to it', 'asas', 'a close as', 'as close as'),
]
MISSES = [
    'a user and a unit and a one', 'an hour and an honest man and an HTML page', 'it had had effect',
    "its own value and it's a fact", 'more than that', 'we will lose data', 'there is a problem',
    'their own value', 'it could have failed', 'it is well known', 'a and b and a or b', 'a usable one', 'eliminates the first class entirely', 'and read only after the rows', 'the full resolution is kept', 'as close as possible at full resolution', 'a Unix count and a unix time', 'an unidentified value', 'a unit and a union', 'A also and A apple', 'a along b', 'a run over its hard stop', 'so its being alive says', 'its A.58 tag', 'solve       solve aligned columns', 'See see the list', 'Ix  Ix and Iy  Iy', 'keys W washout, A area replacement', 'max, or OR combined', 'Deliverable A item 7',
]


class Grammar(unittest.TestCase):
    def test_hits(self):
        for text, kind, word, sug in HITS:
            self.assertEqual([(g[2], g[3], g[4]) for g in TF.grammar(text)], [(kind, word, sug)], text)

    def test_near_misses(self):
        for text in MISSES:
            self.assertEqual(TF.grammar(text), [], text)

    def test_column_is_exact(self):
        g = TF.grammar('xx we want to to go')
        self.assertEqual(g[0][0], 11)
        self.assertEqual('xx we want to to go'[g[0][0]:g[0][0] + len(g[0][3])], 'to to')


class LanguageToolBackend(unittest.TestCase):
    """The optional backend is found at run time; a fake `languagetool` command stands in for the real one."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.repo = spell(self.t.name, {'a.md': 'Everyone are here.\n'})
        self.bin = os.path.join(self.t.name, 'bin')
        os.makedirs(self.bin)

    def fake(self, body):
        p = os.path.join(self.bin, 'languagetool')
        with open(p, 'w') as f:
            f.write('#!/bin/sh\ncat >/dev/null\n' + body + '\n')
        os.chmod(p, 0o755)

    def scan(self):
        env = dict(os.environ, PATH=self.bin + os.pathsep + os.environ['PATH'])
        return subprocess.run([sys.executable, TOOL, 'scan', '--repo', self.repo], capture_output=True, text=True, env=env)

    def test_absent_backend_runs_rules_and_says_so(self):
        r = subprocess.run([sys.executable, TOOL, 'scan', '--repo', self.repo], capture_output=True, text=True,
                           env=dict(os.environ, TEXTFIX_LT_URL=''))
        self.assertEqual(r.returncode, 0)
        self.assertIn('rules only', r.stderr)

    def test_discovered_backend_candidates_join_the_list(self):
        self.fake('echo \'{"matches":[{"offset":9,"length":3,"replacements":[{"value":"is"}],"rule":{"category":{"id":"GRAMMAR"}}}]}\'')
        r = self.scan()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('a.md:1: lt: are -> is', r.stdout)
        self.assertIn('LanguageTool', r.stderr)

    def test_failing_backend_is_logged_and_rules_carry_on(self):
        self.fake('echo boom >&2; exit 7')
        r = self.scan()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('failed', r.stderr)


def run(*args, cwd=None):
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True, cwd=cwd)


class Apply(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.repo = spell(self.t.name, {'a.md': 'first line\nThis has a teh slip.\n', 'b.md': 'And teh other.\n'})
        self.scan = os.path.join(self.t.name, 'scan.tsv')
        r = run('scan', '--repo', self.repo, '--tsv', self.scan)
        self.assertEqual(r.returncode, 0, r.stderr)

    def decide(self, action):
        out = os.path.join(self.t.name, 'dec.tsv')
        with open(self.scan) as f, open(out, 'w') as g:
            for ln in f:
                g.write(action + ln[ln.index('\t'):] if not ln.startswith('#') else ln)
        return out

    def read(self, n):
        with open(os.path.join(self.repo, n)) as f:
            return f.read()

    def test_fix_applies_exactly(self):
        r = run('apply', '--repo', self.repo, self.decide('fix'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read('a.md'), 'first line\nThis has a the slip.\n')
        self.assertEqual(self.read('b.md'), 'And the other.\n')
        self.assertIn('a.md', r.stdout)

    def test_non_fix_rows_change_nothing(self):
        for act in ('ask', 'word'):
            r = run('apply', '--repo', self.repo, self.decide(act))
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.read('b.md'), 'And teh other.\n')
        self.assertIn('teh', self.read('.textfix-words'))

    def test_dirty_file_refused_by_name(self):
        write(self.repo, 'b.md', 'And teh other. edit by someone\n')
        r = run('apply', '--repo', self.repo, self.decide('fix'))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('b.md', r.stderr)
        self.assertEqual(self.read('b.md'), 'And teh other. edit by someone\n')
        self.assertEqual(self.read('a.md'), 'first line\nThis has a the slip.\n')

    def test_write_protected_file_skipped_and_named(self):
        dec = self.decide('fix')
        os.chmod(os.path.join(self.repo, 'a.md'), 0o444)
        r = run('apply', '--repo', self.repo, dec)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn('Traceback', r.stderr)
        self.assertIn('a.md', r.stderr)
        self.assertIn('write-protected', r.stderr)
        self.assertEqual(self.read('a.md'), 'first line\nThis has a teh slip.\n')
        self.assertEqual(self.read('b.md'), 'And the other.\n')

    def test_html_repeated_word_on_one_line_every_occurrence_fixed(self):
        repo = spell(self.t.name + '/h', {'a.html': '<p>one teh and two teh more</p>\n'})
        tsv = os.path.join(self.t.name, 'h.tsv')
        self.assertEqual(run('scan', '--repo', repo, '--tsv', tsv).returncode, 0)
        rows = [ln for ln in open(tsv) if not ln.startswith('#')]
        self.assertEqual(len(rows), 2)
        dec = self.decided(tsv, 'fix')
        r = run('apply', '--repo', repo, dec)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(repo, 'a.html')) as f:
            self.assertEqual(f.read(), '<p>one the and two the more</p>\n')

    def test_named_spellings_are_mentions_not_fixes(self):
        text = ('flag (--colour-curve refused by name)\n'      # attached to --/-
                'color is not colour here\n'                  # both spellings on the line
                'the word "colour" names a spelling\n'        # quoted alone
                'mode (default colour-enhance = x)\n'          # a mode value with a hyphen
                'a colour-wise reader\n'                     # a prose compound, not in code
                'a plain colour sentence\n')                  # a use
        repo = spell(self.t.name + '/m', {'a.md': text, 'b.rs': '// a colour-wise comment is prose\nconst H: &str = "a colour-wise reader";\nconst M: &str = "colour-enhance";\n'})
        tsv = os.path.join(self.t.name, 'm.tsv')
        self.assertEqual(run('scan', '--repo', repo, '--tsv', tsv).returncode, 0)
        rows = {int(ln.split('\t')[2]): ln.split('\t')[4] for ln in open(tsv) if not ln.startswith('#') and ln.split('\t')[1] == 'a.md'}
        self.assertEqual(rows, {1: 'mention', 2: 'mention', 3: 'mention', 4: 'mention', 5: 'spell', 6: 'spell'})
        dec = self.decided(tsv, 'fix')
        r = run('apply', '--repo', repo, dec)
        self.assertNotEqual(r.returncode, 0)
        with open(os.path.join(repo, 'a.md')) as f:
            self.assertEqual(f.read(), text.replace('a plain colour', 'a plain color').replace('a colour-wise', 'a color-wise'))

    def test_changed_line_refused(self):
        dec = self.decide('fix')
        write(self.repo, 'a.md', 'first line\nThis has a teh slip, edited.\n')
        git(self.repo, 'commit', '-qam', 'edit')
        r = run('apply', '--repo', self.repo, dec)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('changed', r.stderr)
        self.assertEqual(self.read('a.md'), 'first line\nThis has a teh slip, edited.\n')
        self.assertEqual(self.read('b.md'), 'And the other.\n')

    def grammar_repo(self):
        repo = spell(self.t.name + '/g', {'a.md': 'we want to to go\nsecond line\n'})
        tsv = os.path.join(self.t.name, 'g.tsv')
        r = run('scan', '--repo', repo, '--tsv', tsv)
        self.assertEqual(r.returncode, 0, r.stderr)
        return repo, tsv

    def decided(self, tsv, action):
        out = tsv + '.dec'
        with open(tsv) as f, open(out, 'w') as g:
            for ln in f:
                g.write(ln if ln.startswith('#') else action + ln[ln.index('\t'):])
        return out

    def test_word_on_a_grammar_row_is_refused_by_name(self):
        repo, tsv = self.grammar_repo()
        r = run('apply', '--repo', repo, self.decided(tsv, 'word'))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('a.md:1', r.stderr)
        self.assertFalse(os.path.exists(os.path.join(repo, '.textfix-words')))

    def test_except_exempts_one_line_and_lapses_when_it_changes(self):
        repo, tsv = self.grammar_repo()
        r = run('apply', '--repo', repo, self.decided(tsv, 'except'))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('to to', open(os.path.join(repo, '.textfix-except')).read())
        r = run('scan', '--repo', repo)
        self.assertNotIn('to to', r.stdout)
        write(repo, 'a.md', 'we want to to go now\nsecond line\n')
        git(repo, 'commit', '-qam', 'edit')
        r = run('scan', '--repo', repo)
        self.assertIn('a.md:1: doubled: to to', r.stdout)

    def test_except_exempts_one_spelling_line_not_the_word(self):
        repo = spell(self.t.name + '/s', {'a.md': 'the teh word\nanother teh line\n'})
        tsv = os.path.join(self.t.name, 's.tsv')
        run('scan', '--repo', repo, '--tsv', tsv)
        out = tsv + '.dec'
        with open(tsv) as f, open(out, 'w') as g:
            for ln in f:
                p = ln.split('\t')
                g.write(ln if ln.startswith('#') else ('except' if p[2] == '1' else 'ask') + ln[ln.index('\t'):])
        r = run('apply', '--repo', repo, out)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = run('scan', '--repo', repo).stdout
        self.assertNotIn('a.md:1:', got)
        self.assertIn('a.md:2: spell: teh', got)

    def test_unknown_argument_prints_help_no_side_effect(self):
        r = run('scan', '--repo', self.repo, '--bogus')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('usage', (r.stdout + r.stderr).lower())
        r = run('frobnicate')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(git(self.repo, 'status', '--porcelain'), '')


class Prose(unittest.TestCase):
    """`prose`: text on stdin, corrected text on stdout, candidates on stderr; no file is read or written, so the words of a
    message that must never be recorded raw can be corrected in memory"""

    def prose(self, text, *extra, cwd=None):
        return subprocess.run([sys.executable, TOOL, 'prose', *extra], input=text, capture_output=True, text=True, cwd=cwd)

    def test_corrects_spelling_and_grammar(self):
        r = self.prose("The recieve step is the the first. Its the end of a full resolution run.\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "The receive step is the first. It's the end of a full-resolution run.\n")

    def test_candidates_listed_on_stderr(self):
        r = self.prose("a recieve slip\n")
        self.assertIn('recieve', r.stderr)
        self.assertIn('receive', r.stderr)

    def test_clean_text_unchanged_and_silent(self):
        r = self.prose("Nothing to fix here.\n")
        self.assertEqual((r.returncode, r.stdout, r.stderr.strip()), (0, "Nothing to fix here.\n", ''))

    def test_writes_no_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.prose("a recieve slip\n", cwd=d)
            self.assertEqual(os.listdir(d), [])

    def test_unknown_argument_prints_help_no_output(self):
        r = self.prose("a recieve slip\n", '--bogus')
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, '')
        self.assertIn('usage', (r.stdout + r.stderr).lower())

    def test_no_git_repository_needed(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.prose("a recieve slip\n", cwd=d).returncode, 0)


if __name__ == '__main__':
    unittest.main()
