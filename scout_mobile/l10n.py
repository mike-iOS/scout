"""Lokalise keys in test cases, resolved to the app's language at run time.

A case names visible text by key, ``{{tv_show_script}}``, so one case runs in every language the app ships.
At run time Scout reads the opening screen, picks the app's language (``detect_language``) and replaces each
key with that language's exact string (``resolve_case``). When the language cannot be told, keys expand to
every translation instead (``language=None``).

String tables come from ``SCOUT_L10N_DIR``: an iOS ``Localization`` folder (``<lang>.lproj/Localizable.strings``)
or an Android ``res`` folder (``values[-<lang>]/strings.xml``). A language missing a key shows English, as the
app does.
"""
from __future__ import annotations
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any
from .config import getenv

PLACEHOLDER = re.compile(r'\{\{([A-Za-z0-9_.]+)\}\}')
STRINGS_ENTRY = re.compile(r'^"((?:[^"\\]|\\.)+)"\s*=\s*"((?:[^"\\]|\\.)*)";', re.M)
FORMAT = re.compile(r'%(?:\d+\$)?(?:@|l{0,2}[dusf]|\.\d+f)')
MAX_PATTERN = 300
# A screen must show at least this many strings unique to one language before Scout trusts the guess.
MIN_EVIDENCE = 2


class LocalizationError(ValueError):
    pass


def has_keys(value: Any) -> bool:
    if isinstance(value, str):return bool(PLACEHOLDER.search(value))
    if isinstance(value, dict):return any(has_keys(item) for item in value.values())
    if isinstance(value, list):return any(has_keys(item) for item in value)
    return False


def _unescape(value: str) -> str:
    return value.replace('\\n', '\n').replace('\\"', '"').replace("\\'", "'").replace('\\\\', '\\')


def _ios_tables(root: Path) -> dict[str, dict[str, str]]:
    return {path.parent.stem: {key: _unescape(value) for key, value in STRINGS_ENTRY.findall(path.read_text(encoding='utf-8'))}
            for path in sorted(root.glob('*.lproj/Localizable.strings'))}


def _android_tables(root: Path) -> dict[str, dict[str, str]]:
    tables = {}
    for path in sorted(root.glob('values*/strings.xml')):
        qualifier = path.parent.name.removeprefix('values').lstrip('-')
        language = qualifier.split('-')[0] if qualifier else 'en'
        if qualifier and not re.fullmatch(r'[a-z]{2,3}(?:-r[A-Z]{2})?', qualifier):continue
        entries = {node.get('name'): _unescape(''.join(node.itertext())) for node in ET.parse(path).getroot().iter('string') if node.get('name')}
        tables.setdefault(language, {}).update(entries)
    return tables


@lru_cache(maxsize=4)
def tables(directory: str | None = None) -> dict[str, dict[str, str]]:
    """{language: {key: value}}; English is required."""
    configured = directory or getenv('SCOUT_L10N_DIR') or ''
    if not configured:raise LocalizationError('This case names text by Lokalise key; set SCOUT_L10N_DIR to the app\'s Localization (iOS) or res (Android) folder.')
    root = Path(configured).expanduser()
    found = _ios_tables(root) or _android_tables(root)
    if 'en' not in found:raise LocalizationError(f'No English strings under {root}; expected en.lproj/Localizable.strings or values/strings.xml.')
    return found


def text(key: str, language: str = 'en') -> str:
    """The exact string for a key in a language, falling back to English."""
    table = tables()
    if key not in table['en']:raise LocalizationError(f'Lokalise key "{key}" is not in the English strings.')
    return table.get(language, {}).get(key) or table['en'][key]


def translations(key: str) -> list[str]:
    """English first, then each other distinct translation."""
    table = tables()
    text(key)
    found = [text(key, language) for language in ['en', *sorted(lang for lang in table if lang != 'en')]]
    return list(dict.fromkeys(value for value in found if value.strip()))


@lru_cache(maxsize=4)
def _distinctive(directory: str | None = None) -> dict[str, set[str]]:
    """Per language, the casefolded strings it shows that English does not."""
    table = tables(directory)
    english = {value.casefold() for value in table['en'].values()}
    return {language: {value.strip().casefold() for value in values.values() if value.strip() and not FORMAT.search(value)} - english
            for language, values in table.items() if language != 'en'}


