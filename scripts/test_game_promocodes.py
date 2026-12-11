import unittest
from update_game_promocodes import parse_dexerto, parse_gameguide, reconcile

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

if __name__ == '__main__': unittest.main()
