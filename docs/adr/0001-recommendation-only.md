# ADR 0001: Recommendation-only, enforced in code

**Status:** proposed, awaiting product-owner approval.

**Decision.** PAF-CPS contains no equipment write path. Mitigations exist only as twin simulations and as human-recorded actions. `settings.control_actions_enabled` is a constant `False`; an acceptance test fails if any module references an industrial-protocol write library.

**Why.** A cyber response can itself cause physical harm. Human authorization under site procedures is the safety boundary, and the system's evidentiary value depends on that boundary being verifiable.

**Consequences.** Response time depends on people; the twin and case workflow exist to make that decision faster and better documented.
