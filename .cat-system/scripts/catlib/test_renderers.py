"""Select the existing renderer through the installed CAT routing catalogue.

The Work supplies a binding and adopted technologies, never a Python module path.
Only the canonical installed Skill entrypoint is executable. No renderer is
loaded for unselected technologies.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from catlib.common import read_json, require


def catalogue(root):
    config = read_json(Path(root) / 'config/routing.json')
    rows = config.get('test_renderers')
    require(isinstance(rows, dict) and rows, 'test renderer catalogue missing')
    schemas = set()
    for name, row in rows.items():
        require(isinstance(name, str) and name and name.isascii() and
                all(c.isalnum() or c in '-_' for c in name),
                'invalid test renderer identity')
        require(isinstance(row, dict) and set(row) ==
                {'binding_schema', 'technology', 'skill', 'module'},
                f'invalid test renderer descriptor: {name}')
        require(all(isinstance(v, str) and v for v in row.values()),
                f'invalid test renderer descriptor values: {name}')
        require(row['binding_schema'] not in schemas, 'duplicate test renderer binding schema')
        schemas.add(row['binding_schema'])
        registered = config.get('technology_skills', {}).get(row['technology'], [])
        registered = [registered] if isinstance(registered, str) else registered
        require(row['skill'] in registered, 'renderer Skill not mapped to its technology')
        for key in ('skill', 'module'):
            value = row[key]
            require(value not in ('.', '..') and '/' not in value and chr(92) not in value
                    and Path(value).name == value, 'invalid renderer path component')
        require(row['module'].endswith('.py'), 'renderer module must be a Python Skill script')
    return rows


def select(root, binding, *, framework=None, technologies=None):
    rows = catalogue(root)
    require(isinstance(binding, dict), 'driver binding must be an object')
    matches = [name for name, row in rows.items() if binding.get('schema') == row['binding_schema']]
    require(len(matches) == 1, 'unsupported test driver binding schema')
    name = matches[0]
    require(framework is None or framework == name, 'test driver binding contradicts selected framework')
    # A standalone compiler call has no Work inventory; its explicit binding
    # selects the renderer. Work callers must select an adopted technology,
    # even when the inventory is empty or has only unregistered technologies.
    if technologies is not None:
        require(rows[name]['technology'] in technologies,
                'test driver binding contradicts Work test technology')
    return name, rows[name]


def load(root, name, row):
    root = Path(root).resolve()
    path = root / 'skills' / row['skill'] / 'scripts' / row['module']
    require(path.is_file() and path.resolve() == path,
            f'test generation requires installed {row["skill"]} Skill renderer')
    spec = importlib.util.spec_from_file_location('_cat_test_renderer_' + name.replace('-', '_'), path)
    require(spec is not None and spec.loader is not None, 'cannot load test renderer')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    require(all(callable(getattr(module, method, None)) for method in ('emit', 'suite_filename', 'suite_report_id')),
            'test renderer does not implement the selected binding contract')
    return module, path


def provided_fields(model, operations):
    """Resolve each active operation to its owner's output fields in stable order."""
    owners = {op['id']: op['source_pi'] for op in model.get('pi_operations', [])
              if op['direction'] == 'provide'}
    return {op: sorted(f['id'] for f in model['fields']
                       if f['role'] == 'output' and f.get('source_pi') == owners[op])
            for op in operations}


def observation_inputs(model, case):
    """Keep the declared observation cut and the full set of admissible inputs."""
    observed = case['observations']
    scope = {f['id']: json.loads(f['source'].removeprefix('same-execution-observation '))
             for f in model['fields'] if f['id'] in observed}
    return scope, case.get('observation_choices', [observed])


def action_targets(model):
    return {field['id']: field['target'] for field in model['fields'] if field['role'] == 'action'}
