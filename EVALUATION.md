# Repository evaluation

The suite pins Click (Python), p-limit (JavaScript), and pathe (TypeScript) to exact commits in `evals/repositories.json`. It checks selected source-reviewed symbols and calls, reverse impact, graph endpoints, source spans, retrieval hit at eight, and a database persistence roundtrip. This small suite is a regression gate, not an estimate of general extraction accuracy. Repository code and dependencies are never executed.

```bash
python scripts/fetch_eval_sources.py /tmp/eval-repositories
repo-intel evaluate --checkout-root /tmp/eval-repositories --output /tmp/evaluation.json
```

Reports distinguish deterministic passes from semantic quality, which is unevaluated unless live inference and a judge are requested. Parser warnings retain incomplete coverage. Python uses the host AST parser: Python 3.9 cannot parse `match` statements; deploy Python 3.10+ for those files. The current host skips Click's `src/click/utils.py` with an explicit coverage warning. An overall deterministic pass means the selected assertions pass, not that every repository file was understood.

## Explanation evaluation

```bash
repo-intel evaluate --checkout-root /tmp/eval-repositories \
  --output /tmp/live-evaluation.json --live-ai --judge-model <registered-model-id>
```

Evaluation uses an isolated database, preserving configured provider/model choices without persisting benchmark projects into the workspace. Live runs may send source excerpts to configured providers and incur their normal usage. Reports and outputs are owner-readable only. Actual answer/model, prompt and rubric versions, evidence locations, schema validity, judge verdict/distribution, latency, token usage and supplied cost are retained. Unknown cost stays unknown. Inspect judgments against the actual source; an AI judge's acceptance is not human ground truth.

The rubric checks every material claim against supplied evidence and separates `supported`, `unsupported`, and `insufficient`. Citation-ID validity is only a structural check. Code execution correctness, dynamic dispatch and runtime claims require stronger evidence or human review. Reference-free prose is not automatically approved. Insufficient or invalid judgments require human review.

## Confidence-based escalation

The cascade follows the locally calibrated routing procedure in [JEV-as-a-Judge, section 8](https://arxiv.org/html/2609.26550v5#S8). This implementation uses the existing model provider boundary; it is not an integration with the hosted JEV service and does not claim its reported efficiency.

Start with at least 100 independent, human-labeled calibration examples per workload. Run both chosen judges on those examples. Each JSON record contains:

```json
{"case_id":"repository-question-id","split":"calibration","workload":"source_faithfulness","expected_label":"supported","fast":{"verdict":"supported","probabilities":{"supported":0.95,"unsupported":0.03,"insufficient":0.02}},"strong":{"verdict":"supported","probabilities":{"supported":0.98,"unsupported":0.01,"insufficient":0.01}}}
```

```bash
repo-intel calibrate-judge /private/calibration.json \
  --fast-model <registered-fast-id> --strong-model <registered-strong-id> \
  --output /private/frozen-policy.json
repo-intel evaluate --checkout-root /tmp/eval-repositories --live-ai \
  --judge-model <registered-strong-id> --fast-judge-model <registered-fast-id> \
  --policy /private/frozen-policy.json --output /private/heldout-evaluation.json
```

The gate uses the maximum label probability. It chooses the most permissive threshold on a fixed grid whose one-sided 95% lower bound on paired accuracy difference stays within two percentage points of the fallback. Ties favor the stricter gate. Missing local labels, an invalid distribution, an unmatched policy, or no qualifying threshold routes to the fallback. Calibration IDs cannot appear in the held-out run. Keep repositories and related questions together when splitting data, and repeat calibration when models, prompts, providers or workload change.

No fast gate is enabled by default. The three repository questions do not supply enough human labels to calibrate one. A distinct, capable fallback and held-out human review are required before relying on automatic routing. The paper's proposed protocol motivates the design; its benchmark results do not establish performance on our source-code workload.
