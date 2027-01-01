#!/usr/bin/env python3
"""Idempotent non-destructive VS Code CAT-TDD multi-harness planner/installer.

Plan by default. Requires --apply for writes; existing differing files are
never overwritten without --overwrite. Does not choose the technology stack.
"""
from __future__ import annotations
import argparse
import hashlib
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from catlib.common import Blocked, json_bytes, read_json, require
from catlib.work import work_file


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources(work, adapter):
    cat = read_json(ROOT / 'config/routing.json')['technology_skills']
    configured = set()
    for tech, mapped in cat.items():
        require(isinstance(mapped, str) or
                (isinstance(mapped, list) and mapped and all(isinstance(x, str) and x for x in mapped)),
                f'invalid technology skill mapping: {tech}')
        configured.update([mapped] if isinstance(mapped, str) else mapped)
    common = sorted(p for p in (ROOT / 'skills').glob('*/SKILL.md')
                    if p.parent.name not in configured)
    selected = []
    for tech in sorted(set(work.get('technologies', []))):
        if tech not in cat:
            continue
        mapped = cat[tech]
        selected.extend(ROOT / 'skills' / name / 'SKILL.md'
                        for name in ([mapped] if isinstance(mapped, str) else mapped))
    extension = None
    if adapter:
        require(adapter.endswith('-adapter'), 'adapter name must end in -adapter')
        extension = ROOT / 'extensions' / adapter
        require((extension / 'SKILL.md').is_file(), f'adapter absent: {adapter}')
    skills = sorted(set(common + selected))
    require(all(p.is_file() for p in skills), 'selected skill absent')
    agents = sorted((ROOT / 'agents').glob('*.agent.md'))
    return agents, skills, extension


def _add_tree(files, base, dest_base):
    if not base.exists():
        return
    candidates = [base] if base.is_file() else sorted(p for p in base.rglob('*') if p.is_file())
    for source in candidates:
        if '__pycache__' in source.parts or source.suffix == '.pyc':
            continue
        rel = source.name if base.is_file() else source.relative_to(base)
        files.append((source, dest_base / rel))


def plan(target, agents, skills, overwrite, extension=None, harness='all'):
    require(harness in ('all', 'copilot', 'codex', 'claude'),
            f'unsupported harness: {harness}')
    enabled = {'copilot', 'codex', 'claude'} if harness == 'all' else {harness}
    files = []
    for top in ('README.md', 'scripts', 'docs', 'config', 'optional-skills', 'entrypoints'):
        base = ROOT / top
        dest = target / '.cat-system' / top if base.is_dir() else target / '.cat-system'
        _add_tree(files, base, dest)
    # Harness entrypoints point to the same runtime rather than copying CAT rules.
    # All harnesses can reference this single shared contract.
    files.append((ROOT / 'entrypoints' / 'AGENTS.md', target / 'AGENTS.md'))
    if 'claude' in enabled:
        files.append((ROOT / 'entrypoints' / 'CLAUDE.md', target / 'CLAUDE.md'))
    if 'copilot' in enabled:
        files.append((ROOT / 'entrypoints' / 'copilot-instructions.md',
                      target / '.github' / 'copilot-instructions.md'))
    # Keep scripts, references and assets alongside the chosen Skill.
    skill_destinations = {
        'copilot': target / '.github' / 'skills',
        'codex': target / '.agents' / 'skills',
        'claude': target / '.claude' / 'skills',
    }
    for skill in skills:
        skill_dir = skill.parent
        _add_tree(files, skill_dir, target / '.cat-system' / 'skills' / skill_dir.name)
        for name in sorted(enabled):
            _add_tree(files, skill_dir, skill_destinations[name] / skill_dir.name)
    for agent in agents:
        files.append((agent, target / '.cat-system' / 'agents' / agent.name))
        if 'copilot' in enabled or 'codex' in enabled:
            files.append((agent, target / '.github' / 'agents' / agent.name))
        if 'claude' in enabled:
            files.append((agent, target / '.claude' / 'agents' /
                          agent.name.replace('.agent.md', '.md')))
    if extension is not None:
        for source in sorted(p for p in extension.rglob('*') if p.is_file()):
            rel = source.relative_to(extension)
            files.append((source, target / '.cat-system' / 'extensions' / extension.name / rel))
        for name in sorted(enabled):
            _add_tree(files, extension, skill_destinations[name] / extension.name)
    # Deduplicate exact destinations while preserving deterministic order.
    unique = {}
    for source, dest in files:
        unique[str(dest)] = (source, dest)
    result = []
    for source, dest in sorted(unique.values(), key=lambda x: str(x[1])):
        require(not dest.is_symlink(), f'refusing symlink target: {dest}')
        state = 'create'
        if dest.exists():
            require(dest.is_file(), f'non-file target: {dest}')
            state = 'same' if digest(source) == digest(dest) else ('replace' if overwrite else 'conflict')
        result.append((source, dest, state))
    return result


