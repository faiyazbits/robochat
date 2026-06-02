# Evaluation suite

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

An offline evaluation suite that guards against regressions across the agent's behavior. Curate
labeled datasets per use case (stored as **Langfuse datasets**). Measure RAG quality on the
Feature-Q&A path with **RAGAS** (faithfulness / answer-relevance / context-precision), and use a
**pytest** harness with deterministic assertions for intent routing, guardrail refusal
precision/recall, and tool-argument extraction. Open-ended answer quality is scored via
LLM-as-judge. Results are logged to **Langfuse** so scores can be tracked over time.

## Acceptance criteria

- [ ] Per-use-case labeled datasets exist as Langfuse datasets
- [ ] RAGAS metrics computed for the Q&A path over the dataset
- [ ] pytest assertions cover routing accuracy, guardrail refusals, and tool-arg extraction
- [ ] LLM-as-judge scores open-ended answer quality
- [ ] Eval run logs scores to Langfuse; the suite runs as a single command

## Blocked by

- `07-supervisor-issue-collection-crm`
