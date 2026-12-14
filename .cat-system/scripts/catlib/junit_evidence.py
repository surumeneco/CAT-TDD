"""Common named evidence from the existing JUnit XML exchange format.

Framework identity and target IDs are supplied by the selected renderer/Work,
not inferred from display text or success counts. No testcase can overwrite
another testcase's failure.
"""
from __future__ import annotations
import xml.etree.ElementTree as ET
from collections import defaultdict
from catlib.common import require


def report(path, expected_ids):
    root = ET.parse(path).getroot()
    nodes = root.findall('.//testcase')
    require(nodes, 'JUnit report contains no testcase')
    aliases = defaultdict(list)
    outcomes = []
    names = []
    for index, node in enumerate(nodes):
        name = node.get('name', '')
        require(name, 'JUnit testcase has no name')
        classname = node.get('classname', '')
        qualified = classname + '#' + name if classname else name
        for key in {name, qualified}:
            aliases[key].append(index)
        names.append(qualified)
        if node.find('error') is not None:
            outcomes.append('error')
        elif node.find('failure') is not None:
            # Both generated relation renderers identify an evaluator/codec
            # failure (including test connection setup) separately from a false
            # membership assertion. Some
            # runners serialize *all* exceptions as <failure>. Preserve the
            # distinction for the existing Red and regression evidence gates.
            failure=node.find('failure')
            message=failure.get('message','').removeprefix('Error: ')
            outcomes.append('error' if message.startswith(('CAT result membership transport:', 'CAT test connection:')) else 'failed')
        elif node.find('skipped') is not None:
            outcomes.append('skipped')
        else:
            outcomes.append('passed')
    require(len(set(expected_ids)) == len(expected_ids), 'duplicate target IDs in Work')
    require(all(len(aliases[t]) == 1 for t in expected_ids),
            'each required JUnit test name must occur exactly once')
    selected = {aliases[t][0]: t for t in expected_ids}
    require(len(selected) == len(expected_ids), 'multiple target IDs name the same JUnit testcase')
    target = {t: outcomes[index] for index, t in selected.items()}
    # Use a distinct synthetic key for every non-target occurrence. The
    # aggregate is never used as semantic identity; retain every outcome.
    all_outcomes = dict(target)
    for index, name in enumerate(names):
        if index in selected:
            continue
        key = 'other:' + str(index) + ':' + name
        while key in all_outcomes:
            key = 'other:' + key
        all_outcomes[key] = outcomes[index]
    return all_outcomes, target