def _heading_ids(path):
    """Yield ATX sections with content in their own body or in a subsection."""
    pending = []
    closing_fence = None
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if closing_fence:
            if closing_fence.fullmatch(line):
                closing_fence = None
                continue
        elif match := re.match(r'^ {0,3}(`{3,}|~{3,})', line):
            marker = match[1]
            closing_fence = re.compile(r' {0,3}' + marker + marker[0] + r'*[ \t]*')
            continue
        elif match := re.match(r'^ {0,3}(#{1,6})[ \t]+(.+)$', line):
            level = len(match[1])
            while pending and pending[-1][0] >= level:
                pending.pop()
            slug = re.sub(r'[^\w -]', '', match[2].strip().lower()).replace(' ', '-')
            pending.append((level, slug))
            continue
        if pending and line.strip():
            yield from (slug for _, slug in pending)
            pending.clear()


def planned_reference_errors(target, rows):
    """Validate local Markdown references against the post-install file set before writing."""
    planned = {dest.resolve(): source for source, dest, _ in rows}
    errors = []
    headings = {}
    md_link = re.compile(r'\[[^\]]*\]\(([^)]+)\)')
    runtime_ref = re.compile(r'`(\.cat-system/[^`\s]+)`')
    for source, dest, _ in rows:
        if source.suffix.lower() != '.md':
            continue
        text = source.read_text(encoding='utf-8-sig')
        refs = []
        for raw in md_link.findall(text):
            ref, _, anchor = raw.strip().partition('#')
            if not ref or '://' in ref or ref.startswith('mailto:'):
                continue
            refs.append(((dest.parent / ref).resolve(), anchor))
        for raw in runtime_ref.findall(text):
            # Only concrete file references are enforceable. Directory mentions and
            # set-notation/examples are documentation, not required installed files.
            ref, _, anchor = raw.partition('#')
            if ref.endswith('/') or any(ch in ref for ch in '{}*<>') or '...' in ref:
                continue
            if Path(ref).suffix:
                refs.append(((target / ref).resolve(), anchor))
        for ref, anchor in refs:
            # A stale workspace copy cannot satisfy a required package section.
            if anchor and ref.suffix == '.md' and (
                    ref in planned or ref.is_relative_to(target / '.cat-system' / 'docs')):
                doc = planned.get(ref)
                if doc and doc not in headings:
                    headings[doc] = set(_heading_ids(doc))
                if not doc or anchor not in headings[doc]:
                    errors.append(f'{dest.relative_to(target)} -> missing {ref.name}#{anchor}')
            elif ref not in planned and not ref.exists():
                errors.append(f'{dest.relative_to(target)} -> missing {ref.relative_to(target) if ref.is_relative_to(target) else ref}')
    return sorted(set(errors))


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--project-root', required=True)
    entry = cli.add_mutually_exclusive_group(required=True)
    entry.add_argument('--work', help='selected Work.md (selects its adopted technology skills)')
    entry.add_argument('--bootstrap', action='store_true', help='install common entrypoints/skills before first Work')
    cli.add_argument('--adapter', help='optional explicitly selected <project>-adapter')
    cli.add_argument('--harness', choices=('all','copilot','codex','claude'), default='all',
                     help='which VS Code harness receives native Skills and agents')
    cli.add_argument('--apply', action='store_true')
    cli.add_argument('--overwrite', action='store_true', help='explicitly replace conflicting managed files')
    args = cli.parse_args(argv)
    try:
        if args.bootstrap:
            w = {'id': None, 'technologies': []}
        else:
            _, w = work_file(args.work)
        target = Path(args.project_root).resolve()
        require(target.is_dir(), 'project root directory not found')
        require(not (args.bootstrap and args.adapter), 'adapter selection requires a Work')
        agents, skills, extension = sources(w, args.adapter)
        files = plan(target, agents, skills, args.overwrite, extension, args.harness)
        conflicts = [str(dst) for _, dst, state in files if state == 'conflict']
        refs = planned_reference_errors(target, files)
        require(not refs, 'post-install references unresolved: ' + '; '.join(refs[:10]))
        if args.apply:
            require(not conflicts, f'conflicting files: {conflicts[:10]} (run without --apply to inspect)')
            for source, dest, state in files:
                if state == 'same':
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                temp = dest.with_name(dest.name + '.cat-install.tmp')
                require(not temp.exists(), f'leftover temporary file: {temp}')
                shutil.copyfile(source, temp)
                os.replace(temp, dest)
        configured_techs = set(read_json(ROOT / 'config/routing.json')['technology_skills'])
        adopted_techs = set(w['technologies'])
        result = {'project_root': str(target), 'work_id': w['id'], 'apply': args.apply,
                  'installed_techs': sorted(adopted_techs & configured_techs),
                  'unknown_technologies': sorted(adopted_techs - configured_techs),
                  'adapter': args.adapter, 'harness': args.harness, 'bootstrap': args.bootstrap,
                  'agent_files': len(agents), 'skill_files': len(skills),
                  'created': sum(s == 'create' for _, _, s in files),
                  'identical': sum(s == 'same' for _, _, s in files),
                  'replacements': sum(s == 'replace' for _, _, s in files),
                  'conflicts': conflicts, 'reference_errors': refs,
                  'status': 'blocked' if conflicts else ('applied' if args.apply else 'plan-only'),
                  'note': 'Static package/reference checks passed; actual harness activation and runtime gates require environment validation'}
        print(json_bytes(result).decode(), end='')
        return 2 if conflicts else 0
    except (Blocked, OSError) as exc:
        print(json_bytes({'status':'blocked', 'error':str(exc)}).decode(), file=sys.stderr, end='')
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
