# Heuristics Registry

Single-source table of every numeric threshold used by the interviewer and ranker.

| Name | Raw Signal | Threshold | Effect | Origin |
| --- | --- | --- | --- | --- |
| `bulk_first_commit_share` | first commit added lines divided by total added lines on main | `0.9` | flags single bulk commit shape and triggers design-decision probe; never decides verdict | picked from observing 6 samples (candidate_05 sprint-board 0.997), not tuned for accuracy |
| `generic_overlap` | project-specific identifier/alias overlap ratio of an extracted claim | `0.15` | marks claim generic when below threshold and generic phrases match; favours vague over wrong | design choice, not calibrated (to favour vague over wrong and protect terse/non-native authors) |
| `interval_gap` | overlap between adjacent candidates' [lower, upper] score intervals | `0.0` | marks adjacent pair as order uncertain when score intervals overlap | conservative design choice so missing/null evidence surfaces rank uncertainty |
| `late_docstring_commit` | maximum share of comment/docstring-only lines added in a non-initial commit | `0.5` | records neutral history shape finding; never decides verdict | picked from observing 6 samples (candidate_04 jotter-api), not tuned for accuracy |
| `level_credit` | strong answers (or strong+partial on distinct facts) at level L and scored turns in area | `2` | credits level L only with >=2 strong (or 1 strong + 1 partial on distinct facts) and >=2 scored turns | conservative design choice to avoid single-turn over-rating |
| `project_unique_specificity` | count of project-unique identifiers, file paths, commit SHAs, real numbers, or rare IDF domain tokens/phrases in claim | `1` | blocks any claim with zero project-unique tokens from becoming supported in Stage A or Stage B | design choice, not calibrated (prevents generic engineering phrases from earning Author) |
| `rank_weights` | weighted combination of job_fit, verified ownership strength, and depth levels | `0.55 / 0.30 / 0.15` | computes expected rank score and [lower, upper] uncertainty bounds | design choice prioritizing role fit and verified ownership over raw depth |
| `readme_trivia_overlap` | token overlap between question answer-key concepts and single README line | `0.85` | rejects non-opening questions answerable directly by quoting one README line | design choice enforcing AI-resistant non-README question grounding |
| `relevance_weights` | job requirement weights (must_have vs nice_to_have) | `3 vs 1` | determines project relevance ordering and job_fit prioritization | design choice weighting mandatory requirements 3x over nice-to-have |
| `semantic_match` | Stage B semantic similarity between answer claim and answer-key gloss | `0.38` | promotes paraphrased claim to supported when cited fact exists; never creates contradictions | design choice, not calibrated (empirically checked against hand-authored golden set; never tuned on synthetic personas) |
| `stop_min_questions` | total questions asked in interview | `4` | earliest turn at which ai_only mode may stop unless repo set is trivial | design choice to ensure multi-project and ladder coverage before stopping |
| `strong_answer_claims` | supported specific claims count and fraction of key items covered | `2 claims and 0.60 key coverage` | assigns strong turn rating when both thresholds are met on a grounded question | conservative design choice requiring multiple grounded facts for strong rating |
| `team_shape` | distinct committer count on main (count only, no names) | `2` | marks team shape, tags full-project scope claims as overclaim_risk, and schedules claimed-part ownership probe | conservative design choice: 2+ committers means code cannot be assumed solo-authored |
