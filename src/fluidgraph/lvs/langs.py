"""Every language lvs maps besides Python.

Which files belong to which language, a forgiving lexer for each family (comments, strings, JavaScript template
literals and regex literals, raw strings, nested comments), the statements that become vectors in the cube, where a
file's pieces start, and a file's one-line intent.

Python files never come here: they keep lvs's own path (Python's tokenizer and docstrings), so a map of Python code
is byte for byte what it always was. Nothing in this module can fail on odd input: an unterminated string or
comment just runs to the end of its line (or of the file, where the language allows it), and pieces are always
contiguous slices of the file, so every file still rebuilds byte-exact.
"""

import bisect
import re

MAX_LINES = 60               # the same limits as the Python splitter (codemap.MAX_LINES)
HARD_LINES = MAX_LINES + 20
INTENT_LINES = 60            # a file's intent comes from a comment in its first lines
NEWLINE = re.compile(r"\r\n|\r|\n")


class Lang:
    """One language: its files, comment and string syntax, keywords, and where its pieces start."""

    def __init__(self, key, name, exts, line=(), block=(), nested=False, quotes=('"', "'"), multiline=(),
                 triple=(), template=False, regex=False, special=(), keywords="", strong=None, index=(),
                 decorators=False, case_insensitive=False):
        self.key, self.name, self.exts = key, name, exts
        self.line, self.block, self.nested = line, block, nested
        self.quotes, self.multiline, self.triple = quotes, multiline, triple
        self.template, self.regex, self.special = template, regex, set(special)
        words = keywords.split()
        self.keywords = frozenset(w.lower() for w in words) if case_insensitive else frozenset(words)
        self.case_insensitive = case_insensitive
        self.strong = re.compile(strong, re.I if case_insensitive else 0) if strong else None
        self.index, self.decorators = index, decorators
        self._master = None

    def is_keyword(self, word):
        return (word.lower() if self.case_insensitive else word) in self.keywords

    def __repr__(self):
        return f"Lang({self.key})"


# ---- keywords ---------------------------------------------------------------------------------------------

JS_KW = """break case catch class const continue debugger default delete do else enum export extends false finally for
function if import in instanceof new null return super switch this throw true try typeof var void while with yield let
static implements interface package private protected public await async of get set as from type namespace declare
abstract readonly keyof infer is satisfies unique override any unknown never undefined boolean number string symbol
object bigint module require"""
GO_KW = """break case chan const continue default defer else fallthrough for func go goto if import interface map package
range return select struct switch type var true false nil iota error string int bool byte rune float64 any"""
RUST_KW = """as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod move
mut pub ref return self Self static struct super trait true type unsafe use where while Box Option Some None Result Ok
Err String Vec"""
JAVA_KW = """abstract assert boolean break byte case catch char class const continue default do double else enum extends
final finally float for goto if implements import instanceof int interface long native new package private protected
public return short static strictfp super switch synchronized this throw throws transient try void volatile while true
false null var record sealed permits yield"""
KOTLIN_KW = """as break class continue do else false for fun if in interface is null object package return super this throw
true try typealias typeof val var when while by catch constructor finally get import init set where actual abstract
annotation companion const data enum expect external final infix inline inner internal lateinit open operator out
override private protected public reified sealed suspend tailrec vararg"""
SCALA_KW = """abstract case catch class def do else extends false final finally for if implicit import lazy match new null
object override package private protected return sealed super this throw trait try true type val var while with yield
given using enum then export extension"""
CSHARP_KW = """abstract as base bool break byte case catch char checked class const continue decimal default delegate do
double else enum event explicit extern false finally fixed float for foreach goto if implicit in int interface internal
is lock long namespace new null object operator out override params private protected public readonly ref return sbyte
sealed short sizeof stackalloc static string struct switch this throw true try typeof uint ulong unchecked unsafe ushort
using virtual void volatile while var async await record init get set value yield partial where dynamic"""
C_KW = """auto break case char const continue default do double else enum extern float for goto if inline int long
register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while bool true
false nullptr class namespace template typename public private protected virtual override final new delete this throw
try catch using operator friend explicit constexpr noexcept decltype mutable concept requires include define ifdef
ifndef endif pragma elif undef"""
SWIFT_KW = """associatedtype class deinit enum extension fileprivate func import init inout internal let open operator
private protocol public rethrows static struct subscript typealias var break case continue default defer do else
fallthrough for guard if in repeat return switch where while as catch false is nil super self Self throw throws true try
async await actor some any mutating override final lazy weak unowned convenience required dynamic optional indirect"""
RUBY_KW = """alias and begin break case class def defined do else elsif end ensure false for if in module next nil not or
redo rescue retry return self super then true undef unless until when while yield attr_reader attr_writer attr_accessor
require require_relative include extend private protected public lambda proc"""
PHP_KW = """abstract and array as break callable case catch class clone const continue declare default do echo else
elseif empty extends final finally fn for foreach function global goto if implements include include_once instanceof
insteadof interface isset list match namespace new or print private protected public readonly require require_once
return static switch throw trait try unset use var while xor yield null true false self parent"""
SHELL_KW = """if then else elif fi case esac for select while until do done in function time local export readonly
declare typeset return exit break continue echo set unset shift source alias"""
SQL_KW = """select from where insert into values update set delete create table alter drop index view join inner outer
left right full on as and or not null is in exists between like group by order having limit offset union all distinct
case when then else end primary key foreign references default constraint unique check begin commit rollback
transaction with returning function procedure trigger"""
LUA_KW = """and break do else elseif end false for function goto if in local nil not or repeat return then true until
while self require"""
HASKELL_KW = """case class data default deriving do else foreign if import in infix infixl infixr instance let module
newtype of then type where qualified as hiding forall family"""
ELIXIR_KW = """after and catch do else end false fn in nil not or rescue true when def defp defmodule defmacro defstruct
defprotocol defimpl alias import require use quote unquote case cond with for receive try raise"""
DART_KW = """abstract as assert async await break case catch class const continue covariant default deferred do dynamic
else enum export extends extension external factory false final finally for Function get hide if implements import in
interface is late library mixin new null on operator part required rethrow return set show static super switch sync
this throw true try typedef var void while with yield"""
ZIG_KW = """align allowzero and anyframe anytype asm async await break callconv catch comptime const continue defer else
enum errdefer error export extern fn for if inline noalias noinline nosuspend opaque or orelse packed pub resume return
struct suspend switch test threadlocal try union unreachable usingnamespace var volatile while"""
JULIA_KW = """baremodule begin break catch const continue do else elseif end export false finally for function global if
import let local macro module quote return struct true try using while abstract mutable primitive type where"""
R_KW = "if else repeat while function for next break TRUE FALSE NULL Inf NaN NA in library require return"
PERL_KW = """my our local sub if elsif else unless while until for foreach last next redo return use require package
and or not eq ne lt gt le ge"""
SOL_KW = """contract function modifier event emit mapping address uint int bool bytes string memory storage calldata public
private internal external view pure payable returns return if else for while require revert assert struct enum import
pragma interface library constructor fallback receive override virtual abstract using is new delete true false"""
PROTO_KW = """syntax package import option message enum service rpc returns stream repeated optional required oneof map
reserved extend true false"""
HCL_KW = "resource data variable output locals module provider terraform for in if true false null"
PS_KW = """begin break catch class continue data do dynamicparam else elseif end exit filter finally for foreach from
function if in param process return switch throw trap try until using var while"""
NIM_KW = """addr and as asm bind block break case cast concept const continue converter defer discard distinct div do elif
else end enum except export finally for from func if import in include interface is isnot iterator let macro method
mixin mod nil not notin object of or out proc ptr raise ref return shl shr static template try tuple type using var when
while xor yield"""

