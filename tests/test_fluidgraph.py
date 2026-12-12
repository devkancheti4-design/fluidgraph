"""The whole tool, tested on small made-up projects. Run with: python -m pytest   (or python -m unittest discover tests)"""

import contextlib
import csv
import io
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from fluidgraph import ask, assistants, cli, export, extract, githook, graph, hooks, laws, mcp, page, report, say, store  # noqa: E402

SHOP = {
    "shop/__init__.py": "",
    "shop/money.py": '''"""Money, in cents"""

RATE = 21
MAX_ORDERS_PER_DAY = 40


def round_up(cents: int) -> int:
    """Round a money amount to whole euros, halves going up."""
    return (cents + 50) // 100 * 100


def with_tax(cents: int) -> int:
    # TODO: rates per country
    return round_up(cents + cents * RATE // 100)
''',
    "shop/cart.py": '''"""A shopping cart"""

from .money import with_tax
from . import money


class Base:
    def total(self):
        return 0


class Cart(Base):
    def __init__(self):
        self.items = []

    def add(self, cents):
        self.items.append(cents)
        return self

    def total(self):
        return with_tax(sum(self.items))

    def receipt(self):
        return f"{self.total()} ({money.round_up(5)})"


def checkout(cart: Cart):
    return cart.total()
''',
    "tests/test_cart.py": '''from shop.cart import Cart, checkout


def test_total():
    assert checkout(Cart().add(100)) == 121
''',
    "web/app.ts": '''import { send } from "./net";

export class App {
  start(): void {
    this.draw();
    send("hello");
  }
  draw(): void {}
}
''',
    "web/net.ts": '''export function send(text: string): void {
  console.log(text);
}
''',
    "srv/main.go": '''package main

import "fmt"

func helper(n int) int {
	return n + 1
}

func main() {
	fmt.Println(helper(2))
}
''',
}


def write(root, files):
    for path, text in files.items():
        full = os.path.join(root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
            if isinstance(e.code, str):
                err.write(e.code)
    return code, out.getvalue(), err.getvalue()


class Shop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(os.path.join(tmp.name, "proj"))
        self.home = os.path.realpath(tmp.name) + "/home"
        os.makedirs(self.home)
        write(self.root, SHOP)
        self.p = store.Project(self.root, create=True)
        self.p.update(full=True)
        self.addCleanup(self.p.close)
        self.g = graph.Graph(self.p)
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "CLAUDE_PROJECT_DIR", "FLUIDGRAPH_ROOT", "XDG_CONFIG_HOME")}
        env.update(HOME=self.home, USERPROFILE=self.home, APPDATA=self.home + "/AppData")
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.root)

    def names(self, rows):
        return [r[0].qual for r in rows]


