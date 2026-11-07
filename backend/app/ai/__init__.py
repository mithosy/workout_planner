"""Optional AI reranking (issue #4): one provider adapter, strict structured output, and the
same deterministic post-validation as the rules planner. The model only orders already-feasible
catalog ids; it can never add an exercise or bypass a rule."""
