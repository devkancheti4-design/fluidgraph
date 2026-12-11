"""assistants.py - set up coding assistants, and take it all out again

    fluidgraph install [names] [-g]        fluidgraph uninstall [names] [-g]        fluidgraph assistants

For every assistant at most three things, each in the assistant's own settings:
  skill   a short SKILL.md, read by the assistant only when it needs it
  mcp     the graph's MCP server
  hooks   the bolt-on: a line after a search, after an edit or on a prompt, when it is worth it (see hooks.py)

Nothing else in a settings file is touched. A file that holds comments, or that cannot be read, is left alone and the lines
to add are printed instead. Every file is written whole or not at all. What was added is remembered in installed.json
(in .fluidgraph, or ~/.config/fluidgraph for -g), so that uninstall can put everything back."""

import json
import os
import re
import shutil
import sys
import tempfile
from collections import namedtuple

NAME = "fluidgraph"
MARK = ("# fluidgraph (added by `fluidgraph install`)", "# fluidgraph end")

A = namedtuple("A", "key title skill gskill mcp gmcp hooks ghooks seen note", defaults=("", "", None, None, None, None, (), ""))
M = namedtuple("M", "path key shape")                     # an MCP setting: the file, the key that lists servers, how one is written
H = namedtuple("H", "path shape")                         # a hooks setting

AG = ".agents/skills"
std = "std"


def home(*p):
    return os.path.join(os.path.expanduser("~"), *p)


def apps(*p):
    """the folder where desktop programs keep their settings"""
    if sys.platform == "darwin":
        return home("Library", "Application Support", *p)
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA") or home("AppData", "Roaming"), *p)
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or home(".config"), *p)


def config(*p):
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or home(".config"), *p)


