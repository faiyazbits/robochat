"""Pure node functions for the Feature-Q&A graph.

Nodes take the per-turn state plus a :class:`GraphDeps` injection, do their
work, and return a partial state update. They do *not* emit SSE frames; the
``streaming.bridge`` is the single place that maps graph progress to events.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import ValidationError

from robochat_api.crm.memory import InMemoryCRMAdapter
from robochat_api.crm.models import FeedbackDraft, IssueDraft
from robochat_api.crm.port import CRMPort
from robochat_api.graph.state import IssueToolInvocation, QAState, Scope, UseCase
from robochat_api.llm.classifier import Classifier, LLMClassifier
from robochat_api.llm.provider import (
    ChatMessage,
    LLMProvider,
    ToolCallingProvider,
    ToolSpec,
)
from robochat_api.llm.router import IntentRouter, LLMIntentRouter
from robochat_api.rag.cache import (
    NullSemanticCache,
    QdrantSemanticCache,
    SemanticCache,
)
from robochat_api.rag.retrieve import RetrievedChunk, Retriever

PromptBuilder = Callable[[str, list[RetrievedChunk]], list[ChatMessage]]

# The ``file_issue`` tool definition derives straight from the IssueDraft schema,
# so the model's required fields are exactly the tool's argument contract.
# ``screenshot_keys`` is excluded: it's server-authoritative (filled from the
# uploaded keys on the state), so the LLM never sees or supplies it.
ISSUE_TOOL_SPEC = ToolSpec.from_model(
    "file_issue",
    "File a well-formed product issue once title, description, and area are known.",
    IssueDraft,
    exclude={"screenshot_keys"},
)

# Streamed when the model files an issue with no accompanying text, and the
# fallback clarifying question when the model neither calls the tool nor speaks.
_DEFAULT_CLARIFY = (
    "I can file that as an issue. Could you tell me a bit more — what "
    "feature or part of Robogebra is affected, and what exactly goes wrong?"
)
_ISSUE_SYSTEM_PROMPT = (
    "You are Robogebra's issue-collection agent. Your job is to file a "
    "well-formed product issue using the file_issue tool. An issue is "
    "well-formed only when you know the title, a description, and the area "
    "(which Robogebra feature/part is affected). If any of those required "
    "fields is missing from the user's message, do NOT call the tool — instead "
    "ask one concise clarifying question for the missing information. If you "
    "have enough, call file_issue with your best-structured arguments."
)

# The ``submit_feedback`` tool definition derives straight from FeedbackDraft;
# every field is LLM-suppliable (no server-authoritative fields), so nothing is
# excluded. Only ``message`` is required → it gates "well-formed".
FEEDBACK_TOOL_SPEC = ToolSpec.from_model(
    "submit_feedback",
    "Log a piece of user feedback once you have a usable feedback message.",
    FeedbackDraft,
)

# Streamed when the model submits feedback with no accompanying text, and the
# fallback clarifying question when the model neither calls the tool nor speaks.
_DEFAULT_FEEDBACK_CLARIFY = (
    "I'd love to pass that along. Could you tell me a bit more about your "
    "feedback — what's working well or what you'd like to see improved?"
)
_FEEDBACK_SYSTEM_PROMPT = (
    "You are Robogebra's feedback-collection agent. Your job is to log user "
    "feedback using the submit_feedback tool. Feedback is usable as soon as you "
    "have a clear feedback message in the user's words. If the user's message "
    "has no usable feedback yet, do NOT call the tool — instead ask one concise "
    "clarifying question. If you have enough, call submit_feedback with your "
    "best-structured arguments (inferring sentiment, category, and area when "
    "you can)."
)

# Canned refusals streamed verbatim (per-word) so the bridge consumes them
# exactly like a real answer. The math copy points the user to Robogebra's
# separate in-app AI Assistant.
OFF_TOPIC_REFUSAL = (
    "I'm Robogebra's product-support assistant, so I can only help with "
    "questions about Robogebra's features and how to use them. I can't help "
    "with that one, but I'm happy to answer anything about the product."
)
MATH_TUTORING_REFUSAL = (
    "I'm Robogebra's product-support assistant, so I help with questions about "
    "the product itself rather than solving math problems. For math tutoring, "
    "please use the in-app AI Assistant inside Robogebra — it's built for that. "
    "I'm here if you have any questions about how the product works."
)


class GraphDeps(Protocol):
    """The minimal injection surface the QA graph nodes need.

    ``retriever`` produces chunks, ``provider`` produces a streamed answer,
    ``prompt`` turns (question, chunks) into the chat prompt the provider
    sees, ``classifier`` decides the guardrail scope. Tests swap any of them.
    """

    retriever: Retriever
    provider: LLMProvider
    prompt: PromptBuilder
    classifier: Classifier
    cache: SemanticCache
    router: IntentRouter
    tool_provider: ToolCallingProvider
    crm: CRMPort


def build_grounded_prompt(
    question: str, chunks: list[RetrievedChunk]
) -> list[ChatMessage]:
    """Assemble a grounded chat prompt: a system instruction that demands
    citations and a user turn that pastes the retrieved chunks verbatim.
    """
    if chunks:
        body = "\n\n".join(
            f"[{i + 1}] ({chunk.source_doc}, {chunk.section})\n{chunk.text}"
            for i, chunk in enumerate(chunks)
        )
    else:
        body = "(no context retrieved)"
    return [
        ChatMessage(
            role="system",
            content=(
                "You are a Robogebra product-support assistant. "
                "Answer using ONLY the provided context. Cite the source doc "
                "for every claim. If the context is insufficient, say so."
            ),
        ),
        ChatMessage(
            role="user",
            content=f"Context:\n{body}\n\nQuestion: {question}",
        ),
    ]


@dataclass
class DefaultDeps:
    """Production bindings for the graph dependencies."""

    retriever: Retriever
    provider: LLMProvider
    prompt: PromptBuilder = build_grounded_prompt
    classifier: Classifier = field(default=None)  # type: ignore[assignment]
    cache: SemanticCache = field(default=None)  # type: ignore[assignment]
    router: IntentRouter = field(default=None)  # type: ignore[assignment]
    tool_provider: ToolCallingProvider = field(default=None)  # type: ignore[assignment]
    crm: CRMPort = field(default=None)  # type: ignore[assignment]

    def __post_init__(self) -> None:
        # Default the classifier to one backed by the same provider, so callers
        # passing only retriever/provider keep working.
        if self.classifier is None:
            self.classifier = LLMClassifier(self.provider)
        # Default the cache the same way: a Qdrant-backed cache when enabled,
        # a no-op cache otherwise.
        if self.cache is None:
            from robochat_api.config import get_settings

            settings = get_settings()
            self.cache = (
                QdrantSemanticCache(settings)
                if settings.cache_enabled
                else NullSemanticCache()
            )
        # Default the supervisor router to one backed by the same provider.
        if self.router is None:
            self.router = LLMIntentRouter(self.provider)
        # Default the tool provider to the same provider when it can do tool
        # calls (DeepSeekProvider does); otherwise leave it for the caller.
        if self.tool_provider is None and hasattr(
            self.provider, "complete_with_tools"
        ):
            self.tool_provider = self.provider  # type: ignore[assignment]
        # Default the CRM adapter to in-memory unless Mongo is configured.
        if self.crm is None:
            from robochat_api.config import get_settings

            settings = get_settings()
            if settings.crm_backend == "mongo":
                from robochat_api.crm.mongo import from_settings

                self.crm = from_settings(settings)
            else:
                self.crm = InMemoryCRMAdapter()


def _token_stream(text: str) -> AsyncIterator[str]:
    """Replay ``text`` as word-split token-like pieces, so the bridge consumes
    a canned/cached answer exactly like a real provider stream."""

    async def _stream() -> AsyncIterator[str]:
        words = text.split(" ")
        for i, word in enumerate(words):
            yield word if i == len(words) - 1 else f"{word} "

    return _stream()


async def retrieve_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Embed the question and pull the top-k chunks from Qdrant."""
    question = state["question"]
    chunks = await deps.retriever.search(question)
    return {"chunks": chunks}


