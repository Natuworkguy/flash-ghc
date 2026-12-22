# GitHub Copilot for Flash

A [Flash](https://github.com/Natuworkguy/Flash) extension that adds the
models of your GitHub Copilot subscription as a model provider. Once it
is installed, they are picked like any other model:

```text
/model @ghc/gpt-4.1
```

They also show in the web UI's model menu, can be a spark's model, and
run sub-agents. Tools, images, thinking, and streaming in the web UI all
work.

## Quick sign-in on Mac

In **Extensions → ghc → Settings**, click **Install GitHub CLI** if
needed, then **Connect GitHub**. Click **Copy code** in Flash and paste
the code on the GitHub page that opens. Authorize the account, then pick
its username in **Account**. The CLI download is the official GitHub
release; no administrator password or Terminal setup is needed.


## Install

```text
/extension install github@Natuworkguy/flash-ghc
```

Or from a folder, to try it out: `/extension install path@/path/to/flash-ghc`.

## Sign in

If you have signed in with the [GitHub CLI](https://cli.github.com)
(`gh auth login`), there is nothing to set: the extension asks `gh` for
its token. Otherwise give it a token that can use Copilot. The easiest
place is its own settings: on Flash's Extensions page, **Settings** on
ghc, then **API key**. It shows as bullets and is never shown again, only
that it is saved. In the terminal:

```text
/extension set ghc api_key gho_...
```

That token goes ahead of one in the environment, so it works whatever
`COPILOT_GITHUB_TOKEN` is. Leave it empty to use the environment
(`/set COPILOT_GITHUB_TOKEN gho_...`), or nothing at all if you signed in
with `gh`.

The token is looked for in this order: the API key setting,
`COPILOT_GITHUB_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN`, then `gh auth token`.
The first one GitHub accepts for Copilot is used. Classic personal access
tokens (`ghp_...`) cannot use Copilot and are skipped.

### Use more than one account

In Flash, open **Extensions → ghc → Settings**, click **Connect GitHub**, and
complete GitHub's device authorization in your browser. Select the GitHub
account you want to add; if your browser doesn't open automatically, go to
the displayed GitHub device URL and enter the one-time code. This uses the
installed GitHub CLI, not a password or a token entered into Flash. Repeat
for each authorized account. It retains the prior active GitHub CLI user
when possible; the login button does not change your Flash Account setting.

Use the **Account** menu to pick from the saved usernames. Older Flash builds
show a username field instead; you can type the exact username there. To
sign in from the terminal instead:

```text
gh auth login --hostname github.com --web
/extension set ghc account your-github-username
```

Switch by explicitly choosing the username. This changes which account handles
subsequent Copilot requests without changing the active account in GitHub
CLI. A named account uses only that login, even if API key or environment
tokens are set. An unavailable or rate-limited account is not replaced
with another. If an expiring login stops working, renew it in GitHub CLI.
Clear Account to restore the sign-in order above. The Flash model picker
may briefly show its cached list after you switch. Switch before starting a
new chat if you do not want the new account to receive the current chat
context.

## Models

`/model` lists what Copilot offers your account, so it changes with your
plan. Names are Copilot's own ids, such as `@ghc/gpt-4.1`. Copilot sometimes names a model
your plan cannot use; asking for it says so.

Copilot serves each model on one of two endpoints, `/chat/completions` or
`/responses`. The extension speaks both and picks the one the model's
listing names, so you never have to know which.

| Setting | Meaning |
| --- | --- |
| Effort (the extension's own setting) | `model default`, `low`, `medium`, `high`, `xhigh` or `max`, for models that reason. While a `@ghc` model is in use it is a slider in Flash's message box, beside the model, with Default as a chip above it; use the picker in the prompt bar. A level the model lacks becomes its nearest one. A reply Flash asks to think harder always goes as hard as the model does. |
| `COPILOT_EFFORT` | The same, used while Effort is left at its model default. |
| `COPILOT_ALL_MODELS` | `1` lists every chat model Copilot names, not only those it puts forward. |

Set them with `/set NAME VALUE`.

## How it works

Flash runs `provider.py` once per request, with JSON on stdin (see
Flash's `docs/EXTENSIONS.md`, Providers). It uses only the standard
library, so nothing is installed.

- **The API** your account is served by (individual, business or
  enterprise) is found from GitHub and kept for a day; the model list for
  ten minutes. Both live in `.cache/` in the extension's folder.
- **Replies are replayed as written.** Flash keeps only the text and tool
  calls of a reply, but the Responses API wants the model's encrypted
  reasoning back on the next step. Each reply is kept in `.replies/`, the
  newest 2000, and sent back only with the same credentials.
- **Thinking** is shown as the model's reasoning summary.
- **A cut-off tool call is never run**: if a reply runs out of room in
  the middle of a tool call, Flash is told so instead.

Your conversations go to GitHub Copilot, so `/stats` never counts these
models as running on your own machine.

MIT licensed. See [LICENSE](LICENSE).
