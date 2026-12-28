"""Dynamic shell completion generator for ``atools`` and ``automation-tools``.

Discovers every tool from ``core.registry.TOOLS`` and introspects each tool's
real ``ArgumentParser`` to extract subcommands, positional choices, and CLI
flags so completions never drift from the actual tool definitions.
"""
from __future__ import annotations

import argparse
import importlib
from typing import Dict, List, Tuple

from automation_tools.core.cli import ArgumentParser
from automation_tools.core.registry import TOOLS

SUPPORTED_SHELLS = ("bash", "zsh", "fish")

_ENGLISH_PREFERRED = frozenset({
    "--apply", "--history", "--config", "--preview", "--yes", "--dir", "--undo",
})


class _CapturedParser(BaseException):
    """Sentinel raised from a monkeypatched parse_args to capture the parser."""

    def __init__(self, parser: argparse.ArgumentParser) -> None:
        super().__init__()
        self.parser = parser


def _extract_from_parser(parser: argparse.ArgumentParser) -> Tuple[List[str], List[str]]:
    """Extracts primary option flags and subcommands/choices from an ArgumentParser."""
    flags: List[str] = ["--json"]
    seen_flags = set(flags)
    words: List[str] = []
    seen_words: set[str] = set()

    def _add_flag(opt: str) -> None:
        if opt and opt not in seen_flags:
            seen_flags.add(opt)
            flags.append(opt)

    def _add_word(word: str) -> None:
        if word and word not in seen_words:
            seen_words.add(word)
            words.append(word)

    def _collect_actions(p: argparse.ArgumentParser) -> None:
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                for sub_name, sub_parser in (action.choices or {}).items():
                    _add_word(str(sub_name))
                    _collect_actions(sub_parser)
                continue

            if action.option_strings:
                # Keep short flag + primary long flag + canonical English aliases
                # so completion lists stay focused without flooding bilingual aliases.
                shorts = [o for o in action.option_strings if o.startswith("-") and not o.startswith("--")]
                longs = [o for o in action.option_strings if o.startswith("--")]
                if shorts:
                    _add_flag(shorts[0])
                if longs:
                    _add_flag(longs[0])
                for opt in longs[1:]:
                    if opt in _ENGLISH_PREFERRED:
                        _add_flag(opt)
            elif action.choices:
                for choice in action.choices:
                    _add_word(str(choice))

    _collect_actions(parser)
    return flags, words


def introspect_tool_options(slug: str) -> Tuple[List[str], List[str]]:
    """Returns ``(flags, subcommands)`` for a tool by inspecting its parser."""
    try:
        module = importlib.import_module(f"automation_tools.tools.{slug}")
    except Exception:
        return ["--help", "--json"], []

    entry = getattr(module, "main", None)
    if not callable(entry):
        return ["--help", "--json"], []

    orig_parse = ArgumentParser.parse_args
    orig_base_parse = argparse.ArgumentParser.parse_args

    def _intercept(self: argparse.ArgumentParser, *_args: object, **_kwargs: object) -> None:
        raise _CapturedParser(self)

    ArgumentParser.parse_args = _intercept  # type: ignore[method-assign,assignment]
    argparse.ArgumentParser.parse_args = _intercept  # type: ignore[method-assign,assignment]
    try:
        entry()
    except _CapturedParser as captured:
        return _extract_from_parser(captured.parser)
    except BaseException:
        return ["--help", "--json"], []
    finally:
        ArgumentParser.parse_args = orig_parse  # type: ignore[method-assign,assignment]
        argparse.ArgumentParser.parse_args = orig_base_parse  # type: ignore[method-assign,assignment]
    return ["--help", "--json"], []


def collect_completion_data() -> Dict[str, Tuple[List[str], List[str]]]:
    """Maps every registered tool slug to its ``(flags, subcommands)``."""
    data: Dict[str, Tuple[List[str], List[str]]] = {}
    for spec in sorted(TOOLS, key=lambda s: s.slug):
        data[spec.slug] = introspect_tool_options(spec.slug)
    return data


