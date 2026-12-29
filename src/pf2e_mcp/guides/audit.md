# Template: checking a character sheet

Finds mistakes, broken rules, missing choices and, on Fantasy Grounds (FG) sheets, missing or wrong automation. Written for FG exports.
A Pathbuilder export works for the build check only (read the guide `pathbuilder`; it has no automation).

Without the pf2e-rules server: run `details.py` from https://github.com/mbastian71/pf2e-mcp (folder `src/pf2e_mcp`; Python 3, nothing to
install) as `python3 details.py Name.xml > Name.txt`, and look the rules up at https://2e.aonprd.com.

## Our campaign rules

If the user hasn't said, ask once, in one message. If they don't know, assume the default and say so.

- Free archetype? (Default: no.) Other variant or house rules? (None.)
- Which older, pre-Remaster content is allowed? (Default: only what has no Remaster version. Report everything else.) Was the character converted from the old rules?
- Extra rewards from the adventure, such as free feats or skill increases?
- May the players read the answer? Then no spoilers.

## 1. Ground rules

- Read only. Don't change the export; corrections are made in FG.
- Exports are personal data. Don't publish them or put their content into a web request. Look rules up by rule name only.
- Look a rule up before you call something an error (`get`, `get_many` for up to 25 names, `search`, `aon`). Memory mixes up editions. Name the source.
  If you can't look something up, say so.
- For the rule itself, take Foundry's record. For what the current FG module contains (automation, actions), call `get` or `get_many` with
  `source="fg-orc"`; without it you only see that data where Foundry has none.
- Something that was legal before the Remaster and isn't now is a question for the GM, not an error. The same goes for uncommon and rare options.
- Call `data_status` first. If something is outdated, tell the user the command it gives and wait for the update or a "go on anyway". Ask whether
  Fantasy Grounds itself is up to date (its updater); the server can't see that. If the ORC
  modules are missing, say so at the top of the result: outdated entries and FG automation then weren't checked.
- Recalculate every total before you report it, with a script where you can. A sheet can be right with an odd-looking entry.
- A whole party: one character after the other. If the user wants parallel agents, give each one character and this whole template, and check their
  "certain" errors yourself.

## 2. Reading the sheet

`character_details` gives the values in parts: `build`, `gear`, `spells`, `automation`, `spell_actions`, `notes`. Go through all six;
`character` is only a summary. Take care:

- An item bonus can be in a `misc` field **or** in an effect. Look at both before you call it missing or doubled.
- A worn item can be listed as only "carried" on purpose, because its bonus was typed into `misc`. Don't count it twice when you suggest a change.
- Effects count only while the character is in the combat tracker. A feat's effect can be on the feat or on the activity of the same name.
- Focus points: the pool is the line FOCUS POINTS, not the `points` field of the focus spell entry.
- FG's Bulk total can be out of date and leaves out items without a bulk value. It includes coins, 1 Bulk per 1,000. Limit before encumbered: 5 + Strength, plus items that raise it.
- FG adds some features that only full members of a class get, for example after a dedication.
- Names are typed by hand: "(S)", "[Study]" or "Rank 5" are the player's notes. A feat chosen daily is not a permanent feat.

## 3. The build

1. **Attributes:** number of boosts for the level (line BOOSTS AND FLAWS; the key attribute gets one too), apex item, limits.
2. **HP, AC, saves, Perception, Speed:** recalculate. Dex cap (stances can have one too), Speed penalties, runes, and the
   ranks from class features.
3. **Skills:** count the increases from class, dedications and other sources against the ranks. Master needs level 7, legendary level 15.
   Additional Lore rises by itself at levels 3, 7 and 15.
4. **Feats:** make a table of slots by level (ancestry, class, skill, general, background, free archetype) and assign every feat. Report empty slots,
   extra feats, duplicates and failed requirements, also whether they were met when the feat was taken. After a dedication, two more feats of
   that archetype come before the next one. With free archetype, class feats and free archetype feats count separately for this:
   https://2e.aonprd.com/Rules.aspx?ID=3345