# ---- where pieces start (matched at column 0) -------------------------------------------------------------

SECTION = r"|//\s?-{3,}|//\s?={3,}|#\s?-{3,}|#\s?={3,}|--\s?-{3,}"
JS_STRONG = (r"(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?"
             r"(?:function\b|class\b|interface\b|enum\b|namespace\b|module\s+[\w'\"])"
             r"|(?:export\s+)?type\s+[A-Za-z_$][\w$]*\s*(?:<[^=]*>)?\s*=\s*\{"
             r"|(?:export\s+(?:default\s+)?)?(?:const|let|var)\s+[A-Za-z_$][\w$]*\s*(?::[^=]{0,120})?=\s*"
             r"(?:async\s+)?(?:function\b|\([^)]*\)\s*(?::[^=]*)?=>|\(\s*$|[A-Za-z_$][\w$]*\s*=>|<)"
             r"|export\s+default\b|module\.exports\b|@[A-Za-z_]\w*"
             r"|(?:describe|it|test|suite|bench|beforeEach|afterEach|beforeAll|afterAll)(?:\.\w+)?\s*\(|/\*\*"
             + SECTION)
STRONG = {
    "go": r"func\b|type\s+\w+\s+(?:struct|interface)\b|type\s*\(|// [A-Z]\w* " + SECTION,
    "rust": (r"(?:pub(?:\([^)]*\))?\s+)?(?:default\s+)?(?:const\s+)?(?:async\s+)?(?:unsafe\s+)?"
             r"(?:extern\s+(?:\"[^\"]*\"\s+)?)?(?:fn|struct|enum|trait|impl|mod|union|macro_rules!)\b|#\[|///" + SECTION),
    "java": r"(?:(?:public|protected|private|abstract|final|static|sealed|non-sealed)\s+)*(?:class|interface|enum|record|@interface)\b|@[A-Za-z_]\w*|/\*\*" + SECTION,
    "kotlin": r"(?:(?:public|private|internal|protected|abstract|open|sealed|data|enum|inline|value|annotation|suspend|override|operator|infix|tailrec)\s+)*(?:class|interface|object|fun|typealias)\b|@[A-Za-z_]\w*|/\*\*" + SECTION,
    "scala": r"(?:(?:private|protected|abstract|final|sealed|implicit|lazy|override|case)\s+)*(?:class|trait|object|def|enum|given|extension)\b|@[A-Za-z_]\w*|/\*\*" + SECTION,
    "csharp": r"(?:(?:public|private|internal|protected|abstract|sealed|static|partial|readonly|unsafe|file)\s+)*(?:class|interface|struct|enum|record|namespace|delegate)\b|\[[A-Z]\w*|///" + SECTION,
    "c": r"(?:static\s+|inline\s+|extern\s+)*(?:struct|union|enum|typedef)\b|#\s*(?:define|if|ifdef|ifndef|pragma)\b|/\*\*|[A-Za-z_][\w\s\*]*\b[A-Za-z_]\w*\s*\([^;]*$" + SECTION,
    "cpp": r"(?:template\s*<|namespace\b|class\b|struct\b|union\b|enum\b|typedef\b|using\s+\w+\s*=|#\s*(?:define|if|ifdef|ifndef|pragma)\b|/\*\*|[A-Za-z_][\w\s\*&:<>,]*\b[A-Za-z_~][\w:]*\s*\([^;]*$)" + SECTION,
    "swift": r"(?:(?:public|private|fileprivate|internal|open|final|static|override|@\w+)\s+)*(?:class|struct|enum|protocol|extension|actor|func|init)\b|@[A-Za-z_]\w*|///" + SECTION,
    "ruby": r"(?:def|class|module)\b|(?:describe|context|it|RSpec\.describe)\b" + SECTION,
    "php": r"(?:(?:abstract|final|readonly)\s+)*(?:class|interface|trait|enum|function)\b|#\[|/\*\*" + SECTION,
    "shell": r"function\s+\w+|[A-Za-z_][\w-]*\s*\(\)\s*\{?" + SECTION,
    "sql": r"(?:create|alter|drop|insert|update|delete|select|with|grant|begin|do)\b" + SECTION,
    "lua": r"(?:local\s+)?function\b" + SECTION,
    "haskell": r"(?:data|newtype|type|class|instance|module)\b|[a-z_][\w']*\s*::" + SECTION,
    "elixir": r"(?:defmodule|def|defp|defmacro|defprotocol|defimpl|describe|test)\b" + SECTION,
    "dart": r"(?:(?:abstract|final|sealed|base|interface|mixin)\s+)*(?:class|mixin|enum|extension|typedef)\b|@[A-Za-z_]\w*|///" + SECTION,
    "zig": r"(?:pub\s+)?(?:fn|const\s+\w+\s*=\s*(?:struct|enum|union))\b|test\b" + SECTION,
    "julia": r"(?:function|macro|struct|mutable\s+struct|module|abstract\s+type)\b" + SECTION,
    "solidity": r"(?:abstract\s+)?(?:contract|interface|library|function|modifier|event|struct|enum)\b|/\*\*|///" + SECTION,
    "proto": r"(?:message|service|enum|extend)\b" + SECTION,
    "hcl": r"(?:resource|data|variable|output|locals|module|provider|terraform)\b" + SECTION,
    "markup": r"<(?:script|style|template)\b" + SECTION,
    "css": r"@(?:media|keyframes|font-face|supports|layer)\b" + SECTION,
    "powershell": r"function\b|filter\b|class\b" + SECTION,
    "nim": r"(?:proc|func|method|iterator|macro|template|type)\b" + SECTION,
    "perl": r"sub\b|package\b" + SECTION,
    "r": r"[A-Za-z_.][\w.]*\s*(?:<-|=)\s*function\b" + SECTION,
}

