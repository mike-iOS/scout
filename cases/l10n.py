"""Expands Lokalise keys in a case ({{tv_show_script}}) to every language the app ships, so one case runs in any app language.

Text checkpoints become text_matches patterns over all translations; prose (goal, steps, expected, classification)
names the English value and lists the others. Controls are better named by accessibility id (button_script),
which does not change with the language.
"""
import os
import re
from functools import lru_cache
from pathlib import Path

STRINGS_DIR = Path(os.getenv('SCOUT_L10N_DIR', Path.home() / 'Documents/GitHub/custom-avatar-ios/Resources/Localization'))
PLACEHOLDER = re.compile(r'\{\{([A-Za-z0-9_.]+)\}\}')
ENTRY = re.compile(r'^"((?:[^"\\]|\\.)+)"\s*=\s*"((?:[^"\\]|\\.)*)";', re.M)
FORMAT = re.compile(r'%(?:\d+\$)?(?:@|l{0,2}[dusf]|\.\d+f)')
MAX_PATTERN = 300


def _unescape(value):
    return value.replace('\\n', '\n').replace('\\"', '"').replace('\\\\', '\\')


@lru_cache(maxsize=None)
def tables():
    """{language: {key: value}} from every <lang>.lproj/Localizable.strings."""
    result = {}
    for path in sorted(STRINGS_DIR.glob('*.lproj/Localizable.strings')):
        text = path.read_text(encoding='utf-8')
        result[path.parent.stem] = {key: _unescape(value) for key, value in ENTRY.findall(text)}
    if 'en' not in result:
        raise FileNotFoundError(f'No en.lproj/Localizable.strings under {STRINGS_DIR}.')
    return result


def values(key):
    """English first, then each other distinct translation; a language without the key shows English."""
    table = tables()
    if key not in table['en']:
        raise KeyError(f'Lokalise key "{key}" is not in en.lproj/Localizable.strings.')
    found = [table['en'][key]] + [table[lang].get(key, table['en'][key]) for lang in table if lang != 'en']
    return list(dict.fromkeys(value for value in found if value.strip()))


def _alternative(value):
    # A format argument (%@, %d) matches any text; whitespace matches any whitespace, since labels may wrap.
    parts = FORMAT.split(value)
    return '.+?'.join(r'\s+'.join(re.escape(word) for word in part.split()) for part in parts)


def key_pattern(key):
    return '(?:' + '|'.join(_alternative(value) for value in values(key)) + ')'


def _pattern(text, literal):
    """Placeholders become key patterns; the rest is escaped when the author wrote a literal."""
    out, last = [], 0
    for match in PLACEHOLDER.finditer(text):
        before = text[last:match.start()]
        out.append(re.escape(before) if literal else before)
        out.append(key_pattern(match.group(1)))
        last = match.end()
    tail = text[last:]
    out.append(re.escape(tail) if literal else tail)
    return ''.join(out)


def prose(text):
    seen = set()

    def name(match):
        key = match.group(1)
        found = values(key)
        others = ' / '.join(found[1:]) if key not in seen else ''
        seen.add(key)
        return f'"{found[0]}"' + (f' (in other app languages: {others})' if others else '')
    return PLACEHOLDER.sub(name, text)


def checkpoint(item):
    expected, method = item['expected'], item['method']
    if not PLACEHOLDER.search(expected):
        return item
    if method == 'text_present':
        item = {**item, 'method': 'text_matches', 'expected': _pattern(expected, literal=True)}
    elif method == 'text_matches':
        item = {**item, 'expected': _pattern(expected, literal=False)}
    elif method == 'text_absent':
        # text_matches searches; this lookahead holds only when no translation appears anywhere on the screen.
        item = {**item, 'method': 'text_matches', 'expected': r'^(?![\s\S]*' + _pattern(expected, literal=True) + ')'}
    elif method == 'control_state':
        raise ValueError(f'Checkpoint {item["id"]}: name the control by accessibility id, not a Lokalise key.')
    else:
        return {**item, 'expected': prose(expected)}
    if len(item['expected']) > MAX_PATTERN:
        raise ValueError(f'Checkpoint {item["id"]}: the pattern over all languages is {len(item["expected"])} '
                         f'characters, over Scout\'s {MAX_PATTERN}. Use a shorter key or split the checkpoint.')
    return item


def expand_case(case):
    expanded = {**case, 'checkpoints': [checkpoint(item) for item in case.get('checkpoints', [])]}
    for field in ('goal', 'steps', 'expected'):
        if field in case:
            expanded[field] = prose(case[field])
    return expanded