def everyone():
    claude = os.environ.get("CLAUDE_CONFIG_DIR") or home(".claude")
    codex = os.environ.get("CODEX_HOME") or home(".codex")
    cline = ("globalStorage", "saoudrizwan.claude-dev", "settings", "cline_mcp_settings.json")
    return [
        A("claude", "Claude Code", ".claude/skills", os.path.join(claude, "skills"), M(".mcp.json", "mcpServers", std),
          M(home(".claude.json") if claude == home(".claude") else os.path.join(claude, ".claude.json"), "mcpServers", "stdio"),
          H(".claude/settings.json", "claude"), H(os.path.join(claude, "settings.json"), "claude"), (claude, "claude", ".claude")),
        A("codex", "Codex", AG, home(".agents", "skills"), M(".codex/config.toml", "mcp_servers", "toml"), M(os.path.join(codex, "config.toml"), "mcp_servers", "toml"),
          H(".codex/hooks.json", "codex"), H(os.path.join(codex, "hooks.json"), "codex"), (codex, "codex", ".codex"), "Codex asks you to trust new hooks: open /hooks once."),
        A("cursor", "Cursor", AG, home(".cursor", "skills"), M(".cursor/mcp.json", "mcpServers", std), M(home(".cursor", "mcp.json"), "mcpServers", std),
          H(".cursor/hooks.json", "cursor"), H(home(".cursor", "hooks.json"), "cursor"), (home(".cursor"), "cursor", ".cursor")),
        A("gemini", "Gemini CLI", AG, home(".gemini", "skills"), M(".gemini/settings.json", "mcpServers", std), M(home(".gemini", "settings.json"), "mcpServers", std),
          H(".gemini/settings.json", "gemini"), H(home(".gemini", "settings.json"), "gemini"), (home(".gemini", "settings.json"), "gemini", ".gemini")),
        A("copilot", "GitHub Copilot CLI", AG, home(".copilot", "skills"), M(".github/mcp.json", "mcpServers", "copilot"), M(home(".copilot", "mcp-config.json"), "mcpServers", "copilot"),
          H(".github/hooks/fluidgraph.json", "copilot"), H(home(".copilot", "hooks", "fluidgraph.json"), "copilot"), (home(".copilot"), "copilot")),
        A("vscode", "VS Code (Copilot Chat)", AG, home(".copilot", "skills"), M(".vscode/mcp.json", "servers", "stdio"), M(apps("Code", "User", "mcp.json"), "servers", "stdio"),
          seen=(apps("Code"), "code", ".vscode")),
        A("windsurf", "Windsurf", ".windsurf/skills", home(".codeium", "windsurf", "skills"), None, M(home(".codeium", "windsurf", "mcp_config.json"), "mcpServers", "pinned"),
          seen=(home(".codeium", "windsurf"), "windsurf", ".windsurf")),
        A("cline", "Cline (VS Code)", AG, home(".agents", "skills"), None, M(apps("Code", "User", *cline), "mcpServers", "cline"),
          seen=(apps("Code", "User", "globalStorage", "saoudrizwan.claude-dev"), ".clinerules")),
        A("cline-cli", "Cline CLI", AG, home(".agents", "skills"), None, M(home(".cline", "data", "settings", "cline_mcp_settings.json"), "mcpServers", "cline"),
          seen=(home(".cline"), "cline")),
        A("roo", "Roo Code", ".roo/skills", home(".roo", "skills"), M(".roo/mcp.json", "mcpServers", std), seen=(home(".roo"), ".roo")),
        A("kilo", "Kilo Code", AG, home(".kilo", "skills"), M(".kilo/kilo.json", "mcp", "local"), M(config("kilo", "kilo.json"), "mcp", "local"),
          seen=(config("kilo"), "kilo", ".kilo")),
        A("opencode", "OpenCode", AG, config("opencode", "skills"), M("opencode.json", "mcp", "local"), M(config("opencode", "opencode.json"), "mcp", "local"),
          seen=(config("opencode"), "opencode", ".opencode")),
        A("droid", "Factory Droid", AG, home(".factory", "skills"), M(".factory/mcp.json", "mcpServers", "stdio"), M(home(".factory", "mcp.json"), "mcpServers", "stdio"),
          H(".factory/hooks.json", "droid"), H(home(".factory", "hooks.json"), "droid"), (home(".factory"), "droid", ".factory")),
        A("qwen", "Qwen Code", ".qwen/skills", home(".qwen", "skills"), M(".qwen/settings.json", "mcpServers", std), M(home(".qwen", "settings.json"), "mcpServers", std),
          H(".qwen/settings.json", "qwen"), H(home(".qwen", "settings.json"), "qwen"), (home(".qwen"), "qwen", ".qwen")),
        A("grok", "Grok Build", ".grok/skills", home(".grok", "skills"), M(".grok/config.toml", "mcp_servers", "toml"), M(home(".grok", "config.toml"), "mcp_servers", "toml"),
          seen=(home(".grok"), "grok", ".grok")),
        A("goose", "Goose", AG, config("goose", "skills"), None, M(config("goose", "config.yaml"), "extensions", "goose"), seen=(config("goose"), "goose")),
        A("amp", "Amp", AG, config("agents", "skills"), M(".amp/settings.json", "amp.mcpServers", std), M(config("amp", "settings.json"), "amp.mcpServers", std),
          seen=(config("amp"), "amp", ".amp")),
        A("crush", "Crush", ".crush/skills", config("crush", "skills"), M(".crush.json", "mcp", "stdio"), M(config("crush", "crush.json"), "mcp", "stdio"),
          seen=(config("crush"), "crush", ".crush")),
        A("zed", "Zed", AG, home(".agents", "skills"), M(".zed/settings.json", "context_servers", "zed"),
          M(config("zed", "settings.json") if os.name != "nt" else apps("Zed", "settings.json"), "context_servers", "zed"), seen=(config("zed"), "zed", ".zed")),
        A("kiro", "Kiro", ".kiro/skills", home(".kiro", "skills"), M(".kiro/settings/mcp.json", "mcpServers", std), M(home(".kiro", "settings", "mcp.json"), "mcpServers", std),
          seen=(home(".kiro"), "kiro-cli", "kiro", ".kiro")),
        A("junie", "Junie (JetBrains)", ".junie/skills", home(".junie", "skills"), M(".junie/mcp/mcp.json", "mcpServers", std), M(home(".junie", "mcp", "mcp.json"), "mcpServers", std),
          seen=(home(".junie"), "junie", ".junie")),
        A("antigravity", "Antigravity", AG, home(".gemini", "config", "skills"), None, M(home(".gemini", "config", "mcp_config.json"), "mcpServers", "pinned"),
          seen=(home(".gemini", "antigravity"), home(".gemini", "config"))),
        A("trae", "Trae", ".trae/skills", home(".trae", "skills"), M(".trae/mcp.json", "mcpServers", std), seen=(home(".trae"), ".trae")),
        A("augment", "Augment", ".augment/skills", home(".augment", "skills"), M(".augment/settings.json", "mcpServers", std), M(home(".augment", "settings.json"), "mcpServers", std),
          seen=(home(".augment"), "auggie", ".augment")),
        A("codebuddy", "CodeBuddy", ".codebuddy/skills", home(".codebuddy", "skills"), M(".mcp.json", "mcpServers", std), M(home(".codebuddy", ".mcp.json"), "mcpServers", "stdio"),
          seen=(home(".codebuddy"), "codebuddy", ".codebuddy")),
        A("continue", "Continue", ".continue/skills", home(".continue", "skills"), M(".continue/mcpServers/fluidgraph.json", "mcpServers", std),
          M(home(".continue", "mcpServers", "fluidgraph.json"), "mcpServers", std), seen=(home(".continue"), "cn", ".continue")),
        A("kimi", "Kimi Code", AG, home(".agents", "skills"), M(".kimi-code/mcp.json", "mcpServers", "kimi"), M(home(".kimi-code", "mcp.json"), "mcpServers", "kimi"),
          seen=(home(".kimi-code"), "kimi", ".kimi-code")),
        A("warp", "Warp", AG, home(".agents", "skills"), M(".warp/.mcp.json", "mcpServers", std), M(home(".warp", ".mcp.json"), "mcpServers", std), seen=(home(".warp"), ".warp")),
        A("iflow", "iFlow", ".iflow/skills", home(".iflow", "skills"), M(".iflow/settings.json", "mcpServers", std), M(home(".iflow", "settings.json"), "mcpServers", std),
          seen=(home(".iflow"), "iflow", ".iflow")),
        A("rovodev", "Rovo Dev", ".rovodev/skills", home(".rovodev", "skills"), None, M(home(".rovodev", "mcp.json"), "mcpServers", "stdio"), seen=(home(".rovodev"), "acli", ".rovodev")),
        A("openhands", "OpenHands", ".openhands/skills", home(".openhands", "skills"), None, M(home(".openhands", "mcp.json"), "mcpServers", std),
          seen=(home(".openhands"), "openhands", ".openhands")),
        A("vibe", "Mistral Vibe", ".vibe/skills", home(".vibe", "skills"), M(".vibe/config.toml", "mcp_servers", "tomls"), M(home(".vibe", "config.toml"), "mcp_servers", "tomls"),
          seen=(home(".vibe"), "vibe", ".vibe")),
        A("hermes", "Hermes", ".hermes/skills", home(".hermes", "skills"), None, M(home(".hermes", "config.yaml"), "mcp_servers", "hermes"), seen=(home(".hermes"), "hermes")),
        A("mastra", "Mastra Code", ".mastracode/skills", home(".mastracode", "skills"), M(".mastracode/mcp.json", "mcpServers", std), M(home(".mastracode", "mcp.json"), "mcpServers", std),
          seen=(home(".mastracode"), "mastracode", ".mastracode")),
        A("fx", "fx", AG, home(".agents", "skills"), None, M(home(".fx", "mcp.json"), "mcp", "local"), seen=(home(".fx"),)),
        A("claude-desktop", "Claude Desktop", "", "", None, M(apps("Claude", "claude_desktop_config.json"), "mcpServers", "pinned"), seen=(apps("Claude"),)),
        A("pi", "Pi", AG, home(".agents", "skills"), seen=(home(".pi"), "pi", ".pi")),
        A("openclaw", "OpenClaw", "skills", home(".openclaw", "skills"), seen=(home(".openclaw"), "openclaw")),
        A("qoder", "Qoder", ".qoder/skills", home(".qoder", "skills"), seen=(home(".qoder"), ".qoder")),
        A("devin", "Devin", ".devin/skills", config("devin", "skills"), seen=(config("devin"), ".devin")),
        A("forge", "Forge Code", ".forge/skills", home(".forge", "skills"), seen=(home(".forge"), "forge", ".forge")),
        A("agents", "any other that reads .agents/skills", AG, home(".agents", "skills")),
    ]