async def generate_node(
    state: QAState, *, deps: GraphDeps
) -> dict[str, object]:
    """Build the grounded prompt and ask the provider to stream an answer.

    Wraps the provider stream with write-through: when the stream is fully
    drained the complete answer is written to the semantic cache. Generate is
    only reachable on a cache-miss in-scope turn, so "always store on
    completion" is correct. A client disconnect that leaves the stream
    undrained simply skips the store (we never cache partial answers).
    """
    question = state["question"]
    chunks = state.get("chunks", [])
    messages = deps.prompt(question, chunks)
    inner = deps.provider.stream_chat(messages)
    vector = state.get("query_vector")

    async def _store_on_complete() -> AsyncIterator[str]:
        pieces: list[str] = []
        async for piece in inner:
            pieces.append(piece)
            yield piece
        await deps.cache.store(question, "".join(pieces), vector=vector)

    return {"answer_stream": _store_on_complete(), "final_answer": ""}


async def cache_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Look up the question in the semantic cache.

    On a miss only the computed query vector is stashed (so the write-through
    in :func:`generate_node` reuses it — one embed per cache turn). On a hit the
    cached answer is replayed as a token stream and retrieve+generate are
    short-circuited by the routing.
    """
    lookup = await deps.cache.lookup(state["question"])
    if lookup.hit is None:
        return {"query_vector": lookup.vector}
    return {
        "query_vector": lookup.vector,
        "cache_hit": {"similarity": lookup.hit.similarity},
        "answer_stream": _token_stream(lookup.hit.answer),
        "final_answer": "",
        "chunks": [],
    }


async def guardrail_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Classify the message into a :class:`Scope`; routing reads it downstream."""
    scope = await deps.classifier.classify(state["question"])
    return {"scope": scope}


