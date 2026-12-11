"""Update the two non-WuWa feeds using two independently parsed public lists."""
import argparse
import json
import re
import urllib.request
from datetime import date
from pathlib import Path
from bs4 import BeautifulSoup, Tag

ROOT = Path(__file__).resolve().parents[1]
GAMES = {
    'reverse1999': ('reverse1999.json', 'https://www.dexerto.com/codes/reverse-1999-codes-3301019/', 'https://www.game.guide/reverse-1999-codes'),
    'dna': ('dna.json', 'https://www.dexerto.com/gaming/duet-night-abyss-codes-2371341/', 'https://www.game.guide/duet-night-abyss-codes'),
}
CODE = re.compile(r'[A-Za-z0-9]{4,48}\Z')
BLOCKED = {'CODE', 'CODES', 'REWARDS', 'COPY', 'FILTER', 'EXPIRED', 'ACTIVE', 'NONE', 'LOAD', 'MORE', 'BUTTON', 'NOREWARDS', 'REDEEM', 'WORKING'}
NO_ACTIVE = re.compile(r'\b(?:no (?:currently )?(?:active|working)(?: [\w:]+){0,5} codes|(?:there are|there is) (?:currently )?no (?:active|working) codes|0 active codes)\b', re.I)
NO_EXPIRED = re.compile(r'\b(?:no (?:known )?expired codes|0 expired codes)\b', re.I)


def clean_code(value):
    value = value.strip()
    return value if CODE.fullmatch(value) and value.upper() not in BLOCKED else None


def heading_section(soup, pattern):
    for heading in soup.find_all(['h2', 'h3', 'h4']):
        if not re.fullmatch(pattern, ' '.join(heading.stripped_strings), re.I):
            continue
        level = int(heading.name[1])
        tags = []
        for node in heading.next_elements:
            if not isinstance(node, Tag) or heading in node.parents:
                continue
            if node.name in ('h1', 'h2', 'h3', 'h4') and int(node.name[1]) <= level:
                break
            tags.append(node)
        return tags
    raise ValueError(f'Heading not found: {pattern}')


def section_text(tags):
    return ' '.join(t.get_text(' ', strip=True) for t in tags if t.name in ('p', 'div', 'span') and not t.find(['h2','h3','h4']))


def parse_dexerto(html):
    soup = BeautifulSoup(html, 'html.parser')
    active = heading_section(soup, r'Active (?:codes in Reverse\s*:?\s*1999|Duet Night Abyss codes)')
    expired = heading_section(soup, r'(?:Expired codes(?: list)?|Are there any expired codes\?)')
    def rows(tags):
        result = {}
        for row in (t for t in tags if t.name == 'tr' or t.get('role') == 'row'):
            cells = row.find_all(lambda x: x.name == 'td' or x.get('role') in ('cell', 'gridcell'), recursive=False)
            if not cells:
                continue
            code = clean_code(cells[0].get_text(' ', strip=True))
            if code:
                reward = cells[1].get_text(' ', strip=True) if len(cells) > 1 else ''
                result[code.upper()] = (code, reward)
        return result
    a, e = rows(active), rows(expired)
    if not a and not NO_ACTIVE.search(section_text(active)):
        raise ValueError('Dexerto active table missing or changed')
    if not e and not NO_EXPIRED.search(section_text(expired)):
        raise ValueError('Dexerto expired table missing or changed')
    return a, set(e)


def parse_gameguide(html):
    soup = BeautifulSoup(html, 'html.parser')
    active = heading_section(soup, r'Active Codes(?:\s*\(?\d+\)?)?')
    expired = heading_section(soup, r'Expired Codes(?:\s*\(?\d+\)?)?')
    a, e = {}, set()
    for button in (t for t in active if t.name == 'button'):
        code = clean_code(button.get_text(' ', strip=True))
        if not code:
            continue
        li = button.find_parent('li')
        if li is None:
            continue
        reward = li.get_text(' ', strip=True)
        reward = re.sub(r'^' + re.escape(code) + r'\s*', '', reward, count=1)
        reward = re.split(r'\bAdded\b|\bCopy\b', reward, maxsplit=1, flags=re.I)[0].strip()
        a[code.upper()] = (code, reward)
    for li in (t for t in expired if t.name == 'li'):
        parts = list(li.stripped_strings)
        if not parts:
            continue
        code = clean_code(parts[0].split()[0])
        if code:
            e.add(code.upper())
    if not a and not NO_ACTIVE.search(section_text(active)):
        raise ValueError('Game.Guide active buttons missing or changed')
    if not e and not NO_EXPIRED.search(section_text(expired)):
        raise ValueError('Game.Guide expired list missing or changed')
    return a, e