SKILL = """---
name: fluidgraph
description: A ready-made graph of this codebase. Use it to find what calls a function, what a change would break, which tests reach it, how two parts connect, or what an unfamiliar repository is made of.
---

# FluidGraph

`fluidgraph` answers from a graph of the code, in about a tenth of a second. It keeps itself up to date.

| To know | Run |
|---|---|
| what the repository is made of | `fluidgraph map` |
| what uses a definition | `fluidgraph callers NAME` |
| what a change would break | `fluidgraph affected NAME` |
| what my uncommitted work reaches, and which tests to run | `fluidgraph diff` |
| the tests that reach a definition | `fluidgraph tests NAME` |
| how two things connect | `fluidgraph path A B` |
| a definition, its uses and what it uses | `fluidgraph explain NAME` |
| its exact code | `fluidgraph get NAME` |
| a file's definitions | `fluidgraph outline FILE` |
| something only described in words | `fluidgraph ask "..."` |

A NAME is `name`, `Class.name`, `file.py:name` or `file.py:120`. Exit code 3 means the name is defined in several places (they are listed); 4 means nothing was found. Links come from the source text, so a call made only at run time (reflection, a name built from strings) can be missing.

For plain text, use your usual search. Run `fluidgraph build` once if there is no graph yet.
"""


