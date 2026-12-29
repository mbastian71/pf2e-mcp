"""Tests for pf2e-mcp. Offline: Archives of Nethys calls are faked. Tests that need the built index
are skipped when it is missing.

Run: python -m unittest discover -s tests -v
"""
import asyncio
import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

os.environ['PF2E_MCP_UPDATE_CHECK'] = '0'  # no requests from the tests
from pf2e_mcp import aon, build_index, character, details, editions, freshness, mechanics, renames, server  # noqa: E402
from pf2e_mcp.common import DB_PATH, clean_text, fts_terms  # noqa: E402


def _indexed(source):
    if not DB_PATH.exists():
        return False
    db = sqlite3.connect(f'file:{DB_PATH}?mode=ro', uri=True)
    try:
        return db.execute('SELECT 1 FROM records WHERE source = ? LIMIT 1', (source,)).fetchone() is not None
    finally:
        db.close()


HAVE_INDEX = _indexed('foundry')
HAVE_FG = _indexed('fg-orc')


def call(tool, args):
    """Call a server tool in-process; returns (is_error, payload)."""
    from mcp import Client

    async def run():
        async with Client(server.mcp) as c:
            r = await c.call_tool(tool, args)
            if r.is_error:
                return True, r.content[0].text
            body = r.structured_content or json.loads(r.content[0].text)
            return False, body.get('result', body) if isinstance(body, dict) else body
    return asyncio.run(run())


class Mechanics(unittest.TestCase):
    def test_persistent_skipped_and_dicemod_per_entry(self):
        act = {'type': 'damage', 'damagelist': [
            {'dice': '2d6', 'dicestat': 'sl', 'type': 'fire'},
            {'dice': '1d6', 'type': 'fire, persistent'},
            {'dice': '1d8', 'dicemod': '-3', 'type': 'cold'}]}
        dice, flat, _ = mechanics.fg_action_damage(act, 3)
        self.assertEqual(dict(dice), {6: 6, 8: 0})  # the -3 can't eat the d6s of another entry

    def test_heal_has_no_dicemod_and_stat_has_no_floor(self):
        act = {'type': 'heal', 'heallist': [{'dice': 'd8', 'dicemod': '2', 'stat': 'evensl', 'statmult': '8'}]}
        dice, flat, _ = mechanics.fg_action_damage(act, 1, healing=True)
        self.assertEqual((dict(dice), flat), ({8: 1}, 0))  # evensl at rank 1 is 0, not 1

    def test_foundry_damage_and_healing_part_counts_both_ways(self):
        p = {'damage': {'0': {'formula': '1d8', 'kinds': ['damage', 'healing'], 'type': 'vitality'}}}
        self.assertEqual(mechanics.signature(*mechanics.foundry_damage(p, 1, 1)[:2]), '1d8')
        self.assertEqual(mechanics.signature(*mechanics.foundry_damage(p, 1, 1, healing=True)[:2]), '1d8')

    def test_options_not_summed(self):
        acts = [{'type': 'damage', 'resultstate': 'success', 'damagelist': [{'dice': '9d6'}]},
                {'type': 'damage', 'resultstate': 'failure', 'damagelist': [{'bonus': '100'}]}]
        opts = mechanics.fg_damage_options(acts, 9)
        self.assertEqual([o['roll'] for o in opts], ['9d6', '100'])
        self.assertIn('9d6', mechanics.fg_candidates(acts, 9))

    def test_strike_traits_and_label(self):
        rules = [{'key': 'Strike', 'label': 'PF2E.SpecificRule.LionsBite.Label', 'category': 'unarmed',
                  'traits': ['deadly-d8', 'versatile-p', 'thrown-20', 'unarmed'],
                  'damage': {'base': {'dice': 1, 'die': 'd6', 'damageType': 'piercing'}}}]
        out, manual = mechanics.suggest_automation(rules, record_name='Lion Bite')
        self.assertEqual(out, ['[WEAPON add Lions Bite|Unarmed attack|Brawling|1d6|piercing|deadly d8, versatile P, thrown 20 ft., unarmed|1|-]'])

    def test_senses_use_fg_spelling(self):
        out, _ = mechanics.suggest_automation([{'key': 'Sense', 'selector': 'low-light-vision'},
                                               {'key': 'Sense', 'selector': 'scent', 'acuity': 'imprecise', 'range': 30}])
        self.assertEqual(out, ['[SENSES /Low-light Vision/Imprecise scent (30 ft.)]'])

    def test_formula_add_mode_and_choice_are_manual(self):
        out, manual = mechanics.suggest_automation([
            {'key': 'Sense', 'selector': 'scent', 'range': 'ternary(gte(@item.level,3),60,30)'},
            {'key': 'ActiveEffectLike', 'mode': 'add', 'path': 'system.skills.arcana.rank', 'value': 1},
            {'key': 'FlatModifier', 'selector': 'ac', 'value': 1, 'predicate': ['self:condition:prone']}])
        self.assertEqual(out, [])
        self.assertEqual(len(manual), 3)

    def test_nothing_suggested_is_always_explained(self):
        for rules in (None, [], [{'key': 'Note'}]):
            out, manual = mechanics.suggest_automation(rules)
            self.assertEqual((out, len(manual)), ([], 1))
        out, manual = mechanics.suggest_automation([{'key': 'FlatModifier', 'selector': ['ac', 'saving-throw'], 'type': 'item', 'value': 1}], item=True)
        self.assertEqual((out, manual), (['[EFFECT equip AC: +1 item]', '[EFFECT equip SAVE: +1 item]'], []))
        _, manual = mechanics.suggest_automation([{'key': 'Resistance', 'type': 'poison', 'value': 'max(1,floor(@actor.level/2))'}])
        self.assertIn('{HLVL}', manual[0])
        self.assertIn('poison', manual[0])

    def test_heightening_gap(self):
        flat = [{'type': 'damage', 'damagelist': [{'dice': 'd4', 'bonus': '1'}]}]
        scaled = [{'type': 'damage', 'damagelist': [{'dice': 'd4', 'dicestat': 'oddsl', 'stat': 'oddsl'}]}]
        text = '(+2) You fire one additional shard with each action you spend.'
        self.assertTrue(mechanics.heightening_gap(text, flat))
        self.assertFalse(mechanics.heightening_gap(text, scaled))
        self.assertFalse(mechanics.heightening_gap('(+1) The range increases by 30 feet.', flat))

    def test_fts_terms_match_tokenizer(self):
        self.assertEqual(fts_terms("Hunter's Edge"), ['"hunter"', '"s"', '"edge"'])
        self.assertEqual(fts_terms('"; DROP --'), ['"drop"'])
        self.assertEqual(fts_terms("''"), [])


