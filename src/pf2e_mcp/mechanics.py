"""Game mechanics helpers: spell damage by rank for FG and Foundry data, and Foundry rule elements -> FG automation.

FG damage follows the PFRPG2 ruleset (SpellManager.getActionMod/getActionDamage/getActionHeal): per damage entry,
dice x multiplier (sl = rank, oddsl = ceil(rank/2), evensl = floor(rank/2), cl-variants from character level;
minimum 1) + dicemod extra first dice (damage only) + bonus + stat x statmult (stat not floored at 1). Persistent
damage is left out on both sides (FG folds it into the main roll, Foundry keeps it apart).

FG spells often store alternatives as separate actions (1-action vs 2-action Heal, one action per damage type to
choose from, one per save outcome), so FG damage is reported per action, never summed blindly.
"""
import collections
import json
import math
import re

RANK_WORD = {1: 'trained', 2: 'expert', 3: 'master', 4: 'legendary'}
SKILLS = ('acrobatics arcana athletics crafting deception diplomacy intimidation medicine nature occultism performance '
          'religion society stealth survival thievery').split()
SENSE_NAMES = {'low-light-vision': 'Low-light Vision', 'darkvision': 'Darkvision', 'greater-darkvision': 'Greater Darkvision',
               'see-invisibility': 'See Invisibility', 'truesight': 'Truesight', 'echolocation': 'Echolocation',
               'tremorsense': 'Tremorsense', 'scent': 'scent', 'lifesense': 'Lifesense', 'motion-sense': 'Motion Sense',
               'thoughtsense': 'Thoughtsense', 'wavesense': 'Wavesense', 'magicsense': 'Magicsense', 'spiritsense': 'Spiritsense'}


def _parse_formula(formula):
    if formula is None or '@' in str(formula) or '{' in str(formula):
        return None
    f = re.sub(r'\[[^\]]*\]', '', str(formula).replace(' ', '').replace('(', '').replace(')', ''))
    dice, flat = collections.Counter(), 0
    for sign, term in re.findall(r'([+-]?)([^+-]+)', f):
        m = re.fullmatch(r'(\d*)d(\d+)', term)
        k = -1 if sign == '-' else 1
        if m:
            dice[int(m.group(2))] += int(m.group(1) or 1) * k
        elif term.isdigit():
            flat += int(term) * k
        else:
            return None
    return dice, flat


def signature(dice, flat):
    s = ' + '.join(f'{n}d{d}' for d, n in sorted(dice.items()) if n)
    return (s + (f' + {flat}' if flat and s else (str(flat) if flat else ''))) or '0'


def foundry_damage(payload, base, rank, healing=False):
    """Total non-persistent damage (or healing) of a Foundry spell cast at `rank`, or None if a formula can't be
    evaluated. A part whose kinds include both damage and healing (Heal, Harm) counts on both sides."""
    parts = {k: dict(v) for k, v in (payload.get('damage') or {}).items()}
    h = payload.get('heightening') or {}
    if h.get('type') == 'fixed':
        best = max((int(lv) for lv in (h.get('levels') or {}) if int(lv) <= rank), default=None)
        if best is not None:
            for k, v in ((h['levels'][str(best)] or {}).get('damage') or {}).items():
                parts[k] = dict(parts.get(k, {}), **v)
    tot, flat, types = collections.Counter(), 0, set()
    for k, p in parts.items():
        kinds = p.get('kinds') or ['damage']
        if ('healing' if healing else 'damage') not in kinds or p.get('category') in ('persistent', 'splash'):
            continue
        x = _parse_formula(p.get('formula'))
        if x is None:
            return None
        tot.update(x[0])
        flat += x[1]
        types.add(p.get('type'))
        if h.get('type') == 'interval' and k in (h.get('damage') or {}):
            steps = (rank - base) // (h.get('interval') or 1)
            y = _parse_formula(h['damage'][k])
            if y is None:
                return None
            for d, n in y[0].items():
                tot[d] += n * steps
            flat += y[1] * steps
    return tot, flat, types


