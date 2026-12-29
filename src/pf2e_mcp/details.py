"""The values of a Fantasy Grounds PF2e character export (XML) that an audit needs, as compact text in parts.

Standard library only, so the file also works on its own, without the server: python3 details.py Name.xml > Name.txt
"""
import re
import sys
import xml.etree.ElementTree as ET

PARTS = ('build', 'gear', 'spells', 'automation', 'spell_actions', 'notes')


def _t(e, path):
    return (e.findtext(path) or '').strip()


def _kids(e, path):
    x = e.find(path)
    return list(x) if x is not None else []


def _num(v):
    try:
        return float(v)
    except ValueError:
        return 0.0


def _short(s, n=200):
    return s if len(s) <= n else s[:n] + '… (cut)'


SKIP = ('shortcut', 'order', 'text', 'description')


def _leaves(e, skip=SKIP):
    """The simple fields of an entry as 'field=value, field=value'."""
    return ', '.join(f'{x.tag}={_short((x.text or "").strip())}' for x in (e if e is not None else [])
                     if len(x) == 0 and (x.text or '').strip() and x.tag not in skip)


def _actions(e):
    out = []
    for a in _kids(e, 'actions'):
        f = {x.tag: (x.text or '').strip() for x in a if len(x) == 0}
        s = f.get('type', '?')
        for k in ('atktype', 'savetype', 'onmissdamage', 'savedcmod', 'savedctype', 'skilltype', 'skilldcmod', 'skilldctype', 'healtype',
                  'label', 'durmod', 'durunit', 'resultstate', 'targeting', 'apply'):
            if f.get(k) not in (None, '', '0'):
                s += f' {k}={f[k]}'
        for lst in ('damagelist', 'heallist'):
            for d in _kids(a, lst):
                n = {x.tag: (x.text or '').strip() for x in d}
                parts = [n.get('dice', '')]
                if n.get('dicestat'):
                    parts.append('x ' + n['dicestat'])
                for k, word in (('dicemod', 'dice'), ('bonus', 'flat')):
                    if _num(n.get(k, '')):
                        parts.append(f'{_num(n[k]):+g} {word}')
                if _num(n.get('dicestatmax', '')):
                    parts.append(f"(max dice factor {n['dicestatmax']})")
                if n.get('stat'):
                    parts.append(f"+ {n['stat']} x {n.get('statmult') or '1'}")
                    if _num(n.get('statmax', '')):
                        parts.append(f"(max {n['statmax']})")
                s += ' {' + ' '.join(p for p in parts + [n.get('type', '')] if p) + '}'
        out.append(s)
    return ' ## '.join(out) or '-'


def _build(c):
    out = [f"NAME {_t(c, 'name')} | LEVEL {_t(c, 'level')} | ANCESTRY {_t(c, 'race')} | BACKGROUND {_t(c, 'background')}",
           'CLASSES ' + ', '.join(f"{_t(x, 'name')} {_t(x, 'level')}" for x in _kids(c, 'classes')),
           'ATTRIBUTES (modifier) ' + ', '.join(f"{a.tag} {_t(a, 'bonus')}" for a in _kids(c, 'abilities'))]
    gen = c.find('chargentracker')
    out.append(f"KEY ATTRIBUTE {_t(c, 'keyability')} | SIZE {_t(c, 'size')}")
    out.append('BOOSTS AND FLAWS ' + ', '.join(f'{x.tag}={x.text.strip()}' for x in (gen.iter() if gen is not None else [])
                                               if len(x) == 0 and re.search('boost|flaw|keyability|partial', x.tag) and 'choice' not in x.tag
                                               and (x.text or '').strip() not in ('', '0')))
    for path, label in (('hp', 'HP'), ('ac/sources', 'AC SOURCES'), ('ac/totals', 'AC TOTALS'), ('saves/fortitude', 'FORTITUDE'), ('saves/reflex', 'REFLEX'),
                        ('saves/will', 'WILL'), ('speed', 'SPEED'), ('sp', 'FOCUS POINTS'), ('initiative', 'INITIATIVE')):
        out.append(f'{label} {_leaves(c.find(path))}')
    senses = c.find('senses')
    out.append('SENSES ' + (_leaves(senses) or (senses.text or '').strip() if senses is not None else ''))
    out.append('LANGUAGES ' + ', '.join(_t(x, 'name') for x in _kids(c, 'languagelist')))
    out.append('\nPROFICIENCIES')
    for g in _kids(c, 'proficiencies'):
        out.append(f'  {g.tag} {_leaves(g)}'.rstrip())
        out += [f'    {_leaves(x)}' for x in g if len(x)]
    out.append('\nSKILLS')
    for x in _kids(c, 'skilllist'):
        name = ' '.join(filter(None, (_t(x, 'label'), _t(x, 'sublabel'))))
        out.append(f"  {name} | rank {_t(x, 'proflevel') or 'untrained'} | prof {_t(x, 'prof')} | attribute {_t(x, 'stat')} | misc {_t(x, 'misc')} | total {_t(x, 'total')}")
    out.append('\nFEATS (the number is the feat\'s own level; "taken" is the level it was entered at, a hint for the slot)')
    for x in sorted(_kids(c, 'featlist'), key=lambda f: (_num(_t(f, 'level')), _t(f, 'name'))):
        out.append(f"  {_t(x, 'level')} {_t(x, 'name')} | taken {_t(x, 'level_applied')} | {_t(x, 'traits')}")
    out.append('\nFEATURES ' + ', '.join(_t(x, 'name') for x in _kids(c, 'specialabilitylist')))
    out.append('TRAITS ' + ', '.join(_t(x, 'name') for x in _kids(c, 'traitlist')))
    return out