class FakeAon(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._home, self._db, self._post = aon.HOME, aon._db, aon._post
        aon.HOME, aon._db = Path(self.tmp.name), None
        aon.MIN_INTERVAL = 0
        self.calls = []

    def tearDown(self):
        if aon._db is not None:
            aon._db.close()
        aon.HOME, aon._db, aon._post = self._home, self._db, self._post
        aon.MIN_INTERVAL = 1.0
        self.tmp.cleanup()

    def fake(self, docs):
        def post(q):
            self.calls.append(q)
            if 'terms' in q['query']:
                return [d for d in docs if d['id'] in q['query']['terms']['id']]
            return list(docs)
        aon._post = post

    DOCS = [{'id': 'spell-180', 'name': 'Magic Missile', 'category': 'spell', 'remaster_id': ['spell-1536'], 'url': '/Spells.aspx?ID=180'},
            {'id': 'spell-1536', 'name': 'Force Barrage', 'category': 'spell', 'legacy_id': ['spell-180'], 'url': '/Spells.aspx?ID=1536'}]


class AonCache(FakeAon):
    def test_query_cached_regardless_of_case_and_limit(self):
        self.fake(self.DOCS)
        aon.search('Magic Missile', 'spell', 1)
        r = aon.search('  magic   MISSILE ', 'Spell', 5)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(r), 2)

    def test_links_served_from_cache_ids_normalized_and_misses_cached(self):
        self.fake(self.DOCS)
        aon.search('Magic Missile')
        r = aon.by_id([' SPELL-1536 ', 'spell-180'])
        self.assertEqual([x['name'] for x in r], ['Force Barrage', 'Magic Missile'])
        self.assertEqual(len(self.calls), 1)
        r = aon.by_id(['spell-999'])
        r2 = aon.by_id(['spell-999'])
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(r[0]['not_found'] and r2[0]['not_found'])

    def test_stale_on_any_failure_and_partial_offline(self):
        self.fake(self.DOCS)
        aon.search('Magic Missile')
        aon._cache().execute('UPDATE queries SET fetched = 0')

        def broken(q):
            raise aon.AonError('ValueError: bad JSON')
        aon._post = broken
        r = aon.search('Magic Missile')
        self.assertTrue(r[0]['stale'])
        r = aon.by_id(['spell-180', 'spell-777'])
        self.assertEqual(r[0]['name'], 'Magic Missile')
        self.assertTrue(r[1]['unavailable'])

    def test_remaster_first_and_no_repeats(self):
        self.fake([{'id': 'feat-1', 'name': 'X', 'url': '/F?ID=1', 'remaster_id': ['feat-2']},
                   {'id': 'feat-2-9-bonus-1', 'name': 'X', 'url': '/F?ID=2', 'legacy_id': ['feat-1']},
                   {'id': 'feat-2', 'name': 'X', 'url': '/F?ID=2', 'legacy_id': ['feat-1']},
                   {'id': 'feat-3', 'name': 'X (Greater)', 'url': '/F?ID=2'}])
        self.assertEqual([r['aon_id'] for r in aon.search('x')], ['feat-2', 'feat-1', 'feat-3'])

    def test_edition_and_name_of_the_other_version(self):
        self.fake(self.DOCS)
        old, new = aon.search('Magic Missile')
        self.assertEqual((old['edition'], old['other_version_names']), ('legacy', ['Force Barrage']))
        self.assertEqual((new['edition'], new['other_version_names']), ('Remaster', ['Magic Missile']))

    def test_empty_name_rejected(self):
        self.fake(self.DOCS)
        with self.assertRaises(ValueError):
            aon.search("  '' ")
        self.assertEqual(self.calls, [])

    def test_post_wraps_payload_errors(self):
        import urllib.request

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, *a):
                return b'{"oops": 1}'
        orig = urllib.request.urlopen
        urllib.request.urlopen = lambda *a, **k: Resp()
        try:
            with self.assertRaises(aon.AonError):
                self._post({'query': {}})
        finally:
            urllib.request.urlopen = orig


