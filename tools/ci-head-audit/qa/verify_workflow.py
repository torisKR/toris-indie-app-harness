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
# Guard the reviewed quick-demo path against an OS-only or silent no-test change.
# This is a static configuration contract; the hosted jobs must still execute
# the actual Python tests and built CLI on each of the three platforms.
def matrix_lines(job):
    lines = job.splitlines()
    indices = [i for i, line in enumerate(lines) if line == '      matrix:']
    assert len(indices) == 1, 'expected one reviewed matrix'
    result = []
    for line in lines[indices[0] + 1:]:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if not line.startswith('        '):
            break
        result.append(line)
    return result

os_matrix = '        os: [ubuntu-latest, macos-latest, windows-latest]'
assert matrix_lines(blocks['rust-cli']) == [
    os_matrix,
    '        crate: [manifest-core, release-matrix, transfer-audit, store-notice-audit, play-fee-audit, reward-guard, impact-plan, ci-head-audit]',
], 'all 24 reviewed Rust matrix job names are required'
assert matrix_lines(blocks['store-review-access']) == [os_matrix], 'all three store review OS jobs are required'
rust_steps = re.split(r'^      - ', blocks['rust-cli'], flags=re.M)[1:]

def unique_rust_step(header):
    matches = [i for i, step in enumerate(rust_steps) if step.splitlines()[0].startswith(header)]
    assert len(matches) == 1, f'expected one rust step: {header}'
    return matches[0], rust_steps[matches[0]].rstrip().splitlines()

build_index, build = unique_rust_step('name: Build')
setup_index, setup = unique_rust_step('uses: actions/setup-python@')
smoke_index, smoke = unique_rust_step('name: Quick demo unit tests and actual release binary smoke test')
assert build_index < setup_index < smoke_index, 'quick demo must follow the release build'
assert build == [
    'name: Build',
    '        working-directory: "tools/${{ matrix.crate }}"',
    '        run: cargo +1.101.0 build --offline --release --locked',
], 'quick demo must use the checked-out, locked release build'
assert setup == [
    'uses: actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1 # v6 pinned',
    "        if: matrix.crate == 'release-matrix'",
    '        with:',
    "          python-version: '3.12'",
], 'quick demo needs pinned Python on every release-matrix OS'
assert smoke == [
    'name: Quick demo unit tests and actual release binary smoke test',
    "        if: matrix.crate == 'release-matrix'",
    '        working-directory: tools/release-matrix',
    '        shell: bash',
    '        run: |',
    """          python -B -c 'import sys, unittest; suite=unittest.defaultTestLoader.discover("tests", pattern="test_quick_demo.py"); count=suite.countTestCases(); print(f"Quick demo cases: {count}"); sys.exit(1 if count < 1 else (0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1))'""",
    "          suffix=''",
    '''          if [[ "$RUNNER_OS" == Windows ]]; then suffix='.exe'; fi''',
    '          python -B scripts/quick_demo.py --binary "./target/release/release-matrix${suffix}"',
    '          cd ../..',
    '          CARGO_NET_OFFLINE=true python -B tools/release-matrix/scripts/quick_demo.py',
], 'quick demo must run nonempty tests and both executable and README paths on every release-matrix OS'
print('local CI configuration contract checks passed (not hosted CI)')
