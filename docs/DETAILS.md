# pf2e-mcp: details

Installing and using it: see the [README](../README.md).

## Rules sources

Foundry VTT's pf2e data answers rules questions. The free `PF2-ORC-*.mod` modules of Fantasy Grounds are the reserve, and Archives of Nethys is
contacted only if you ask or agree. The repository contains no rules text; you build the index yourself. Purchased modules are never read.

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

## Outdated entries on a sheet

A feat or spell on a sheet is a copy and doesn't change when Fantasy Grounds updates the module. The server compares the copies
with the free `PF2-ORC-*` modules, which have the same rules content as Player Core, Player Core 2, GM Core and Monster Core (some GM Core items lack
automation there). Content from other books can't be compared.

## Character exports: what is tested

| Format | Status |
|---|---|
| **Fantasy Grounds** | **In regular use.** The server summarizes the XML export. |
| **Pathbuilder** | **Used to a degree.** The session reads the JSON with a template, checked against one character. |
| **Foundry VTT** | **Never used with a real character; might need work.** The template is based only on Foundry's sample characters. Foundry doesn't export AC, saves or DCs, so the session has to calculate them. |

## More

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
