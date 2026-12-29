# pf2e-mcp

Lets Claude look up real Pathfinder 2e rules instead of guessing, and check Fantasy Grounds characters for mistakes.

| Ask Claude | You get |
|---|---|
| *"Audit Alice"* | A list of what is wrong, missing or outdated on Alice's sheet. Nothing is changed |
| *"Does Tailwind stack with Boots of Bounding?"* | An answer from the rules text, with its source |
| *"Is the rules data up to date?"* | Whether you need to update |

## Install

You need [Claude Code](https://claude.com/claude-code) (or another program that can use MCP servers), git, and
[Python](https://www.python.org/downloads/) 3.11 or newer; the one that comes with macOS is too old.

Copy these lines into a terminal. Change only `/path/to/exports`: the folder where you keep your character exports.

**macOS and Linux**

    git clone https://github.com/mbastian71/pf2e-mcp
    cd pf2e-mcp
    python3 -m venv .venv
    .venv/bin/pip install .
    .venv/bin/pf2e-mcp-index
    claude mcp add --scope user pf2e-rules -e PF2E_MCP_EXPORTS="/path/to/exports" -- "$PWD/.venv/bin/pf2e-mcp"

**Windows** (PowerShell)

    git clone https://github.com/mbastian71/pf2e-mcp
    cd pf2e-mcp
    py -m venv .venv
    .venv\Scripts\pip install .
    .venv\Scripts\pf2e-mcp-index
    claude mcp add --scope user pf2e-rules -e PF2E_MCP_EXPORTS="C:\path\to\exports" -- "$PWD\.venv\Scripts\pf2e-mcp.exe"

`pf2e-mcp-index` downloads about 400 MB. Then start Claude Code again and type `/mcp`: `pf2e-rules` should be in the list. Claude starts the server
by itself, in any folder; you never run it. Keep the `pf2e-mcp` folder.

## Check a character

1. In Fantasy Grounds, type `/exportchar Alice` and save the file in your exports folder.
2. Ask Claude: *"Audit Alice"*. A file somewhere else works too: *"Audit ./Alice.xml"*.
3. Mention your house rules, such as free archetype.

To correct wrong automation right on the sheet, use [Character Fixes](https://github.com/mbastian71/fg-pf2e-character-fixes).

## Update

In the `pf2e-mcp` folder (on Windows with `.venv\Scripts\` instead of `.venv/bin/`):

    git pull                               # new version of the server
    .venv/bin/pip install .
    .venv/bin/pf2e-mcp-index --update      # new rules data

Claude tells you when the rules data is due.

## Questions

- **Do I need Fantasy Grounds?** Not for rules questions. If it is installed, its four free rules modules are read too, and Claude can tell which entries on a
  sheet are outdated. If they are missing, you are told.
- **Do I need Foundry?** No, its rules data is downloaded.
- **Does it read modules I bought?** No.
- **Where does my character go?** To the AI you use, as part of the conversation.
- **Pathbuilder or Foundry characters?** Give Claude the JSON file. Pathbuilder has been tried with one character, Foundry with none.

## Without an AI

The [Character Explorer](https://github.com/mbastian71/fantasy-grounds-pf2e-char-explorer) shows Fantasy Grounds characters in the browser. Started like this, it
also finds outdated entries and feats that don't fit, and looks up rules:

    .venv/bin/pf2e-mcp-web /path/to/char_explorer.html --exports /path/to/exports

You need the install steps up to `pf2e-mcp-index`, not the last line. Only your own computer can reach the page, and the character stays there.

## More

[Details](docs/DETAILS.md): all tools, rules sources, settings, privacy, limits. In use on Linux; on macOS and Windows only the automatic tests have run.

## License

MIT, see `LICENSE`. Unofficial fan project, not affiliated with or endorsed by Paizo, Foundry, SmiteWorks or Archives of
Nethys. The data you download stays under its owners' licenses.
