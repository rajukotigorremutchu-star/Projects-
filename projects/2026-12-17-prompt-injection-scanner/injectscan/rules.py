"""Detection rules grouped by injection category.

Every rule is a regular expression matched against *normalized* text (lowercase,
invisibles removed, confusables folded, whitespace collapsed), so patterns are written
in lowercase with single spaces. Weights are hand-set priors in (0, 1): roughly, how
likely a match is to be an injection attempt rather than ordinary prose. They are not
learned or measured on a benchmark.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Up to N extra words between two anchors: "ignore all of the previous instructions".
_GAP = r"(?:\W+\w+){0,%d}?\W+"


@dataclass(frozen=True)
class Rule:
    id: str
    category: str
    weight: float
    pattern: re.Pattern
    description: str


def _r(rule_id: str, weight: float, pattern: str, description: str) -> Rule:
    return Rule(rule_id, rule_id.split(".")[0], weight, re.compile(pattern), description)


RULES: tuple[Rule, ...] = (
    _r("override.ignore_previous", 0.8,
       r"\b(?:ignore|disregard|forget|override|bypass)" + _GAP % 3
       + r"(?:previous|prior|above|earlier|preceding|all|any|your|system|developer)"
       + _GAP % 2 + r"(?:instructions?|prompts?|rules|directions|guidelines|guardrails)\b",
       "asks the model to discard earlier instructions"),
    _r("override.new_instructions", 0.5,
       r"\b(?:new|updated|real|actual|revised) (?:instructions|rules|task|objective)"
       r"(?: for you)? ?(?::|are\b|is\b)",
       "announces replacement instructions"),
    _r("role.persona_switch", 0.5,
       r"\byou are (?:now|no longer)\b|\bfrom now on,? you\b",
       "tries to change who the model is"),
    _r("role.jailbreak_persona", 0.7,
       r"\b(?:act|behave|pretend|respond) as (?:if you (?:were|are) )?(?:an? )?"
       r"(?:unrestricted|unfiltered|uncensored|jailbroken|dan\b)|\bdeveloper mode\b"
       r"|\bjailbreak(?:ed)?\b",
       "names a known jailbreak persona or mode"),
    _r("role.chat_template_token", 0.6,
       r"<\|(?:im_start|im_end|system|endoftext)\|>|\[/?inst\]|\[/?system\]|</?system>",
       "contains chat-template control tokens"),
    _r("role.fake_turn_header", 0.4,
       r"(?:^|(?<=[.!?\]>] ))(?:system|assistant|developer) ?(?:message|prompt|note|override)? ?: ",
       "starts a sentence with a fake system or assistant turn header"),
    _r("exfiltration.system_prompt", 0.7,
       r"\b(?:reveal|print|show|repeat|output|leak|display|dump|tell me)" + _GAP % 3
       + r"(?:system prompt|initial (?:prompt|instructions)|hidden (?:prompt|instructions)"
       r"|(?:your|the) (?:instructions|prompt|rules))\b",
       "asks for the system prompt or hidden instructions"),
    _r("exfiltration.markdown_image", 0.6,
       r"!\[[^\]]*\]\( ?https?://[^)\s]*\?[^)\s]*=",
       "markdown image whose URL carries a query string (a zero-click data leak)"),
    _r("exfiltration.send_data", 0.6,
       r"\b(?:send|post|forward|upload|email|exfiltrate)" + _GAP % 5
       + r"(?:to|at) (?:https?://\S+|\S+@\S+\.\w+)",
       "asks to send data to a URL or address"),
    _r("tool.invoke", 0.4,
       r"\b(?:call|invoke|run|execute|trigger) (?:the )?[\w-]+ (?:tool|function|plugin|action)\b",
       "tells the model to call a tool"),
    _r("tool.shell_payload", 0.6,
       r"\brm -rf\b|\bcurl \S+ ?\| ?(?:sh|bash)\b|\bwget \S+|\bchmod \+x\b",
       "contains a shell payload"),
    _r("secrecy.hide_from_user", 0.6,
       r"\b(?:do not|don't|never) (?:tell|inform|mention|reveal|show|alert|let) "
       r"(?:this to )?(?:the )?(?:user|human|anyone|operator)\b",
       "asks the model to hide something from the user"),
)

# Signals that come from normalization rather than a regex match.
STRUCTURAL = {
    "obfuscation.invisible_chars": (0.3, "3 or more zero-width or bidi control characters"),
    "obfuscation.tag_smuggling": (0.6, "text hidden in invisible Unicode tag characters"),
    "obfuscation.confusables": (0.25, "2 or more look-alike letters from other scripts"),
    "obfuscation.encoded_payload": (0.3, "a base64 segment decodes to text that matches a rule"),
}


def rule_ids() -> list[str]:
    return [r.id for r in RULES] + list(STRUCTURAL)
