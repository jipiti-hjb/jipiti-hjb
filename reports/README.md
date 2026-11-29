`reports/eval_report.json` and `reports/train_eval_report.json` are historical artifacts of the
retired single-call pipeline on the old 400/100 train-test split. ADR-0005 cites the 46%
single-call accuracy from these files. Their `triage_distribution` is all `Unknown` because that
run predates the field-name fix in `scripts/evaluate_cases.py`, and they are not metrics for the
current two-stage pipeline; regenerate with `--split BLIND` after a real assessment run.
