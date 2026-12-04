# ADR 0003: Deterministic rules plus an interpretable model first

**Status:** proposed, awaiting product-owner approval.

**Decision.** High and critical alerts require a broken safety-envelope rule. The learned model is a standardized logistic regression whose score decomposes into per-feature contributions, used as supporting evidence. Deeper models are added only if validation shows a gap the simple model cannot close.

**Why.** Engineers and reviewers can check a rule and a linear score by hand. This keeps model risk low in the first release and makes validation evidence clearer.

**Consequences.** Subtle attacks that stay inside the envelope can only reach medium severity. That is a deliberate trade-off to revisit with pilot data.