def _generate_bash(data: Dict[str, Tuple[List[str], List[str]]]) -> str:
    slugs = sorted(data)
    meta = ["completions", "preset", "pipeline", "watch"]
    all_cmds = " ".join(["--list", "--help", "--json", *meta, *slugs])
    tui_cmds = " ".join(["--list", "--help", *slugs])

    cases: List[str] = []
    cases.append(
        '        completions|completion)\n'
        '            COMPREPLY=( $(compgen -W "bash zsh fish" -- "$cur") )\n'
        '            return 0\n'
        '            ;;'
    )
    cases.append(
        '        preset|presets)\n'
        '            COMPREPLY=( $(compgen -W "list show save delete run --tool --file --help" -- "$cur") )\n'
        '            return 0\n'
        '            ;;'
    )
    cases.append(
        '        pipeline)\n'
        '            COMPREPLY=( $(compgen -W "run exec --input --work-dir --continue-on-error --help" -- "$cur") )\n'
        '            return 0\n'
        '            ;;'
    )
    cases.append(
        '        watch)\n'
        '            COMPREPLY=( $(compgen -W "--tool --preset --pipeline --recursive --ext --exclude --poll --debounce --once --max-events --max-seconds --help" -- "$cur") )\n'
        '            return 0\n'
        '            ;;'
    )
    for slug in slugs:
        flags, subcmds = data[slug]
        words = " ".join([*subcmds, *flags])
        cases.append(
            f'        {slug})\n'
            f'            if [[ "$cur" == -* ]]; then\n'
            f'                COMPREPLY=( $(compgen -W "{" ".join(flags)}" -- "$cur") )\n'
            f'            elif [[ -n "{" ".join(subcmds)}" && $COMP_CWORD -eq 2 ]]; then\n'
            f'                COMPREPLY=( $(compgen -W "{words}" -- "$cur") )\n'
            f'            else\n'
            f'                COMPREPLY=( $(compgen -f -- "$cur") )\n'
            f'            fi\n'
            f'            return 0\n'
            f'            ;;'
        )
    case_block = "\n".join(cases)

    return f"""# Bash completion for atools and automation-tools
# Install: eval "$(atools completions bash)"

_atools_complete() {{
    local cur cmd
    cur="${{COMP_WORDS[COMP_CWORD]}}"
    if [[ $COMP_CWORD -eq 1 ]]; then
        COMPREPLY=( $(compgen -W "{all_cmds}" -- "$cur") )
        return 0
    fi
    cmd="${{COMP_WORDS[1]}}"
    if [[ "$cmd" == "--json" && $COMP_CWORD -eq 2 ]]; then
        COMPREPLY=( $(compgen -W "{" ".join(["--list", *meta, *slugs])}" -- "$cur") )
        return 0
    fi
    if [[ "$cmd" == "--json" ]]; then
        cmd="${{COMP_WORDS[2]}}"
    fi
    case "$cmd" in
{case_block}
        *)
            COMPREPLY=( $(compgen -f -- "$cur") )
            ;;
    esac
}}

_automation_tools_complete() {{
    local cur="${{COMP_WORDS[COMP_CWORD]}}"
    if [[ $COMP_CWORD -eq 1 ]]; then
        COMPREPLY=( $(compgen -W "{tui_cmds}" -- "$cur") )
        return 0
    fi
}}

complete -F _atools_complete atools
complete -F _automation_tools_complete automation-tools
"""