C_LINE, C_BLOCK = ("//",), (("/*", "*/"),)
LANGS = [
    Lang("typescript", "TypeScript", (".ts", ".tsx", ".mts", ".cts"), C_LINE, C_BLOCK, template=True, regex=True,
         keywords=JS_KW, strong=JS_STRONG, index=("index.ts", "index.tsx", "mod.ts"), decorators=True),
    Lang("javascript", "JavaScript", (".js", ".jsx", ".mjs", ".cjs"), C_LINE, C_BLOCK, template=True, regex=True,
         keywords=JS_KW, strong=JS_STRONG, index=("index.js", "index.jsx", "index.mjs"), decorators=True),
    Lang("go", "Go", (".go",), C_LINE, C_BLOCK, special=("go_raw",), keywords=GO_KW, strong=STRONG["go"],
         index=("doc.go",)),
    Lang("rust", "Rust", (".rs",), C_LINE, C_BLOCK, nested=True, quotes=('"',), special=("rust",),
         keywords=RUST_KW, strong=STRONG["rust"], index=("mod.rs", "lib.rs", "main.rs")),
    Lang("java", "Java", (".java",), C_LINE, C_BLOCK, triple=('"""',), keywords=JAVA_KW, strong=STRONG["java"],
         index=("package-info.java",), decorators=True),
    Lang("kotlin", "Kotlin", (".kt", ".kts"), C_LINE, C_BLOCK, nested=True, triple=('"""',), keywords=KOTLIN_KW,
         strong=STRONG["kotlin"], decorators=True),
    Lang("scala", "Scala", (".scala", ".sc"), C_LINE, C_BLOCK, nested=True, triple=('"""',), keywords=SCALA_KW,
         strong=STRONG["scala"], decorators=True),
    Lang("csharp", "C#", (".cs",), C_LINE, C_BLOCK, triple=('"""',), special=("csharp",), keywords=CSHARP_KW,
         strong=STRONG["csharp"]),
    Lang("c", "C", (".c", ".h"), C_LINE, C_BLOCK, keywords=C_KW, strong=STRONG["c"]),
    Lang("cpp", "C++", (".cc", ".cpp", ".cxx", ".c++", ".hh", ".hpp", ".hxx", ".h++", ".ipp", ".inl"), C_LINE, C_BLOCK,
         special=("cpp_raw",), keywords=C_KW, strong=STRONG["cpp"]),
    Lang("objc", "Objective-C", (".m", ".mm"), C_LINE, C_BLOCK, keywords=C_KW + " interface implementation end property",
         strong=r"[-+]\s*\(|@(?:interface|implementation|protocol)\b" + SECTION, decorators=False),
    Lang("swift", "Swift", (".swift",), C_LINE, C_BLOCK, nested=True, quotes=('"',), triple=('"""',),
         special=("swift_raw",), keywords=SWIFT_KW, strong=STRONG["swift"], decorators=True),
    Lang("dart", "Dart", (".dart",), C_LINE, C_BLOCK, nested=True, triple=('"""', "'''"), keywords=DART_KW,
         strong=STRONG["dart"], decorators=True),
    Lang("php", "PHP", (".php", ".phtml"), ("//", "#"), C_BLOCK, multiline=('"', "'"), keywords=PHP_KW,
         strong=STRONG["php"], index=("index.php",)),
    Lang("ruby", "Ruby", (".rb", ".rake", ".gemspec"), ("#",), (), multiline=('"', "'"), special=("ruby_doc",),
         regex=True, keywords=RUBY_KW, strong=STRONG["ruby"]),
    Lang("shell", "Shell", (".sh", ".bash", ".zsh", ".ksh", ".fish"), ("#",), (), multiline=('"', "'"),
         special=("shell",), keywords=SHELL_KW, strong=STRONG["shell"]),
    Lang("powershell", "PowerShell", (".ps1", ".psm1"), ("#",), (("<#", "#>"),), multiline=('"', "'"),
         keywords=PS_KW, strong=STRONG["powershell"], case_insensitive=True),
    Lang("perl", "Perl", (".pl", ".pm"), ("#",), (), multiline=('"', "'"), regex=True, keywords=PERL_KW,
         strong=STRONG["perl"]),
    Lang("r", "R", (".r",), ("#",), (), multiline=('"', "'"), keywords=R_KW, strong=STRONG["r"]),
    Lang("julia", "Julia", (".jl",), ("#",), (("#=", "=#"),), nested=True, quotes=('"',), triple=('"""',),
         keywords=JULIA_KW, strong=STRONG["julia"]),
    Lang("elixir", "Elixir", (".ex", ".exs"), ("#",), (), triple=('"""', "'''"), keywords=ELIXIR_KW,
         strong=STRONG["elixir"]),
    Lang("nim", "Nim", (".nim",), ("#",), (("#[", "]#"),), nested=True, quotes=('"',), triple=('"""',),
         keywords=NIM_KW, strong=STRONG["nim"]),
    Lang("lua", "Lua", (".lua",), (), (), special=("lua",), keywords=LUA_KW, strong=STRONG["lua"]),
    Lang("sql", "SQL", (".sql",), ("--",), C_BLOCK, quotes=("'", '"'), multiline=("'", '"'), special=("sql",),
         keywords=SQL_KW, strong=STRONG["sql"], case_insensitive=True),
    Lang("haskell", "Haskell", (".hs", ".lhs", ".elm", ".purs"), ("--",), (("{-", "-}"),), nested=True,
         special=("haskell",), keywords=HASKELL_KW, strong=STRONG["haskell"]),
    Lang("zig", "Zig", (".zig",), C_LINE, (), keywords=ZIG_KW, strong=STRONG["zig"]),
    Lang("solidity", "Solidity", (".sol",), C_LINE, C_BLOCK, keywords=SOL_KW, strong=STRONG["solidity"]),
    Lang("proto", "Protocol Buffers", (".proto",), C_LINE, C_BLOCK, keywords=PROTO_KW, strong=STRONG["proto"]),
    Lang("hcl", "Terraform", (".tf", ".hcl"), ("#", "//"), C_BLOCK, keywords=HCL_KW, strong=STRONG["hcl"]),
    Lang("markup", "HTML/Vue/Svelte", (".vue", ".svelte", ".astro", ".html", ".htm"), C_LINE,
         (("<!--", "-->"), ("/*", "*/")), template=True, keywords=JS_KW, strong=STRONG["markup"]),
    Lang("css", "CSS", (".css", ".scss", ".sass", ".less"), C_LINE, C_BLOCK, keywords="", strong=STRONG["css"]),
]
BY_EXT = {ext: lang for lang in LANGS for ext in lang.exts}
BY_KEY = {lang.key: lang for lang in LANGS}
assert len(BY_EXT) == sum(len(lang.exts) for lang in LANGS), "an extension belongs to two languages"
GENERATED = re.compile(r"(?:\.min\.(?:js|mjs|cjs|css)|[.-]bundle\.js|\.chunk\.js|\.pb\.go|_pb2?\.(?:js|ts)"
                       r"|\.generated\.\w+|\.g\.dart|\.freezed\.dart)$", re.I)


