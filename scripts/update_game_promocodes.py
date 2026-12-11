"""Strict active-only feeds; keep the last successful list on total source failure."""
import argparse
import json
import re
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from bs4 import BeautifulSoup, Tag

ROOT = Path(__file__).resolve().parents[1]
GAMES = {
    'wuwa': ('promocodes.json', None, 'https://www.game.guide/wuthering-waves-codes'),
    'silverpalace': ('silverpalace.json', None, None),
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
            if not item.get('rewards') or 'источник PCGamesN' in item.get('rewards', ''):
                item['rewards'] = reward or 'Награда по данным открытых источников'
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
        if not url:
            continue
        try:
            data = parser(fetch(url))
        except (OSError, ValueError) as exc:
            message = str(exc).replace('\r', ' ').replace('\n', ' ')
            print(f'::warning::{name}: {message}; source not used')
            continue
        print(f'{name}: {len(data[0])} active / {len(data[1])} expired')
        results.append(data)
    if not results:
        raise ValueError('All configured sources failed; last published feed unchanged')
    return results


def reconcile_available(results, old):
    if len(results) == 2:
        return reconcile(results[0], results[1], old, allow_empty=True)
    active, expired = results[0]
    print('::warning::Single-source mode; only currently listed active codes retained')
    return reconcile((active, expired), ({}, set()), old, allow_empty=True)


SILVER_URL = 'https://www.prydwen.gg/silver-palace/codes'
SILVER_START = datetime(2026, 12, 14, 3, 0, tzinfo=timezone.utc)
SILVER_END = datetime(2026, 12, 21, 15, 59, 59, tzinfo=timezone.utc)
SILVER_CODE = 'SILVERPALACE1214'


def parse_silver(html, now=None):
    """Only headings tied to a copy control in the actual active section.
    The separately announced launch code has an explicit redemption window.
    Unknown/changed HTML raises rather than becoming an empty feed.
    """
    now = now or datetime.now(timezone.utc)
    soup = BeautifulSoup(html, 'html.parser')
    active = heading_section(soup, r'Active Silver Palace Codes')
    expired = heading_section(soup, r'Expired Silver Palace Codes')
    codes = {}
    deadlines = {}
    def extract(tags):
        found = {}
        for h in (t for t in tags if t.name in ('h3', 'h4')):
            code = clean_code(h.get_text(' ', strip=True))
            if not code:
                continue
            body = heading_section(soup, re.escape(h.get_text(' ', strip=True)))
            buttons = [t for t in body if t.name == 'button' and re.search(r'copy(?: code)?', ' '.join([t.get_text(' ', strip=True), str(t.get('aria-label', '')), str(t.get('title', ''))]), re.I)]
            if not buttons:
                continue
            txt = section_text(body)
            if re.search(r'\b(?:not yet active|not yet available|upcoming|starts on|available from)\b', txt, re.I) and code.upper() != SILVER_CODE:
                continue
            # Explicit timestamp shown by Prydwen; if a date is present but cannot be
            # parsed safely, leave the code out rather than guessing its deadline.
            expiry = re.search(r'Expires\s+(\d{1,2} [A-Za-z]{3} \d{4}),?\s+(\d{1,2}:\d{2})\s+UTC([+-]\d{1,2})(?::(\d{2}))?', txt, re.I)
            if expiry:
                sign = '+' if expiry[3].startswith('+') else '-'
                offset = sign + f'{abs(int(expiry[3])):02d}' + (expiry[4] or '00')
                try:
                    end = datetime.strptime(expiry[1] + ' ' + expiry[2] + ' ' + offset, '%d %b %Y %H:%M %z').replace(second=59)
                except ValueError:
                    continue
                if end < now:
                    continue
                deadlines[code.upper()] = end.isoformat()
            elif re.search(r'\bExpires\b', txt, re.I) and code.upper() != SILVER_CODE and not re.search(r'Expires\s+(?:never|unknown)', txt, re.I):
                continue
            found[code.upper()] = (code, '')
        return found
    codes.update(extract(active))
    if not codes and not NO_ACTIVE.search(section_text(active)):
        raise ValueError('Prydwen active section missing or changed')
    if SILVER_START <= now <= SILVER_END:
        # Read the separately announced code only during its published window.
        try:
            stream = heading_section(soup, r'Silver Palace Launch Livestream Code')
        except ValueError:
            stream = []
        launch = extract(stream)
        if SILVER_CODE in launch:
            codes[SILVER_CODE] = (SILVER_CODE, '1600 Reactor Crystal, 30000 Ounces и другие награды')
    if not SILVER_START <= now <= SILVER_END:
        codes.pop(SILVER_CODE, None)
    elif SILVER_CODE in codes:
        deadlines[SILVER_CODE] = SILVER_END.isoformat()
    dead = set()
    for row in (t for t in expired if t.name == 'tr'):
        cells = row.find_all('td', recursive=False)
        if cells:
            c = clean_code(cells[0].get_text(' ', strip=True))
            if c:
                dead.add(c.upper())
    if not dead and not NO_EXPIRED.search(section_text(expired)):
        raise ValueError('Prydwen expired section missing or changed')
    if now < SILVER_START:
        codes.clear()
    return (codes, dead), deadlines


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
    if args.game == 'silverpalace':
        result, deadlines = parse_silver(fetch(SILVER_URL))
        print(f'Prydwen: {len(result[0])} active / {len(result[1])} expired')
        codes = reconcile_available([result], old)
        for item in codes:
            if item['code'].upper() in deadlines:
                item['expiresAt'] = deadlines[item['code'].upper()]
    else:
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
