"""
A deterministic, keyless chat model used to exercise the adapter's wiring.

`--model stub` runs the entire LangGraph pipeline - collect, classify, review,
assemble, finalize, validate - with no API key and no network. It answers from
crude rules over the prompt text, so it proves the plumbing, the schemas and the
orchestrator hand-off work.

It is NOT an audit. It cannot classify a page or judge a sentence, and the two
findings it can raise are the ones a regex could already have found. Any real run
uses `--model anthropic:...` or `--model openai:...`. The adapter's own test suite
uses this model, which is why the test needs no credentials.
"""
import json
import re
from typing import Any, List, Optional

from langchain_core.language_models.chat_models import SimpleChatModel
from langchain_core.messages import BaseMessage

URL_RE = re.compile(r'"url":\s*"([^"]+)"')
EXCERPT_EMPTY_RE = re.compile(
    r'"(served_text_excerpt|above_fold_text|excerpt)":\s*""')
# Anchored on the header render_task() writes, NOT on the task name appearing
# anywhere in the prompt: the system prompt is the adjudication protocol, which
# names every task type in its own documentation. Matching loose keywords made
# every task look like a page-type classification.
TASK_TYPE_RE = re.compile(r"^TASK TYPE:\s*(\S+)\s*$", re.M)
# Only the keys the renderer explicitly offers - not every "finding_key" string
# that happens to appear in a task's `emit` hint.
GATE_KEYS_RE = re.compile(r"^GATE KEYS YOU MAY RETURN:\s*(.+)$", re.M)


def _classify(url: str) -> dict:
    """Deliberately shallow: URL-pattern classification is exactly what the real
    protocol forbids, and it is all a model with no comprehension can do."""
    u = url.rstrip("/").lower()
    if re.search(r"/(pricing|plans|packages)$", u):
        return {"type": "pricing", "commercial_importance": "high"}
    if re.search(r"/(products?|shop|store)(/|$)", u):
        return {"type": "product", "commercial_importance": "high"}
    if re.search(r"/(contact|get-in-touch)$", u):
        return {"type": "contact", "commercial_importance": "high"}
    if re.search(r"/about$", u):
        return {"type": "about", "commercial_importance": "medium"}
    if re.search(r"/(blog|news|articles?)/", u):
        return {"type": "article", "commercial_importance": "low"}
    if re.search(r"/(privacy|terms|legal|cookie)", u):
        return {"type": "legal", "commercial_importance": "low"}
    if re.match(r"^https?://[^/]+$", u):
        return {"type": "homepage", "commercial_importance": "high"}
    return {"type": "other", "commercial_importance": "medium"}


class StubChatModel(SimpleChatModel):
    """Returns schema-shaped JSON derived from the prompt, never from a network."""

    @property
    def _llm_type(self) -> str:
        return "brand-audit-stub"

    def _call(self, messages: List[BaseMessage], stop: Optional[List[str]] = None,
              run_manager: Any = None, **kwargs: Any) -> str:
        text = "\n".join(
            m.content if isinstance(m.content, str) else json.dumps(m.content)
            for m in messages
        )

        m = TASK_TYPE_RE.search(text)
        task_type = m.group(1) if m else ""

        if task_type == "page_type_classification":
            urls, seen = {}, set()
            for u in URL_RE.findall(text):
                if u.startswith("http") and u not in seen:
                    seen.add(u)
                    urls[u] = _classify(u)
            return json.dumps({"page_types": urls})

        # Gate decisions: confirm nothing it cannot see. The stub only confirms
        # gates whose finding evidence is present in the prompt, and says so.
        gate_decisions = {}
        offered = GATE_KEYS_RE.search(text)
        for key in [k.strip() for k in (offered.group(1).split(",") if offered else [])
                    if k.strip()]:
            gate_decisions[key] = {
                "confirmed": False,
                "note": "stub model: no judgement available, gate left unconfirmed "
                        "so the finding is reported as provisional rather than "
                        "asserted",
            }

        findings = []
        if task_type == "quotability_review" and EXCERPT_EMPTY_RE.search(text):
            url = next((u for u in URL_RE.findall(text) if u.startswith("http")), None)
            findings.append({
                "key": "facts-not-stated-plainly",
                "title": "Served text contains no statement of what the page is",
                "severity_base": "medium",
                "category": "discoverability",
                "mechanism": "B",
                "evidence": "The served_text_excerpt supplied for this page is "
                            "empty, so there is no sentence a retrieval agent "
                            "could quote.",
                "affected_urls": [url] if url else [],
                "confidence": "medium",
                "suggested_action": {
                    "summary": "Server-render a one-sentence description of the "
                               "page into the HTML.",
                    "priority": "medium",
                    "details": "",
                    "verification": "curl the URL and confirm the sentence is in "
                                    "the raw response.",
                },
            })

        if task_type == "journey_review":
            # A deliberate wiring probe: an ungrounded finding citing a URL that
            # was never crawled. The orchestrator must reject it and record the
            # rejection, which proves the adapter cannot bypass the grounding
            # enforcement that protects the report.
            findings.append({
                "key": "stub-grounding-probe",
                "title": "Ungrounded finding emitted by the stub model on purpose",
                "severity_base": "high",
                "category": "trust",
                "mechanism": "D",
                "evidence": "This finding cites a URL that was never crawled. If it "
                            "appears in a report, the orchestrator's grounding check "
                            "has stopped working.",
                "affected_urls": ["https://never-crawled.invalid/probe"],
                "confidence": "low",
                "suggested_action": {"summary": "Ignore: this is a test probe.",
                                     "priority": "low", "details": "",
                                     "verification": ""},
            })

        return json.dumps({
            "findings": findings,
            "gate_decisions": gate_decisions,
            "proactive": [],
            "notes": "produced by the stub model; not a substantive review",
        })