class RulesText(unittest.TestCase):
    def test_foundry_codes(self):
        for code, text in (
                ('in a @Template[type:emanation|distance:10]', 'in a 10-foot emanation'),
                ('a @Template[line|distance:60|width:10]', 'a 60-foot line (10 feet wide)'),
                ('@Template[burst|distance:20]{20-foot burst}', '20-foot burst'),
                ('a @Check[reflex|dc:20|basic] save', 'a DC 20 basic Reflex save'),
                ('@Check[type:fortitude|dc:31|showDC:all] save', 'DC 31 Fortitude save'),
                ('a @Check[will|against:class-spell] save', 'a Will save'),
                ('@Damage[2d6[fire]] damage', '2d6 fire damage'),
                ('@Damage[(1d8+2)[persistent,fire]|options:area-damage]', '1d8+2 persistent fire'),
                ('@Damage[1d6[fire],1d6[cold]]', '1d6 fire and 1d6 cold'),
                ('@Damage[(floor(@actor.level/2))d6[fire]]', '(floor(level/2))d6 fire'),
                ('@Damage[@item.level[bleed]]', 'item level bleed'),
                ('[[/act grapple dc=20]] or [[/r 1d4 #rounds]]{1d4 rounds}', 'Grapple (DC 20) or 1d4 rounds'),
                ('[[/gmr 2d6[fire] #x]]', '2d6 fire'),
                ('a @Check[flat|dc:5]', 'a DC 5 flat check'),
                ('a @Check[flat|dc:5] check', 'a DC 5 flat check'),
                ('[[/act recall-knowledge skill=devil-lore]]', 'Recall Knowledge (Devil Lore)'),
                ('@Damage[(@actor.system.skills.athletics.rank)d8[healing]]', '(athletics rank)d8 healing'),
                ('@UUID[Compendium.pf2e.conditionitems.Item.Prone]', 'Prone')):
            self.assertEqual(clean_text(code), text, code)


class AonNeedsAYes(FakeAon):
    """The website is contacted only with a yes; the cache answers without one."""

    def test_uncached_lookup_asks_first(self):
        self.fake(self.DOCS)
        for tool, args in (('aon', {'name': 'Magic Missile'}), ('aon_record', {'aon_ids': ['spell-180']})):
            err, msg = call(tool, args)
            self.assertTrue(err)
            self.assertIn('Ask the user first', msg)
        self.assertEqual(self.calls, [])

    def test_cached_answers_need_no_yes(self):
        self.fake(self.DOCS)
        self.assertFalse(call('aon', {'name': 'Magic Missile', 'user_agreed': True})[0])
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(call('aon', {'name': 'Magic Missile'})[0])
        self.assertFalse(call('aon_record', {'aon_ids': ['spell-1536']})[0])
        self.assertEqual(len(self.calls), 1)

    def test_refresh_expired_and_partly_cached_ask_first(self):
        self.fake(self.DOCS)
        call('aon', {'name': 'Magic Missile', 'user_agreed': True})
        self.assertTrue(call('aon', {'name': 'Magic Missile', 'refresh': True})[0])
        self.assertTrue(call('aon_record', {'aon_ids': ['spell-180', 'spell-999']})[0])
        aon._cache().execute('UPDATE queries SET fetched = 0')
        self.assertTrue(call('aon', {'name': 'Magic Missile'})[0])
        self.assertEqual(len(self.calls), 1)


