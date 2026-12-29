# Template: reading a Fantasy Grounds character export

XML, often over 1 MB. Don't load it whole. Use the `character` tool if the file is in the server's export folder
(`list_characters` shows them), and `character_details` for every value behind the totals.
To check a sheet for mistakes, read the guide `audit`. Otherwise read the parts you need, all under `<root><character>`:

| Value | Where |
|---|---|
| Attribute modifiers | `abilities/<name>/bonus` |
| HP, AC, saves | `hp/total`, `ac/totals/general`, `saves/<save>/total` with `proflevel` |
| Skills | `skilllist/*`: `label`, `sublabel` (Lore), `proflevel`, `total` |
| Casting | `spellset/*`: `label`, `tradition`, `castertype`, `dc/total`, `availablelevelN` (slots of rank N), `levels/*/spells/*` |
| Focus pool | `sp/total` of the character, not a field of the focus spell entry |
| Feats, features | `featlist`, `specialabilitylist` |
| Weapons, gear | `weaponlist`; `inventorylist/*` with `carried`: 0 not carried, 1 carried, 2 worn or held |

**Take care**
- Totals are what the sheet shows. They can be out of date, or lack bonuses that FG applies as effects during play.
- For a prepared caster `levels` is the whole spellbook; `prepared` on a spell says how often it is ready.
- Players rename things ("(S)" for a signature spell, "*" for notes) and keep dummy entries. Look rules up under the plain name.
- FG's automation can differ from the rules: `get` shows both, `spell_damage` compares the damage.
