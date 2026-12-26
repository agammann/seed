# Seed

Seed makes a smaller local JSON or CSV fixture for a failure you can check with a trusted test. It retains only selected fields, replaces selected values with consistent tokens, and tries removing records one at a time. It writes the resulting fixture and a review receipt. Seed requires Python 3.10 or newer and uses only the standard library.

[Two fictional records](examples/input.json) shrink to one.

```json
[{"bug":"yes","id":"seed_2"}]
```

**[Shrink the failing fixture](https://project-demos.alx21.chatgpt.site/seed/)** · [Demo source](https://github.com/agammann/seed/blob/main/docs/try-it.html)

The secret is gone, the ID is replaced and the [same test](examples/oracle.py) still fails with exit code **7**. Review the fixture before sharing it.

## Try the synthetic example

```sh
python seed.py --trust-oracle examples/input.json examples/policy.json output -- python examples/oracle.py '{input}'
python -m unittest -v
```

Run from this directory and choose an unused output directory. In Windows Command Prompt, use `"{input}"`. The bundled example uses fictional values. You should see one retained row in `output/fixture.json` and a `REVIEW_REQUIRED` receipt in `output/receipt.json`. Seed prints both paths to stderr for review before sharing. Stdout contains only the JSON receipt.

The demo deliberately preserves a failing test. `examples/oracle.py` exits with code 7 if any row has `"bug": "yes"` and 0 otherwise. The policy keeps `bug`, replaces `id` with a token and drops `secret`. Seed can discard the `"no"` row, but removing the `"yes"` row would make the test pass.

Run `python examples/oracle.py output/fixture.json` to replay the failure. Expect a silent exit with code 7, matching `failure_exit_code` in the receipt. Seed itself exits successfully when it writes the reduced example. `REVIEW_REQUIRED` means you still need to check the data for sensitive details.

## Policy and oracle

Every JSON object in the policy and input must have unique keys. Seed rejects duplicates before running the oracle. It also rejects nonfinite JSON numbers and decimals whose numeric value would change when written back to JSON. For example, `0.1` is accepted, but `9007199254740993.0` and `1e-400` are rejected.

Set each field in the policy's `fields` object to `keep` or `replace`. Seed drops fields absent from the list. Replacement assigns equal values the same synthetic token within a field. Optional `relationships` lists groups of replacement fields that use the same tokens. Check any foreign-key relationships, type requirements, inequality or format constraints your test depends on.

Use `--trust-oracle` only with a local test you trust. Seed runs it repeatedly without a shell and replaces one standalone `{input}` argument with a local temporary path. The test should return a distinct positive exit code for the intended failure and zero when the test passes. Seed checks the same original file bytes twice after detecting a failure. It compares the transformed fixture and each reduction trial against that baseline, then rechecks the exact output bytes. It uses only the exit code and discards the test's stdout and stderr. Similar exit codes, unrelated exceptions and intermittent failures can give false evidence.

`--timeout` bounds each invocation and `--budget` bounds the number of invocations. Seed leaves subprocess descendants and other side effects to your own isolation. Its temporary directory normally cleans up automatically. Interrupted runs or backups can retain copies of the original input.

## Inputs and review

Use UTF-8 JSON with a top-level list of flat objects, or UTF-8 CSV with a header of unique, nonempty field names. File extensions are case-insensitive. The reduced file is always named `fixture.json` or `fixture.csv`. Choose an output location separate from the input and repository. Greedy removal works within the configured budget and can leave a fixture larger than the smallest possible result.

Each CSV record must have exactly as many fields as the header, so write `yes,x,` for an empty third field.

**Field replacement offers no anonymization guarantee.** Kept fields, token patterns, relationships and the failure itself can disclose private facts. The receipt includes input and output counts, the failure code, and a fixture hash. Review both files before sharing them.

## Positioning

[Picire](https://github.com/renatahodovan/picire) provides delta debugging; [Hypothesis](https://github.com/HypothesisWorks/hypothesis) provides property-based generation and shrinking; [Tonic Structural](https://www.tonic.ai/products/tonic-structural) provides data masking and relationship preservation. Seed combines a small local field policy and a single trusted failure oracle with a review receipt. It does not incorporate those projects or claim that this combination is unique. Its simple greedy reducer is deliberately not a replacement for Picire.

Original code is MIT licensed. No third-party code is included.