class Links(Shop):
    def test_calls_inside_and_across_files(self):
        self.assertEqual(self.names(self.g.callers(self.g.one("with_tax"))), ["Cart.total"])
        self.assertEqual(sorted(self.names(self.g.callers(self.g.one("round_up")))), ["Cart.receipt", "with_tax"])
        self.assertEqual(self.names(self.g.callees(self.g.one("Cart.total"))), ["with_tax"])

    def test_a_typed_parameter_tells_which_method_is_meant(self):
        self.assertIn("checkout", self.names(self.g.callers(self.g.one("Cart.total"))))
        self.assertNotIn("checkout", self.names(self.g.callers(self.g.one("Base.total"))))

    def test_base_classes(self):
        self.assertIn("Base", [x[0].qual for x in self.g.callees(self.g.one("Cart")) if "base" in x[1]])

    def test_typescript_and_go(self):
        self.assertEqual(self.names(self.g.callers(self.g.one("send"))), ["App.start"])
        self.assertEqual(self.names(self.g.callers(self.g.one("App.draw"))), ["App.start"])
        self.assertEqual(self.names(self.g.callers(self.g.one("helper"))), ["main"])

    def test_react(self):
        write(self.root, {"ui/App.tsx": "import React from 'react';\n\nexport const Card: React.FC = () => (\n  <p>hi</p>\n);\n\nexport default function App() {\n  return <Card />;\n}\n",
                          "ui/main.tsx": "import App from './App';\n\nrender(<App />);\n"})
        self.p.update()
        self.assertIn("ui/main.tsx", [f for _, _, f, *_ in self.callers_files("App", "ui/App.tsx")])
        self.assertEqual(self.names(self.g.callers(self.g.one("Card"))), ["App"])

    def callers_files(self, name, path):
        return [(name, path, f) for f, in self.p.db.execute(
            "SELECT f.path FROM links l JOIN files f ON f.id=l.file JOIN defs d ON d.id=l.dst JOIN files g ON g.id=d.file WHERE d.qual=? AND g.path=?", (name, path))]

    def test_methods_named_like_another_languages_words(self):
        write(self.root, {"web/k.js": "export class K {\n  go() { this.match(); }\n  match() { return 1; }\n}\n"})
        self.p.update()
        self.assertEqual(self.names(self.g.callers(self.g.one("K.match"))), ["K.go"])

    def test_an_import_line_is_not_a_use(self):
        write(self.root, {"web/z.ts": "import { send } from \"./net\";\n"})
        self.p.update()
        self.assertEqual(len(self.g.callers(self.g.one("send"))), 1)

    def test_a_library_is_not_the_project(self):
        write(self.root, {"shop/lib.py": "import numpy as np\n\n\ndef f(x):\n    return np.round_up(x)\n"})
        self.p.update()
        self.assertNotIn("f", self.names(self.g.callers(self.g.one("round_up"))))

    CLICKY = {
        "cl/types.py": '''import typing as t

T = t.TypeVar("T")


class ParamType(t.Generic[T]):
    def to_info_dict(self):
        return {"name": self.name}

    def fail(self, message):
        raise ValueError(message)

    def convert(self, value):
        return value


class BoolParamType(ParamType[bool]):
    def convert(self, value):
        if value is None:
            self.fail("not a bool")
        return bool(value)


class Choice(ParamType):
    def to_info_dict(self):
        info = super().to_info_dict()
        return info

    def fail(self, message):
        return super().fail(message.upper())

    def convert(self, value):
        return self.fail(value)
''',
        "cl/more.py": '''from .types import ParamType as PT


class Path(PT):
    def convert(self, value):
        self.fail("no such path")
''',
        "cl/other.py": '''class Job:
    def fail(self, why):
        return why

    def run(self):
        self.fail("late")
''',
        "cl/files.py": '''class LazyFile:
    def open(self):
        return open(self.name)

    def next(self):
        return next(iter(self.lines))


class Cycler:
    def next(self):
        return 1
''',
        "cl/use.py": '''def first(items):
    with open("/dev/null", "w") as fh:
        fh.write("")
    return next(i for i in items)
''',
        "cl/own.py": '''def open(path):
    return path


def use():
    return open("x")
''',
        "cl/took.py": '''from .own import open
from .own import use as go


def f():
    return open("y")


def g():
    return go()
'''}

    def test_a_builtin_is_not_a_method(self):
        write(self.root, self.CLICKY)
        self.p.update()
        for name in ("LazyFile.open", "LazyFile.next", "Cycler.next"):
            n = self.g.one(name)
            self.assertEqual(self.names(self.g.callers(n, sure=False)), [], name)
            self.assertEqual([r[0] for r in self.g.loose(n)], [], name)
            self.assertEqual(self.g.affected(n, sure=False), [], name)

    def test_a_builtins_name_is_the_projects_where_the_file_says_so(self):
        write(self.root, self.CLICKY)
        self.p.update()
        self.assertEqual(sorted(self.names(self.g.callers(self.g.one("cl/own.py:open")))), ["f", "use"])
        self.assertEqual(self.names(self.g.callers(self.g.one("cl/own.py:use"))), ["g"])

    def test_inherited_methods(self):
        write(self.root, self.CLICKY)
        self.p.update()
        fail = self.names(self.g.callers(self.g.one("ParamType.fail")))
        for who in ("BoolParamType.convert", "Choice.fail", "Path.convert"):
            self.assertIn(who, fail)
        self.assertNotIn("Choice.convert", fail)               # it calls Choice's own fail
        self.assertNotIn("Job.run", self.names(self.g.callers(self.g.one("ParamType.fail"), sure=False)))
        self.assertEqual(self.names(self.g.callers(self.g.one("Job.fail"), sure=False)), ["Job.run"])
        self.assertEqual(self.names(self.g.callers(self.g.one("ParamType.to_info_dict"))), ["Choice.to_info_dict"])
        self.assertNotIn("Choice.to_info_dict", self.names(self.g.callers(self.g.one("Choice.to_info_dict"), sure=False)))
        bases = [x[0].qual for x in self.g.callees(self.g.one("BoolParamType")) if "base" in x[1]]
        self.assertEqual(bases, ["ParamType"])

    def test_inherited_methods_called_without_a_receiver(self):
        write(self.root, {"j/base/Base.java": "package base;\npublic class Base {\n  protected void save() {}\n  protected void save(int n) {}\n}\n",
                          "j/app/Form.java": "package app;\nimport base.Base;\npublic class Form extends Base {\n  void send() { save(); }\n}\n",
                          "j/app/Disk.java": "package app;\npublic class Disk {\n  void save() {}\n  void flush() { save(); }\n}\n"})
        self.p.update()
        got = self.p.db.execute("SELECT s.qual, d.qual FROM links l JOIN defs s ON s.id=l.src JOIN defs d ON d.id=l.dst WHERE d.name='save' AND l.level=2").fetchall()
        self.assertEqual(sorted(set(got)), [("Disk.flush", "Disk.save"), ("Form.send", "Base.save")])

    def test_a_likely_use_is_never_called_no_use(self):
        n = self.g.one("with_tax")
        self.p.db.execute("UPDATE links SET level=1 WHERE dst=?", (n.id,))
        self.assertEqual(self.names(self.g.callers(n)), [])
        for cmd in ("callers", "affected", "explain"):
            code, out, _ = run(cmd, "with_tax")
            self.assertNotIn("is seen to use", out, cmd)
            self.assertIn("likely to use it too (1 place): shop/cart.py", out, cmd)
        code, out, _ = run("callers", "with_tax", "--likely")
        self.assertIn("Cart.total  (likely)", out)
        self.assertNotIn("likely to use it too", out)

    def test_names_seen_only_where_they_are(self):
        write(self.root, {"z.py": "class A:\n    def wrap(f):\n        return f\n\n    @wrap\n    def b(self):\n        def inner():\n            return 1\n        return inner()\n\n"
                                  "    def c(self):\n        return wrap(inner)\n",
                          "z.rs": "mod foo { pub fn bar() {} }\nuse crate::foo::bar;\nfn main_one() { bar(); }\n",
                          "z.go": "package a\n\ntype T struct{}\n\nfunc (t T) copy() int { return 1 }\n\nfunc x() { copy(nil, nil) }\n"})
        self.p.update()
        self.assertNotIn("A.c", self.names(self.g.callers(self.g.one("A.wrap"), sure=False)))
        self.assertIn("A", self.names(self.g.callers(self.g.one("A.wrap"), sure=False)))
        self.assertEqual(self.names(self.g.callers(self.g.one("A.b.inner"))), ["A.b"])
        self.assertIn("main_one", self.names(self.g.callers(self.g.one("foo.bar"), sure=False)))
        self.assertEqual(self.names(self.g.callers(self.g.one("T.copy"), sure=False)), [])

    def test_affected_and_tests(self):
        got = [x.qual for _, x, *_ in self.g.affected(self.g.one("round_up"))]
        for name in ("with_tax", "Cart.total", "checkout"):
            self.assertIn(name, got)
        self.assertIn("test_total", [x.qual for _, x in self.g.tests(self.g.one("checkout"))])

    def test_path(self):
        way, chain = self.g.path(self.g.one("checkout"), self.g.one("round_up"))
        self.assertEqual(way, "forward")
        self.assertEqual([c[0].qual for c in chain], ["checkout", "Cart.total", "with_tax", "round_up"])

    def test_names(self):
        self.assertEqual(self.g.one("Cart.total").path, "shop/cart.py")
        self.assertEqual(self.g.one("shop/money.py:with_tax").qual, "with_tax")
        self.assertEqual(self.g.one("money.py:8").qual, "round_up")
        with self.assertRaises(graph.Ambiguous):
            self.g.one("total")
        with self.assertRaises(graph.NotFound) as e:
            self.g.one("round_upp")
        self.assertIn("round_up", e.exception.near)

    def test_the_text_does_not_settle_everything_and_says_so(self):
        write(self.root, {"shop/x.py": "def f(thing):\n    return thing.receipt()\n"})
        self.p.update()
        n = self.g.one("Cart.receipt")
        self.assertEqual(self.names(self.g.callers(n)), [])
        self.assertEqual([r[0] for r in self.g.loose(n)], ["shop/x.py"])
        self.assertIn("shop/x.py:2", say.loose(self.g, n))
        self.assertNotIn("Cart.receipt", [x.qual for x in self.g.uncalled()])

    def test_cycles_areas_hubs_notes(self):
        write(self.root, {"shop/a.py": "from . import b\n", "shop/b.py": "from . import a\n"})
        self.p.update()
        self.assertIn(["shop/a.py", "shop/b.py"], self.g.cycles())
        self.assertEqual(sum(len(a["files"]) for a in self.g.areas()), self.p.counts()["files"])
        self.assertTrue(self.g.hubs(3))
        self.assertIn("rates per country", self.g.notes(["TODO"])[0][3])


