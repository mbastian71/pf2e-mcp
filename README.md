# pf2e-mcp

A local [MCP](https://modelcontextprotocol.io) server that lets Claude (or another MCP client) look up
Pathfinder 2e rules instead of answering from memory. It has two extras for Fantasy Grounds users: it compares
FG's spell automation with Foundry's, and it reads FG character exports.

| Source | What it adds |
|---|---|
| Foundry VTT pf2e data (`github.com/foundryvtt/pf2e`) | Remaster and pre-Remaster records with machine-readable rule elements, spell damage and heightening |
| The free `PF2-ORC-*.mod` modules of Fantasy Grounds (optional) | FG automation strings and spell actions |
| Archives of Nethys (live) | Creatures, gaps, tiebreaker; links pre-Remaster and Remaster versions |

This repository holds code only, no rules text. The index is built on your machine from the sources above.
Purchased Fantasy Grounds modules are never read, only files named `PF2-ORC-*.mod`.

## Setup

Needs Python 3.11 or newer and git. Run this in the project folder, on Linux or macOS:

    python3 -m venv .venv
    .venv/bin/pip install .
    .venv/bin/pf2e-mcp-index          # first run downloads Foundry's data (~400 MB)
    claude mcp add --scope user pf2e-rules -- "$PWD/.venv/bin/pf2e-mcp"

On Windows the programs are in `.venv\Scripts\` instead of `.venv/bin/`. Windows and macOS are untested.

In Claude Code, `/mcp` then lists `pf2e-rules`. After a Foundry or FG update, run
`.venv/bin/pf2e-mcp-index --update`.

To use character exports, tell the server where they are:

    claude mcp add --scope user pf2e-rules -e PF2E_MCP_EXPORTS="$HOME/my-exports" -- "$PWD/.venv/bin/pf2e-mcp"

## Tools

| Tool | Does |
|---|---|
| `search` | Full-text search over names and rules text; filter by type, source, Remaster |
| `get` | Every record with a name, Foundry and FG side by side |
| `aon` / `aon_record` | Archives of Nethys lookup by name or id |
| `spell_damage` | Damage and healing by rank, Foundry next to FG; flags ranks that don't match |
| `suggest_fg_automation` | Foundry rule elements as FG automation strings, plus what needs manual work |
| `list_characters` / `character` | Summary of an FG character export: stats, skills, spells, slots, feats, items |

The `tactics` prompt (character and situation) asks for options the character actually has, checked against the rules.

## Settings

| Variable | Meaning | Default |
|---|---|---|
| `PF2E_MCP_HOME` | Index, Foundry data and AoN cache | `~/.cache/pf2e-mcp` |
| `PF2E_MCP_EXPORTS` | Folder with FG character exports; nothing outside it is read | none |
| `PF2E_MCP_FG_MODULES` | FG `modules` folder | the usual FG data folder of your system |
| `PF2E_MCP_FOUNDRY` | Existing Foundry pf2e checkout | `$PF2E_MCP_HOME/foundry` |

## Good to know

- **What leaves your machine:** `aon` and `aon_record` send the name or id to Archives of Nethys. Your MCP client
  sends tool results, character summaries included, to the AI model it uses.
- **Archives of Nethys** has no official API; the server uses the search backend of its website, which can change at
  any time. Requests are at least 1 s apart, and answers are cached for 30 days (empty ones for 1 day).
- **Pre-Remaster rules:** Foundry only keeps those that were never remastered. For the others (Magic Missile,
  flat-footed), use `aon`.
- **Creatures and hazards** aren't in the local index; use `aon`.
- `spell_damage` differences and `suggest_fg_automation` output are leads to check, not verdicts. Damage that depends
  on an attribute modifier isn't calculated.

## Tests

    .venv/bin/python -m unittest discover -s tests -v

They run offline. Tests that need the index are skipped if it isn't built.

## License

The code is under the MIT license, see `LICENSE`.

This is an unofficial fan project, not affiliated with or endorsed by Paizo, Foundry, SmiteWorks or Archives of Nethys. The data
you download stays under its owners' licenses.
