"""
Pydantic mirrors of the marketplace's agent-adjudication contract.

These types exist so a LangChain chain can be *forced* to emit the shape that
`audit-orchestrator/scripts/run_audit.py --phase finalize` already accepts. They
add no new fields and relax nothing: the orchestrator remains the authority and
still rejects any finding that is ungrounded, unsevered or unactionable. The
schema just moves most of those rejections earlier, into the parser, where a
retry can fix them.

Contract source of truth:
  skills/audit-orchestrator/references/agent-adjudication-protocol.md
"""
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

Severity = Literal["critical", "high", "medium", "low"]
Category = Literal["discoverability", "trust", "engagement"]
Mechanism = Literal["A", "B", "C", "D", "E", "F"]
Importance = Literal["high", "medium", "low"]
Confidence = Literal["high", "medium", "low"]

PAGE_TYPES = (
    "homepage", "product", "pricing", "service", "about", "contact", "signup",
    "booking", "location", "case-study", "article", "listing", "docs", "legal",
    "utility", "other",
)
PageTypeName = Literal[
    "homepage", "product", "pricing", "service", "about", "contact", "signup",
    "booking", "location", "case-study", "article", "listing", "docs", "legal",
    "utility", "other",
]


class PageClassification(BaseModel):
    type: PageTypeName
    commercial_importance: Importance = Field(
        description="high = a page a prospective customer needs in order to buy, "
                    "book or make contact. Not the same as 'gets the most traffic'."
    )


class PageTypeAnswer(BaseModel):
    """Answer to the page_type_classification task."""
    page_types: Dict[str, PageClassification] = Field(
        default_factory=dict,
        description="Keyed by the exact URL given in the payload.",
    )


class SuggestedAction(BaseModel):
    summary: str = Field(
        description="The change to make, named concretely. Not a goal."
    )
    priority: Severity
    details: str = ""
    verification: str = Field(
        default="", description="How to confirm the fix landed."
    )


class AgentFinding(BaseModel):
    key: str = Field(description="kebab-case, stable across runs")
    title: str
    severity_base: Severity
    category: Category
    mechanism: Mechanism
    evidence: str = Field(
        min_length=10,
        description="Quote or cite the supplied evidence. Never assert a fact "
                    "about the site that was not in the payload.",
    )
    affected_urls: List[str] = Field(
        default_factory=list,
        description="Only URLs that appeared in the payload.",
    )
    confidence: Confidence = "medium"
    suggested_action: SuggestedAction


class GateDecision(BaseModel):
    confirmed: bool
    note: str = ""


class ProactiveRecommendation(BaseModel):
    key: str
    title: str
    rationale: str
    priority: Severity = "medium"
    effort: Literal["low", "medium", "high"] = "medium"


class ReviewAnswer(BaseModel):
    """Answer to any review task: quotability, orientation, schema fit, claims,
    corroboration, entity ambiguity, identity links, journey."""
    findings: List[AgentFinding] = Field(default_factory=list)
    gate_decisions: Dict[str, GateDecision] = Field(default_factory=dict)
    proactive: List[ProactiveRecommendation] = Field(default_factory=list)
    notes: Optional[str] = None


class AgentOutput(BaseModel):
    """The file the orchestrator's finalize phase reads."""
    page_types: Dict[str, PageClassification] = Field(default_factory=dict)
    gate_decisions: Dict[str, GateDecision] = Field(default_factory=dict)
    tool_availability: Dict[str, bool] = Field(default_factory=dict)
    findings: List[AgentFinding] = Field(default_factory=list)
    proactive: List[ProactiveRecommendation] = Field(default_factory=list)