class Keeping(Shop):
    def dump(self, p):
        name = {i: f"{path}::{q}" for i, path, q in p.db.execute("SELECT d.id, f.path, d.qual FROM defs d JOIN files f ON f.id=d.file")}
        file = dict(p.db.execute("SELECT id, path FROM files"))
        return dict(
            defs=sorted(name.values()),
            links=sorted((name.get(s, ""), file[f], name[d], h, lv, ln) for s, f, d, h, lv, ln in p.db.execute("SELECT src,file,dst,how,level,line FROM links")),
            loose=sorted((name.get(s, ""), file[f], n, ln) for s, f, n, ln in p.db.execute("SELECT src,file,name,line FROM loose")),
            imports=sorted((file[a], file[b]) for a, b in p.db.execute("SELECT file,target FROM imports")),
            text={path: p.file_text(path) for path in file.values()},
            words=sorted((w, len(store.unpack(b))) for w, b in p.db.execute("SELECT word, ids FROM words")))

    def same_as_new(self):
        with tempfile.TemporaryDirectory() as t:
            for path in self.dump(self.p)["text"]:
                write(t, {path: open(os.path.join(self.root, path), encoding="utf-8", newline="").read()})
            q = store.Project(t, create=True)
            q.update(full=True)
            a, b = self.dump(self.p), self.dump(q)
            q.close()
        for k in a:
            self.assertEqual(a[k], b[k], k)

    def test_every_file_byte_for_byte(self):
        odd = {"odd/crlf.py": "a = 1\r\n\r\n\r\ndef f():\r\n    return a\r\n", "odd/empty.py": "", "odd/no_end.py": "x = 1", "odd/broken.py": "def f(:\n  (((\n",
               "odd/uni.py": "# naïve ☃\ndef café():\n    return '☃'\n", "odd/blank.py": "\n\n\n"}
        write(self.root, odd)
        self.p.update()
        for path, text in {**SHOP, **odd}.items():
            if text:
                self.assertEqual(self.p.file_text(path), text, path)
        code, out, _ = run("check")
        self.assertEqual(code, 0, out)
        code, out, _ = run("rebuild", self.home + "/copy")
        for path, text in {**SHOP, **odd}.items():
            with open(os.path.join(self.home, "copy", path), "rb") as fh:
                self.assertEqual(fh.read(), text.encode(), path)

    def test_an_update_gives_the_graph_a_new_build_would(self):
        rnd = random.Random(7)
        steps = [
            {"shop/money.py": SHOP["shop/money.py"].replace("round_up", "round_off")},
            {"shop/cart.py": SHOP["shop/cart.py"].replace("from .money import with_tax", "from .money import with_tax as taxed").replace("return with_tax(", "return taxed(")},
            {"shop/money.py": SHOP["shop/money.py"]},
            {"shop/extra.py": "from shop.cart import Cart\n\n\nclass Big(Cart):\n    def total(self):\n        return super().total() * 2\n"},
            {"shop/__init__.py": "from .money import with_tax\nfrom .cart import Cart\n", "use.py": "import shop\n\n\ndef go():\n    return shop.with_tax(shop.Cart().total())\n"},
            {"web/net.ts": "export function post(text: string): void {}\n"},
        ]
        for s in steps:
            write(self.root, s)
            self.p.update()
            self.same_as_new()
        for _ in range(12):
            path = rnd.choice(["shop/money.py", "shop/cart.py", "use.py", "shop/extra.py"])
            full = os.path.join(self.root, path)
            if rnd.random() < .25 and os.path.exists(full):
                os.remove(full)
            else:
                lines = (SHOP.get(path) or "def go():\n    return with_tax(3)\n\n\ndef with_tax(x):\n    return x\n").split("\n")
                del lines[rnd.randrange(len(lines))]
                write(self.root, {path: "\n".join(lines)})
            self.p.update()
            self.same_as_new()

    def test_an_update_follows_what_classes_inherit(self):
        a = "class A:\n    def hit(self):\n        return 1\n\n\nclass B:\n    def hit(self):\n        return 2\n"
        mid = "from lib.a import A, B\n\n\nclass M(A):\n    pass\n"
        use = "from lib.mid import M\n\n\nclass U(M):\n    def go(self):\n        return self.hit()\n\n\ndef f(m: M):\n    return m.hit()\n"
        both = {"lib/__init__.py": "", "lib/a.py": a, "lib/mid.py": mid, "lib/use.py": use}
        steps = [both,
                 {"lib/mid.py": mid.replace("M(A)", "M(B)")},
                 {"lib/mid.py": mid.replace("M(A)", "M(A, B)")},
                 {"lib/mid.py": mid.replace("import A, B", "import A as X, B").replace("M(A)", "M(X)")},
                 {"lib/mid.py": mid.replace("import A, B", "import B as X").replace("M(A)", "M(X)")},
                 {"lib/mid.py": "from other import A\n\n\nclass M(A):\n    pass\n"},
                 {"other.py": "from lib.a import A\n"},
                 {"other/__init__.py": ""},
                 {"lib/mid.py": mid},
                 {"lib/__init__.py": "from .mid import *\n"},
                 {"lib/use.py": use.replace("from lib.mid import M", "from lib import M")},
                 {"lib/a.py": a.replace("class B:", "class B(A):")},
                 {"lib/a.py": a.replace("def hit(self):\n        return 1", "def miss(self):\n        return 1")}]
        for k, s in enumerate(steps):
            if k == 7:
                os.remove(os.path.join(self.root, "other.py"))
            write(self.root, s)
            self.p.update()
            self.same_as_new()
        for path in ("lib/a.py", "lib/mid.py", "lib/__init__.py"):
            os.remove(os.path.join(self.root, path))
            self.p.update()
            self.same_as_new()

    def test_nothing_changed_nothing_read(self):
        self.assertEqual(self.p.update()["read"], 0)
        os.utime(os.path.join(self.root, "shop/money.py"))
        self.assertEqual(self.p.update()["read"], 0)

    def test_files_left_out(self):
        write(self.root, {".fluidgraphignore": "gen/\n*_pb2.py\n!keep_pb2.py\n", "gen/x.py": "a = 1\n", "z_pb2.py": "a = 1\n", "keep_pb2.py": "a = 1\n",
                          "node_modules/m/i.js": "x()\n", ".hidden/x.py": "a = 1\n"})
        with open(os.path.join(self.root, "bad.py"), "wb") as fh:
            fh.write(b"\xff\xfe\x00bad")
        self.p.update()
        have = {x for x, in self.p.db.execute("SELECT path FROM files")}
        self.assertIn("keep_pb2.py", have)
        for x in ("gen/x.py", "z_pb2.py", "node_modules/m/i.js", ".hidden/x.py", "bad.py"):
            self.assertNotIn(x, have)

    def test_a_store_made_by_other_laws_is_made_again(self):
        self.p.set("format", "1")
        self.p.set("exclude", '["gen/"]')
        self.p.close()
        self.p = store.Project(self.root)
        self.assertEqual(self.p.get("exclude"), '["gen/"]')
        self.p.refresh()
        self.assertEqual(self.p.counts()["files"], len([f for f, t in SHOP.items()]))

    def test_pack(self):
        rnd = random.Random(1)
        for _ in range(50):
            xs = sorted(rnd.sample(range(1, 10 ** 6), rnd.randrange(0, 80)))
            self.assertEqual(store.unpack(store.pack(xs)), xs)

    def test_git_ignored_files_stay_out(self):
        subprocess.run(["git", "init", "-q", self.root], check=True)
        write(self.root, {".gitignore": "secret.py\n", "secret.py": "key = 1\n"})
        self.p.update()
        self.assertNotIn("secret.py", {x for x, in self.p.db.execute("SELECT path FROM files")})


