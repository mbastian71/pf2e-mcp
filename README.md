# pf2e-mcp

A local [MCP](https://modelcontextprotocol.io) server that gives Claude (or another MCP client) accurate Pathfinder 2e
rules for questions, strategy and advice, with or without a character. The server supplies facts and templates; the
session does the thinking.

**Rules sources:** Foundry VTT's pf2e data, the free `PF2-ORC-*.mod` modules of Fantasy Grounds (optional) and the
Archives of Nethys website, which is contacted only if you ask or agree. The repository contains no rules text; you build the index yourself.
Purchased modules are never read.

## Character exports: what is tested

| Format | Status |
|---|---|
| **Fantasy Grounds** | **In regular use.** The server summarizes the XML export. |
| **Pathbuilder** | **Used to a degree.** The session reads the JSON with a template, checked against one character. |
| **Foundry VTT** | **Never used with a real character; might need work.** The template is based only on Foundry's sample characters. Foundry doesn't export AC, saves or DCs, so the session has to calculate them. |

## Setup

Needs Python 3.11+ and git. Used on Linux; macOS and Windows are untested (on Windows, use `.venv\Scripts\`).

    python3 -m venv .venv
    .venv/bin/pip install .
    .venv/bin/pf2e-mcp-index          # downloads Foundry's data (~400 MB); later: --update
    claude mcp add --scope user pf2e-rules -- "$PWD/.venv/bin/pf2e-mcp"

For Fantasy Grounds exports, add `-e PF2E_MCP_EXPORTS="/path/to/exports"` after `pf2e-rules`.

## Tools

| Tool | Does |
|---|---|
| `search`, `get`, `get_many` | Find and read rules in the local index |
| `aon`, `aon_record` | Archives of Nethys: from the cache at once, from the website only if you ask or agree |
| `spell_damage` | Damage by rank, Foundry next to Fantasy Grounds |
| `suggest_fg_automation` | Foundry rules as Fantasy Grounds automation strings, to review |
| `guide` | Templates: `advice`, `audit`, `pathbuilder`, `foundry`, `fantasy-grounds` |
| `list_characters`, `character` | Summary of a Fantasy Grounds export |
| `character_details` | Every value of the export, for checking a sheet |

The `tactics` prompt takes a situation and, if you like, a character.

## Checking a character

Export the character from Fantasy Grounds into the folder you set as `PF2E_MCP_EXPORTS` during setup, for example as `Alice.xml`. Then
ask *"Audit Alice"* (no `.xml` needed), or use the `audit` prompt. The session goes through the sheet with the `audit` template: calculation errors, broken
rules, empty feat slots, missing or wrong Fantasy Grounds automation. It changes nothing; you get a list. Tell it your campaign rules, such
as free archetype. Without the server, give your AI assistant the text of
[`audit.md`](src/pf2e_mcp/guides/audit.md) and the output of `python3 src/pf2e_mcp/details.py Alice.xml`.

[Character Fixes](https://github.com/mbastian71/fg-pf2e-character-fixes) can then correct wrong automation right on the sheet.

## Good to know

- **Archives of Nethys** has no official API; the server uses the website's own search. Answers are cached for 30 days. The
  tools rely on the AI model to say truthfully that you agreed; to block them for certain, deny both in your client.
- **Remaster and legacy:** every record is marked. Old names (True Strike, Bag of Holding) lead to the Remaster version, using
  Foundry's list of changes; names missing from that list are only flagged as legacy.
- **Creatures** and the old texts of most remastered rules are not in the local index.
- **Errata** are not checked. If sources disagree, look at [Paizo's FAQ and errata](https://paizo.com/pathfinder/faq).
- **Privacy:** tool results, character summaries included, go to the AI model you use.
- **Other settings:** `PF2E_MCP_HOME` (data, default `~/.cache/pf2e-mcp`), `PF2E_MCP_FG_MODULES`, `PF2E_MCP_FOUNDRY`.
- **Tests:** `.venv/bin/python -m unittest discover -s tests`

## License

MIT, see `LICENSE`. Unofficial fan project, not affiliated with or endorsed by Paizo, Foundry, SmiteWorks or Archives of
Nethys. The data you download stays under its owners' licenses.
