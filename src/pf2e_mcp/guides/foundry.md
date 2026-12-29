# Template: reading a Foundry VTT character export

JSON from "Export Data" on the actor, usually 200 KB or more, mostly item descriptions. Don't load it whole: shrink it
first.

**Tell the user this format is little tested:** the template was only checked against the sample characters of the pf2e system
(November 2026), never with a player's export. Have them compare your numbers with their sheet.

```python
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
drop = {"description", "publication", "_migration", "_stats", "img", "effects", "ownership", "folder", "sort"}
def slim(o):
    if isinstance(o, dict):
        return {k: slim(v) for k, v in o.items() if k not in drop and v not in (None, "", [], {})}
    return [slim(v) for v in o] if isinstance(o, list) else o
for i in d["items"]:
    if i["type"] == "spell":  # rules details come from the get tool
        i["system"] = {k: i["system"].get(k) for k in ("level", "location", "traits")}
    elif i["type"] == "class":
        i["system"].pop("items", None)
    for r in i["system"].get("rules") or []:
        r.pop("choices", None)
d.pop("prototypeToken", None)
print(json.dumps(slim(d), ensure_ascii=False, separators=(",", ":")))
```

**Foundry calculates most totals while it runs and does not save them.** AC, saves, spell DCs, skill totals and maximum HP are
missing. If the user can read them off the sheet, those numbers win. Otherwise calculate, and label the result as calculated.

**In the file**
- Level `system.details.level.value`; current HP `system.attributes.hp.value`; focus points left `system.resources.focus.value`.
- Everything else is in `items[]`, by `type`: ancestry, heritage, background, class, feat, lore, spellcastingEntry, spell,
  weapon, armor, shield, equipment, consumable, backpack.
- `feat` includes class features (`system.category` is "classfeature"). `system.level.value` is the feat's level,
  `system.level.taken` (not always there) when it was taken; a `system.location` such as "class-2" is the slot.
- Gear: `system.quantity`; `system.equipped.carryType` is worn, held, stowed or dropped; `system.equipped.invested`; `system.containerId`.
- Runes: `system.runes` with `potency`, `striking` or `resilient`, `property`.

**Attribute modifiers.** Add 1 per boost and subtract 1 per flaw, up to the character's level:
- Ancestry: `system.alternateAncestryBoosts` if set (then no flaws), else `system.boosts` and `system.flaws`. In each entry
  take `selected`, or `value` if it has exactly one.
- Background `system.boosts`, read the same way; the class attribute `system.details.keyability.value`.
- `system.build.attributes.boosts` of the character, by level.
- From +4 on, each further +1 takes two boosts. An apex item is extra.
- If `system.abilities` isn't null, attributes were typed in by hand: use its `mod` values.

**Ranks** (0 untrained to 4 legendary). `system.skills.<skill>.rank` can be too low, because grants are applied live. Take the
highest of: that value; class `trainedSkills`, `savingThrows`, `perception`, `attacks`, `defenses`; background `trainedSkills`;
`system.subfeatures.proficiencies` of the feats and class features; their `rules` with key ActiveEffectLike and a path ending in `.rank`.

**Totals:** bonus = 0 if untrained, else 2 x rank + level.
- Skill, save, Perception: attribute + bonus + item bonus (a FlatModifier rule on a worn item, the resilient rune).
- AC: 10 + Dexterity (at most the armor's `dexCap`) + bonus for the armor's category + `acBonus` + potency rune.
- Max HP: ancestry `hp` + level x (class `hp` + Constitution), plus extras such as Toughness (+level). In the samples this was
  right for 9 out of 10 characters; the rest had other bonuses.

**Spells.** A `spell` belongs to the `spellcastingEntry` whose `_id` is in its `system.location.value`.
- Entry: `system.tradition.value`, `system.ability.value`, `system.prepared.value` (prepared, spontaneous, innate, focus).
  `system.proficiency.value` is often only 1: the real rank comes from the class features.
- Slots: `system.slots.slot1.max` and so on (`slot0` is cantrips). Prepared spells are listed there by `id`, matching the
  spell's `_id`.
- Rank of a spell: `system.location.heightenedLevel` if set, else `system.level.value`. `signature` marks signature spells.
- The focus pool holds at most 3 points and normally one per focus spell known (cantrips don't count).

Rules with a `predicate`, and choices (`ChoiceSet`), only apply under conditions: read them, don't just add them.
