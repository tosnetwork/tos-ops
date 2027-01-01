"""The mutation guards still find their code: a renamed or reformatted line breaks them.

mutants.py leaves this file out of its own runs.
"""

import mutants


def test_every_pattern_occurs_exactly_once():
    texts = {path: path.read_text() for _, path, _, _ in mutants.M}
    wrong = {label: texts[path].count(old) for label, path, old, _ in mutants.M}
    assert {label: count for label, count in wrong.items() if count != 1} == {}
