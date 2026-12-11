"""codemap.py - lvs's numbered pieces: a file cut at its natural starts, every byte kept, and the words of each piece."""

import ast
import warnings
import io
import re

STOP = set("""
the and for with that this from into are was its not but all any can has have one two out per via
each when then than else only also just more most very over under after before while where what
which who how why our your their them they there here these those been being will would should
could may might must does did about again once both few other some such own same too let use used
self none true false return def class import const var function new null undefined args kwargs
value values data item items result list dict str int float len range print get set key keys
""".split())
STRONG = re.compile(r"(?:def |class |async def |@|if __name__|PAGE = |# ---|function |async function "
                    r"|// ---|<style>|<script>|<body>)")
MAX_LINES = 60
WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+")


def lines_of(text):
    """A file's lines with their endings, split only at \\n, \\r\\n and \\r, as Python and editors count
    them (str.splitlines also splits at form feeds and \\u2028, which would throw line numbers off)."""
    return io.StringIO(text, newline="").readlines()


def split_pieces(text):
    """Cut a file into pieces at natural starts (def, class, function, sections,
    blank-line breaks). The pieces cover every byte, in order."""
    lines = lines_of(text)
    cuts = [0]
    for i in range(1, len(lines)):
        line, prev, size = lines[i], lines[i - 1], i - cuts[-1]
        col0 = line[:1].strip() and line[:1] not in "})]" and not line.startswith(('"""', "'''", "</"))
        strong = STRONG.match(line) and not prev.startswith("@")
        soft = not prev.strip() and size >= 4
        if (col0 and (strong or soft)) or (size >= MAX_LINES and not prev.strip()) or size >= MAX_LINES + 20:
            cuts.append(i)
    cuts.append(len(lines))
    spans = list(zip(cuts, cuts[1:]))
    return ["".join(lines[a:b]) for a, b in spans], [(a + 1, b) for a, b in spans]


def intent_of(source):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")            # an odd escape in the file being read is not our news
            doc = ast.get_docstring(ast.parse(source))
    except (SyntaxError, ValueError):
        doc = None
    line = doc.strip().splitlines()[0] if doc and doc.strip() else ""
    if not line:
        line = next((ln.strip("# ").strip() for ln in source.splitlines() if ln.startswith("#") and not ln.startswith("#!")), "")
    return line if len(line) <= 100 else line[:99] + "…"


def label_of(piece):
    first = next((ln.strip() for ln in piece.splitlines() if ln.strip()), "")
    return first if len(first) <= 72 else first[:71] + "…"


def words_of(text, stop):
    found = set()
    for token in WORD.findall(text):
        for part in token.split("_"):
            for w in CAMEL.findall(part):
                w = w.lower()
                if len(w) >= 3 and w not in stop:
                    found.add(w)
        joined = token.lower().replace("_", "")
        if len(joined) >= 3 and joined.isalpha() and joined not in stop:
            found.add(joined)
    return found