@unittest.skipUnless(HAVE_INDEX, 'index not built')
class Server(unittest.TestCase):
    def test_nothing_found_suggests_asking_the_user(self):
        for tool, args in (('search', {'query': 'zzqxnothing'}), ('get', {'name': 'zzqxnothing'}), ('spell_damage', {'name': 'zzqxnothing'})):
            err, msg = call(tool, args)
            self.assertTrue(err, tool)
            self.assertIn('aon tool', msg)

    def test_search_with_apostrophe(self):
        err, hits = call('search', {'query': "hunter's edge", 'limit': 5})
        self.assertFalse(err)
        self.assertIn("Hunter's Edge", [h['name'] for h in hits])

    def test_similar_names_are_only_suggested(self):
        err, msg = call('get', {'name': "share hunter's edge flurry"})
        self.assertTrue(err)
        self.assertIn('Similar names, not necessarily what is meant', msg)
        self.assertIn("Effect: Share Hunter's Edge (Flurry);", msg.replace('(Flurry).', '(Flurry);'))

    def test_old_names_lead_to_the_remaster_record(self):
        for old, new in (('True Strike', 'Sure Strike'), ('magic missile', 'Force Barrage'), ('Weird', 'Phantasmagoria'),
                         ('Flat-Footed', 'Off-Guard'), ('Bag of Holding', 'Spacious Pouch (Type I)')):
            err, body = call('get', {'name': old})
            self.assertFalse(err, body)
            self.assertEqual(body['records'][0]['name'].lower(), new.lower())
            self.assertTrue(body['records'][0]['remaster'])
            self.assertTrue(body['remaster_changes'], old)
            self.assertEqual(call('search', {'query': old})[1][0]['old_name'].lower(), old.lower())

    def test_current_names_are_left_alone(self):
        for name in ('Phantasmagoria', 'Fireball'):
            err, body = call('get', {'name': name})
            self.assertNotIn('remaster_changes', body)
            self.assertNotIn('note', body)

    def test_unlisted_legacy_record_is_flagged(self):
        with server._db() as db:
            name = db.execute("SELECT name FROM records r WHERE source = 'foundry' AND type = 'spell' AND remaster = 0 AND NOT EXISTS "
                              '(SELECT 1 FROM records x WHERE x.nname = r.nname AND x.remaster = 1) AND NOT EXISTS '
                              '(SELECT 1 FROM renames n WHERE n.nold = r.nname) ORDER BY name LIMIT 1').fetchone()[0]
        self.assertIn('Pre-Remaster record', call('get', {'name': name})[1]['note'])

    def test_spell_damage_says_what_it_cannot_compare(self):
        self.assertTrue(any('Nothing to compare' in w for w in call('spell_damage', {'name': 'Blazing Dive'})[1]['warnings']))
        self.assertTrue(any('Trust the text' in w for w in call('spell_damage', {'name': 'Breath of Life'})[1]['warnings']))

    def test_get_many(self):
        err, body = call('get_many', {'names': ['Fireball', 'True Strike', 'zzqxnothing'], 'text_limit': 300})
        self.assertFalse(err, body)
        self.assertEqual(body['Fireball']['records'][0]['name'], 'Fireball')
        self.assertEqual(body['True Strike']['records'][0]['name'], 'Sure Strike')
        self.assertIn('error', body['zzqxnothing'])
        self.assertTrue(all(len(r['text']) <= 301 for r in body['Fireball']['records']))

    def test_search_falls_back_to_some_words(self):
        err, hits = call('search', {'query': 'fireball zzqxnothing'})
        self.assertFalse(err, hits)
        self.assertTrue(all(h['partial_match'] for h in hits))
        self.assertNotIn('partial_match', call('search', {'query': 'fireball burst'})[1][0])

    def test_no_foundry_codes_left(self):
        with server._db() as db:
            left = db.execute("SELECT name FROM records WHERE source = 'foundry' AND (text LIKE '%@item%' OR text LIKE '%@actor%' "
                              "OR text LIKE '%[[/%' OR text LIKE '%in a emanation%')").fetchall()
        self.assertLess(len(left), 10, [r[0] for r in left[:10]])

    def test_spell_damage_with_an_old_name(self):
        err, body = call('spell_damage', {'name': 'Weird'})
        self.assertEqual((body['spell'], body['remaster_changes'][0]['old_name']), ('Phantasmagoria', 'Weird'))

    def test_no_creature_stubs(self):
        for t in ('npc', 'hazard'):
            err, msg = call('search', {'query': 'dragon', 'type': t})
            self.assertTrue(err)
            self.assertIn('aon tool', msg)

    def test_spell_damage_alternatives_not_flagged(self):
        for spell in ('Heal', 'Fireball'):
            err, body = call('spell_damage', {'name': spell, 'max_rank': 5})
            self.assertFalse(err, body)
            self.assertEqual(body['ranks_that_differ'], [], spell)

    @unittest.skipUnless(HAVE_FG, 'free FG modules not indexed')
    def test_spell_damage_flags_real_bug(self):
        err, body = call('spell_damage', {'name': 'Daze', 'max_rank': 5})
        self.assertEqual(body['ranks_that_differ'], [3, 4, 5])

    @unittest.skipUnless(HAVE_FG, 'free FG modules not indexed')
    def test_heightening_gap_warning(self):
        # Foundry doesn't model Force Barrage's heightening, so only FG's own text reveals that it never scales
        err, body = call('spell_damage', {'name': 'Force Barrage', 'max_rank': 5})
        self.assertFalse(err, body)
        self.assertTrue(any('none of its FG' in w for w in body['warnings']), body)
        err, body = call('spell_damage', {'name': 'Fireball', 'max_rank': 5})
        self.assertNotIn('warnings', body)

    def test_effect_records_get_no_automation(self):
        err, body = call('suggest_fg_automation', {'name': 'Effect: Rage', 'type': 'effect'})
        if not err:
            self.assertEqual(body['suggested_fg_automation'], '')


class Renames(unittest.TestCase):
    def test_parse(self):
        def page(name, body):
            return {'name': name, 'text': {'content': body}}

        def link(item, label=''):
            return f'@UUID[Compendium.pf2e.x.Item.{item}]' + (f'{{{label}}}' if label else '')
        got = renames.parse({'pages': [
            page('Spells', '<tr><th>Spell Name</th><th>Status</th><th>New Name</th></tr>'
                           f'<tr><td>Old</td><td>Renamed</td><td>{link("New")}</td></tr><tr><td>Gone</td><td>Removed</td><td>—</td></tr><tr></tr>'),
            page('Equipment', f'<tr><td><p>A, A (Greater)</p></td><td>{link("B")}, {link("B (Greater)")}</td></tr>'
                              f'<tr><td>Grit</td><td>{link("Wrong Serum", "Right Tincture")}</td></tr><li><p>Darkwood is now duskwood.</p></li>'),
            page('Rules and Languages', '<h3>Languages</h3><li>Abyssal is now Chthonian.</li>')]})
        self.assertEqual(got, [
            ('spell', 'Old', 'renamed', 'New', ['New']), ('spell', 'Gone', 'removed', '', []),
            ('equipment', 'A', 'renamed', 'B', ['B']), ('equipment', 'A (Greater)', 'renamed', 'B (Greater)', ['B (Greater)']),
            ('equipment', 'Grit', 'renamed', 'Right Tincture', ['Right Tincture']),
            ('material', 'Darkwood', 'renamed', 'Duskwood', ['Duskwood']), ('language', 'Abyssal', 'renamed', 'Chthonian', ['Chthonian'])])


class Guides(unittest.TestCase):
    def test_every_topic_is_installed(self):
        for topic in ('advice', 'audit', 'pathbuilder', 'foundry', 'fantasy-grounds'):
            err, text = call('guide', {'topic': topic})
            self.assertFalse(err, topic)
            self.assertIn('# Template', str(text))
        self.assertTrue(call('guide', {'topic': '../server'})[0])

    def test_errata_link(self):
        self.assertIn(server.ERRATA_URL, server.mcp.instructions)
        self.assertIn(server.ERRATA_URL, server.guide('advice'))

    def test_tactics_without_a_character(self):
        self.assertIn('No character given', server.tactics('a troll at level 5'))
        self.assertIn('Testa', server.tactics('a troll', 'Testa'))

    def test_audit_prompt(self):
        self.assertIn('ask as the guide says', server.audit('Testa'))
        self.assertIn('free archetype', server.audit('Testa', 'free archetype'))