def fetch(url):
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; WorldWolfram-PromoCodes/1.0)', 'Accept-Language': 'en-US,en;q=0.9'})
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError('Response too large')
    return raw.decode('utf-8', errors='replace')


def reconcile(first, second, existing, *, allow_empty=False):
    a, ae = first
    b, be = second
    expired = ae | be
    active = {**b, **a}
    conflicts = set(active) & expired
    if conflicts:
        print('Disputed codes excluded:', ', '.join(sorted(conflicts)))
    old = {item['code'].upper(): item for item in existing['codes']}
    result = []
    for key in sorted(set(active) - expired):
        code, reward = active[key]
        if key in old:
            # Keep curated rewards/casing from the launcher feed, and any known deadline.
            item = dict(old[key])
        else:
            item = {'code': code, 'rewards': reward or 'Награда по данным открытых источников'}
        deadline = item.get('expiresAt')
        if isinstance(deadline, str):
            from datetime import datetime, timezone
            try:
                if re.fullmatch(r'\d{4}-\d{2}-\d{2}', deadline):
                    if date.fromisoformat(deadline) < datetime.now(timezone.utc).date():
                        continue
                else:
                    end = datetime.fromisoformat(deadline.replace('Z', '+00:00'))
                    if end.tzinfo is not None and end <= datetime.now(timezone.utc):
                        continue
            except ValueError:
                pass
        result.append(item)
    # Empty feeds are legitimate if both sources explicitly report no active codes
    # (the parsers reject an unrecognizable empty list). Otherwise require manual review.
    if not result and (a or b) and not allow_empty:
        raise ValueError('All candidates excluded; keep last feed for safety')
    return result


def collect_sources(url1, url2):
    results = []
    for name, parser, url in [('Dexerto', parse_dexerto, url1), ('Game.Guide', parse_gameguide, url2)]:
        try:
            data = parser(fetch(url))
        except (OSError, ValueError) as exc:
            message = str(exc).replace('\r', ' ').replace('\n', ' ')
            print(f'::warning::{name}: {message}; source not used')
            continue
        print(f'{name}: {len(data[0])} active / {len(data[1])} expired')
        results.append(data)
    if not results:
        raise ValueError('Both sources failed; last published feed unchanged')
    return results


def reconcile_available(results, old):
    if len(results) == 2:
        return reconcile(results[0], results[1], old)
    active, expired = results[0]
    # Absence from a single source is not proof of expiration.
    # Keep old entries unless explicitly expired or past a known deadline.
    previous = {item['code'].upper(): (item['code'], item.get('rewards', '')) for item in old['codes']}
    candidates = {**previous, **active}
    # Pre-filter explicitly expired entries so an entirely expired list can be emptied.
    candidates = {key: value for key, value in candidates.items() if key not in expired}
    print('::warning::Single-source mode; unconfirmed removals deferred')
    return reconcile((candidates, expired), ({}, set()), old, allow_empty=True)


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('game', choices=GAMES)
    cli.add_argument('--dry-run', action='store_true')
    args = cli.parse_args()
    filename, url1, url2 = GAMES[args.game]
    path = ROOT / filename
    old = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(old.get('codes'), list):
        raise ValueError('Invalid existing feed')
    results = collect_sources(url1, url2)
    codes = reconcile_available(results, old)
    print('Selected:', ', '.join(item['code'] for item in codes) or '(none)')
    if codes == old['codes']:
        print('No changes')
        return
    updated = {**old, 'updatedAt': date.today().isoformat(), 'codes': codes}
    if args.dry_run:
        print(json.dumps(updated, ensure_ascii=False, indent=2))
        return
    temp = path.with_suffix('.json.tmp')
    temp.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temp.replace(path)


if __name__ == '__main__':
    main()