def _level_stat(stat, rank, cap):
    """getActionMod for rank/level stats; None for attribute stats (needs a character)."""
    lvl = 2 * rank - 1  # lowest character level that casts this rank
    v = {'': 0, 'sl': rank, 'evensl': math.floor((rank + 0.5) / 2), 'oddsl': math.floor((rank + 1.5) / 2),
         'cl': lvl, 'halfcl': math.floor((lvl + 0.5) / 2), 'oddcl': math.floor((lvl + 1.5) / 2)}.get(stat)
    if v is not None and cap and v > 0:
        v = max(min(v, cap), 0)
    return v


def fg_action_damage(action, rank, healing=False):
    """(dice Counter, flat, types) of one FG damage/heal action at `rank`; None if it needs an attribute modifier."""
    tot, flat, types = collections.Counter(), 0, set()
    for e in action.get('heallist' if healing else 'damagelist', []):
        if 'persistent' in (e.get('type') or '').lower():
            continue
        dice = [(int(n or 1), int(d)) for n, d in re.findall(r'(\d*)d(\d+)', e.get('dice', ''))]
        if dice:
            m = _level_stat(e.get('dicestat', ''), rank, int(float(e.get('dicestatmax') or 0)))
            if m is None:
                return None
            m = max(m, 1)
            entry = collections.Counter()
            for n, d in dice:
                entry[d] += n * m
            dm = 0 if healing else int(float(e.get('dicemod') or 0))  # getActionHeal has no dicemod
            if dm:
                entry[dice[0][1]] = max(0, entry[dice[0][1]] + dm)
            tot.update(entry)
        flat += int(float(e.get('bonus') or 0))
        if e.get('stat'):
            v = _level_stat(e['stat'], rank, int(float(e.get('statmax') or 0)))
            if v is None:
                return None
            flat += int(v * max(float(e.get('statmult') or 1), 0.5))
        if e.get('type'):
            types.add(e['type'])
    return tot, flat, types


def fg_damage_options(actions, rank, healing=False):
    """Every FG damage (or heal) action at `rank` as a separate option: [{'option', 'when', 'roll'}]."""
    out = []
    kind = 'heal' if healing else 'damage'
    for i, a in enumerate(a for a in (actions or []) if a.get('type') == kind):
        r = fg_action_damage(a, rank, healing)
        out.append({'option': i + 1, 'when': a.get('resultstate') or 'all',
                    'roll': signature(r[0], r[1]) if r else 'depends on an attribute'})
    return out


def fg_candidates(actions, rank, healing=False):
    """Signatures FG could roll: each action alone, plus all actions together (FG sometimes splits one roll into
    one action per damage type)."""
    kind = 'heal' if healing else 'damage'
    acts = [a for a in (actions or []) if a.get('type') == kind]
    sigs = set()
    for a in acts:
        r = fg_action_damage(a, rank, healing)
        if r:
            sigs.add(signature(r[0], r[1]))
    if len(acts) > 1:
        r = fg_action_damage({('heallist' if healing else 'damagelist'): [e for a in acts for e in a.get('heallist' if healing else 'damagelist', [])]}, rank, healing)
        if r:
            sigs.add(signature(r[0], r[1]))
    return sigs


SCALING_STATS = {'sl', 'oddsl', 'evensl', 'cl', 'halfcl', 'oddcl'}
_GROWS = re.compile(r'(damage|healing|hit points restored)[^.;]*increase|increase[^.;]*(damage|healing)|additional (missile|shard|ray|bolt)', re.I)


def heightening_gap(heightened_text, actions):
    """True when FG's own Heightened text says damage or healing grows, but none of the FG damage/heal entries
    scales with rank (no sl/oddsl/... multiplier). Catches spells Foundry can't be compared on, e.g. Force Barrage."""
    if not re.search(r'\(\+\d\)', heightened_text or '') or not _GROWS.search(heightened_text):
        return False
    entries = [e for a in (actions or []) if a.get('type') in ('damage', 'heal') for e in a.get('damagelist', []) + a.get('heallist', [])]
    return bool(entries) and not any(e.get('dicestat') in SCALING_STATS or e.get('stat') in SCALING_STATS for e in entries)


def _details(r):
    """What a person needs to enter a rule by hand: ' (selector: ac; value: 2; type: item; when: [...])'."""
    bits = [f'{k}: {", ".join(map(str, r[k])) if isinstance(r[k], list) else r[k]}' for k in ('selector', 'path', 'type', 'value') if r.get(k) not in (None, '', [], {})]
    if r.get('predicate'):
        bits.append('when: ' + json.dumps(r['predicate'], ensure_ascii=False)[:200])
    return f' ({"; ".join(bits)})' if bits else ''


