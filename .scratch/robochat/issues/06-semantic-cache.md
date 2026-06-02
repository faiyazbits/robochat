# Semantic cache for the Q&A path

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

Make repeated/similar feature questions feel instant by caching **only the read-only Feature-Q&A
answers**. Cache entries are keyed by query-embedding similarity (threshold-gated, with a TTL) and
stored in a dedicated **Qdrant** collection. On a hit, the cached answer is **replayed as streamed
tokens** so the UX is identical to a fresh answer, and a `cache_hit` event lets the widget show a
cache-hit indicator. Stateful flows (issue/feedback/feature-request) are never cached.

## Acceptance criteria

- [ ] A repeated/paraphrased feature question returns from cache without a fresh LLM generation
- [ ] Cache hits emit a `cache_hit` event and replay the answer as streamed tokens
- [ ] Similarity threshold and TTL are enforced; below-threshold queries miss and generate fresh
- [ ] Only the Q&A path is cached; collection flows bypass the cache entirely
- [ ] Tests assert hit (replayed stream + `cache_hit`) and miss (fresh generation) behavior

## Blocked by

- `04-feature-qa-rag`