def detect_language(lines: list[str]) -> tuple[str | None, dict[str, int]]:
    """The app language shown by these screen strings, or None when no language has enough evidence."""
    seen = {line.strip().casefold() for line in lines if line and line.strip()}
    scores = {language: len(seen & values) for language, values in _distinctive().items()}
    english = len(seen & {value.casefold() for value in tables()['en'].values()})
    best = max(scores, key=scores.get, default=None)
    if best and scores[best] >= MIN_EVIDENCE and list(scores.values()).count(scores[best]) == 1:return best, {'en': english, **scores}
    if english >= MIN_EVIDENCE and not any(scores.values()):return 'en', {'en': english, **scores}
    return None, {'en': english, **scores}


def _alternative(value: str) -> str:
    # A format argument (%@, %d) matches any text; whitespace matches any whitespace, since labels may wrap.
    return '.+?'.join(r'\s+'.join(re.escape(word) for word in part.split()) for part in FORMAT.split(value))


def _key_pattern(key: str, language: str | None) -> str:
    values = [text(key, language)] if language else translations(key)
    return _alternative(values[0]) if len(values) == 1 else '(?:' + '|'.join(_alternative(value) for value in values) + ')'


def _pattern(value: str, language: str | None, literal: bool) -> str:
    out, last = [], 0
    for match in PLACEHOLDER.finditer(value):
        before = value[last:match.start()]
        out.append(re.escape(before) if literal else before)
        out.append(_key_pattern(match.group(1), language))
        last = match.end()
    tail = value[last:]
    out.append(re.escape(tail) if literal else tail)
    return ''.join(out)


def _plain(value: str, language: str) -> str | None:
    """The literal text when every key resolves to a string without format arguments."""
    resolved = PLACEHOLDER.sub(lambda match: text(match.group(1), language), value)
    return None if FORMAT.search(resolved) else resolved


def resolve_text(value: str, language: str | None) -> str:
    """Prose for the decision agent: the app's own words, or every translation when the language is unknown."""
    if language:return PLACEHOLDER.sub(lambda match: f'"{text(match.group(1), language)}"', value)
    seen: set[str] = set()

    def name(match):
        key = match.group(1)
        found = translations(key)
        others = ' / '.join(found[1:]) if key not in seen else ''
        seen.add(key)
        return f'"{found[0]}"' + (f' (in other app languages: {others})' if others else '')
    return PLACEHOLDER.sub(name, value)


def resolve_checkpoint(item: dict[str, Any], language: str | None) -> dict[str, Any]:
    expected, method = item['expected'], item['method']
    if not PLACEHOLDER.search(expected):return item
    if method in {'text_present', 'text_absent'} and language and (plain := _plain(expected, language)) is not None:
        return {**item, 'expected': plain}
    if method == 'text_present':
        item = {**item, 'method': 'text_matches', 'expected': _pattern(expected, language, literal=True)}
    elif method == 'text_matches':
        item = {**item, 'expected': _pattern(expected, language, literal=False)}
    elif method == 'text_absent':
        # text_matches searches; this lookahead holds only when the text appears nowhere on the screen.
        item = {**item, 'method': 'text_matches', 'expected': r'^(?![\s\S]*' + _pattern(expected, language, literal=True) + ')'}
    elif method == 'control_state':
        if not language:raise LocalizationError(f'Checkpoint {item["id"]}: the app language is unknown, so a control cannot be named by key; use its accessibility id.')
        # control_state compares an exact label, so the key becomes the bare string.
        return {**item, 'expected': PLACEHOLDER.sub(lambda match: text(match.group(1), language), expected)}
    else:
        return {**item, 'expected': resolve_text(expected, language)}
    if len(item['expected']) > MAX_PATTERN:
        raise LocalizationError(f'Checkpoint {item["id"]}: the pattern is {len(item["expected"])} characters, over {MAX_PATTERN}. Use a shorter key or name the language.')
    return item


def resolve_case(case: dict[str, Any], language: str | None) -> dict[str, Any]:
    resolved = {**case, 'checkpoints': [resolve_checkpoint(item, language) for item in case.get('checkpoints') or []]}
    for field in ('goal', 'steps', 'expected'):
        if isinstance(case.get(field), str):resolved[field] = resolve_text(case[field], language)
    return resolved
