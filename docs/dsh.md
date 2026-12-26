# DeepSeek Harness (DSH) trial

Tested with the [official command hook bridge](https://github.com/deepseek-ai/deepseek-harness/tree/dsh-v0.3.0-rc.4/packages/experimental/hooks-claude-code) and DSH CLI 0.3.0-rc.4 on Linux. Use a trusted checkout, Python 3.9+ and a compatible DSH installation. The bridge runs local commands. Use a dedicated profile for trusted projects.

From the plugin checkout, create a temporary overlay. Install the matching bridge in your profile if missing. This example uses the web profile.

```sh
dsh plugin --profile web add @deepseek-ai/dsh-hooks-claude-code@0.3.0-rc.4
overlay="$(mktemp -d)/silent-deviation.yml"
python3 hooks/dsh_patch.py > "$overlay"
dsh --profile web --patch "$overlay" --dump-config | grep -A4 'id: silent-deviation'
```

Keep the checkout in place. Create [silent-deviation.json](../README.md#try-it) in the working directory of a disposable project and launch from there in the same shell.

```sh
dsh --profile web --patch "$overlay"
```

Omit the patch on the next launch to disable it. The bridge follows the session working directory. Changing directories can change or disable the policy. To pin one project, set `projectDir` to its absolute path inside the overlay's `config` and use that process only for that project.

The adapter maps bash, read, write and edit. It repeats pre-call warnings as model context after execution. Inspect local logs in `~/.local/state/silent-deviation/` for what fired. Context may reach your model provider. A missing post event can hide a warning. There is no separate failure event or reliable exit code. Use an explicit budget success pattern. Final-message rules are unavailable. Data checks warn after observation and never undo edits.

## Reproduce the bridge test

From the checkout with Node 24.22.3 and npm, use a temporary directory. The test loads the real bridge with a local shell and simulated tool events. No model or account is needed.

```sh
tmp="$(mktemp -d)"
npm install --prefix "$tmp" --ignore-scripts @deepseek-ai/dsh-hooks-claude-code@0.3.0-rc.4
cp tests/dsh.mjs "$tmp/"
node "$tmp/dsh.mjs"
```
