# Review of the six suggested pipeline changes

Scope: the legacy `src/core` and `src/plugins` pipeline cited by the imported repository. The running application uses the separate `src/repo_intelligence` implementation. This review does not apply the suggested legacy changes.

| Suggestion | Verdict | Source finding |
| --- | --- | --- |
| 1. Deduplicate imported modules | Valid | `core/metadata_engine/traceability_builder.py:79` always appends a node. Reprocessing an import creates another module node with the same ID. Deduplication belongs in the shared node insertion function. |
| 2. Handle file/JSON errors | Valid | `traceability_builder.py:34` opens and decodes JSON without handling missing files, invalid JSON, or schema errors. A malformed document raises `JSONDecodeError`. A skipped file must be reported as incomplete coverage rather than silently ignored. |
| 3. Include other files' calls in each file summary | Misdiagnosed | `core/semantic_engine/semantic_index_builder.py:61` intentionally selects outgoing calls from the current file. A target in another file is already included. Adding all callers would mix unrelated files; incoming callers should have a separate field. There is a real boundary bug: the prefix check also matches `a.pyx` when summarizing `a.py`. More importantly, the supplied traceability builder emits no `CALLS` edges at all. |
| 4. Add more AST node types | Partly valid | Assignment metadata is not captured. However, Tree-sitter Python represents `async def` as `function_definition` with an optional `async` token, so the claim that async functions are necessarily ignored is incorrect. The current extractor also recursively visits all child nodes. A separate issue is that class methods can be counted again as functions during that recursive walk. |
| 5. Parse imports structurally | Valid | `plugins/python/python_ast_extractor.py:95` stores the whole import statement. Module names, imported symbols, aliases, and relative-import levels should be separate fields. Trimming whitespace alone would not solve this. |
| 6. Remove the unused calls list | Incorrect | `core/ast_engine/ast_builder.py:34` delegates to `PythonASTExtractor.extract`; its `_walk` method at line 28 appends parsed calls to that same list. A focused invocation populated it with a call record. Removing it would discard working data. |

The async grammar behavior is visible in the [official Tree-sitter Python grammar](https://github.com/tree-sitter/tree-sitter-python/blob/master/grammar.js#L379). The Python grammar package is not installed in this application's environment, so this review does not claim a full runtime execution of the legacy parser.

Verification: focused in-memory invocations reproduced duplicate nodes, uncaught malformed JSON, the filename-prefix collision, and successful population of `data['calls']`. No repository code was executed and no legacy pipeline source was changed.