# An invented character in the shape of a Fantasy Grounds export.
SHEET = """<root><character>
<name>Testa</name><level>5</level><race>Elf</race>
<classes><id-00001><name>Bard</name><level>5</level></id-00001></classes>
<abilities><dexterity><bonus>3</bonus></dexterity><charisma><bonus>4</bonus></charisma></abilities>
<sp><total>2</total></sp><keyability>charisma</keyability>
<chargentracker><ancestry_flaw>constitution</ancestry_flaw><class_keyability>charisma</class_keyability><free_boost_1>0</free_boost_1></chargentracker>
<coins><id-00001><name>GP</name><amount>2500</amount></id-00001></coins>
<skilllist>
<id-00001><label>Stealth</label><proflevel>expert</proflevel><prof>9</prof><misc>1</misc></id-00001>
<id-00002><label>Arcana</label><proflevel>untrained</proflevel></id-00002>
</skilllist>
<inventorylist>
<id-00001><name>Lute</name><carried>2</carried><count>1</count></id-00001>
<id-00002><name>Minor Healing Potion</name><type>Potion</type><carried>1</carried><count>3</count></id-00002>
<id-00003><name>Anvil</name><carried>1</carried><count>2</count><bulk>3</bulk></id-00003>
<id-00004><name>Torch</name><carried>1</carried><count>12</count><bulk>L</bulk></id-00004>
</inventorylist>
<spellset><id-00001><label>Bard</label><availablelevel1>3</availablelevel1><availablelevel2>1</availablelevel2><dc><total>21</total></dc><levels><level1><level>1</level><spells>
<id-00001><name>Test Bolt</name><level>1</level><actions><id-00001><type>damage</type><damagelist><id-00001><dice>2d6</dice><dicestat>sl</dicestat>
<dicemod>-1</dicemod><type>fire</type></id-00001></damagelist></id-00001></actions></id-00001>
</spells></level1><level2><level>2</level></level2></levels></id-00001></spellset>
<notes>Hello</notes>
</character></root>"""