def lang_of(path):
    """The language of a file by its name, or None. Python is "python" (handled by lvs's own path)."""
    if path.endswith(".py"):
        return "python"
    low = path.lower()
    dot = low.rfind(".")
    lang = BY_EXT.get(low[dot:]) if dot >= 0 else None
    return lang.key if lang else None


def generated(path, text):
    """Why a file looks machine-made (minified, bundled, generated), or None. Such files are left out and named."""
    if GENERATED.search(path):
        return "generated file name"
    lines = text.count("\n") + 1
    longest = max((len(x) for x in NEWLINE.split(text)), default=0) if len(text) > 2000 else 0
    if longest > 5000 or (len(text) > 20000 and len(text) / lines > 300):
        return "minified (very long lines)"
    head = text[:600]
    if re.search(r"(?i)(?:@generated|code generated .* do not edit|auto-generated|autogenerated)", head):
        return "marked as generated"
    return None


# ---- the lexer --------------------------------------------------------------------------------------------

NUMBER = re.compile(r"0[xX][0-9a-fA-F_]+[nuUlL]*|0[bB][01_]+[nuUlL]*|0[oO][0-7_]+[nuUlL]*"
                    r"|(?:\d[\d_]*(?:\.(?!\.)[\d_]*)?|\.\d[\d_]*)(?:[eEpP][+-]?\d[\d_]*)?[A-Za-z]*")
