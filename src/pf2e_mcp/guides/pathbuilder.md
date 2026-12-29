# Template: reading a Pathbuilder 2e export

JSON from Pathbuilder's "Export to JSON", about 15 KB: `{"success": true, "build": {...}}`. Read it directly. Everything
below is under `build`. Checked against exports of one unarmored spellcaster (2026), so take care with armor, runes and martial characters.
The format is undocumented and may change.

**Attribute modifier** = (`abilities.<str|dex|con|int|wis|cha>` - 10) / 2, rounded down. `abilities` holds scores; an odd
score such as 21 is a half-finished boost and still counts as +5.

**Proficiency**: `proficiencies.<name>` is 0, 2, 4, 6 or 8 (untrained to legendary), *without* the level. The bonus is
0 if untrained, else that number + `level`.

| Value | How |
|---|---|
| Skill, save, Perception | attribute modifier + proficiency bonus + item bonus |
| Item bonus | `mods.<Name>["Item Bonus"]`, if present. Saves also get the resilient rune in `armor[].res`: resilient 1, greater 2, major 3. Same type, so take the higher one, never both |
| Lore | `lores` is a list of `[name, 0/2/4/6/8]`; Intelligence |
| AC | `acTotal.acTotal`, already final (without a raised shield) |
| Max HP | `attributes`: ancestryhp + (classhp + Con modifier + bonushpPerLevel) x level + bonushp |
| Speed | `attributes.speed` + `attributes.speedBonus` |
| Class DC | 10 + key attribute (`keyability`) + proficiency bonus of `classDC` |
| Weapons | `weapons[].attack` and `damageBonus` are final. `die` is the die size; `str` is probably the striking rune (seen only empty = one die) |

**Spellcasting**, one entry in `spellCasters` per source:
- Spell DC = 10 + `level` + `proficiency` + modifier of `ability`; the spell attack is the same without the 10. If
  `proficiency` is 0, don't add the level.
- `perDay` is slots by rank: index 0 is cantrips, index 1 is rank 1, up to index 10.
- `spells` is the repertoire, or the *whole spellbook* of a prepared caster. What a prepared caster has ready is in
  `prepared`. An empty `prepared` means it wasn't filled in: ask.
- Focus spells are in `focus.<tradition>.<attribute>`, the size of the pool in `focusPoints`.

**Feats**: `[name, chosen option, kind, level taken, ...]`. Class features and choices such as a bloodline: `specials`.
**Gear**: `equipment` is `[name, quantity, ...]`; an extra ID is the container (`equipmentContainers`). The word
"Invested" is on ordinary items too, so it proves nothing.

**Not in the file:** current HP, used slots, conditions, notes, and most situational bonuses. It is a build, not the state
of play. Ask if it matters.
