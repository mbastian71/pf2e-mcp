# Template: strategy and advice

Works with or without a character. The local data supplies the rules; the judgement is yours.

1. **Settle the frame.** Party level and size, what they face, what has happened so far. Ask only for what changes the
   answer; otherwise state your assumption and go on. No character given: advise for the level and class or role named.
2. **Read the character, if there is one.** Guides: `pathbuilder`, `foundry`, `fantasy-grounds`. Suggest only what the
   character has. A spell on the list still needs a slot of its rank, a prepared caster needs it prepared, and a feat's
   requirements must be met.
3. **Look up every rule you rely on** with `get` (`get_many` for several at once), or find it
   with `search`. Remaster first. Check action cost, range,
   traits, save, duration, frequency, and what each degree of success does. Memory mixes up editions.
   If the user uses an old name (`remaster_changes`), name both. A legacy rule is only an option if the table allows it.
4. **Nothing found locally?** Try `aon`: cached answers come at once, otherwise it tells you to ask the user before
   it contacts the website. Creatures are never in the local index, so look there before relying on a creature's AC, saves, immunities or weaknesses. Never fill a gap with a guess
   that looks like a fact.
5. **Sources disagree, or a rule looks wrong?** Say so. The server doesn't check errata, so give the user the link to
   Paizo's FAQ and errata: https://paizo.com/pathfinder/faq. The page blocks automated access; don't fetch it.
6. **Do the numbers.** Use the character's own modifiers. `spell_damage` gives damage by rank. Bonuses of the same type
   (circumstance, item, status) don't stack: only the highest counts, and likewise the worst penalty of a type.
   Untyped ones add up.

## Shape of the answer

- The best option first, with action cost and the reason in one line.
- Two or three alternatives, and when each is better.
- What could go wrong: immunities, attacks of opportunity (Reactive Strike), concentration, friends in the area.
- For a fight, a short plan by round; for a social or exploration scene, by step with the skill and its modifier.
- Which facts came from the rules data, which from the user, and which are assumptions.
