# Official recommendation validator fixtures

These are synthetic, sanitized examples for the Harness execution validator.
They are **not** an Android or Harmony business implementation, recorded network
traffic, an installed HAP, or evidence of a real-device pass. The test suite
materializes them in a temporary artifact root and explicitly uses
`contract_executed`. Device validation tests use isolated synthetic receipts to
exercise rejection rules; they do not claim a connected device was used.

`scenarios.json` is a reusable scenario fragment. A run must bind each scenario to
its actual parity ids, source evidence ids, source file hashes, required execution
kind, and a hash-bound fixture artifact before execution. The official endpoint
identity and page sizes occur only in these feature-specific examples; the
validator contains no application-specific constants.

Coverage includes fresh startup, a cached last page, a disabled switch, asynchronous
two-image previews, an omitted optional array, preview versus full-category query
parameters, page-two data, final-consumer delivery, JSON conflict precedence, and
malformed JSON fallback. The expected merge behavior is a fixture assumption that
must be replaced with source-confirmed semantics for another migration.
