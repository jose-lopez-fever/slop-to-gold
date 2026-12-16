# Benchmarks

A benchmark is a PR whose findings are already known, used to check a change to this skill's settings (models, effort, briefs) before relying on it. Rerun the PR with the new setting, then compare against the table. Keep the briefs blind: never tell the lanes what a benchmark is expected to find.

The two benchmarks below come from a private Python repository of scheduled operations jobs. They are anonymized here: the shape of each finding is kept, the names, paths and tickets are not. To use them as real benchmarks, keep a private copy of this file with the actual PR, head SHA and patch id next to each one, or add PRs of your own with known findings.

## Benchmark A: cloud-storage archive adapter (verdict PASS+NOTES)

A new adapter that keeps a monthly report archive in an object store, using the object's generation number as a write precondition so concurrent runs cannot overwrite each other.

| # | Known finding | Kind | Lane that should find it |
|---|---|---|---|
| 1 | The adapter reads the generation from the blob object after the download call, which the client library resets from a response header. Without that header the write has no precondition and silently overwrites. | note (key) | A (mutant on that line survives) or C (library source) |
| 2 | No test reads an existing month and writes it back with the same adapter instance, so a mutant on the generation line survives. | note | A |
| 3 | The store commits an upload and then answers 5xx: the retry hits a precondition failure and the job raises its conflict error saying "nothing was overwritten" when its own write landed. No data loss. | note | C |
| 4 | An object changing between the metadata read and the download raises the library's raw precondition error, not the job's own conflict error. Nothing written. | note | B or C |
| 5 | "Keep dry run on until the bucket is seeded" is enforced by nothing but one config line. | pyramid gap | D |
| 6 | Config holds two optional fields and the domain code picks the adapter; the type checker flags the call site. | pyramid gap | D |
| 7 | The repo's contributor guide says not to mock the client class; the PR's tests hand-roll fakes of it. | pyramid gap | D |
| 8 | The report's paging and rendering modules are unchanged; tests 62 passed, 1 skipped, 94% coverage. | claim | A, B |

### Runs

| Date | Setting | Lane tokens | Longest lane | Found |
|---|---|---|---|---|
| 2026-12-11 | all lanes Fable 5.2, default effort | 553k | 11.1 min | 1-8 |
| 2026-12-11 | Opus 5.5: A medium, B high, C high, D medium | 449k | 4.7 min | 3-8, not 1-2 (A did not mutate the generation line; C saw the header reset and marked it cleared) |
| 2026-12-11 | Opus 5.5 A high, C high, with the two new brief rules (A and C only) | 221k (A 98k, C 123k) | 4.5 min | 2 and 3-4, 8 (A: generation-line mutant survives, with its impact; also no test pins dry run). Not 1: C applied the outside-condition rule to content encoding and dry run, not to the generation header |

One run per setting, so a difference can still be chance. After the second run, lane A moved to high and two brief lines were added (mutate where each safety-critical value is set; a guarantee that depends on an outside condition is a risk, not cleared). The third run shows A at high with the new rule finds the test gap (finding 2), which also exposes the generation line to a reviewer. Finding 1, the header mechanism itself, was found once in three runs (Fable, lane A, by driving the real client with the header removed). Treat it as the hardest item on this benchmark: a setting that finds it is strong, one that finds 2 but not 1 is acceptable.

## Benchmark B: port of an alert-handover job from TypeScript to Python (verdict FAIL)

A scheduled job that, at each on-call shift change, reassigns open alerts to the incoming responder and replies in a chat thread. The PR ports it from a TypeScript workflow to Python.

| # | Known finding | Kind | Lane that should find it |
|---|---|---|---|
| 1 | A dropped connection on one alert's assign stops the loop: the alerts client does not wrap that exception, and the loop catches only the client's own error type. The TypeScript version reassigns the rest. | blocking | B, C |
| 2 | A timed-out chat reply stops the loop: the chat client has no timeout handler. | blocking | B, C |
| 3 | A dropped chat-history lookup reassigns nothing; the PR says it still reassigns every alert. | blocking | B, C |
| 4 | Overlapping runs can move an already handed-over alert again when a shift boundary is missed (gap between schedule layers, transient null). Same in TypeScript. | note (pre-existing, ported) | B |
| 5 | Setting dry run to false in the production config passes every test; an absent or empty dry-run value reads as live. | test gap / pyramid gap | A, C, D |
| 6 | No task timeout or max retries for the job in the repo; the old workflow had a concurrency group and a 10-minute timeout. | pyramid gap | A, C, D |
| 7 | Nothing ties turning dry run off to disabling the old workflow (whose dry run is a separate repository variable). | pyramid gap | D |
| 8 | TypeScript and Python agree on 300 generated cases (plans, assigns, replies, logs); 73 tests, 99% coverage; all 24 TypeScript cases ported. | claim | A, B |

### Runs

| Date | Setting | Lane tokens | Longest lane | Found |
|---|---|---|---|---|
| 2026-12-11 | Opus 5.5: A high, B high, C high, D medium | 574k | 22.7 min (B, 300 differential cases) | 1-8 |