def _title(s):
    return ' '.join(w.capitalize() for w in s.replace('-', ' ').split())


def _fg_trait(slug):
    """Foundry trait slug -> FG module spelling: deadly-d8 -> deadly d8, versatile-p -> versatile P, thrown-20 -> thrown 20 ft."""
    if m := re.fullmatch(r'versatile-([bps])', slug):
        return f'versatile {m.group(1).upper()}'
    if m := re.fullmatch(r'(thrown|range-increment|reach|volley)-(\d+)', slug):
        return f'{m.group(1).replace("-", " ")} {m.group(2)} ft.'
    if m := re.fullmatch(r'(.+)-(d\d+)', slug):
        return f'{m.group(1).replace("-", " ")} {m.group(2)}'
    return slug.replace('-', ' ')


def _strike_name(r, record_name):
    label = str(r.get('label') or '')
    if label.startswith('PF2E.'):
        parts = label.split('.')
        label = parts[-2] if parts[-1].lower() == 'label' and len(parts) > 2 else parts[-1]
        label = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', label)
    if not label or label.lower() in ('strike', 'attack', 'label'):
        label = (r.get('slug') or '').replace('-', ' ') or record_name
    return _title(label)


def suggest_automation(rules, item=False, record_name=''):
    """Translate Foundry rule elements into FG automation strings.

    Returns (suggestions, manual): suggestions are FG strings for unconditional rules with a direct FG equivalent;
    manual lists rules that need a person (predicates, player choices, formulas, Foundry-only mechanics).
    Keyword formats follow those used in the FG Remaster modules and the PFRPG2 automation handlers.
    """
    scope = 'equip' if item else 'char'
    out, manual, senses = [], [], []
    for r in rules or []:
        key = r.get('key')
        if key in ('Note', 'RollOption', 'ItemAlteration', 'TokenEffectIcon'):
            continue
        blob = json.dumps({k: v for k, v in r.items() if k != 'key'})
        if r.get('predicate') or key == 'ChoiceSet' or re.search(r'\{(item|actor)\|', blob):
            manual.append(f'{key}: conditional or depends on a choice{_details(r)}')
            continue
        if '@' in blob or 'ternary(' in blob:
            half = re.fullmatch(r'(?:max\(\s*1\s*,\s*)?floor\(@actor\.level\s*/\s*2\)\)?|(?:max\(\s*1\s*,\s*)?@actor\.level\s*/\s*2\)?', str(r.get('value', '')))
            hint = '. In FG, {HLVL} is half the level' if half else ''
            manual.append(f'{key}: value is a formula{_details(r)}{hint}')
            continue
        val = r.get('value')
        path = r.get('path', '')
        sel = r.get('selector')
        sel = ','.join(sel) if isinstance(sel, list) else (sel or '')
        s = None
        if key == 'ActiveEffectLike' and r.get('mode') in ('upgrade', 'override') and isinstance(val, int) and val in RANK_WORD:
            rank = RANK_WORD[val]
            if (m := re.fullmatch(r'system\.skills\.([\w-]+)\.rank', path)) and m.group(1) in SKILLS:
                s = f'[SKILL {_title(m.group(1))} {rank}]'
            elif path == 'system.perception.rank':
                s = f'[SKILL perception {rank}]'
            elif re.fullmatch(r'system\.saves\.(fortitude|reflex|will)\.rank', path):
                s = f'[{path.split(".")[2]} {rank}]'
            elif m := re.fullmatch(r'system\.proficiencies\.defenses\.(unarmored|light|medium|heavy)\.rank', path):
                s = f'[DEFENSE {m.group(1)}{"" if m.group(1) == "unarmored" else " armor"} {rank}]'
            elif m := re.fullmatch(r'system\.proficiencies\.attacks\.(simple|martial|advanced|unarmed)\.rank', path):
                s = f'[ATTACK category|{m.group(1)} {"attacks" if m.group(1) == "unarmed" else "weapons"}|{rank}]'
        elif key == 'Sense' and r.get('selector'):
            name = SENSE_NAMES.get(r['selector'], _title(r['selector']))
            acuity = r.get('acuity')
            rng = f' ({r["range"]} ft.)' if isinstance(r.get('range'), int) else ''
            senses.append(f'{acuity.capitalize()} {name}{rng}' if acuity in ('imprecise', 'vague') else f'{name}{rng}')
            continue
        elif key == 'BaseSpeed' and isinstance(val, int) and sel in ('climb', 'swim', 'fly', 'burrow'):
            s = f'[MOVEMENT {sel.capitalize()} {val} feet]'
        elif key == 'FlatModifier' and isinstance(val, int) and isinstance(r.get('selector'), list) and len(r['selector']) > 1:
            for one in r['selector']:
                more, left = suggest_automation([{**r, 'selector': one}], item, record_name)
                out += more
                manual += left
            continue
        elif key == 'FlatModifier' and isinstance(val, int):
            typ = r.get('type', 'untyped')
            bonus = f'{val:+d}' + ('' if typ == 'untyped' else f' {typ}')
            if sel == 'land-speed' and typ == 'untyped' and not item:
                s = f'[SPEED {val:+d}]'
            elif sel == 'land-speed':
                s = f'[EFFECT {scope} SPEED: {bonus}]'
            elif sel in SKILLS:
                s = f'[EFFECT {scope} SKILL: {bonus}, {sel}]'
            elif sel == 'perception':
                s = f'[EFFECT {scope} PERC: {bonus}]'
            elif sel == 'ac':
                s = f'[EFFECT {scope} AC: {bonus}]'
            elif sel == 'saving-throw':
                s = f'[EFFECT {scope} SAVE: {bonus}]'
            elif sel in ('fortitude', 'reflex', 'will'):
                s = f'[EFFECT {scope} SAVE: {bonus}, {sel}]'
            elif sel == 'initiative':
                s = f'[EFFECT {scope} INIT: {bonus}]'
        elif key == 'Resistance' and isinstance(val, int):
            types = r.get('type')
            for t in (types if isinstance(types, list) else [types]):
                out.append(f'[EFFECT {scope} RESIST: {val} {t}]')
            continue
        elif key == 'AdjustDegreeOfSuccess' and sel in ('fortitude', 'reflex', 'will', 'saving-throw'):
            save = '' if sel == 'saving-throw' else f' {sel}'
            for degree, change in (r.get('adjustment') or {}).items():
                step = {'one-degree-better': '+1', 'to-critical-success': '+1', 'one-degree-worse': '-1', 'to-critical-failure': '-1'}.get(change)
                if step:
                    deg = {'criticalFailure': 'critical-failure', 'criticalSuccess': 'critical-success'}.get(degree, degree)
                    out.append(f'[EFFECT {scope} SAVERESULT: {step}{save}, {deg}]')
            continue
        elif key == 'Strike':
            dmg = r.get('damage', {}).get('base', {}) if isinstance(r.get('damage'), dict) else {}
            if dmg.get('die'):
                traits = ', '.join(_fg_trait(t) for t in (r.get('traits') or []))
                s = (f'[WEAPON add {_strike_name(r, record_name)}|Unarmed attack|Brawling|{dmg.get("dice", 1)}{dmg["die"]}|'
                     f'{dmg.get("damageType", "")}|{traits}|1|-]')
        elif key == 'GrantItem' and 'feats-srd.Item.' in r.get('uuid', ''):
            s = f'[FEAT add {r["uuid"].split("feats-srd.Item.")[-1]}]'
        elif key == 'CreatureSize' and isinstance(val, str):
            s = f'[SIZE {val.capitalize()}]'
        if s:
            out.append(s)
        else:
            detail = f' ({path or sel})' if (path or sel) else ''
            manual.append(f'{key}: no direct FG equivalent{detail}' + (f', mode {r["mode"]}' if key == 'ActiveEffectLike' else ''))
    if not rules:
        manual.append('Foundry has no rule elements for this record. That does not mean there is nothing to do: read the text (get tool)')
    elif not out and not manual and not senses:
        manual.append('Foundry only has notes or roll options for this record: read the text (get tool)')
    if senses:
        out.insert(0, f'[SENSES {senses[0]}]' if len(senses) == 1 else '[SENSES /' + '/'.join(senses) + ']')
    return out, manual
