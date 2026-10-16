# Readiness verification — 16 October 2026

Backend changes are deployed to the existing host, and the frontend was published to the existing Vercel project after normal CLI reauthentication. GitHub connection is implemented but intentionally left unconfigured at the user’s request; live private-repository authorization is deferred.

## Real hosted workflows

A dedicated readiness account imported three public repositories through the existing hosted frontend API proxy. The imported projects are retained as `readiness-click`, `readiness-p-limit`, and `readiness-pathe` for inspection. Test credentials are stored owner-only outside Git.

| Repository | Import | Files | Functions | Graph | Search | Chat | Report |
| --- | --- | ---: | ---: | --- | --- | --- | --- |
| click | succeeded | 90 | 1265 | 200 | 200 | 200 | 200 |
| p-limit | succeeded | 6 | 182 | 200 | 200 | 200 | 200 |
| pathe | succeeded | 12 | 181 | 200 | 200 | 200 | 200 |

Click initially failed with duplicate persistent symbol IDs for repeated definitions. The analyzer now retains separate source identities for overloaded/redefined symbols. Python method calls now resolve within class or explicit import scope instead of guessing across unrelated definitions. Both defects have regression tests.

Large imports initially waited for every embedding batch before the project became available. The worker now reports source ingestion complete after persistence; graph and keyword search are usable while semantic indexing prepares. Unexpected indexing failures record a separate operational event and preserve successful source ingestion.

## Source and explanation evaluation

Pinned source revisions and selected symbol/call/impact/retrieval checks passed for all three repositories, including database roundtrips. This is a small regression suite, not a broad accuracy benchmark. Click has incomplete Python coverage on the current Python 3.9 host: `src/click/utils.py` uses `match` syntax. The skipped file is reported explicitly. Python 3.10+ is needed for that syntax.

Three live generated explanations passed response-schema and citation-ID validation. The existing NVIDIA model also returned `supported` for all three under the source-faithfulness rubric. Answering and judging used the same configured model, so these are smoke checks with correlated evaluator errors, not independently established correctness. Costs were not supplied and remain unknown. The confidence gate is disabled; no JEV service account or locally calibrated policy is configured.

The evaluation design follows the calibration-and-escalation procedure in [JEV-as-a-Judge](https://arxiv.org/html/2609.26550v5), using the existing provider layer. It retains invalid verdicts, abstentions, latency and usage, requires a dedicated human-labeled calibration set, and prevents calibration case IDs from appearing in held-out runs. See [EVALUATION.md](EVALUATION.md).

## Automated verification

118 backend tests passed. The frontend production build and type checks passed. Desktop/mobile browser checks passed for the new controls, both locally and against the hosted app. After dependency updates, architecture generation, saved viewer access, source inspection, graph filtering and Mermaid export passed browser regression checks. GitHub Actions now runs backend tests, pinned repository evaluation, and the frontend build on pushes and pull requests.

## Recovery and monitoring

- The current SQLite database passed online backup, integrity checking, isolated restoration, and logical schema/data/hash comparison.
- The daily systemd backup timer is enabled. Its service completed successfully and retains 14 days of generated local backups. Schedule: 03:00–03:05 Asia/Kolkata.
- Queue claims, failure isolation, interrupted-job recovery, late-worker fencing, and retry behavior have regression coverage.
- Safe incident IDs and administrator-only operational events passed request-level tests; raw exception values are not returned.
- Off-host backup storage and external alert delivery still require destinations. Local backups alone do not protect against host loss.

## GitHub connection validation

Local backend tests cover PKCE/state replay and account/session isolation, encrypted storage, refresh-token rotation, disconnect, private-repository sharing consent, account-scoped retries, and clone credential isolation. Desktop and mobile browser checks at 1440px and 390px cover repository selection, consent, failed-import retry controls, settings, and overflow. Live GitHub authorization is intentionally deferred; public imports remain available. [GitHub App setup](GITHUB_SETUP.md) is retained for a future activation.

## Dependency audit

The deployment surfaced existing npm advisories. Compatible dependency updates, a targeted PostCSS override, and removal of the unused Mermaid browser package remove the runtime audit findings. Graphs use React Flow; Mermaid text export does not require that package. The remaining high entries belong to the development-only ESLint / fast-glob / micromatch / braces chain; the [braces advisory](https://github.com/advisories/GHSA-vfj7-8cjw-p6xm) lists no patched version. The production runtime audit is clean; this is not a claim that the entire development dependency tree is vulnerability-free.

## Deployment limits

Backend service and backup timer are active. Frontend build and local browser checks passed, and Vercel production deployment succeeded after normal reauthentication. GitHub activation is deferred. Off-host backup storage, external alert destinations and human-labeled judge calibration remain separate operational configuration work.