# ---- the command the assistants run -------------------------------------------------------------------------------------

def command(glob):
    """how an assistant starts FluidGraph: its plain name in a project's files (they may be shared), its full path in yours"""
    exe = shutil.which(NAME)
    if exe and not glob:
        return [NAME]
    if exe:
        return [os.path.abspath(exe)]
    return [sys.executable, "-m", NAME]


def line_of(cmd):
    if os.name == "nt":
        import subprocess
        return subprocess.list2cmdline(cmd)
    import shlex
    return shlex.join(cmd)


def server(shape, cmd, root):
    c, a = cmd[0], cmd[1:] + ["mcp"]
    if shape in ("pinned", "cline"):
        a = a + ["--root", root]
    if shape == "stdio":
        return {"type": "stdio", "command": c, "args": a}
    if shape == "copilot":
        return {"type": "stdio", "command": c, "args": a, "tools": ["*"]}
    if shape == "local":
        return {"type": "local", "command": [c] + a, "enabled": True}
    if shape == "cline":
        return {"command": c, "args": a, "disabled": False}
    if shape == "zed":
        return {"source": "custom", "command": c, "args": a}
    if shape == "kimi":
        return {"transport": "stdio", "command": c, "args": a}
    return {"command": c, "args": a}


SHELL = {"claude": "Bash|Grep|Edit|Write|MultiEdit", "codex": "Bash|apply_patch|Edit|Write", "cursor": "Shell|Grep|Write|Edit",
         "gemini": "run_shell_command|search_file_content|grep_search|write_file|replace",
         "qwen": "run_shell_command|grep_search|search_file_content|edit|write_file|replace", "droid": "Execute|Grep|Edit|MultiEdit|Create|Write|ApplyPatch"}


def hook_entries(shape, cmd):
    """{event: entry} for one assistant"""
    run = lambda event: line_of(cmd + ["hook", shape, event])                        # noqa: E731
    if shape == "cursor":
        return {"postToolUse": {"command": run("after"), "matcher": SHELL[shape]}}
    if shape == "copilot":
        return {"PostToolUse": {"type": "command", "bash": run("after"), "powershell": run("after"), "timeoutSec": 10}}
    wait = 10000 if shape == "gemini" else 10
    entry = lambda event, m=None: {**({"matcher": m} if m else {}), "hooks": [{"type": "command", "command": run(event), "timeout": wait}]}    # noqa: E731
    if shape == "gemini":
        return {"AfterTool": entry("after", SHELL[shape])}
    return {"PostToolUse": entry("after", SHELL[shape]), "UserPromptSubmit": entry("prompt")}


# ---- files ------------------------------------------------------------------------------------------------------------

class HandsOff(Exception):
    """a file this must not edit; the lines to add by hand"""


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise HandsOff(f"{path} cannot be read ({e})") from None