NAME = re.compile(r"(?:[^\W\d]|\$)[\w$]*")
NAME_PRIME = re.compile(r"(?:[^\W\d]|\$)[\w$']*")
OPS = sorted(""">>>= ... === !== **= <<= >>= >>> ??= ?. ?? => -> <- :: == != <= >= && || ++ -- += -= *= /= %= &= |= ^=
<< >> ** := .. |> <>""".split(), key=len, reverse=True)
OP = re.compile("|".join(re.escape(o) for o in OPS) + r"|[^\s\w]", re.S)
SPACE = re.compile(r"[ \t\f\v\u00a0\u1680\u2000-\u200b\u2028\u2029\u202f\u205f\u3000\ufeff\x85]+|\\(?:\r\n|\r|\n)")
REGEX_LIT = re.compile(r"/(?![*/])(?:\\[^\r\n]|\[(?:\\[^\r\n]|[^\]\\\r\n])*\]|[^/\\\[\r\n])+/[A-Za-z]*")
RUST_CHAR = re.compile(r"b?'(?:\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]{1,6}\}|[^\r\n])|[^\\'\r\n])'")
RUST_RAW = re.compile(r"(?:b|c)?r(#*)\"[\s\S]*?\"\1|(?:b|c)?r(#*)\"[\s\S]*")
CPP_RAW = re.compile(r"(?:u8|u|U|L)?R\"([^()\\ \t\r\n]{0,16})\([\s\S]*?\)\1\"|(?:u8|u|U|L)?R\"[^()\\ \t\r\n]{0,16}\([\s\S]*")
CS_VERBATIM = re.compile(r"(?:\$@|@\$|@)\"(?:\"\"|[^\"])*\"?")
CS_INTERPOLATED = re.compile(r"\$+\"(?!\"\")(?:\\[^\r\n]|\{[^{}\r\n]*\}|[^\"\\\r\n])*\"?")
SWIFT_RAW = re.compile(r"(#+)\"\"\"[\s\S]*?\"\"\"\1|(#+)\"[^\r\n]*?\"\2")
LUA_LONG_COMMENT = re.compile(r"--\[(=*)\[[\s\S]*?\]\1\]|--\[=*\[[\s\S]*")
LUA_LONG_STRING = re.compile(r"\[(=*)\[[\s\S]*?\]\1\]")
LUA_LINE = re.compile(r"--[^\r\n]*")
SQL_STRING = {q: re.compile(f"{q}(?:{q}{q}|[^{q}])*{q}?") for q in ("'", '"')}
REGEX_AFTER_OP = set("( , = : [ ! & | ? { } ; + - * % < > ~ ^".split()) | {
    "=>", "==", "===", "!=", "!==", "&&", "||", "??", "+=", "-=", "*=", "/=", "%=", "<=", ">=", "...", "**", "<<",
    ">>", "&=", "|=", "^=", "??=", "?."}
REGEX_AFTER_WORD = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do",
                    "else", "yield", "await", "export", "default"}


def _quoted(q, multiline):
    body = r"\\[\s\S]|[^\\" + re.escape(q) + ("]" if multiline else r"\r\n]")
    return re.compile(re.escape(q) + "(?:" + body + ")*" + re.escape(q) + "?")


def _master(lang):
    """Per-language compiled pieces, built once."""
    if lang._master is None:
        lang._master = {
            "line": [(s, re.compile(re.escape(s) + r"[^\r\n]*")) for s in lang.line],
            "triple": [(t, re.compile(re.escape(t) + r"[\s\S]*?" + re.escape(t) + "|" + re.escape(t) + r"[\s\S]*"))
                       for t in lang.triple],
            "quotes": {q: _quoted(q, q in lang.multiline) for q in lang.quotes},
        }
    return lang._master


def _nested_block(text, pos, opener, closer):
    """End of a block comment that may nest (Rust, Swift, Kotlin, Haskell...)."""
    depth, i, n = 0, pos, len(text)
    while i < n:
        if text.startswith(opener, i):
            depth += 1
            i += len(opener)
        elif text.startswith(closer, i):
            depth -= 1
            i += len(closer)
            if depth == 0:
                return i
        else:
            i += 1
    return n


def _template(text, pos):
    """End of a JavaScript template literal starting at pos (a backtick), with ${...} inside it nesting
    braces, strings, comments and further template literals."""
    i, n = pos + 1, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
        elif c == "`":
            return i + 1
        elif c == "$" and text.startswith("${", i):
            i = _interpolation(text, i + 2)
        else:
            i += 1
    return n


def _interpolation(text, i):
    depth, n, last = 1, len(text), "{"
    while i < n:
        c = text[i]
        if c == "/" and last in "(,=:[!&|?{};+<>":     # perhaps a regular expression, whose quotes and braces are its own
            mm = REGEX_LIT.match(text, i)
            if mm:
                i, last = mm.end(), "/"
                continue
        if not c.isspace():
            last = c
        if c == "{":
            depth += 1
            i += 1
        elif c == "}":
            depth -= 1
            i += 1
            if depth == 0:
                return i
        elif c == "`":
            i = _template(text, i)
        elif c in "'\"":
            j = i + 1
            while j < n and text[j] != c and text[j] not in "\r\n":
                j += 2 if text[j] == "\\" else 1
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            i += 1
    return n