def _generate_zsh(data: Dict[str, Tuple[List[str], List[str]]]) -> str:
    slugs = sorted(data)
    spec_desc = {spec.slug: spec.title.replace("'", "") for spec in TOOLS}
    tool_entries = "\n".join(
        f"        '{slug}:{spec_desc.get(slug, slug)}'"
        for slug in slugs
    )
    cases: List[str] = [
        "        completions|completion)\n"
        "            compadd bash zsh fish\n"
        "            ;;",
        "        preset|presets)\n"
        "            compadd list show save delete run --tool --file --help\n"
        "            ;;",
        "        pipeline)\n"
        "            compadd run exec --input --work-dir --continue-on-error --help\n"
        "            _files\n"
        "            ;;",
        "        watch)\n"
        "            compadd -- --tool --preset --pipeline --recursive --ext --exclude --poll --debounce --once --max-events --max-seconds --help\n"
        "            _files\n"
        "            ;;",
    ]
    for slug in slugs:
        flags, subcmds = data[slug]
        items = " ".join(f"'{w}'" for w in [*subcmds, *flags])
        cases.append(
            f"        {slug})\n"
            f"            compadd -- {items}\n"
            f"            _files\n"
            f"            ;;"
        )
    case_block = "\n".join(cases)

    return f"""#compdef atools automation-tools
# Zsh completion for atools and automation-tools
# Install: eval "$(atools completions zsh)"

_atools_tools() {{
    local -a tools
    tools=(
        'completions:Generate shell completion script'
        'preset:Save, list or run shared CLI/TUI presets'
        'pipeline:Chain tools sequentially (TOML/JSON or inline)'
        'watch:Watch a folder and trigger tools on settled files'
        '--list:List all available tools'
        '--json:Emit structured JSON output'
{tool_entries}
    )
    _describe -t tools 'tool' tools
}}

_atools() {{
    if (( CURRENT == 2 )); then
        _atools_tools
        return
    fi
    local cmd="${{words[2]}}"
    if [[ "$cmd" == "--json" ]]; then
        if (( CURRENT == 3 )); then
            _atools_tools
            return
        fi
        cmd="${{words[3]}}"
    fi
    case "$cmd" in
{case_block}
        *)
            _files
            ;;
    esac
}}

_automation_tools() {{
    if (( CURRENT == 2 )); then
        _atools_tools
    fi
}}

compdef _atools atools
compdef _automation_tools automation-tools
"""


def _generate_fish(data: Dict[str, Tuple[List[str], List[str]]]) -> str:
    slugs = sorted(data)
    spec_desc = {spec.slug: spec.title.replace("'", "") for spec in TOOLS}
    lines: List[str] = [
        "# Fish completion for atools and automation-tools",
        "# Install: atools completions fish | source",
        "",
        "complete -c atools -n '__fish_use_subcommand' -a 'completions' -d 'Generate shell completions'",
        "complete -c atools -n '__fish_use_subcommand' -a 'preset' -d 'Manage and run shared presets'",
        "complete -c atools -n '__fish_use_subcommand' -a 'pipeline' -d 'Run multi-tool pipelines'",
        "complete -c atools -n '__fish_use_subcommand' -a 'watch' -d 'Watch a directory and trigger tools'",
        "complete -c atools -n '__fish_use_subcommand' -l list -d 'List available tools'",
        "complete -c atools -n '__fish_use_subcommand' -l json -d 'Output structured JSON'",
        "complete -c atools -n '__fish_seen_subcommand_from completions completion' -f -a 'bash zsh fish'",
        "complete -c atools -n '__fish_seen_subcommand_from preset presets' -f -a 'list show save delete run'",
        "complete -c atools -n '__fish_seen_subcommand_from pipeline' -f -a 'run exec'",
        "",
    ]
    for slug in slugs:
        desc = spec_desc.get(slug, slug)
        lines.append(
            f"complete -c atools -n '__fish_use_subcommand' -a '{slug}' -d '{desc}'"
        )
        lines.append(
            f"complete -c automation-tools -n '__fish_use_subcommand' -a '{slug}' -d '{desc}'"
        )
        flags, subcmds = data[slug]
        if subcmds:
            sub_str = " ".join(subcmds)
            lines.append(
                f"complete -c atools -n '__fish_seen_subcommand_from {slug}' -a '{sub_str}'"
            )
        for flag in flags:
            if flag.startswith("--"):
                lines.append(
                    f"complete -c atools -n '__fish_seen_subcommand_from {slug}' -l '{flag[2:]}'"
                )
            elif flag.startswith("-") and len(flag) == 2:
                lines.append(
                    f"complete -c atools -n '__fish_seen_subcommand_from {slug}' -s '{flag[1]}'"
                )
    return "\n".join(lines) + "\n"


def generate_completion(shell: str) -> str:
    """Generates a completion script for ``bash``, ``zsh``, or ``fish``."""
    target = shell.strip().lower()
    if target not in SUPPORTED_SHELLS:
        raise ValueError(
            f"Unsupported shell '{shell}'. Choose one of: {', '.join(SUPPORTED_SHELLS)}."
        )
    data = collect_completion_data()
    if target == "bash":
        return _generate_bash(data)
    if target == "zsh":
        return _generate_zsh(data)
    return _generate_fish(data)


__all__ = [
    "SUPPORTED_SHELLS",
    "collect_completion_data",
    "generate_completion",
    "introspect_tool_options",
]
