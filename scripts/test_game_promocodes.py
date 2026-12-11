import unittest
from unittest.mock import patch
from update_game_promocodes import parse_dexerto, parse_gameguide, reconcile, collect_sources, reconcile_available, parse_silver, SILVER_CODE, SILVER_START, SILVER_END

DEX = '''<h2>Active codes in Reverse 1999</h2><table><tr><th>Code</th><th>Rewards</th></tr><tr><td>NewCode</td><td>30 Clear Drops<br>10 Dust</td></tr><tr><td>OLD123</td><td>Coins</td></tr></table><h2>How to redeem codes</h2><table><tr><td>IGNOREME</td></tr></table><h2>Expired codes list</h2><table><tr><td>DEAD123</td></tr></table><h2>Other codes</h2><table><tr><td>IGNORE2</td></tr></table>'''
GUIDE = '''<h2>Active Codes <span>2</span></h2><ul><li><button>NewCode</button><p>30 Clear Drops<span>Added Dec 4, 2026</span></p><button>Copy</button></li><li><button>OtherCode</button><p>10 Coins</p></li></ul><h2>How to Redeem</h2><h2>Expired Codes</h2><ul><li><strong>OLD123</strong> Coins</li><li><strong>DEAD123</strong></li></ul><h2>Related</h2><li>IGNORE3</li>'''

class Tests(unittest.TestCase):
    def test_dexerto(self):
        a, e = parse_dexerto(DEX)
        self.assertEqual(set(a), {'NEWCODE', 'OLD123'})
        self.assertEqual(e, {'DEAD123'})
        self.assertEqual(a['NEWCODE'][0], 'NewCode')
    def test_guide(self):
        a, e = parse_gameguide(GUIDE)
        self.assertEqual(set(a), {'NEWCODE', 'OTHERCODE'})
        self.assertEqual(e, {'OLD123', 'DEAD123'})
    def test_reconcile(self):
        old = {'codes': [{'code':'OLD123'}, {'code':'NewCode','rewards':'Русский текст'}, {'code':'UNKNOWN'}]}
        result = reconcile(parse_dexerto(DEX),parse_gameguide(GUIDE),old)
        self.assertEqual([x['code'] for x in result], ['NewCode','OtherCode'])
        self.assertEqual(result[0]['rewards'], 'Русский текст')
    def test_missing_sections(self):
        for parser in (parse_dexerto, parse_gameguide):
            with self.assertRaises(ValueError): parser('<h1>Access denied</h1>')
    def test_broken_active_table(self):
        with self.assertRaises(ValueError): parse_dexerto(DEX.replace('<td>','<th>').replace('</td>','</th>'))
    def test_confirmed_empty(self):
        one = parse_dexerto('<h2>Active Duet Night Abyss codes</h2><p>No active codes</p><h2>Are there any expired codes?</h2><p>No expired codes</p>')
        two = parse_gameguide('<h2>Active Codes</h2><p>No active codes</p><h2>Expired Codes</h2><p>No expired codes</p>')
        self.assertEqual(reconcile(one,two,{'codes':[{'code':'OLD123'}]}), [])
    def test_all_conflicts(self):
        with self.assertRaises(ValueError): reconcile(({'OLD123':('OLD123','')},set()), ({}, {'OLD123'}), {'codes':[]})
    def test_known_expiration(self):
        a = {'NEWCODE':('NewCode',''), 'OTHER':('Other','')}
        old = {'codes':[{'code':'NewCode','expiresAt':'2000-01-01'}]}
        self.assertEqual(reconcile((a,set()),(a,set()),old),[{'code':'Other','rewards':'Награда по данным открытых источников'}])

    def test_role_table(self):
        html = DEX.replace('<tr>', '<div role="row">').replace('</tr>', '</div>').replace('<td>', '<div role="cell">').replace('</td>', '</div>').replace('<table>', '<div role="table">').replace('</table>', '</div>')
        self.assertEqual(set(parse_dexerto(html)[0]), {'NEWCODE', 'OLD123'})
    def test_dexerto_failure_uses_guide(self):
        with patch('update_game_promocodes.fetch', side_effect=['<h1>Blocked</h1>', GUIDE]):
            result = collect_sources('dex', 'guide')
        old = {'codes': [{'code':'OLD123'}, {'code':'UNKNOWN'}, {'code':'NewCode','rewards':'Russian'}, {'code':'PAST123','expiresAt':'2000-01-01'}]}
        self.assertEqual([x['code'] for x in reconcile_available(result, old)], ['NewCode','OtherCode'])
    def test_guide_failure_uses_dexerto(self):
        with patch('update_game_promocodes.fetch', side_effect=[DEX, OSError('timeout')]):
            result = collect_sources('dex', 'guide')
        self.assertEqual(len(result), 1)
        self.assertEqual(set(result[0][0]), {'NEWCODE','OLD123'})
    def test_both_fail(self):
        with patch('update_game_promocodes.fetch', side_effect=[OSError('timeout'), '<h1>Blocked</h1>']):
            with self.assertRaises(ValueError): collect_sources('dex','guide')
    def test_single_source_expired_only(self):
        self.assertEqual(reconcile_available([({}, {'OLD123'})], {'codes':[{'code':'OLD123'}]}), [])
    def test_single_source_known_deadline_only(self):
        self.assertEqual(reconcile_available([({}, set())], {'codes':[{'code':'OLD123','expiresAt':'2000-01-01'}]}), [])
    def test_single_source_empty_drops_unknown(self):
        self.assertEqual(reconcile_available([({}, set())], {'codes':[{'code':'OLD123'}]}), [])

    def test_strict_conflicts_empty(self):
        self.assertEqual(reconcile_available([({'OLD123':('OLD123','')},set()), ({}, {'OLD123'})], {'codes':[]}), [])
    def test_wuwa_guide_only(self):
        with patch('update_game_promocodes.fetch', return_value=GUIDE) as fetch:
            out = collect_sources(None, 'guide')
            fetch.assert_called_once_with('guide')
        self.assertEqual(len(reconcile_available(out, {'codes':[{'code':'OLD123'}]})), 2)
    def test_silver_window(self):
        from datetime import timedelta
        html = '<h2>Active Silver Palace Codes</h2><p>No active codes.</p><h2>Silver Palace Launch Livestream Code</h2><p>Redeem starting December 14.</p><h3>SILVERPALACE1214</h3><div>Expires 21 Dec 2026, 23:59 UTC+8</div><button>Copy code</button><h2>How to Redeem Silver Palace Codes</h2><h2>Expired Silver Palace Codes</h2><p>No expired codes.</p>'
        self.assertEqual(parse_silver(html, SILVER_START-timedelta(seconds=1))[0][0], {})
        self.assertIn(SILVER_CODE, parse_silver(html, SILVER_START)[0][0])
        self.assertEqual(parse_silver(html, SILVER_END+timedelta(seconds=1))[0][0], {})
    def test_silver_future_active(self):
        html = '<h2>Active Silver Palace Codes</h2><h3>NEWCODE99</h3><div>Rewards</div><button>Copy code</button><h2>Expired Silver Palace Codes</h2><p>No expired codes.</p>'
        self.assertIn('NEWCODE99', parse_silver(html, SILVER_START)[0][0])
    def test_silver_broken(self):
        with self.assertRaises(ValueError): parse_silver('<h1>Access denied</h1>', SILVER_START)

if __name__ == '__main__': unittest.main()