def _gear(c):
    items = _kids(c, 'inventorylist')
    carried = [x for x in items if _t(x, 'carried') not in ('', '0')]
    light = sum(_num(_t(x, 'count')) for x in carried if _t(x, 'bulk') == 'L')
    bulk = sum(_num(_t(x, 'bulk')) * _num(_t(x, 'count')) for x in carried) + light // 10
    coins = sum(_num(_t(x, 'amount')) for x in _kids(c, 'coins'))
    out = [f"ENCUMBRANCE in FG {_leaves(c.find('encumbrance'))}",
           f'BULK of the carried items, from their bulk field: {bulk:g} | coins: {coins:g} = {coins // 1000:g} Bulk (1 per 1,000) | together: {bulk + coins // 1000:g} | carried without a bulk value: '
           + (', '.join(_t(x, 'name') for x in carried if not _t(x, 'bulk')) or 'none'),
           'COINS ' + ', '.join(f"{_t(x, 'amount')} {_t(x, 'name')}" for x in _kids(c, 'coins')),
           '\nITEMS (carried: 0 not carried, 1 carried, 2 worn or held)']
    for x in items:
        fields = (('count', 'count'), ('carried', 'carried'), ('level', 'level'), ('bulk', 'bulk'), ('usage', 'methodofuse'), ('in', 'location'),
                  ('speed penalty', 'speedpenalty'), ('AC', 'ac'), ('potency', 'bonus'), ('runes', 'properties'), ('dex cap', 'maxstatbonus'), ('strength', 'armorstrength'),
                  ('check penalty', 'checkpenalty'), ('hardness', 'hardness'), ('HP', 'itemhp'), ('broken at', 'itembt'), ('traits', 'traits'))
        out.append(f"  {_t(x, 'name')} | " + ' | '.join(f'{label} {_t(x, tag)}' for label, tag in fields if _t(x, tag)))
    out.append('\nATTACKS')
    for x in _kids(c, 'weaponlist'):
        dmg = '; '.join(' '.join(filter(None, (_t(d, 'dice'), f"{_num(_t(d, 'bonus')):+g}", f"+ {_t(d, 'stat')} x {_t(d, 'statmult') or '1'}" if _t(d, 'stat') else '',
                                               _t(d, 'type')))) for d in _kids(x, 'damagelist'))
        more = ''.join(f' | {label} {_t(x, tag)}' for label, tag in (('attribute', 'attackstat'), ('modifier', 'attack1modifier'), ('group', 'group'),
                                                                     ('range', 'rangeincrement'), ('runes', 'properties')) if _t(x, tag) not in ('', '0'))
        out.append(f"  {_t(x, 'name')} | to hit {_t(x, 'attack1')}{more} | rank {_t(x, 'proflevel')} | item bonus {_t(x, 'bonus')} | damage {dmg} | {_t(x, 'traits')}")
    return out


def _spells(c):
    out = []
    for s in _kids(c, 'spellset'):
        out += [f"SPELL ENTRY {_t(s, 'label')} | {_leaves(s, skip=(*SKIP, 'label', *(f'availablelevel{n}' for n in range(11))))}", f"  DC {_leaves(s.find('dc'))}"]
        for lv in _kids(s, 'levels'):
            spells = _kids(lv, 'spells')
            if spells or _num(_t(s, 'available' + lv.tag)):
                out.append(f"  {lv.tag} | slots {_t(s, 'available' + lv.tag) or '0'} | " + '; '.join(
                    _t(x, 'name') + (f" (prepared {_t(x, 'prepared')})" if _t(x, 'prepared') not in ('', '0') else '') for x in spells) + ('' if spells else 'NO SPELLS LISTED'))
    return out


def _automation(c):
    out = ['EFFECTS']
    out += [f'  {_leaves(x)}' for x in _kids(c, 'effects')]
    out.append('\nAUTOMATION: name | automation text | actions ("-" = none)')
    for path in ('featlist', 'specialabilitylist', 'traitlist', 'inventorylist'):
        out.append(f' {path}')
        out += [f"  {_t(x, 'name')} | {_t(x, 'automation') or '-'} | {_actions(x)}" for x in _kids(c, path)]
    out.append('\nACTIVITIES')
    root = c.find('activityset')
    out += [f"  {_t(x, 'name')} | {_actions(x)}" for x in (root.iter() if root is not None else []) if x.find('actions') is not None]
    return out


def _spell_actions(c):
    out = ['SPELL ACTIONS: entry, listed at | spell | own rank | type | actions']
    for s in _kids(c, 'spellset'):
        for lv in _kids(s, 'levels'):
            out += [f"  {_t(s, 'label')} {lv.tag} | {_t(x, 'name')} | {_t(x, 'level')} | {_t(x, 'spelltype')} | {_actions(x)}" for x in _kids(lv, 'spells')]
    return out


def _notes(c):
    n = c.find('notes')
    return ['NOTES', ''.join(n.itertext()).replace('\\n', '\n').strip() if n is not None else '']


def characters(path):
    """The characters of an export; an export of the whole party has several."""
    found = ET.parse(path).getroot().findall('character')
    if not found:
        raise ValueError('not a Fantasy Grounds character export')
    return found


def details(c, part):
    """c: the <character> element."""
    return '\n'.join(globals()['_' + part](c))


def main():
    if len(sys.argv) != 2:
        sys.exit('Usage: details.py Name.xml')
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        print('\n\n\n'.join('\n\n'.join(details(c, p) for p in PARTS) for c in characters(sys.argv[1])))
    except (OSError, ET.ParseError, ValueError) as e:
        sys.exit(f'{sys.argv[1]}: {e}')


if __name__ == '__main__':
    main()
