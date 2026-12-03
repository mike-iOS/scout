"""Resolve a case's Lokalise keys ({{key}}) to the app's language, read from the observed screen."""
from __future__ import annotations
from ...checkpoints import validate_checkpoints
from ...l10n import detect_language, resolve_case
from ..node import Node, RunContext


def _lines(screen) -> list[str]:
    return [*screen.text.splitlines(), *(element.label for element in screen.elements)] if screen else []


def _apply(ctx: RunContext, language: str | None, scores: dict[str, int]) -> None:
    agent = ctx.agent
    resolved = resolve_case(agent.l10n_source, language)
    case = agent.config.test_case
    for field in ('goal', 'steps', 'expected', 'checkpoints'):
        if field in resolved:case[field] = resolved[field]
    agent.checkpoints = agent.redact_object(validate_checkpoints(resolved['checkpoints']))
    # Keep any verdict already reached; only the expected text and method change.
    agent.checkpoint_verdicts = {item['id']: {**agent.checkpoint_verdicts.get(item['id'], {}), **item} for item in agent.checkpoints}
    agent.app_language = language
    if getattr(ctx, 'goal', None):
        ctx.goal = agent.redact(f"{case.get('goal','')}\nSteps:\n{case.get('steps','')}\nExpected:\n{case.get('expected','')}")
    note = {'language': language or 'unknown', 'evidence': {lang: count for lang, count in scores.items() if count}}
    if agent.history:agent.history[-1]['localization'] = note


class ResolveLocalization(Node):
    name = 'localize';stage = 'setup';role = 'perception'
    summary = 'Pick the app language from the opening screen and resolve the case\'s Lokalise keys to it.'
    requires = ('screen',)
    def run(self, ctx: RunContext):
        if ctx.agent.l10n_source is None:return None
        language, scores = detect_language(_lines(ctx.screen))
        # Unknown (a splash screen): every translation matches until a later screen names the language.
        _apply(ctx, language, scores)
        return None


class LateLocalization(Node):
    name = 'localize_late';role = 'perception'
    summary = 'While the app language is still unknown, read it from each new screen and re-resolve the case.'
    def run(self, ctx: RunContext):
        agent = ctx.agent
        if agent.l10n_source is None or agent.app_language:return None
        language, scores = detect_language(_lines(ctx.screen))
        if language:_apply(ctx, language, scores)
        return None
