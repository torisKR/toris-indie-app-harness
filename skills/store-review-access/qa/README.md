# Reproduce the checklist checks

From this skill's directory, using Python 3.9+ and a trusted, writable local directory:

```sh
python -B -m unittest discover -s tests -v
python -B qa/acceptance.py scripts/check_evidence.py --report /tmp/review-access-qa.json --jobs 4
python -B qa/security_suite.py scripts/check_evidence.py
```

The independent probes execute the checker as a subprocess using original, harmless synthetic JSON. The acceptance runner uses a fixed seed and an independent expected-result model; the adversarial runner probes the strict schema, filesystem boundaries and output redaction. They do not import the implementation. They create temporary local files; the Linux-only extended probes may check optional OS capabilities like FIFOs, UNIX sockets and concurrent final-path replacement. Capability exclusions are not passes. Do not use real evidence or a connected store, and do not run these tests on untrusted or production directories.

The unit suite is configured for Linux, macOS and Windows in the proposed workflow. The extended suites are configured for Linux. No hosted execution or actual native macOS/Windows result is implied by this configuration. See the top-level verification record for the exact tested version and results.
