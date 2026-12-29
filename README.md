# pf2e-mcp

A local [MCP](https://modelcontextprotocol.io) server that gives Claude (or another MCP client) accurate Pathfinder 2e
rules for questions, strategy and advice, with or without a character. The server supplies facts and templates; the
session does the thinking.

**Rules sources:** Foundry VTT's pf2e data, as a reserve the free `PF2-ORC-*.mod` modules of Fantasy Grounds (optional), and the
Archives of Nethys website, which is contacted only if you ask or agree. The repository contains no rules text; you build the index yourself.
Purchased modules are never read.

## Character exports: what is tested

| Format | Status |
|---|---|
| **Fantasy Grounds** | **In regular use.** The server summarizes the XML export. |
| **Pathbuilder** | **Used to a degree.** The session reads the JSON with a template, checked against one character. |
| **Foundry VTT** | **Never used with a real character; might need work.** The template is based only on Foundry's sample characters. Foundry doesn't export AC, saves or DCs, so the session has to calculate them. |

## Setup

Needs git and Python 3.11 or newer (check with `python3 --version`; the Python that comes with macOS is too old, get one from
[python.org](https://www.python.org/downloads/)). In regular use on Linux; on macOS and Windows only the automatic tests have run.

**Linux and macOS**

    git clone https://github.com/mbastian71/pf2e-mcp
    cd pf2e-mcp
    python3 -m venv .venv
    .venv/bin/pip install .
    .venv/bin/pf2e-mcp-index          # downloads Foundry's data (~400 MB)
    claude mcp add --scope user pf2e-rules -e PF2E_MCP_EXPORTS="/path/to/exports" -- "$PWD/.venv/bin/pf2e-mcp"

**Windows** (PowerShell)

    git clone https://github.com/mbastian71/pf2e-mcp
    cd pf2e-mcp
    py -m venv .venv
    .venv\Scripts\pip install .
    .venv\Scripts\pf2e-mcp-index
    claude mcp add --scope user pf2e-rules -e PF2E_MCP_EXPORTS="C:\path\to\exports" -- "$PWD\.venv\Scripts\pf2e-mcp.exe"

`PF2E_MCP_EXPORTS` is the folder for Fantasy Grounds exports; leave out `-e ...` if you don't use them. Keep the `pf2e-mcp` folder: the server runs from it.

**Updating the rules data:** `.venv/bin/pf2e-mcp-index --update` fetches the latest Foundry data and reads the Fantasy Grounds modules again. The server
tells you when that is due: when Fantasy Grounds has changed a module, or when the Foundry data is two weeks behind. Or ask it: *"Is the rules
data up to date?"* It can't see whether Fantasy Grounds itself needs an update; run its updater for that. New version of the server: `git pull`, then the `pip install .` line again.

## Tools

| Tool | Does |
|---|---|
| `search`, `get`, `get_many` | Find and read rules in the local index |
| `aon`, `aon_record` | Archives of Nethys: from the cache at once, from the website only if you ask or agree |
| `spell_damage` | Damage by rank, Foundry next to Fantasy Grounds |
| `suggest_fg_automation` | Foundry rules as Fantasy Grounds automation strings, to review |
| `data_status` | Is the local Foundry or ORC data outdated? |
| `guide` | Templates: `advice`, `audit`, `pathbuilder`, `foundry`, `fantasy-grounds` |
| `list_characters`, `character` | Summary of a Fantasy Grounds export |
| `character_details` | The values of the export in parts, for checking a sheet |
| `character_outdated` | Entries older than the current module or from before the Remaster |
| `character_feats` | Feats whose level or prerequisites don't fit the sheet, as far as a program can tell |

The `tactics` prompt takes a situation and, if you like, a character.

## Fantasy Grounds modules

The four free ORC modules (Player Core, Player Core 2, GM Core, Monster Core) come with Fantasy Grounds. `pf2e-mcp-index` reads them from your
installation, and server and index tell you if they are missing; without Fantasy Grounds everything else still works. They have no separate download
that we know of; on a computer without Fantasy Grounds, set `PF2E_MCP_FG_MODULES` to a folder with your own copies. They are used for reference only:
- when Foundry has no Remaster record of something,
- as a third source when Foundry and Archives of Nethys disagree, and
- when you check a Fantasy Grounds character: is its copy of a rule up to date, and is its automation right?

For rules questions, Foundry answers.

## Checking a character

Export the character from Fantasy Grounds into the folder you set as `PF2E_MCP_EXPORTS` during setup, for example as `Alice.xml`. Then
ask *"Audit Alice"* (no `.xml` needed), or use the `audit` prompt. The session goes through the sheet with the `audit` template: calculation errors, broken
rules, empty feat slots, outdated entries, missing or wrong Fantasy Grounds automation. It changes nothing; you get a list. Tell it your campaign rules, such
as free archetype. Without the server, give your AI assistant the text of
[`audit.md`](src/pf2e_mcp/guides/audit.md) and the output of `python3 src/pf2e_mcp/details.py Alice.xml`.

**Outdated entries:** a feat or spell on a sheet is a copy and doesn't change when Fantasy Grounds updates the module. The server compares the copies
with the free `PF2-ORC-*` modules, which have the same rules content as Player Core, Player Core 2, GM Core and Monster Core (some GM Core items lack
automation there). Content from other books can't be compared.

[Character Fixes](https://github.com/mbastian71/fg-pf2e-character-fixes) can then correct wrong automation right on the sheet.

## Without an AI

`pf2e-mcp-web` puts the same rules data behind the
[Character Explorer](https://github.com/mbastian71/fantasy-grounds-pf2e-char-explorer), a page that shows Fantasy Grounds characters in the
browser. Do the setup above up to `pf2e-mcp-index`, download the page, then:

    .venv/bin/pf2e-mcp-web /path/to/char_explorer.html --exports /path/to/exports

On Windows: `.venv\Scripts\pf2e-mcp-web`. The page then also shows outdated entries and feats that don't fit, and has a rules lookup. Only your own
computer can reach it, and the character stays there. It can't judge a build or read prerequisites such as a heritage; it lists those for you.

## Good to know

- **Archives of Nethys** has no official API; the server uses the website's own search. Answers are cached for 30 days, empty ones for one day. The
  tools rely on the AI model to say truthfully that you agreed; to block them for certain, deny both in your client.
- **Remaster and legacy:** every record is marked. Old names (True Strike, Bag of Holding) lead to the Remaster version, using
  Foundry's list of changes; names missing from that list are only flagged as legacy.
- **Creatures** and the old texts of most remastered rules are not in the local index.
- **Errata** are not checked. If sources disagree, look at [Paizo's FAQ and errata](https://paizo.com/pathfinder/faq).
- **Privacy:** tool results, character summaries included, go to the AI model you use.
- **Update check:** once a day at most, the server asks GitHub for the date of the newest Foundry rules change. Nothing about you is sent.
  `PF2E_MCP_UPDATE_CHECK=0` turns it off.
- **Other settings:** `PF2E_MCP_HOME` (data, default `~/.cache/pf2e-mcp`), `PF2E_MCP_FG_MODULES`, `PF2E_MCP_FOUNDRY`.
- **Tests:** `.venv/bin/python -m unittest discover -s tests`

## License

MIT, see `LICENSE`. Unofficial fan project, not affiliated with or endorsed by Paizo, Foundry, SmiteWorks or Archives of
Nethys. The data you download stays under its owners' licenses.