def scan(text, lang):
    """Tokens of a file: (kind, start, end) with kind NAME, NUMBER, STRING, COMMENT, OP or NL (a line break).
    Never fails: whatever it cannot read becomes a one-character OP."""
    if isinstance(lang, str):
        lang = BY_KEY[lang]
    m = _master(lang)
    sp = lang.special
    out, n, pos = [], len(text), 0
    prev = None                    # the last significant token: (kind, text), for regex literals
    at_line_start = True
    name_re = NAME_PRIME if "haskell" in sp else NAME
    while pos < n:
        c = text[pos]
        if c in "\r\n":
            end = pos + 2 if text.startswith("\r\n", pos) else pos + 1
            out.append(("NL", pos, end))
            pos, at_line_start = end, True
            continue
        s = SPACE.match(text, pos)
        if s:
            pos = s.end()
            continue
        start, kind, end = pos, None, None
        # comments
        if "ruby_doc" in sp and at_line_start and text.startswith("=begin", pos):
            j = re.compile(r"^=end\b[^\r\n]*", re.M).search(text, pos)
            kind, end = "COMMENT", (j.end() if j else n)
        elif "lua" in sp and text.startswith("--", pos):
            mm = LUA_LONG_COMMENT.match(text, pos) or LUA_LINE.match(text, pos)
            kind, end = "COMMENT", mm.end()
        if kind is None:
            for opener, closer in lang.block:
                if text.startswith(opener, pos):
                    if lang.nested:
                        end = _nested_block(text, pos, opener, closer)
                    else:
                        j = text.find(closer, pos + len(opener))
                        end = n if j < 0 else j + len(closer)
                    kind = "COMMENT"
                    break
        if kind is None:
            for opener, rx in m["line"]:
                if text.startswith(opener, pos):
                    if "shell" in sp and opener == "#" and pos > 0 and text[pos - 1] not in " \t\r\n;(&|":
                        continue
                    kind, end = "COMMENT", rx.match(text, pos).end()
                    break
        # strings
        if kind is None:
            mm = None
            if "rust" in sp and c in "rbc":
                mm = RUST_RAW.match(text, pos)
            elif "cpp_raw" in sp and c in "uULR":
                mm = CPP_RAW.match(text, pos)
            elif "csharp" in sp and c in "@$":
                mm = CS_VERBATIM.match(text, pos) or CS_INTERPOLATED.match(text, pos)
            elif "swift_raw" in sp and c == "#":
                mm = SWIFT_RAW.match(text, pos)
            elif "lua" in sp and c == "[":
                mm = LUA_LONG_STRING.match(text, pos)
            if mm:
                kind, end = "STRING", mm.end()
        if kind is None:
            for t, rx in m["triple"]:
                if text.startswith(t, pos):
                    kind, end = "STRING", rx.match(text, pos).end()
                    break
        if kind is None:
            if c == "`" and lang.template:
                kind, end = "STRING", _template(text, pos)
            elif c == "`" and "go_raw" in sp:
                j = text.find("`", pos + 1)
                kind, end = "STRING", (n if j < 0 else j + 1)
            elif c == "'" and "rust" in sp:
                mm = RUST_CHAR.match(text, pos)
                if mm:
                    kind, end = "STRING", mm.end()
                else:                                  # a lifetime or label: 'a, 'static
                    mm = NAME.match(text, pos + 1)
                    kind, end = ("NAME", mm.end()) if mm else ("OP", pos + 1)
            elif c in m["quotes"]:
                rx = SQL_STRING[c] if "sql" in sp else m["quotes"][c]
                kind, end = "STRING", rx.match(text, pos).end()
            elif c == "/" and lang.regex and _regex_allowed(prev):
                mm = REGEX_LIT.match(text, pos)
                if mm and (prev is None or prev[1] != "<") and not text.startswith("/>", pos):     # not a JSX tag's slash
                    kind, end = "STRING", mm.end()
        # names, numbers, operators
        if kind is None:
            mm = NUMBER.match(text, pos) if (c.isdigit() or (c == "." and pos + 1 < n and text[pos + 1].isdigit())) else None
            if mm:
                kind, end = "NUMBER", mm.end()
            else:
                mm = name_re.match(text, pos)
                if mm:
                    kind, end = "NAME", mm.end()
                else:
                    mm = OP.match(text, pos)
                    kind, end = "OP", (mm.end() if mm else pos + 1)
        if end <= start:                               # never loop: at least one character per token
            end = start + 1
        out.append((kind, start, end))
        if kind != "COMMENT":
            prev = (kind, text[start:end])
        pos, at_line_start = end, False
    return out


def _regex_allowed(prev):
    """A slash starts a regex literal after an operator, an opening bracket, a keyword like return, or at the
    start of a file; after a name, number, string or closing bracket it divides."""
    if prev is None:
        return True
    kind, text = prev
    if kind == "OP":
        return text in REGEX_AFTER_OP
    if kind == "NAME":
        return text in REGEX_AFTER_WORD
    return False


# ---- lines: where they start, and what they hold ----------------------------------------------------------

def line_starts(text):
    """Character offset of every line, split at \\n, \\r\\n and \\r only (the same lines as codemap.lines_of)."""
    starts = [0] if text else []
    for mm in NEWLINE.finditer(text):
        if mm.end() < len(text):
            starts.append(mm.end())
    return starts


def analyze(text, lang, tokens=None):
    """Per line: inside (the line starts within a comment or string that began on an earlier line) and kind
    (0 blank, 1 comment only, 2 code). Also returns the tokens and line starts."""
    tokens = scan(text, lang) if tokens is None else tokens
    starts = line_starts(text)
    nlines = len(starts)
    inside, kind = [False] * nlines, [0] * nlines
    for k, a, b in tokens:
        if k == "NL":
            continue
        la = bisect.bisect_right(starts, a) - 1
        lb = bisect.bisect_right(starts, max(a, b - 1)) - 1
        level = 1 if k == "COMMENT" else 2
        for ln in range(la, lb + 1):
            if kind[ln] < level:
                kind[ln] = level
        for ln in range(la + 1, lb + 1):
            inside[ln] = True
    return inside, kind, tokens, starts


# ---- statements, the units of the vector space -----------------------------------------------------------

CONTINUES = {",", ".", "(", "[", "=", "+", "-", "*", "/", "%", "&&", "||", "&", "|", "^", "?", ":", "=>", "->", "??",
             "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<", ">>", "==", "!=", "===", "!==", "<=", ">=",
             "?.", "::", "..", "|>", ":=", "<-"}
PUNCT_ONLY = set("}{)];,")
STATEMENT_LINES = 30          # a statement that runs longer ends at its next line break, whatever the brackets say


