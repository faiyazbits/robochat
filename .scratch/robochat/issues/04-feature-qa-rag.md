# Feature Q&A over docs (RAG) with DeepSeek

Status: ready-for-agent
Type: AFK

## Parent

`.scratch/robochat/PRD.md`

## What to build

The first real intelligence: answer questions *about* Robogebra features grounded in the product
docs. An ingestion step performs **semantic chunking** of `docs/*.pdf` and indexes the chunks with
metadata (source doc, feature, section) into **Qdrant**, using the local `bge-m3` embeddings
service. A Feature-Q&A path retrieves relevant chunks and has **DeepSeek `deepseek-chat`** (behind
an LLM-provider abstraction) generate a grounded answer streamed over SSE. The widget surfaces a
"retrieving" agent-state while retrieval runs, then renders the streamed answer.

Wire **Langfuse** tracing so the retrieval + generation appear as a trace.

## Acceptance criteria

- [ ] Re-runnable ingestion semantic-chunks `docs/*.pdf` and populates a Qdrant RAG collection with metadata
- [ ] DeepSeek accessed through a provider abstraction (fallback-swappable); `deepseek-reasoner` not used
- [ ] Asking a feature question (e.g. "How does Edit and Explore work?") streams a grounded answer
- [ ] Widget shows a retrieval/agent-state indicator before the answer streams
- [ ] Each Q&A produces a Langfuse trace (retrieval + generation, tokens, latency)
- [ ] Endpoint + graph tests assert the Q&A path streams an answer using a deterministic fake LLM + stubbed retriever

## Blocked by

- `03-angular-bubble-widget`