async def refuse_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Stream a canned refusal for an off-topic or math-tutoring message.

    Mirrors :func:`generate_node`'s shape (an ``answer_stream`` of token-like
    pieces) so the bridge streams it identically to a real answer.
    """
    message = (
        MATH_TUTORING_REFUSAL
        if state.get("scope") == Scope.MATH_TUTORING
        else OFF_TOPIC_REFUSAL
    )
    return {"answer_stream": _token_stream(message), "final_answer": "", "chunks": []}


async def supervisor_node(state: QAState, *, deps: GraphDeps) -> dict[str, object]:
    """Route an in-scope message to a :class:`UseCase`; routing reads it
    downstream. Pure — sets routing only, parallel to :func:`guardrail_node`."""
    use_case = await deps.router.route(state["question"])
    return {"use_case": use_case}


async def collect_issue_node(
    state: QAState, *, deps: GraphDeps
) -> dict[str, object]:
    """Single-turn Issue Collection: either file the issue or ask one
    clarifying question.

    Uses the tool-calling provider to extract a well-formed :class:`IssueDraft`.
    No tool call → stream the model's clarifying question (no CRM write). A
    ``file_issue`` call → validate the args, persist through the CRM port, and
    stream a confirmation. Nodes never emit events; the structured
    ``tool_invocations`` are what the bridge turns into tool events.
    """
    use_case = state.get("use_case", UseCase.ISSUE_COLLECTION)
    messages = [
        ChatMessage(role="system", content=_ISSUE_SYSTEM_PROMPT),
        ChatMessage(role="user", content=state["question"]),
    ]
    turn = await deps.tool_provider.complete_with_tools(
        messages, tools=[ISSUE_TOOL_SPEC]
    )

    call = next(
        (c for c in turn.tool_calls if c.name == "file_issue"), None
    )
    if call is None:
        # Clarifying question: stream the model's text (or a default) and end.
        return {
            "use_case": use_case,
            "answer_stream": _token_stream(turn.text or _DEFAULT_CLARIFY),
            "final_answer": "",
            "tool_invocations": [],
        }

    try:
        draft = IssueDraft.model_validate(call.arguments)
    except ValidationError:
        # The model proposed malformed args; record the failure and ask again.
        retry = (
            "I couldn't file that yet — I'm missing some required details. "
            "Could you give me a clear title, a short description, and which "
            "Robogebra feature or part is affected?"
        )
        return {
            "use_case": use_case,
            "answer_stream": _token_stream(retry),
            "final_answer": "",
            "tool_invocations": [
                IssueToolInvocation(
                    tool="file_issue",
                    args=call.arguments,
                    ok=False,
                    summary="Validation failed",
                )
            ],
        }

    # Screenshot keys are server-authoritative: overwrite whatever the model
    # emitted (it can't — the field is excluded from the tool) with the keys the
    # widget uploaded out-of-band, threaded onto the state by the bridge.
    draft.screenshot_keys = state.get("screenshot_keys", [])

    record = await deps.crm.create_issue(draft, user_id=state["user_id"])
    attachment_note = ""
    if record.screenshot_keys:
        count = len(record.screenshot_keys)
        attachment_note = (
            f" with {count} screenshot{'s' if count != 1 else ''} attached"
        )
    confirmation = (
        f"I've filed your issue '{record.title}' (ref {record.id}){attachment_note}. "
        "Our team will take a look — thanks for the report!"
    )
    return {
        "use_case": use_case,
        "answer_stream": _token_stream(confirmation),
        "final_answer": "",
        "tool_invocations": [
            IssueToolInvocation(
                tool="file_issue",
                args=call.arguments,
                ok=True,
                summary=f"Filed issue {record.id}",
            )
        ],
    }


async def collect_feedback_node(
    state: QAState, *, deps: GraphDeps
) -> dict[str, object]:
    """Single-turn Feedback Collection: either log the feedback or ask one
    clarifying question.

    Mirrors :func:`collect_issue_node`. Uses the tool-calling provider to
    extract a :class:`FeedbackDraft`. No tool call → stream the model's
    clarifying question (no CRM write). A ``submit_feedback`` call → validate the
    args, persist through the CRM port, and stream a confirmation. Feedback is
    text-only (no ``screenshot_keys``). Nodes never emit events; the structured
    ``tool_invocations`` are what the bridge turns into tool events.
    """
    use_case = state.get("use_case", UseCase.FEEDBACK_COLLECTION)
    messages = [
        ChatMessage(role="system", content=_FEEDBACK_SYSTEM_PROMPT),
        ChatMessage(role="user", content=state["question"]),
    ]
    turn = await deps.tool_provider.complete_with_tools(
        messages, tools=[FEEDBACK_TOOL_SPEC]
    )

    call = next(
        (c for c in turn.tool_calls if c.name == "submit_feedback"), None
    )
    if call is None:
        # Clarifying question: stream the model's text (or a default) and end.
        return {
            "use_case": use_case,
            "answer_stream": _token_stream(
                turn.text or _DEFAULT_FEEDBACK_CLARIFY
            ),
            "final_answer": "",
            "tool_invocations": [],
        }

    try:
        draft = FeedbackDraft.model_validate(call.arguments)
    except ValidationError:
        # The model proposed malformed args; record the failure and ask again.
        retry = (
            "I couldn't log that yet — could you share your feedback in a "
            "sentence or two so I can pass it along?"
        )
        return {
            "use_case": use_case,
            "answer_stream": _token_stream(retry),
            "final_answer": "",
            "tool_invocations": [
                IssueToolInvocation(
                    tool="submit_feedback",
                    args=call.arguments,
                    ok=False,
                    summary="Validation failed",
                )
            ],
        }

    record = await deps.crm.create_feedback(draft, user_id=state["user_id"])
    confirmation = (
        f"Thanks for the feedback! I've logged it (ref {record.id})."
    )
    return {
        "use_case": use_case,
        "answer_stream": _token_stream(confirmation),
        "final_answer": "",
        "tool_invocations": [
            IssueToolInvocation(
                tool="submit_feedback",
                args=call.arguments,
                ok=True,
                summary=f"Logged feedback {record.id}",
            )
        ],
    }