def statements(text, lang):
    """Split a file into statements: (first_line, last_line, column, tokens), tokens as (kind, text) pairs with
    kind NAME, NUMBER, OP, STRING or COMMENT, the same shape as lvs's Python lexer gives. A statement ends at a
    line break outside ( ) and [ ] unless the line ends with an operator, or at a semicolon; a comment on its own
    line is a statement of its own. Lines with nothing but closing brackets are left out."""
    lang = BY_KEY[lang] if isinstance(lang, str) else lang
    toks = scan(text, lang)
    starts = line_starts(text)

    def where(off):
        ln = bisect.bisect_right(starts, off) - 1
        return ln + 1, off - starts[ln]

    out, cur, depth, first, col, last = [], [], 0, 0, 0, 0

    def flush():
        nonlocal cur, depth
        if cur and not all(k == "OP" and t in PUNCT_ONLY for k, t in cur):
            out.append((first, last, col, cur))
        cur, depth = [], 0

    for kind, a, b in toks:
        if kind == "NL":
            if cur and ((depth <= 0 and not (cur[-1][0] == "OP" and cur[-1][1] in CONTINUES))
                        or last - first >= STATEMENT_LINES):
                flush()
            continue
        s = text[a:b]
        if kind == "COMMENT" and not cur:
            ln, c = where(a)
            out.append((ln, where(max(a, b - 1))[0], c, [("COMMENT", s)]))
            continue
        if not cur:
            first, col = where(a)
        last = where(max(a, b - 1))[0]
        cur.append((kind, s))
        if kind == "OP":
            if s in "([":
                depth += 1
            elif s in ")]":
                depth -= 1
            elif s == ";" and depth <= 0:
                flush()
    flush()
    return out


# ---- pieces ------------------------------------------------------------------------------------------------

CONT_START = set(".,;:?&|+*=%")


def split_pieces(text, lang, lines):
    """Cut a file into pieces at natural starts, the way the Python splitter does (a declaration at column 0, a
    blank-line break, or a long run), with three things the language's lexer adds: no cut inside a comment or
    string that spans lines, a declaration's leading comments, decorators and attributes travel with it, and a run
    of one-line declarations stays together. `lines` are codemap.lines_of(text). The pieces cover every byte."""
    lang = BY_KEY[lang] if isinstance(lang, str) else lang
    inside, kind, _, _ = analyze(text, lang)
    nlines = len(lines)
    inside += [False] * (nlines - len(inside))
    kind += [0] * (nlines - len(kind))

    def lead(i):
        """a line that belongs to the declaration below it: a comment, a decorator, an attribute"""
        if kind[i] == 1:
            return True
        s = lines[i].lstrip()
        if lang.decorators and s.startswith("@"):
            return True
        return (lang.key == "rust" and s.startswith(("#[", "#!["))) or (lang.key == "csharp" and re.match(r"\[[A-Z]", s)) \
            or (lang.key == "php" and s.startswith("#["))

    cuts = [0]
    for i in range(1, nlines):
        line, prev, size = lines[i], lines[i - 1], i - cuts[-1]
        if size >= HARD_LINES:                          # a long run is cut whatever it is in
            cuts.append(i)
            continue
        if inside[i]:                                   # never inside a comment or string that spans lines
            continue
        first = line[:1]
        col0 = (bool(first.strip()) and first not in "})]" and first not in CONT_START and not line.startswith("</")
                and (first != "/" or line.startswith(("//", "/*"))))
        if (col0 and not prev.strip() and size >= 4) or (size >= MAX_LINES and not prev.strip()):
            cuts.append(i)
            continue
        if col0 and size >= 3 and lang.strong and lang.strong.match(line):
            a = cuts[-1]
            if lead(a) and all(lines[k].strip() for k in range(a, i)):
                continue                                # the piece so far is this declaration's own leading lines
            j = i
            while j - 1 > a and lead(j - 1) and (lines[j - 1].strip() or inside[j - 1]):
                j -= 1                                  # its comments, decorators and attributes go with it
            while j > a and inside[j]:
                j -= 1                                  # a comment is cut before its first line, never inside
            if j > a:
                cuts.append(j)
    cuts.append(nlines)
    spans = list(zip(cuts, cuts[1:]))
    return ["".join(lines[a:b]) for a, b in spans], [(a + 1, b) for a, b in spans]


# ---- a file's one-line intent ----------------------------------------------------------------------------------

SKIP_COMMENT = re.compile(r"(?i)copyright|licen[cs]e|spdx|all rights reserved|\(c\)\s*\d{4}|eslint|prettier|@ts-|tslint"
                          r"|jshint|istanbul|c8 |biome-|deno-|rustfmt|clippy|nolint|noqa|go:build|\+build|go:generate"
                          r"|go:embed|-\*-|vim:|#region|#endregion|@flow|@jsx|environment|@format|@refresh|webpack"
                          r"|swiftlint|ktlint|checkstyle|nolint|pragma|#!|^\s*todo\b|^\s*fixme\b|@generated"
                          r"|^\W*(?:en)?coding[:=]|frozen_string_literal|^\W*@?charset\b|use strict|^\W*(?:#\s*)?include\b"
                          r"|^\W*<(?:reference|amd-module|amd-dependency)\b")
TAG = re.compile(r"^@(?:fileoverview|file|overview|module|description|packagedocumentation|brief|summary)\b[:\s]*", re.I)
DEFS = re.compile(r"(?:^|[\s(])(?:function\*?|class|interface|enum|struct|trait|impl(?:<[^>]*>)?|fn|func|def|defp|defmodule|module"
                  r"|namespace|object|record|protocol|extension|actor|union|type|contract|library|message|service|proc|sub"
                  r"|fun|typealias|mixin)\s+(?:\([^)]*\)\s*)?(?:[\w$.]+::)?([A-Za-z_$][\w$]*)")
VARS = re.compile(r"(?:^|\s)(?:const|let|var|val)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]*)?=")
EXPORTED = re.compile(r"^(?:export\s+(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?(?:function\*?|class|const|let|var"
                      r"|interface|type|enum|namespace)\s+([A-Za-z_$][\w$]*)|pub(?:\([^)]*\))?\s+(?:async\s+)?(?:unsafe\s+)?"
                      r"(?:fn|struct|enum|trait|type|mod|const|static)\s+([A-Za-z_]\w*)|func\s+(?:\([^)]*\)\s*)?([A-Z]\w*)"
                      r"|type\s+([A-Z]\w*)\s+(?:struct|interface)|(?:public\s+)?(?:(?:abstract|final|sealed|static|data|open)\s+)*"
                      r"(?:class|interface|enum|record|object)\s+([A-Z]\w*)|(?:def|defmodule|module|class)\s+([A-Za-z_][\w.:]*))",
                      re.M)