def read_any(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def write(path, text):
    """the whole file or nothing, keeping its permissions; a link stays a link"""
    path = os.path.realpath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".fluidgraph-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.chmod(tmp, os.stat(path).st_mode & 0o777 if os.path.exists(path) else 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def unindent(text):
    m = re.search(r"^([ \t]+)\S", text or "", re.M)
    return m.group(1) if m else "  "


def load(path):
    """(the object a JSON file holds, its text); ({}, None) when there is no file"""
    text = read(path)
    if text is None or not text.strip():
        return {}, text
    try:
        obj = json.loads(text.lstrip("﻿"))
    except ValueError:
        raise HandsOff(f"{path} is not plain JSON (it may hold comments), so it was left alone") from None
    if not isinstance(obj, dict):
        raise HandsOff(f"{path} does not hold a JSON object, so it was left alone")
    return obj, text


def dump(obj, text):
    return json.dumps(obj, indent=unindent(text), ensure_ascii=False) + ("\n" if not text or text.endswith("\n") else "")


def ours(entry):
    """True for a hook entry this program added"""
    return bool(re.search(r"\bfluidgraph(?:\.exe)?[\"']? hook ", json.dumps(entry).replace('\\"', '"')))


# ---- the steps: each can be done, undone and shown -------------------------------------------------------------------

class Step:
    def __init__(self, path, what):
        self.path, self.what = path, what

    def new(self, text, notes):
        """the file's text with this step done (None: nothing to change)"""

    def old(self, text, notes):
        """the file's text with this step undone ("": nothing is left of it)"""


class Json(Step):
    def __init__(self, path, key, value):
        super().__init__(path, f"mcp   {path}")
        self.key, self.value = key, value

    def new(self, text, notes):
        obj, text = load(self.path)
        box = obj.get(self.key)
        if box is None:
            notes["key"] = True
            box = obj[self.key] = {}
        if not isinstance(box, dict):
            raise HandsOff(f"{self.path}: {self.key} is not an object, so it was left alone")
        if box.get(NAME) == self.value:
            return None
        box[NAME] = self.value
        return dump(obj, text)

    def old(self, text, notes):
        obj, text = load(self.path)
        box = obj.get(self.key)
        if not isinstance(box, dict) or NAME not in box:
            return None
        del box[NAME]
        if not box and (notes.get("key") or notes.get("made")):
            del obj[self.key]
        return "" if not obj and notes.get("made") else dump(obj, text)

    def hand(self):
        return json.dumps({self.key: {NAME: self.value}}, indent=2)


class Hooks(Step):
    def __init__(self, path, shape, entries):
        super().__init__(path, f"hooks {path}")
        self.shape, self.entries = shape, entries
        self.box = None if shape == "droid" else "hooks"

    def events(self, obj, notes):
        if self.box is None:
            return obj
        if self.box not in obj:
            notes["box"] = True
            obj[self.box] = {}
        if not isinstance(obj[self.box], dict):
            raise HandsOff(f"{self.path}: hooks is not an object, so it was left alone")
        return obj[self.box]

    def new(self, text, notes):
        obj, text = load(self.path)
        before = json.dumps(obj)
        if self.shape in ("cursor", "copilot") and "version" not in obj:
            obj["version"] = 1
            notes["version"] = True
        ev = self.events(obj, notes)
        for name, entry in self.entries.items():
            have = ev.setdefault(name, [])
            if not isinstance(have, list):
                raise HandsOff(f"{self.path}: {name} is not a list, so it was left alone")
            have[:] = [x for x in have if not ours(x)] + [entry]
        return None if json.dumps(obj) == before else dump(obj, text)

    def old(self, text, notes):
        obj, text = load(self.path)
        before = json.dumps(obj)
        ev = obj if self.box is None else obj.get(self.box)
        if not isinstance(ev, dict):
            return None
        for name in list(ev):
            if isinstance(ev[name], list) and any(ours(x) for x in ev[name]):
                ev[name] = [x for x in ev[name] if not ours(x)]
                if not ev[name]:
                    del ev[name]
        if self.box and not ev and (notes.get("box") or notes.get("made")):
            del obj[self.box]
        if json.dumps(obj) == before:
            return None
        if notes.get("version") and set(obj) <= {"version"}:
            obj.pop("version", None)
        return "" if not obj and notes.get("made") else dump(obj, text)

    def hand(self):
        ev = {k: [v] for k, v in self.entries.items()}
        return json.dumps(ev if self.box is None else {self.box: ev}, indent=2)


class Block(Step):
    """a marked block in a TOML or YAML file"""

    def __init__(self, path, body, under=None, taken=None):
        super().__init__(path, f"mcp   {path}")
        self.body, self.under, self.taken = body, under, taken           # under: the YAML key it goes inside

    def strip(self, text):
        return re.sub(r"(?ms)^[ \t]*" + re.escape(MARK[0]) + r"\n.*?^[ \t]*" + re.escape(MARK[1]) + r"\n?", "", text)

    def new(self, text, notes):
        text = read(self.path)
        clean = self.strip(text or "")
        if self.taken and re.search(self.taken, clean):
            raise HandsOff(f"{self.path} already has an entry called {NAME}, so it was left alone")
        if clean.strip():
            clean = clean.rstrip("\n") + "\n" if self.under is None or not clean.endswith("\n") else clean
        block = "\n".join([MARK[0]] + self.body + [MARK[1]]) + "\n"
        if self.under is None:
            out = clean + ("\n" if clean.strip() else "") + block
            if text and clean.strip() and text == out:
                return None
            self.check(out)
        else:
            m = re.search(rf"(?m)^{self.under}:[ \t]*(#.*)?$", clean)
            if m:
                kids = re.match(r"\n(?:[ \t]*(?:#.*)?\n)*([ \t]+)\S", clean[m.end():])
                pad = kids.group(1) if kids else "  "
                if "\t" in pad:
                    raise HandsOff(f"{self.path} could not be edited safely, so it was left alone")
                at = m.end() + 1
                out = clean[:at] + "".join(pad + x + "\n" for x in block.rstrip("\n").split("\n")) + clean[at:]
            elif re.search(rf"(?m)^['\"]?{self.under}['\"]?\s*:", clean) or clean.lstrip().startswith(("{", "---", "%")):
                raise HandsOff(f"{self.path} could not be edited safely, so it was left alone")
            else:
                notes["under"] = True
                out = clean + f"{self.under}:\n" + "".join("  " + x + "\n" for x in block.rstrip("\n").split("\n"))
        return None if out == text else out

    def check(self, out):
        try:
            import tomllib
        except ImportError:                                               # Python 3.10
            return
        try:
            tomllib.loads(out)
        except ValueError as e:
            raise HandsOff(f"{self.path} could not be edited safely ({e}), so it was left alone") from None

    def old(self, text, notes):
        text = read(self.path)
        if text is None or MARK[0] not in text:
            return None
        out = self.strip(text)
        if self.under is None:
            out = re.sub(r"\n\n+\Z", "\n", out)
        elif notes.get("under") or notes.get("made"):
            out = re.sub(rf"(?m)^{self.under}:[ \t]*\n(?![ \t])", "", out)
        return out if out.strip() else ("" if notes.get("made") else out)

    def hand(self):
        return ("" if self.under is None else f"{self.under}:\n") + "\n".join(("" if self.under is None else "  ") + x for x in self.body)


class File(Step):
    """a file of our own"""

    def __init__(self, path, content):
        super().__init__(path, f"skill {path}")
        self.content = content

    def new(self, text, notes):
        return None if read(self.path) == self.content else self.content

    def old(self, text, notes):
        return None if read(self.path) is None else ""

    def hand(self):
        return self.content


def quote(s):
    return json.dumps(s, ensure_ascii=False)


def steps(a, root, glob, parts):
    """what setting up one assistant takes, and what it cannot have here"""
    cmd = command(glob)
    out, without = [], []
    at = (lambda p: p) if glob else (lambda p: os.path.join(root, p))
    folder = a.gskill if glob else a.skill
    if "skill" in parts and folder:
        out.append(File(os.path.join(at(folder), NAME, "SKILL.md"), SKILL))
    m = a.gmcp if glob else a.mcp
    if "mcp" in parts:
        if m is None:
            if a.gmcp and not glob:
                without.append("its MCP setting covers all projects: add -g")
        elif m.shape in ("toml", "tomls"):
            c, args = cmd[0], cmd[1:] + ["mcp"]
            if m.shape == "toml":
                body = [f"[mcp_servers.{NAME}]", f"command = {quote(c)}", f"args = [{', '.join(map(quote, args))}]"]
                taken = rf"(?m)^\s*\[mcp_servers\.[\"']?{NAME}[\"']?\]"
            else:
                body = ["[[mcp_servers]]", f"name = {quote(NAME)}", 'transport = "stdio"', f"command = {quote(c)}", f"args = [{', '.join(map(quote, args))}]"]
                taken = rf"(?m)^\s*name\s*=\s*[\"']{NAME}[\"']"
            out.append(Block(at(m.path), body, None, taken))
        elif m.shape in ("goose", "hermes"):
            c, args = cmd[0], cmd[1:] + ["mcp"]
            if m.shape == "goose":
                body = [f"{NAME}:", f"  name: {NAME}", "  type: stdio", f"  cmd: {quote(c)}", f"  args: [{', '.join(map(quote, args))}]",
                        "  enabled: true", "  envs: {}", "  timeout: 300"]
            else:
                body = [f"{NAME}:", f"  command: {quote(c)}", f"  args: [{', '.join(map(quote, args))}]"]
            out.append(Block(at(m.path), body, m.key, rf"(?m)^[ \t]+{NAME}:"))
        elif m.shape in ("pinned", "cline") and root in (os.path.expanduser("~"), os.path.abspath(os.sep)):
            without.append("its MCP server reads one project: run this in that project's folder")
        else:
            path = at(m.path)
            if m.shape == "local" and not os.path.exists(path) and os.path.exists(path + "c"):
                path += "c"                                               # opencode.jsonc, kilo.jsonc
            out.append(Json(path, m.key, server(m.shape, cmd, root)))
    h = a.ghooks if glob else a.hooks
    if "hooks" in parts and h:
        out.append(Hooks(at(h.path), h.shape, hook_entries(h.shape, cmd)))
    return out, without


# ---- doing it ------------------------------------------------------------------------------------------------------------

class Record:
    """what was added where, and for whom"""

    def __init__(self, root, glob):
        self.path = os.path.join(config(NAME) if glob else os.path.join(root, ".fluidgraph"), "installed.json")
        try:
            with open(self.path, encoding="utf-8") as fh:
                self.files = json.load(fh)["files"]
        except (OSError, ValueError, KeyError, TypeError):
            self.files = {}

    def save(self):
        if self.files:
            write(self.path, json.dumps(dict(files=self.files), indent=1) + "\n")
        elif os.path.exists(self.path):
            os.remove(self.path)
            if os.path.basename(os.path.dirname(self.path)) == NAME:
                tidy(os.path.dirname(self.path))


def tidy(folder, stop=None):
    """take away folders that are empty now, up to `stop`"""
    stop = os.path.abspath(stop or os.path.expanduser("~"))
    folder = os.path.abspath(folder)
    while folder != stop and folder.startswith(stop + os.sep):
        try:
            os.rmdir(folder)
        except OSError:
            return
        folder = os.path.dirname(folder)


def here(a, root):
    """True if an assistant is on this computer or has settings in this project"""
    for s in a.seen:
        if os.path.isabs(s):
            if os.path.exists(s):
                return True
        elif s.startswith("."):
            if os.path.exists(os.path.join(root, s)):
                return True
        elif shutil.which(s):
            return True
    return False


def chosen(names, root, glob, all_of=None):
    every = everyone()
    by = {a.key: a for a in every}
    alias = {"claude-code": "claude", "gemini-cli": "gemini", "github-copilot": "copilot", "copilot-cli": "copilot", "code": "vscode", "roo-code": "roo",
             "kilocode": "kilo", "kilo-code": "kilo", "factory": "droid", "qwen-code": "qwen", "grok-build": "grok", "mistral-vibe": "vibe",
             "kimi-code": "kimi", "jetbrains": "junie", "auggie": "augment", "kiro-cli": "kiro"}
    if "all" in names:
        return every
    if names:
        bad = [n for n in names if alias.get(n.lower(), n.lower()) not in by]
        if bad:
            raise SystemExit(f"fluidgraph: unknown assistant {', '.join(bad)}. Known: {', '.join(by)}")
        return [by[alias.get(n.lower(), n.lower())] for n in names]
    if all_of is not None:
        return [a for a in every if a.key in all_of]
    return [a for a in every if here(a, root)]


def run(args, what):
    from . import store
    root = os.path.abspath(args.root) if args.root else (store.find_root(".") or os.getcwd())
    glob = args.glob
    if not glob and root in (os.path.expanduser("~"), os.path.abspath(os.sep)):
        raise SystemExit("fluidgraph: run this in a project's folder, or with -g for all your projects")
    rec = Record(root, glob)
    parts = {"skill", "mcp", "hooks"} - ({x for x in ("skill", "mcp", "hooks") if getattr(args, "no_" + x)} if what == "install" else set())
    if what == "install":
        todo = chosen(args.names, root, glob)
        if not todo:
            print("no coding assistant found here. Name the one you use: " + ", ".join(a.key for a in everyone()))
            return 4
        if not glob and not args.dry_run and not os.path.exists(os.path.join(root, store.HOME, "graph.db")):
            p = store.Project(root, create=True)
            p.set("name", os.path.basename(root))
            done = p.update(full=True)
            print(f"built the graph: {done['read']} files ({done['seconds']:.1f} s)")
            p.close()
    else:
        was = {k for f in rec.files.values() for k in f["by"]}
        todo = chosen(args.names, root, glob, was or {a.key for a in everyone()})
    code, pinned = 0, False
    names = {a.key for a in todo}
    for a in todo:
        plan, without = steps(a, root, glob, parts)
        if what == "uninstall":
            plan = plan[::-1]
        said = []
        short = lambda t: t if glob else t.replace(root + os.sep, "")                 # noqa: E731
        for s in plan:
            r = rec.files.get(s.path)
            try:
                if what == "install":
                    notes = dict(r["notes"]) if r else {"made": not os.path.exists(s.path)}
                    kind = type(s).__name__
                    mine = dict(notes.get(kind, {}), made=notes["made"])
                    text = s.new(None, mine)
                    mine.pop("made")
                    if mine:
                        notes[kind] = mine
                    if not args.dry_run:
                        if text is not None:
                            write(s.path, text)
                        by = sorted(set((r or {}).get("by", [])) | {a.key})
                        rec.files[s.path] = dict(by=by, notes=notes)
                    said.append(("  already " if text is None else "  ") + short(s.what))
                else:
                    if r and set(r["by"]) - names:                          # another assistant still uses it
                        if a.key in r["by"] and not args.dry_run:
                            r["by"].remove(a.key)
                        continue
                    notes = (r or {}).get("notes", {})
                    kind = type(s).__name__
                    made = notes.get("made", isinstance(s, File))
                    text = s.old(None, dict(notes.get(kind, {}), made=made))
                    if text is None:
                        continue
                    if not args.dry_run:
                        if text == "" and made:
                            os.remove(s.path)
                            tidy(os.path.dirname(s.path), None if glob else root)
                        else:
                            write(s.path, text)
                    said.append("  " + short(s.what))
            except HandsOff as e:
                if what == "uninstall" and NAME not in (read_any(s.path) or ""):
                    continue
                said.append(f"  ! {e}" + (f". To add it by hand:\n{s.hand()}" if what == "install" else ""))
                code = 1
            except OSError as e:
                said.append(f"  ! {e}")
                code = 1
            pinned |= isinstance(s, Json) and "--root" in json.dumps(s.value)
        if what == "uninstall" and not args.dry_run:
            for path, r in list(rec.files.items()):
                if a.key in r["by"] and not set(r["by"]) - names:
                    r["by"] = [k for k in r["by"] if k != a.key]
                if not r["by"]:
                    del rec.files[path]
        if said or without:
            print(a.title)
            print("\n".join(said + [f"  ({w})" for w in without]))
            if what == "install" and a.note and parts & {"hooks"}:
                print(f"  {a.note}")
    if not args.dry_run:
        if not glob and what == "install":
            os.makedirs(os.path.join(root, ".fluidgraph"), exist_ok=True)
        rec.save()
    if args.dry_run:
        print("(nothing was changed)")
    elif what == "install":
        if glob and pinned:
            print(f"These read one project: {root}.")
        print("Done. Start the assistant again to see it.")
    elif not todo:
        print("nothing to take out")
    return code


def show(args):
    from . import store
    root = os.path.abspath(args.root) if args.root else (store.find_root(".") or os.getcwd())
    rows = []
    for a in everyone():
        if a.key == "agents":
            continue
        rows.append(dict(name=a.key, title=a.title, found=here(a, root), skill=bool(a.skill), mcp="project" if a.mcp else "all projects" if a.gmcp else "",
                         hooks=bool(a.hooks)))
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    print(f"{len(rows)} coding assistants. `fluidgraph install NAME ...` sets one up here, with -g for all your projects.\n")
    for r in rows:
        print(f"  {'*' if r['found'] else ' '} {r['name']:15} {r['title']:24} " + ", ".join(
            x for x in ("skill" if r["skill"] else "", "MCP" + (" (-g)" if r["mcp"] == "all projects" else "") if r["mcp"] else "", "hooks" if r["hooks"] else "") if x))
    print("\n  * found on this computer")
    return 0
