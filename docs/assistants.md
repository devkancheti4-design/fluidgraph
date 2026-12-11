# Assistants

```bash
fluidgraph install claude cursor
```

Sets them up in this project. Add `-g` for all your projects, `--dry-run` to see what would change, or `--no-hooks`,
`--no-mcp` or `--no-skill` to leave a part out. `fluidgraph uninstall` takes it all out again.

Nothing else in a settings file is changed. A file with comments is left alone, and the lines to add are printed.

**-g** means that part is set up only with `-g`, because the assistant keeps that setting per user.

| Assistant | Name to use | Skill | MCP | Hooks |
|---|---|---|---|---|
| Claude Code | `claude` | yes | yes | yes |
| Codex | `codex` | yes | yes | yes |
| Cursor | `cursor` | yes | yes | yes |
| Gemini CLI | `gemini` | yes | yes | yes |
| GitHub Copilot CLI | `copilot` | yes | yes | yes |
| VS Code (Copilot Chat) | `vscode` | yes | yes |  |
| Windsurf | `windsurf` | yes | -g |  |
| Cline (VS Code) | `cline` | yes | -g |  |
| Cline CLI | `cline-cli` | yes | -g |  |
| Roo Code | `roo` | yes | yes |  |
| Kilo Code | `kilo` | yes | yes |  |
| OpenCode | `opencode` | yes | yes |  |
| Factory Droid | `droid` | yes | yes | yes |
| Qwen Code | `qwen` | yes | yes | yes |
| Grok Build | `grok` | yes | yes |  |
| Goose | `goose` | yes | -g |  |
| Amp | `amp` | yes | yes |  |
| Crush | `crush` | yes | yes |  |
| Zed | `zed` | yes | yes |  |
| Kiro | `kiro` | yes | yes |  |
| Junie (JetBrains) | `junie` | yes | yes |  |
| Antigravity | `antigravity` | yes | -g |  |
| Trae | `trae` | yes | yes |  |
| Augment | `augment` | yes | yes |  |
| CodeBuddy | `codebuddy` | yes | yes |  |
| Continue | `continue` | yes | yes |  |
| Kimi Code | `kimi` | yes | yes |  |
| Warp | `warp` | yes | yes |  |
| iFlow | `iflow` | yes | yes |  |
| Rovo Dev | `rovodev` | yes | -g |  |
| OpenHands | `openhands` | yes | -g |  |
| Mistral Vibe | `vibe` | yes | yes |  |
| Hermes | `hermes` | yes | -g |  |
| Mastra Code | `mastra` | yes | yes |  |
| fx | `fx` | yes | -g |  |
| Claude Desktop | `claude-desktop` |  | -g |  |
| Pi | `pi` | yes |  |  |
| OpenClaw | `openclaw` | yes |  |  |
| Qoder | `qoder` | yes |  |  |
| Devin | `devin` | yes |  |  |
| Forge Code | `forge` | yes |  |  |