class Laws(Shop):
    def test_the_tables_are_the_proven_ones(self):
        self.assertEqual(laws.intact(), [])
        with mock.patch.object(laws, "LINK", [0] * 256):
            self.assertEqual(laws.intact(), ["LINK"])

    def test_ask_answers_from_the_code(self):
        got = ask.ask(self.p, 'Which function has this docstring: "Round a money amount to whole euros, halves going up."?', self.g)
        self.assertTrue(got.startswith("ANSWER"), got)
        self.assertIn("round_up — shop/money.py:7", got)

    def test_ask_hands_over_pieces_when_it_cannot(self):
        got = ask.ask(self.p, "how is tax added to the cart?", self.g)
        self.assertIn("PIECES", got)
        self.assertIn("NO PIECE", ask.ask(self.p, "zzz qqq xyzzy", self.g))


class Commands(Shop):
    def test_exit_codes(self):
        self.assertEqual(run("callers", "with_tax")[0], 0)
        self.assertEqual(run("callers", "total")[0], 3)
        self.assertEqual(run("callers", "nosuchname")[0], 4)
        self.assertEqual(run("path", "send", "helper")[0], 4)
        self.assertEqual(run("nosuchcommand")[0], 2)
        os.chdir(self.home)
        code, _, err = run("map")
        self.assertEqual(code, 1)
        self.assertIn("fluidgraph build", err)

    def test_every_lookup_prints_something(self):
        for argv in (["map"], ["ask", "what is RATE?"], ["explain", "Cart"], ["def", "Cart"], ["callers", "round_up"], ["callees", "checkout"], ["affected", "round_up"],
                     ["tests", "checkout"], ["path", "checkout", "round_up"], ["importers", "shop/money.py"], ["outline", "cart.py"], ["hubs"], ["areas"], ["cycles"],
                     ["uncalled"], ["notes"], ["files"], ["files", "shop"], ["find", "tax"], ["find", "tax", "--in", "web"], ["get", "checkout"], ["get", "1", "Cart.add"],
                     ["status"], ["check"]):
            code, out, err = run(*argv)
            self.assertIn(code, (0, 3), (argv, out, err))
            self.assertTrue(out.strip(), argv)
        for argv in (["explain", "Cart"], ["callers", "round_up"], ["affected", "round_up"], ["hubs"], ["areas"], ["path", "checkout", "round_up"], ["outline", "cart.py"]):
            json.loads(run(*argv, "--json")[1])

    def test_get_is_exact(self):
        _, out, _ = run("get", "checkout")
        self.assertEqual(out, "--- shop/cart.py:27-28 ---\ndef checkout(cart: Cart):\n    return cart.total()\n")

    def test_a_lookup_sees_a_change_made_a_moment_ago(self):
        self.p.set("checked", 0)
        write(self.root, {"shop/new.py": "from .money import with_tax\n\n\ndef late():\n    return with_tax(1)\n"})
        self.assertIn("shop/new.py:5  late", run("callers", "with_tax")[1])

    def test_diff(self):
        git = lambda *a: subprocess.run(["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], check=True, capture_output=True)  # noqa: E731
        self.assertEqual(run("diff")[0], 1)
        git("init", "-q")
        git("add", "-A")
        git("commit", "-qm", "x")
        self.assertEqual(run("diff")[0], 4)
        write(self.root, {"shop/money.py": SHOP["shop/money.py"].replace("+ 50", "+ 49")})
        self.p.set("checked", 0)
        code, out, _ = run("diff", "--depth", "4")
        self.assertEqual(code, 0)
        for text in ("def round_up", "with_tax", "tests/test_cart.py"):
            self.assertIn(text, out)

    def test_clean(self):
        run("install", "claude")
        self.assertEqual(run("clean")[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".fluidgraph", "graph.db")))
        self.assertEqual(run("uninstall")[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".mcp.json")))

    def test_a_build_prints_no_warnings_about_the_code_it_reads(self):
        write(self.root, {"odd.py": '"""an odd \\[ escape"""\nX = "\\z"\n'})
        env = {k: v for k, v in os.environ.items() if k != "PYTHONWARNINGS"}
        env["PYTHONPATH"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")
        r = subprocess.run([sys.executable, "-m", "fluidgraph", "build"], capture_output=True, text=True, cwd=self.root, env=env, timeout=60)
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("Warning", r.stdout + r.stderr)

    def test_never_a_whole_home_folder(self):
        self.assertNotEqual(run("build", self.home)[0], 0)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".fluidgraph")))

    def test_git_hook(self):
        subprocess.run(["git", "init", "-q", self.root], check=True)
        own = os.path.join(self.root, ".git", "hooks", "post-commit")
        write(self.root, {".git/hooks/post-commit": "#!/bin/sh\necho mine\nexit 0\n"})
        run("git-hook", "install")
        run("git-hook", "install")
        text = open(own).read()
        self.assertEqual(text.count(githook.START), 1)
        self.assertLess(text.index(githook.START), text.index("exit 0"))
        self.assertTrue(os.access(own, os.X_OK))
        run("git-hook", "remove")
        self.assertEqual(open(own).read(), "#!/bin/sh\necho mine\nexit 0\n")
        self.assertFalse(os.path.exists(os.path.join(self.root, ".git", "hooks", "post-merge")))


