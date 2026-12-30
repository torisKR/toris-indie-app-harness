# ci-head-audit independent acceptance

This is a standard-library-only *black-box* Python suite. It derives the expected status and each required check verdict from an independently aggregated set of synthetic records, not from Rust source, fixture outputs, GitHub responses, or observed program output. It uses a fixed seed (0xC1A06) and compares actual JSON key sets, nested value types, ordering of required checks, exact values, and process exit code. Check IDs in synthetic snapshots are deliberately shuffled, so a last ID rule cannot pass a rerun collision. For successful parses it rejects unexpected stderr and unrelated observation content in stdout. Invalid input must exit 2 and produce no pass JSON; a parser diagnostic need not be a particular phrase. It hashes the input after each run to detect mutation.

Run:

    python3 acceptance.py /path/to/release/ci-head-audit --report /path/to/output.json

Coverage:
- All specified status/conclusion pairs and snapshot completeness combinations; state/conclusion consistency.
- Wrong commit/app/context/case, Unicode exact matching, extra observations, stale checks, same context from distinct apps, reruns and ambiguous records, ordered mixed verdicts.
- Missing and unknown keys, duplicate and conflicting fields (including escaped duplicate keys), object/array distinction, exact types, strict integers, SHA constraints, UTF-8/JSON syntax, Unicode, control, invisible/bidi and display-control restrictions, record and input limits, global duplicate IDs.
- Valid 200-byte UTF-8 names, 256 required checks, 10,000 observations, exact/just under/over 4 MiB files, u64 boundary, zero/empty cases.
- Seeded mixed evidence with independent valid and malformed snapshots (600+200 by default), and CLI, file handling, JSON/human modes, FIFO rejection where POSIX available.
- No live repository, authenticated source, merge, review verification, branch protection, workflow execution, platform coverage or source authenticity is implied. A passing local audit is evidence only of the implemented normalization contract given those synthetic inputs.

The suite is intentionally independent of the crate tests. If distributed in the crate, the script may be copied unchanged to qa/acceptance.py; use a separately supplied report path to avoid creating files in the repository.
