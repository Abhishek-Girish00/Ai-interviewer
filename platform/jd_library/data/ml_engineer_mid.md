# Machine Learning Engineer

## About the role

Build deterministic offline inference pipelines, semantic scoring utilities, and evaluation suites.

## Requirements

Must have:

- Python and numerical code: you build clean inference wrappers in Python and NumPy.
- Model packaging: you run local quantized or ONNX models offline with integrity hash verification.
- Evaluation discipline: you measure false positive/false negative rates on golden sets without tuning on leaks.
- Fallback paths: you degrade gracefully to rule-based logic when model runtime is disabled.
- Testing: you test determinism, latency bounds, and edge inputs via automated suites.

Nice to have:

- Subprocess memory budgeting and worker concurrency sizing.
- Tokenizer batching and embedding caching for low-latency search.
- Fairness counterfactual testing across protected attributes.