class WrittenOut(Shop):
    def test_exports(self):
        d = export.data(self.p, self.g, "shop")
        ids = {n["id"] for n in d["nodes"]}
        self.assertTrue(all(e["source"] in ids and e["target"] in ids for e in d["links"]))
        self.assertEqual(json.loads(export.as_json(d)), json.loads(json.dumps(d)))
        ET.fromstring(export.as_graphml(d))
        self.assertTrue(export.as_dot(d).startswith("digraph"))
        self.assertIn("flowchart", export.as_mermaid(d))
        self.assertGreater(len(list(csv.reader(io.StringIO(export.as_csv(d))))), 3)
        m = export.merge([d, d])
        self.assertEqual(len(m["nodes"]), 2 * len(d["nodes"]))
        for f in ("json", "graphml", "dot", "mermaid", "csv"):
            self.assertEqual(run("export", f)[0], 0)
        self.assertEqual(run("wiki", os.path.join(self.home, "wiki"))[0], 0)
        self.assertTrue(os.listdir(os.path.join(self.home, "wiki")))

    def test_the_page_needs_nothing_from_outside(self):
        write(self.root, {"shop/evil.py": "def f():\n    '''</script><script>alert(1)</script>'''\n", "shop/</script><b>.py": "def g():\n    pass\n"} if os.name != "nt" else {})
        self.p.update()
        text = page.page(self.p, self.g, "</title><script>alert(1)</script>")
        self.assertNotIn("http://", text)
        self.assertNotIn("https://", text)
        self.assertNotIn("alert(1)</script>", text)
        blob = text.split('id="data">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(len(json.loads(blob)["files"]), self.p.counts()["files"])

    def test_report(self):
        text = report.report(self.p, self.g, "shop")
        for x in ("# shop", "## Areas", "## Hubs"):
            self.assertIn(x, text)


class Hooks(Shop):
    def hook(self, payload, assistant="claude", event="after"):
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", mock.Mock(buffer=io.BytesIO(raw.encode()))), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["hook", assistant, event]), 0)
        return json.loads(out.getvalue()) if out.getvalue() else None

    def search(self, out, command="grep -rn x .", session="", **kw):
        return self.hook(dict(session_id=session, cwd=self.root, tool_name="Bash", tool_input=dict(command=command), tool_response=dict(stdout=out, stderr="")), **kw)

    HIT = "shop/money.py:12:def with_tax(cents: int) -> int:\n"

    def test_speaks_only_where_the_law_says_so(self):
        with mock.patch.object(hooks, "BOLT", [1] * 256):
            got = self.search(self.HIT)["hookSpecificOutput"]
            self.assertEqual(got["hookEventName"], "PostToolUse")
            self.assertIn("shop/money.py:12-14 with_tax; used by shop/cart.py:21 total", got["additionalContext"])
        with mock.patch.object(hooks, "BOLT", [0] * 256):
            self.assertIsNone(self.search(self.HIT))

    def test_the_word(self):
        n = self.g.one("with_tax")
        self.assertEqual(hooks.bolt_word([12], dict(hit={12}, seen={12}), n, 1, 1), 4 | 8)
        self.assertEqual(hooks.bolt_word([12, 14], dict(hit={12, 14}, seen={12, 14}), n, 12, 2), 3 | 4 | 16 | 128)

    def test_never_twice_in_a_session_and_never_what_was_just_printed(self):
        with mock.patch.object(hooks, "BOLT", [1] * 256):
            self.assertTrue(self.search(self.HIT, session="s"))
            self.assertIsNone(self.search(self.HIT, session="s"))
            self.assertTrue(self.search(self.HIT, session="t"))
            both = self.HIT + "shop/cart.py:21:        return with_tax(sum(self.items))\n"
            text = self.search(both, session="u")["hookSpecificOutput"]["additionalContext"]
            self.assertNotIn("used by shop/cart.py:21", text)

    def test_stale_or_foreign_lines_say_nothing(self):
        with mock.patch.object(hooks, "BOLT", [1] * 256):
            self.assertIsNone(self.search("shop/money.py:12:def something_else():\n"))
            self.assertIsNone(self.search("/etc/hosts:1:127.0.0.1\n"))
            self.assertIsNone(self.search(self.HIT, command="ls -la"))

    def test_grep_tool_and_other_assistants(self):
        with mock.patch.object(hooks, "BOLT", [1] * 256):
            hit = dict(cwd=self.root, tool_name="Grep", tool_input=dict(pattern="x"), tool_response=dict(mode="content", content=self.HIT))
            self.assertTrue(self.hook(hit))
            got = self.hook(dict(conversation_id="c", workspace_roots=[self.root], tool_name="Shell", tool_input=dict(command="rg -n x"),
                                 tool_output=json.dumps(dict(output=self.HIT))), "cursor")
            self.assertIn("with_tax", got["additional_context"])
            got = self.hook(dict(cwd=self.root, tool_name="bash", tool_input=dict(command="grep -n x shop/money.py"),
                                 tool_result=dict(text_result_for_llm="12:def with_tax(cents: int) -> int:")), "copilot")
            self.assertIn("with_tax", got["additionalContext"])
            got = self.hook(dict(cwd=self.root, tool_name="run_shell_command", tool_input=dict(command="grep -rn x ."), tool_response=dict(llmContent=self.HIT)), "gemini")
            self.assertEqual(got["hookSpecificOutput"]["hookEventName"], "AfterTool")

    def edit(self, path, a, b, **kw):
        text = open(os.path.join(self.root, path)).read()
        self.assertIn(a, text)
        write(self.root, {path: text.replace(a, b)})
        return self.hook(dict(session_id=kw.pop("session", ""), cwd=self.root, tool_name="Edit", tool_input=dict(file_path=os.path.join(self.root, path))), **kw)

    def test_an_edit_that_breaks_callers(self):
        got = self.edit("shop/money.py", "def with_tax(cents: int) -> int:", "def with_tax(cents: int, country: str) -> int:")
        self.assertIn("with_tax changed its signature; used by shop/cart.py:21", got["hookSpecificOutput"]["additionalContext"])
        got = self.edit("shop/money.py", "def round_up(", "def rounded(")
        self.assertIn("round_up is no longer in shop/money.py; used by shop/cart.py:24", got["hookSpecificOutput"]["additionalContext"])

    def test_an_edit_that_breaks_nothing(self):
        self.assertIsNone(self.edit("shop/money.py", "+ 50", "+ 49"))
        self.assertEqual(self.p.file_text("shop/money.py").count("+ 49"), 1)

    def test_a_patch(self):
        write(self.root, {"shop/money.py": SHOP["shop/money.py"].replace("def with_tax(cents: int)", "def with_tax(cents: int, land)")})
        got = self.hook(dict(cwd=self.root, tool_name="apply_patch", tool_input=dict(command="*** Begin Patch\n*** Update File: shop/money.py\n@@\n*** End Patch")), "codex")
        self.assertIn("with_tax", got["hookSpecificOutput"]["additionalContext"])

    def test_prompts(self):
        say_ = lambda t, s="": self.hook(dict(session_id=s, cwd=self.root, prompt=t), event="prompt")     # noqa: E731
        got = say_("Make `with_tax` faster")["hookSpecificOutput"]
        self.assertEqual(got["hookEventName"], "UserPromptSubmit")
        self.assertIn("shop/money.py:12-14 def with_tax", got["additionalContext"])
        self.assertIsNone(say_("Make the page load faster, please"))
        self.assertIsNone(say_("what does total() do?"))                                                    # several definitions: silence

    def test_never_in_the_way(self):
        for raw in ("", "nonsense", "[]", "{}", '{"tool_name":"Bash"}', '{"tool_name":"Bash","tool_input":"x","tool_response":7,"cwd":"/nowhere/at/all"}'):
            self.assertIsNone(self.hook(raw))
        os.chdir(self.home)
        self.assertIsNone(self.hook(dict(cwd=self.home, tool_name="Bash", tool_input=dict(command="grep -n x y"), tool_response=self.HIT)))


class Mcp(Shop):
    def setUp(self):
        super().setUp()
        self.s = mcp.Server(self.root)

    def call(self, name, **args):
        r = self.s.handle(dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=name, arguments=args)))["result"]
        return r["isError"], r["content"][0]["text"]

    def test_handshake(self):
        r = self.s.handle(dict(jsonrpc="2.0", id=1, method="initialize", params=dict(protocolVersion="2025-03-26")))["result"]
        self.assertEqual(r["protocolVersion"], "2025-03-26")
        r = self.s.handle(dict(jsonrpc="2.0", id=1, method="initialize", params=dict(protocolVersion="1999-01-01")))["result"]
        self.assertEqual(r["protocolVersion"], mcp.LATEST)
        self.assertIsNone(self.s.handle(dict(jsonrpc="2.0", method="notifications/initialized")))
        self.assertEqual(self.s.handle(dict(jsonrpc="2.0", id=2, method="ping"))["result"], {})
        self.assertEqual(self.s.handle(dict(jsonrpc="2.0", id=2, method="no/such"))["error"]["code"], -32601)
        self.assertEqual(self.s.handle([])["error"]["code"], -32600)

    def test_tools_are_few_and_short(self):
        tools = self.s.handle(dict(jsonrpc="2.0", id=1, method="tools/list"))["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["map", "graph", "find", "get", "ask", "build"])
        self.assertLess(len(json.dumps(tools)), 3200)

    def test_answers(self):
        self.assertIn("Cart.total", self.call("graph", do="callers", names=["with_tax"])[1])
        self.assertIn("checkout calls down to round_up", self.call("graph", do="path", names=["checkout", "round_up"])[1])
        self.assertIn("files", self.call("map")[1])
        self.assertIn("money.py", self.call("find", words=["tax"])[1])
        self.assertIn("def checkout", self.call("get", what=["checkout"])[1])
        self.assertIn("ANSWER", self.call("ask", question='which function says "Round a money amount to whole euros, halves going up."?')[1])
        self.assertEqual(self.call("graph", do="callers", names=["total"])[0], False)

    def test_wrong_calls(self):
        for name, args in (("graph", dict(do="nope")), ("graph", dict(do="path", names=["a"])), ("graph", dict(do="callers")), ("find", {}), ("get", dict(what=[])),
                           ("ask", {}), ("graph", dict(do="diff", names=["--output=x"])), ("find", dict(words=["x"], within=3))):
            self.assertTrue(self.call(name, **args)[0], (name, args))
        self.assertIn("error", self.s.handle(dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name="zzz"))))

    def test_words_that_look_like_options_stay_words(self):
        self.assertFalse(self.call("find", words=["--help"])[0])
        self.assertFalse(self.call("ask", question="--version")[0])

    def test_build_first(self):
        with tempfile.TemporaryDirectory() as t:
            write(t, {"a.py": "def f():\n    pass\n"})
            s, self.s = self.s, mcp.Server(os.path.realpath(t))
            self.assertIn("call `build` first", self.call("map")[1])
            self.assertFalse(self.call("build")[0])
            self.assertIn("a.py", self.call("map")[1])
            self.s = s

    def test_over_a_pipe(self):
        lines = [json.dumps(dict(jsonrpc="2.0", id=1, method="initialize", params={})), "junk", "", json.dumps(dict(jsonrpc="2.0", method="notifications/initialized")),
                 json.dumps(dict(jsonrpc="2.0", id=2, method="tools/call", params=dict(name="graph", arguments=dict(do="def", names=["Cart"]))))]
        env = dict(os.environ, PYTHONPATH=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
        r = subprocess.run([sys.executable, "-m", "fluidgraph", "mcp"], input="\n".join(lines) + "\n", capture_output=True, text=True, cwd=self.root, env=env, timeout=30)
        out = [json.loads(x) for x in r.stdout.splitlines()]
        self.assertEqual([x.get("id") for x in out], [1, None, 2])
        self.assertIn("shop/cart.py:12", out[2]["result"]["content"][0]["text"])


class Assistants(Shop):
    def tree(self):
        out = {}
        for top in (self.root, self.home):
            for d, ds, fs in os.walk(top):
                ds[:] = [x for x in ds if x != ".fluidgraph"]
                for f in fs + ds:
                    p = os.path.join(d, f)
                    out[p] = open(p, "rb").read() if os.path.isfile(p) else None
        return out

    MINE = {
        ".claude/settings.json": '{\n  "permissions": {\n    "allow": [\n      "Bash(ls:*)"\n    ]\n  },\n  "hooks": {\n    "PostToolUse": [\n      {\n        "matcher": "Edit",\n'
                                 '        "hooks": [\n          {\n            "type": "command",\n            "command": "./fmt.sh"\n          }\n        ]\n      }\n    ]\n  }\n}\n',
        ".mcp.json": '{\n    "mcpServers": {\n        "other": {\n            "command": "x"\n        }\n    }\n}\n',
        ".codex/config.toml": 'model = "m"\n\n[mcp_servers.other]\ncommand = "x"\n',
        ".gemini/settings.json": '{\n\t"theme": "GitHub"\n}',
        ".cursor/hooks.json": '{\n  "version": 1,\n  "hooks": {\n    "stop": [\n      {\n        "command": "a.sh"\n      }\n    ]\n  }\n}\n',
        ".zed/settings.json": '{\n  // mine\n  "tab_size": 2\n}\n',
    }
    HOME = {".config/goose/config.yaml": "GOOSE_MODEL: x\nextensions:\n  dev:\n    enabled: true\nother: 1\n", ".hermes/config.yaml": "a: 1\n",
            ".claude.json": '{\n  "numStartups": 3\n}\n', ".codex/config.toml": "[a]\nb = 1\n", ".claude/settings.json": "{}\n"}

    def test_twenty_and_more(self):
        self.assertGreaterEqual(len(json.loads(run("assistants", "--json")[1])), 40)

    def test_in_and_out_again(self):
        write(self.root, self.MINE)
        write(self.home, self.HOME)
        for top in ("/", "-g"):
            flags = [] if top == "/" else ["-g"]
            before = self.tree()
            code, out, _ = run("install", "all", *flags)
            after = self.tree()
            self.assertGreater(len(after), len(before) + 40)
            for p, t in after.items():
                if t and p.endswith(".json") and ".zed" not in p:
                    json.loads(t)
                if t and p.endswith(".toml") and sys.version_info >= (3, 11):
                    import tomllib
                    tomllib.loads(t.decode())
            run("install", "all", *flags)
            self.assertEqual(self.tree(), after, "a second install changes nothing")
            code, out, _ = run("uninstall", "all", *flags)
            self.assertEqual(code, 0, out)
            left = self.tree()
            self.assertEqual({p for p in left if p not in before}, set())
            for p, t in before.items():
                self.assertEqual(left.get(p), t, p)

    def test_each_alone(self):
        for a in assistants.everyone():
            for flags in ([], ["-g"]):
                before = self.tree()
                run("install", a.key, *flags)
                run("uninstall", a.key, *flags)
                self.assertEqual(self.tree(), before, (a.key, flags))

    def test_a_shared_file_stays_for_the_other(self):
        run("install", "cursor", "zed")
        run("uninstall", "cursor")
        self.assertTrue(os.path.exists(os.path.join(self.root, ".agents/skills/fluidgraph/SKILL.md")))
        run("uninstall", "zed")
        self.assertFalse(os.path.exists(os.path.join(self.root, ".agents")))

    def test_what_is_the_users_stays_the_users(self):
        write(self.root, self.MINE)
        run("install", "claude", "codex", "cursor", "gemini")
        s = json.load(open(os.path.join(self.root, ".claude/settings.json")))
        self.assertEqual(s["permissions"], {"allow": ["Bash(ls:*)"]})
        self.assertEqual(s["hooks"]["PostToolUse"][0]["hooks"][0]["command"], "./fmt.sh")
        self.assertEqual(json.load(open(os.path.join(self.root, ".mcp.json")))["mcpServers"]["other"], {"command": "x"})

    def test_a_file_with_comments_is_left_alone(self):
        write(self.root, self.MINE)
        code, out, _ = run("install", "zed")
        self.assertEqual(code, 1)
        self.assertIn('"context_servers"', out)
        self.assertEqual(open(os.path.join(self.root, ".zed/settings.json")).read(), self.MINE[".zed/settings.json"])

    def test_dry_run_and_parts(self):
        before = self.tree()
        run("install", "all", "--dry-run")
        self.assertEqual(self.tree(), before)
        run("install", "claude", "--no-mcp", "--no-hooks")
        self.assertEqual({p[len(self.root) + 1:] for p in self.tree() if p not in before and os.path.isfile(p)}, {".claude/skills/fluidgraph/SKILL.md"})

    def test_unknown_name(self):
        self.assertNotEqual(run("install", "nosuch")[0], 0)

    def test_hooks_are_recognised(self):
        for cmd in (["fluidgraph"], ["/a b/fluidgraph"], [sys.executable, "-m", "fluidgraph"]):
            for shape in ("claude", "cursor", "copilot", "gemini"):
                for e in assistants.hook_entries(shape, cmd).values():
                    self.assertTrue(assistants.ours(e), e)
        self.assertFalse(assistants.ours({"hooks": [{"command": "./fmt.sh fluidgraph"}]}))

    def test_skill(self):
        head = assistants.SKILL.split("---")[1]
        self.assertIn("name: fluidgraph", head)
        self.assertLess(len(head), 400)


class Languages(unittest.TestCase):
    def defs(self, path, text, lang):
        return {d.qual: d.kind for d in extract.extract(path, text, lang)["defs"]}

    def calls(self, path, text, lang):
        return {(c.name, c.how) for c in extract.extract(path, text, lang)["calls"]}

    def test_many(self):
        for path, lang, text, defs, calls in (
            ("a.js", "javascript", "class A extends B {\n  go() { this.run(); }\n}\nconst f = (x) => g(x);\n", ["A", "A.go", "f"], ["run", "g"]),
            ("a.go", "go", "package a\n\ntype T struct{}\n\nfunc (t *T) Go() { other() }\n", ["T", "T.Go"], ["other"]),
            ("a.rs", "rust", "struct S;\nimpl S {\n    fn go(&self) { help(1); }\n}\nfn help(x: i32) {}\n", ["S", "help"], ["help"]),
            ("A.java", "java", "class A extends B {\n  int go() { return help(2); }\n  int help(int x) { return x; }\n}\n", ["A", "A.go", "A.help"], ["help"]),
            ("a.c", "c", "int help(int x) { return x; }\nint main(void) { return help(2); }\n", ["help", "main"], ["help"]),
            ("a.rb", "ruby", "class A\n  def go\n    help(1)\n  end\nend\n", ["A"], ["help"]),
            ("a.php", "php", "<?php\nclass A {\n  function go() { return help(1); }\n}\n", ["A", "A.go"], ["help"]),
        ):
            got = self.defs(path, text, lang)
            for d in defs:
                self.assertIn(d, got, (path, got))
            names = {n for n, _ in self.calls(path, text, lang)}
            for c in calls:
                self.assertIn(c, names, (path, names))

    def test_code_inside_strings_and_tags(self):
        for lang, text, names in (
            ("typescript", "const a = (t) => `x ${f(t.replace(/\"/g, ''))} ${xs.map(x => `<li>${g(x)}</li>`)}`;\nfunction z() { return `${h({a: 1})}`; }\n", {"f", "g", "h"}),
            ("typescript", "const V = () => <p><A x={two()} /><B y={three()} /></p>;\nfunction w() { four(); }\n", {"A", "B", "two", "three", "four"}),
            ("kotlin", 'fun a() = "x ${f(1)} y"\n', {"f"}),
            ("swift", 'func a() -> String { return "x \\(f(1)) y" }\n', {"f"}),
        ):
            self.assertLessEqual(names, {n for n, _ in self.calls("a", text, lang)}, (lang, text))

    def test_odd_input_never_fails(self):
        rnd = random.Random(3)
        from fluidgraph.lvs import langs
        for lang in ["python"] + list(langs.BY_KEY):
            for _ in range(6):
                text = "".join(rnd.choice("abc(){}[]<>\"'`;:=.,#/*\n\t @$%\\|&!?-+0") for _ in range(400))
                extract.extract("x", text, lang)

    def test_tests_are_known_by_their_names(self):
        for p, want in (("tests/a.py", True), ("src/test_a.py", True), ("a_test.go", True), ("a.spec.ts", True), ("src/contest.py", False), ("latest/a.py", False)):
            self.assertEqual(extract.is_test(p), want, p)


class Papers(unittest.TestCase):
    """the written pages say what is so"""
    TOP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

    def read(self, *p):
        with open(os.path.join(self.TOP, *p), encoding="utf-8") as fh:
            return fh.read()

    def test_assistants(self):
        rows = [a for a in assistants.everyone() if a.key != "agents"]
        text = self.read("docs", "assistants.md")
        for a in rows:
            self.assertIn(f"| {a.title} | `{a.key}` |", text)
        readme = self.read("README.md")
        self.assertIn(f"[{len(rows)} assistants]", readme)
        for part, n in (("hooks", sum(bool(a.hooks or a.ghooks) for a in rows)), ("mcp", sum(bool(a.mcp or a.gmcp) for a in rows)),
                        ("skill", sum(bool(a.skill or a.gskill) for a in rows))):
            self.assertIn(f"| {n} assistants |", readme, part)

    def test_commands(self):
        text = self.read("docs", "commands.md")
        for c in ("build", "update", "watch", "status", "check", "doctor", "clean", "map", "ask", "explain", "def", "callers", "callees", "affected", "tests", "path",
                  "diff", "outline", "importers", "hubs", "areas", "cycles", "uncalled", "notes", "files", "find", "get", "rebuild", "report", "html", "wiki",
                  "export", "merge", "git-hook"):
            self.assertIn(f"| `{c}", text, c)

    def test_version(self):
        from fluidgraph import __version__
        self.assertIn(f"## {__version__}", self.read("CHANGELOG.md"))


if __name__ == "__main__":
    unittest.main()