class Characters(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._exports = server.EXPORTS
        server.EXPORTS = Path(self.tmp.name) / 'exports'
        server.EXPORTS.mkdir()
        (server.EXPORTS / 'Testa.xml').write_text(SHEET, encoding='utf-8')
        (Path(self.tmp.name) / 'Outside.xml').write_text(SHEET, encoding='utf-8')

    def tearDown(self):
        server.EXPORTS = self._exports
        self.tmp.cleanup()

    def test_summary(self):
        self.assertEqual(call('list_characters', {}), (False, ['Testa']))
        err, s = call('character', {'name': 'Testa'})
        self.assertFalse(err, s)
        self.assertEqual(s['focus_points'], 2)
        self.assertEqual(s['skills'], {'Stealth': {'rank': 'expert', 'total': 13}})
        self.assertEqual(s['equipped_or_invested'], ['Lute'])
        self.assertEqual(s['consumables'], ['Minor Healing Potion x3'])

    def test_details(self):
        want = {'build': 'Stealth | rank expert | prof 9', 'gear': 'bulk field: 7 | coins: 2500 = 2 Bulk (1 per 1,000) | together: 9 | carried without a bulk value: Lute, Minor Healing Potion',
                'spells': 'level1 | slots 3 | Test Bolt', 'automation': 'Lute | - | -', 'spell_actions': 'damage {2d6 x sl -1 dice fire}', 'notes': 'Hello'}
        self.assertEqual(tuple(want), details.PARTS)
        for part, text in want.items():
            err, got = call('character_details', {'name': 'Testa', 'part': part})
            self.assertFalse(err, got)
            self.assertIn(text, got)
        self.assertTrue(call('character_details', {'name': '../Outside.xml', 'part': 'notes'})[0])

    def test_details_values_that_are_easy_to_miss(self):
        self.assertIn('ancestry_flaw=constitution, class_keyability=charisma', call('character_details', {'name': 'Testa', 'part': 'build'})[1])
        self.assertIn('level2 | slots 1 | NO SPELLS LISTED', call('character_details', {'name': 'Testa', 'part': 'spells'})[1])

    def test_unclear_names_are_not_guessed(self):
        folder = server.EXPORTS
        for stem, who in (('Alice', 'Alice'), ('Alice_old', 'Alice the Elder'), ('Ольга', 'Ольга'), ('export7', 'Zoë')):
            (folder / f'{stem}.xml').write_text(SHEET.replace('Testa', who), encoding='utf-8')
        for want, name in (('Alice.xml', 'alice'), ('Alice.xml', 'Alice.xml'), ('Alice_old.xml', 'alice old'), ('Ольга.xml', 'ольга'), ('export7.xml', 'Zoe'), ('Alice_old.xml', '_old')):
            self.assertEqual(character.find(folder, name.removesuffix('.xml'))[0].name, want, name)
        for name in ('', '???', 'Иван', 'al', 'nobody'):
            with self.assertRaises(LookupError, msg=name):
                character.find(folder, name)

    def test_export_of_the_whole_party(self):
        one = SHEET[len('<root>'):-len('</root>')]
        (server.EXPORTS / 'party.xml').write_text('<root>' + one.replace('Testa', 'Anna') + one.replace('Testa', 'Ben') + '</root>', encoding='utf-8')
        self.assertEqual(call('character', {'name': 'Ben'})[1]['name'], 'Ben')
        self.assertIn('Anna, Ben', call('character', {'name': 'party'})[1])

    def test_details_without_the_server(self):
        p = subprocess.run([sys.executable, '-I', details.__file__, str(server.EXPORTS / 'Testa.xml')], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('NOTES\nHello', p.stdout)

    def test_broken_export_is_explained(self):
        (server.EXPORTS / 'Broken.xml').write_text('<root><character>', encoding='utf-8')
        for tool, args in (('character', {}), ('character_details', {'part': 'build'})):
            err, msg = call(tool, {'name': 'Broken', **args})
            self.assertTrue(err)
            self.assertIn('Could not read Broken.xml', msg)

    def test_only_files_in_the_export_folder(self):
        for name in ('../Outside.xml', str(Path(self.tmp.name) / 'Outside.xml'), '/etc/hostname.xml'):
            self.assertTrue(call('character', {'name': name})[0], name)

    def test_unset_folder_is_explained(self):
        server.EXPORTS = None
        err, msg = call('list_characters', {})
        self.assertTrue(err)
        self.assertIn('PF2E_MCP_EXPORTS', msg)


def outdated_index():
    db = sqlite3.connect(':memory:')
    build_index.schema(db)
    db.execute('CREATE TABLE renames (kind, old, nold, status, new, targets)')
    acts = [{'type': 'damage', 'damagelist': [{'dice': '2d6', 'dicestat': 'sl', 'type': 'fire'}]}]
    for src, book, typ, name, new, data in (
            ('fg-orc', 'Player Core', 'feat', 'Tough', 1, {'automation': '[EFFECT char SAVE: 1]'}), ('foundry', 'Pathfinder Player Core', 'feat', 'Tough', 1, {}),
            ('fg-orc', 'Player Core', 'spell', 'Bolt', 1, {'actions': acts}), ('foundry', 'Pathfinder Player Core', 'spell', 'Bolt', 1, {}),
            ('foundry', 'Pathfinder Player Core', 'spell', 'New Ray', 1, {}), ('foundry', 'Pathfinder Core Rulebook', 'spell', 'Lost Ray', 0, {}),
            ('foundry', 'Pathfinder GM Core', 'equipment', 'Lamp', 1, {})):
        db.execute('INSERT INTO records (source, book, type, name, nname, remaster, payload, text) VALUES (?,?,?,?,?,?,?,?)',
                   (src, book, typ, name, name.lower(), new, json.dumps(data), ''))
    db.execute("INSERT INTO renames VALUES ('spell', 'Old Ray', 'old ray', 'renamed', 'New Ray', '[\"New Ray\"]')")
    return db


class ModulesAreAReserve(unittest.TestCase):
    """Foundry answers; the FG modules only fill gaps or answer when asked for."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = Path(self.tmp.name) / 'i.sqlite'
        db = outdated_index()
        for src, name, new in (('fg-orc', 'Only Module', 1), ('fg-orc', 'Lost Ray', 1)):
            db.execute("INSERT INTO records (source, book, type, name, nname, remaster, payload, text) VALUES (?, 'x', 'spell', ?, ?, ?, '{}', 'glow')", (src, name, name.lower(), new))
        db.execute("INSERT INTO records_fts(records_fts) VALUES('rebuild')")
        db.commit()
        with contextlib.closing(sqlite3.connect(path)) as out:
            db.backup(out)
        db.close()
        self.addCleanup(self.tmp.cleanup)
        for module in (server, freshness):
            patch = mock.patch.object(module, 'DB_PATH', path)
            patch.start()
            self.addCleanup(patch.stop)

    def sources(self, tool, **args):
        err, got = call(tool, args)
        self.assertFalse(err, got)
        return sorted({r['source'] for r in (got['records'] if tool == 'get' else got) if 'source' in r})

    def test_get(self):
        self.assertEqual(self.sources('get', name='Bolt'), ['foundry'])
        self.assertTrue(call('get', {'name': 'Bolt'})[1]['also_in_fg_orc'])
        self.assertEqual(self.sources('get', name='Bolt', source='fg-orc'), ['fg-orc'])
        self.assertEqual(self.sources('get', name='Only Module'), ['fg-orc'])
        self.assertIn('fg-orc', self.sources('get', name='Lost Ray'))  # Foundry only has the old version

    def test_third_source_is_in_the_instructions(self):
        self.assertIn('disagrees with Archives of Nethys, also read the module', server.mcp.instructions)

    def test_search(self):
        self.assertEqual(self.sources('search', query='bolt'), ['foundry'])
        self.assertEqual(self.sources('search', query='bolt', source='fg-orc'), ['fg-orc'])
        self.assertEqual(self.sources('search', query='only module'), ['fg-orc'])


class Outdated(unittest.TestCase):
    def report(self, feats='', items='', spells=''):
        xml = (f'<character><name>T</name><featlist>{feats}</featlist><inventorylist>{items}</inventorylist><spellset><a><label>Bard</label><levels><level1><spells>'
               f'{spells}</spells></level1></levels></a></spellset></character>')
        text = editions.report(ET.fromstring(xml), outdated_index())
        self.text = text
        return {b.split(':')[0].split('?')[0]: b for b in text.split('\n\n')}

    def test_module_update_added_automation(self):
        old, new = '<a><name>[X] Tough (note)</name><source>Player Core</source></a>', '<b><name>Tough</name><automation>[EFFECT  char SAVE: 1]</automation></b>'
        self.report(feats=old)
        self.assertIn('feat | Tough | sheet: none | module: [EFFECT char SAVE: 1]', self.text)
        self.report(feats=new)
        self.assertNotIn('sheet: none', self.text)

    def test_spell_actions(self):
        def bolt(dice, more=''):
            return (f'<a><name>Bolt Grad 3 (S2)</name><source>Player Core</source><actions><b><order>4</order><type>damage</type>{more}<damagelist><c><dice>{dice}</dice>'
                    '<dicestat>sl</dicestat><bonus>0</bonus><type>fire</type></c></damagelist></b></actions></a>')
        self.assertIn('Bolt | casts, rolls or effects differ', str(self.report(spells=bolt('3d6'))))
        self.assertNotIn('differ |', str(self.report(spells=bolt('d6,d6', '<durmult>1</durmult>'))))
        self.assertIn('Bolt | the sheet has none', str(self.report(spells='<a><name>Bolt</name></a>')))

    def test_editions(self):
        spells = ''.join(f'<x{i}><name>{n}</name><source>{s}</source></x{i}>' for i, (n, s) in enumerate(
            [('Old Ray', 'Core Rulebook'), ('New Ray', 'Player Core'), ('Lost Ray', 'Core Rulebook'), ('Bolt', 'Pathfinder Second Edition Core Rules')]))
        r = self.report(spells=spells, items='<a><name>Lamp</name><source>GM Core - Pathfinder 2 ORC</source></a>')
        old = r['PRE-REMASTER COPY']
        self.assertIn('Old Ray | the Remaster has New Ray (renamed)', old)
        self.assertIn('Bolt | copy from Pathfinder Second Edition Core Rules; now in Pathfinder Player Core', old)
        self.assertNotIn('Lost Ray', old)
        self.assertIn('Lost Ray', r['PRE-REMASTER, NOTHING NEWER KNOWN'])
        self.assertIn('Old Ray and New Ray', r['OLD AND NEW VERSION BOTH ON THE SHEET'])
        self.assertNotIn('Lamp |', str(r))


class Freshness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.mod = self.dir / 'PF2-ORC-Player Core.mod'
        self.mod.write_text('one')
        self.local = ('aaa', '2026-11-16T16:35:24-05:00')
        self.answer = [{'sha': 'bbb', 'commit': {'committer': {'date': '2026-12-28T10:00:00Z'}}}]
        self.requests = 0

        def urlopen(req, timeout):
            self.requests += 1
            if self.answer is None:
                raise OSError('offline')
            return io.BytesIO(json.dumps(self.answer).encode())
        for p in (mock.patch.multiple(freshness, DB_PATH=self.dir / 'i.sqlite', CACHE=self.dir / 'c.json', FG_MODULES=self.dir, _told=False, _failed_at=None,
                                      foundry_version=lambda folder: self.local),
                  mock.patch.object(freshness.urllib.request, 'urlopen', urlopen), mock.patch.dict(os.environ, {'PF2E_MCP_UPDATE_CHECK': '1'})):
            p.start()
            self.addCleanup(p.stop)
        self.build()

    def build(self):
        with contextlib.closing(sqlite3.connect(self.dir / 'i.sqlite')) as db:
            freshness.store(db, self.dir, sorted(self.dir.glob('*.mod')))
            db.commit()

    def test_old_foundry_data(self):
        s = freshness.status()['foundry']
        self.assertEqual((s['status'], s['local'], s['newest'], s['behind_days']), ('outdated', '2026-11-16', '2026-12-28', 41))
        self.assertIn('--update', freshness.reminder())
        self.assertIsNone(freshness.reminder())  # once is enough
        self.assertEqual(self.requests, 1)  # the answer is kept for a day

    def test_current_foundry_data(self):
        self.local = ('ccc', '2026-12-29T00:00:00+01:00')  # a later commit that didn't touch the rules
        self.build()
        self.assertEqual(freshness.status()['foundry']['status'], 'current')
        self.assertIsNone(freshness.reminder())

    def test_a_few_days_are_no_reason_to_nag(self):
        self.local = ('ccc', '2026-12-20T00:00:00Z')
        self.build()
        self.assertEqual(freshness.status()['foundry']['status'], 'outdated')
        self.assertIsNone(freshness.reminder())

    def test_no_connection_is_not_current(self):
        for answer in (None, {'message': 'rate limit'}, []):
            self.answer, freshness._failed_at = answer, None
            s = freshness.status()['foundry']
            self.assertEqual(s['status'], 'unknown')
        n = self.requests
        freshness.status()
        self.assertEqual(self.requests, n)  # not again at once
        os.environ['PF2E_MCP_UPDATE_CHECK'] = '0'
        freshness._failed_at = None
        self.assertIn('turned off', freshness.status()['foundry']['detail'])
        self.assertEqual(self.requests, n)

    def test_downloaded_but_not_indexed(self):
        self.local = ('ddd', '2026-12-29T00:00:00Z')
        self.assertIn('not rebuilt', freshness.status()['foundry']['detail'])

    def test_modules(self):
        for name in ('Player Core 2', 'Monster Core', 'GM Core'):
            (self.dir / f'PF2-ORC-{name}.mod').write_text('x')
        self.build()
        self.assertEqual(freshness.status()['fg_orc']['status'], 'current')
        os.utime(self.mod, (1000, 1000))  # another date, same content
        self.assertEqual(freshness.orc_note(), '')
        self.mod.write_text('two')
        self.assertIn('changed since the index was built: Player Core.', freshness.orc_note())
        self.build()
        self.assertEqual(freshness.orc_note(), '')

    def test_missing_modules_are_called_out(self):
        for name in ('Player Core 2', 'GM Core', 'Monster Core'):
            (self.dir / f'PF2-ORC-{name}.mod').write_text('x')
        self.assertIn('Player Core 2, GM Core, Monster Core are not in the index, although they are installed', freshness.orc_missing())
        self.build()
        self.assertEqual(freshness.orc_missing(), '')
        for m in self.dir.glob('*.mod'):
            m.unlink()
        self.assertEqual(freshness.status()['fg_orc']['status'], 'unknown')  # still in the index
        self.build()
        self.assertEqual(freshness.status()['fg_orc']['status'], 'missing')
        self.assertIn('modules are missing', freshness.orc_note())
        with contextlib.closing(sqlite3.connect(self.dir / 'i.sqlite')) as db, contextlib.closing(outdated_index()) as full:
            sources = db.execute('SELECT * FROM sources').fetchall()
            full.execute("DELETE FROM records WHERE source = 'fg-orc'")
            full.execute("INSERT INTO records_fts(records_fts) VALUES('rebuild')")
            full.execute('CREATE TABLE sources (source, name, version, date, size, mtime)')
            full.executemany('INSERT INTO sources VALUES (?,?,?,?,?,?)', sources)
            full.commit()
            full.backup(db)
        with mock.patch.object(server, 'DB_PATH', self.dir / 'i.sqlite'):
            for tool, args in (('get', {'name': 'Bolt', 'source': 'fg-orc'}), ('search', {'query': 'bolt', 'source': 'fg-orc'})):
                err, text = call(tool, args)
                self.assertTrue(err)
                self.assertIn('modules are missing', text)
            self.assertIn('modules are missing', str(call('spell_damage', {'name': 'Bolt'})[1]['warnings']))
            self.assertIn('modules are missing', call('suggest_fg_automation', {'name': 'Tough'})[1]['warning'])
            self.assertNotIn('modules', str(call('get', {'name': 'Nothing at all'})[1]))  # a rules question: no nagging

    def test_a_broken_check_stops_nothing(self):
        (self.dir / 'i.sqlite').unlink()
        self.assertIsNone(freshness.reminder())

    def test_index_of_an_older_version(self):
        (self.dir / 'i.sqlite').unlink()
        sqlite3.connect(self.dir / 'i.sqlite').close()
        self.assertEqual({s['status'] for s in freshness.status().values()}, {'outdated'})
        self.assertIn('older version', freshness.reminder())


class Download(unittest.TestCase):
    def test_update_follows_a_new_main_branch(self):
        with tempfile.TemporaryDirectory() as d:
            origin, home = Path(d) / 'origin', Path(d) / 'home'

            def git(*args):
                subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false', *args], check=True, capture_output=True)
            git('init', '-q', '-b', 'v1', str(origin))
            (origin / 'a').write_text('1')
            git('-C', str(origin), 'add', '.')
            git('-C', str(origin), 'commit', '-qm', '1')
            git('clone', '-q', '--depth', '1', origin.as_uri(), str(home / 'foundry'))
            git('-C', str(origin), 'checkout', '-q', '-b', 'v2')
            (origin / 'a').write_text('2')
            git('-C', str(origin), 'commit', '-qam', '2')
            with mock.patch.multiple(build_index, HOME=home, FOUNDRY_DIR=home / 'foundry', git=git):
                build_index.update()
                build_index.update()
            self.assertEqual((home / 'foundry' / 'a').read_text(), '2')

    def test_interrupted_download_starts_again(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / 'foundry' / '.git').mkdir(parents=True)
            (home / 'foundry.part').mkdir()

            def git(*args):
                if args[0] == 'clone':
                    self.assertFalse(Path(args[-1]).exists())
                    p = Path(args[-1]) / 'packs' / 'pf2e' / 'spells'
                    p.mkdir(parents=True)
                    (p / 'x.json').write_text('{"name": "X", "type": "spell", "system": {}}')
            db = sqlite3.connect(':memory:')
            build_index.schema(db)
            with mock.patch.multiple(build_index, HOME=home, FOUNDRY_DIR=home / 'foundry', git=git):
                self.assertEqual(build_index.foundry(db), 1)
            self.assertFalse((home / 'foundry.part').exists())

    def test_an_empty_result_keeps_the_old_index(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / 'foundry' / 'packs').mkdir(parents=True)
            (home / 'i.sqlite').write_text('old')
            with mock.patch.multiple(build_index, HOME=home, FOUNDRY_DIR=home / 'foundry', DB_PATH=home / 'i.sqlite'), mock.patch.object(sys, 'argv', ['x']):
                with self.assertRaises(SystemExit):
                    build_index.main()
            self.assertEqual((home / 'i.sqlite').read_text(), 'old')


class ModuleGlob(unittest.TestCase):
    def test_only_free_orc_modules_are_indexed(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ('PF2-ORC-Free.mod', 'Purchased Book.mod'):
                with zipfile.ZipFile(Path(d) / name, 'w') as z:
                    z.writestr('db.xml', f'<root><spells><id-1><name>From {name}</name><level>1</level></id-1></spells></root>')
            orig, build_index.FG_MODULES = build_index.FG_MODULES, Path(d)
            db = sqlite3.connect(':memory:')
            try:
                build_index.schema(db)
                build_index.fg_orc(db)
                self.assertEqual(db.execute('SELECT name FROM records').fetchall(), [('From PF2-ORC-Free.mod',)])
            finally:
                build_index.FG_MODULES = orig
                db.close()


if __name__ == '__main__':
    unittest.main()
