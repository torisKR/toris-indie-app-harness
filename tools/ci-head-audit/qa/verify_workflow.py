from pathlib import Path
import re
import sys
path = Path(sys.argv[1]) if len(sys.argv) == 2 else Path(__file__).resolve().parents[3] / '.github/workflows/ci.yml'
s=path.read_text()
# config-contract checks, not actual workflow execution
assert 'pull_request_target:' not in s
assert 'permissions:\n  contents: read' in s
assert s.count('ref: "${{ github.event.pull_request.head.sha || github.sha }}"') == 3
assert s.count('EXPECTED_SHA: "${{ github.event.pull_request.head.sha || github.sha }}"') == 3
assert s.count("test \"$(git rev-parse HEAD)\" = \"$EXPECTED_SHA\"") == 3
assert s.count('persist-credentials: false') == 3
assert s.count('shell: bash') >= 3
assert re.search(r'crate: \[.*ci-head-audit\]',s)
# Verify each job has its own exact checkout and guard instead of accepting pooled counts.
blocks = dict(re.findall(r'^  ([a-z][a-z-]*):\n(.*?)(?=^  [a-z][a-z-]*:\n|\Z)', s.split('jobs:\n',1)[1], re.M | re.S))
assert set(blocks) == {'rust-cli', 'synthetic-finance', 'store-review-access'}
for job in blocks.values():
    assert job.count('persist-credentials: false') == 1
    assert job.count('ref: "${{ github.event.pull_request.head.sha || github.sha }}"') == 1
    assert job.count('EXPECTED_SHA: "${{ github.event.pull_request.head.sha || github.sha }}"') == 1
    assert job.count('test "$(git rev-parse HEAD)" = "$EXPECTED_SHA"') == 1
    assert job.index('persist-credentials: false') < job.index('test "$(git rev-parse HEAD)" = "$EXPECTED_SHA"')
assert 'python -B -m unittest discover -s tests -v' in blocks['store-review-access']
assert 'continue-on-error:' not in s
print('local CI configuration contract checks passed (not hosted CI)')