def _clean_comment(text):
    lines = []
    for raw in text.splitlines():
        s = raw.strip()
        s = re.sub(r"^(?:/\*\*+|/\*!?|\*+/|\*+|///?!?|#+|--+\[?=*\[?|<!--|-->|\{-|-\}|#=|=#|=begin|=end)\s?", "", s)
        s = re.sub(r"\s*(?:\*+/|-->|-\}|=#)\s*$", "", s).strip()
        lines.append(s)
    return lines


def intent(text, lang):
    """A file's one-line intent: the first meaningful comment in its first lines (license headers, lint
    directives and separators skipped; a JSDoc @fileoverview tag read); otherwise the names it exports;
    otherwise the empty string."""
    lang = BY_KEY[lang] if isinstance(lang, str) else lang
    starts = line_starts(text)
    limit = starts[INTENT_LINES] if len(starts) > INTENT_LINES else len(text)
    for k, a, b in scan(text[:limit], lang):
        if k != "COMMENT":
            continue
        if a > 0 and text[a - 1] not in "\r\n":         # only comments that begin their line
            line_begin = max(text.rfind("\n", 0, a), text.rfind("\r", 0, a)) + 1
            if text[line_begin:a].strip():
                continue
        body = text[a:b]
        if SKIP_COMMENT.search(body[:400]):
            continue
        for s in _clean_comment(body):
            if not s or not re.search(r"[A-Za-z]{2}", s):
                continue
            s = TAG.sub("", s).strip()
            if not s or (s.startswith("@") and not TAG.match(s)):
                continue
            return s if len(s) <= 100 else s[:99] + "…"
    names = []
    for mm in EXPORTED.finditer(text):
        name = next((g for g in mm.groups() if g), None)
        if name and name not in names:
            names.append(name)
    if names:
        shown = ", ".join(names[:5]) + (f" (+{len(names) - 5} more)" if len(names) > 5 else "")
        line = f"defines {shown}"
        return line if len(line) <= 100 else line[:99] + "…"
    return ""


def owner(label):
    """The name a piece declares, read off its first line (function, class, fn, func, const x = ...), or None."""
    mm = DEFS.search(label) or VARS.search(label)
    return mm.group(1) if mm else None


LEAD_LINE = re.compile(r"\s*(?:$|//|/\*|\*|#|--|@|\[[A-Z]|<!--|\{-|=begin|=end|;)")


def piece_owner(text, upto):
    """The name a piece declares on its first line that is not a comment, decorator or attribute, if that line
    comes before line `upto` (0-based) of the piece; otherwise None (the line at `upto` is the declaration itself,
    or there is none)."""
    for line in NEWLINE.split(text)[:upto]:
        if not LEAD_LINE.match(line):
            return owner(line)
    return None


# ---- statements for the live view: kind, group, label ------------------------------------------------------

MODIFIERS = {"export", "default", "declare", "abstract", "async", "public", "private", "protected", "internal",
             "static", "readonly", "final", "sealed", "open", "override", "virtual", "extern", "inline", "unsafe",
             "pub", "data", "inner", "suspend", "lateinit", "partial", "fileprivate", "mutating", "required",
             "convenience", "lazy", "weak", "transient", "synchronized", "native", "strictfp", "local"}
DEFINES = {"function", "class", "interface", "enum", "struct", "trait", "impl", "fn", "func", "defp", "defmodule",
           "module", "namespace", "object", "record", "protocol", "extension", "actor", "union", "type", "typedef",
           "contract", "library", "message", "service", "proc", "sub", "macro", "fun", "typealias", "template",
           "mixin", "defmacro", "resource", "def"}
IMPORTS = {"import", "use", "using", "require", "include", "from", "package", "require_relative", "library", "mod"}
FLOW = {"if", "else", "elif", "elsif", "for", "foreach", "while", "do", "switch", "case", "match", "when", "try",
        "catch", "finally", "except", "return", "throw", "raise", "yield", "break", "continue", "goto", "defer",
        "guard", "loop", "select", "unless", "until", "rescue", "ensure"}
ASSIGN = {"=", ":=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", ">>>=", "**=", "??=", "||=", "&&=",
          "<-"}


def classify(tokens, lang):
    """(kind, group, label) of a statement, the same groups as the Python live view: 0 definitions, 1 control
    flow, 2 assignments, 3 other."""
    code = [(k, t) for k, t in tokens if k != "COMMENT"]
    if not code:
        return "comment", 3, ""
    words = [t for _, t in code]
    if words[0] in ("@", "#") and len(words) > 1 and (words[0] == "@" or words[1] == "["):
        return "decorator", 0, ""
    i = 0
    while i < len(words) - 1 and words[i] in MODIFIERS:
        i += 1
    head = words[i]
    if head in DEFINES:
        name = next((t for k, t in code[i + 1:] if k == "NAME"), "")
        return head, 0, f"{head} {name}".strip()
    if head in IMPORTS or (head == "#" and len(words) > 1 and words[1] in ("include", "import")):
        return "import", 0, ""
    if head in FLOW or head == "}" and len(words) > 1 and words[1] in FLOW:
        return (words[1] if head == "}" else head), 1, ""
    depth = 0
    for kind, text in code:
        if kind != "OP":
            continue
        if text in "([{":
            depth += 1
        elif text in ")]}":
            depth -= 1
        elif depth <= 0 and text in ASSIGN:
            return "assignment", 2, ""
    if all(kind == "STRING" for kind, _ in code):
        return "string", 3, ""
    return ("call" if "(" in words else "expression"), 3, ""