5. **Spells:** DC, attribute and rank of every entry; number of slots; prepared spells against slots; tradition and rank of each spell; focus pool
   (one point per focus spell, at most 3; focus cantrips don't count).
6. **Gear:** Bulk, at most 10 invested items (12 with Incredible Investiture), two worn items in the same place, proficiency, attack and damage values, runes and items behind the
   character's level. Worn items need `carried` 2.
   **Over the Bulk limit? Look for a bag first** (Spacious Pouch, formerly Bag of Holding; Handy Haversack). Say which items to move and
   the new total. In FG those items must then be set to "not carried".
7. **Loose ends:** choices still open in the notes, temporary benefits that ran out, empty or doubled entries, missing granted feats and focus spells,
   number of languages.

## 4. Outdated entries

A sheet keeps the copy it was given. It never follows a module update or a new edition, so an entry can be right by name and still be old.
Call `character_outdated` first; its findings explain many errors in the automation. `character_feats` checks feat levels and simple
prerequisites; read the prerequisites it lists as unchecked yourself.

- **Module updated:** the current module has automation or actions that the copy on the sheet lacks. Example: Diehard taken before the update
  doesn't raise the dying limit. The fix is to delete the entry and add it again from the module, **not** to type the value in by hand. Say what
  the player has to enter again (notes, own changes), and that a value already typed in by hand must be removed, or it counts twice.
- **Spell actions differ:** an older copy or the player's own correction. Compare with the rule before you suggest replacing it.
- **Pre-Remaster copy:** report every entry that has a Remaster version, also under a new name, and say what changed in the rule.
  Plain gear such as a backpack or soap doesn't matter: name it in one line.
  An entry without a Remaster version is fine if the group allows it: list those briefly. Some old spells have a successor with another name that
  the local data doesn't link; `aon` may know it.
- **Old and new version both on the sheet:** report it.
- The comparison uses the free modules, which have the same rules content as Player Core, Player Core 2, GM Core and Monster Core; some GM Core items
  lack their automation there. Entries from other books are listed as not compared: ask the user to compare those with the module in FG.

Without the server, the user can do this in FG: open the entry on the sheet next to the one in the library.

## 5. The automation

Compare every feat, feature, item and spell with its rule. `spell_damage` and `suggest_fg_automation` give leads, not verdicts.

- **Missing:** a constant bonus, resistance, Speed or save effect that nothing on the sheet applies; a damage, healing or save spell without
  actions. Pure story entries need none.
- **Wrong:** dice, damage type, save, basic save or not, bonus value and type, duration, target, DC.
- **Counted twice:** the same bonus in `misc` and in an effect, or in two effects. Typed effects of one type don't stack, but `misc` always adds.
- **Always on by mistake:** stances, activated items and spells as permanent effects.

Often seen:
- damage, resistance or duration that doesn't grow with the rank, or dice that grow too fast;
- healing entered as damage, a missing save, rounds instead of minutes;
- an effect for the enemy that lands on the caster (`targeting=self`), or one tied to the wrong save result;
- a bonus without a type, which then stacks with everything;
- copies: the same spell in several places, scrolls and wands that differ from it, entries without actions;
- misspelled conditions ("Stupified").

How to read it:
- Dice factors: `sl` = spell rank, `oddsl` / `evensl` = half the rank rounded up / down, `cl` = level (or the `cl` value of the spell entry, if it has one), `oddcl` / `halfcl` = half the level rounded up / down.
  `{2d6 x sl fire}` at rank 3 is 6d6. Several `{...}` of one action add up.
- For cantrips and focus spells `sl` is half the character's level, rounded up, whatever rank they are listed at. FG goes by the spell's own type
  (third column in `spell_actions`): a cantrip or focus spell without it doesn't grow.
- A fixed number is right for one rank only: compare it with the rank the spell is listed at.
- `[EFFECT equip ...]` works while the item is worn, `[EFFECT carry ...]` while it is carried, `[EFFECT char ...]` always, `[EFFECT item ...]` only for
  rolls with that item. Clauses are separated by `;`, not by `,`.
- `PERC` is Perception (not `SKILL: perception`), `FHEAL` fast healing (`FASTHEAL` does nothing), `PERS` persistent damage.
  `SAVERESULT: +1 will, success` turns a success into a critical success. `{HLVL}` is half the level.
- FG can't automate some rules, for example Untrained Improvisation. List those as "by hand", not as errors.
- Before you suggest an effect, check whether the bonus is already in a `misc` field. If so, say to remove it there.

Wrong spell, item and feat automation can be corrected in one go with https://github.com/mbastian71/fg-pf2e-character-fixes.

## 6. The answer

For each character, most important first:

1. **Correct on the sheet:** field, current value, right value, calculation, source.
2. **Not allowed:** which requirement fails, source, and a legal way to fix it.
3. **Missing choices:** which slot at which level.
4. **Outdated entries:** which to replace from the module, and what to enter again afterwards.
5. **Automation:** entry, what is wrong, and the exact text or numbers to enter; "by hand" where FG can't do it. Say if you aren't sure about the syntax.
6. **Questions** for the GM or the player.

Write "certain" only if you recalculated it or read the rule; counted slots are "probable". List what you couldn't check. End with a short to-do
list for the player.
