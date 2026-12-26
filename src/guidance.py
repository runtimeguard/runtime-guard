"""Turn a policy decision into a reply that tells the agent why, and what to do instead."""

import config
from default_rules import guidance_for
from models import PolicyResult

DELIBERATE = (
    "This limit is deliberate, so do not look for another way to do the same thing. "
    "If the task needs it, leave that part undone, tell the operator, and carry on with the rest."
)


def explains_blocks() -> bool:
    return bool(config.POLICY.get("guidance", {}).get("explain_blocks", True))


def why_and_instead(result: PolicyResult) -> str:
    custom = config.POLICY.get("guidance", {}).get("rules", {})
    reason, alternative = guidance_for(result.matched_rule, result.decision_tier, custom)
    return f"Why: {reason}\nInstead: {alternative}"


def blocked_text(result: PolicyResult) -> str:
    """The reply for a file tool."""
    text = f"[POLICY BLOCK] {result.reason}"
    if result.matched_rule is None or not explains_blocks():
        return text
    return f"{text}\n\n{why_and_instead(result)}\n{DELIBERATE}"
