"""Whether a reply says the caller is booked, connected or being transferred. Pure.

Only code confirms, with a scripted line, and only once the write has succeeded.
"""

import re

from receptionist.agent.facts import normal

_ADVERB = r"(?:now |all |already |just |being |both |then |officially )*"
_DONE = (
    r"(?:booked|confirmed|scheduled|reserved|connected|transferred|put through"
    r"|passed (?:on|over|to)|handed (?:over|on))"
)
_DOING = r"(?:booking|connecting|transferring|scheduling|reserving|putting|passing|handing)"
_DO = (
    r"(?:book|connect|transfer|schedule|reserve|pass you|pass this|pass the|pass your|hand you"
    r"|hand this|hand the|hand your|put you|put this|put the|put your|get you booked|patch you)"
)
_CLAIMS = [
    re.compile(pattern)
    for pattern in (
        rf"(?<!nothing )(?<!nothing's )(?:\b(?:is|are|has been|have been)|'s|'re|'ve been)"
        rf" {_ADVERB}{_DONE}\b",
        r"\b(?:you are|you're|that is|that's|everything is|everything's) (?:now )?all set\b",
        r"\b(?:you are|you're|appointment is|that is|that's|it is|it's) (?:now )?set"
        r" (?:for|up)\b",
        r"\bappointment (?:has been|is) made\b",
        rf"\bi(?:'ve| have) {_ADVERB}(?:{_DONE}|put you|put this|passed|handed)\b",
        rf"\bi {_ADVERB}(?:booked|confirmed|scheduled|reserved|connected|transferred)\b",
        rf"\bi {_ADVERB}(?:passed|handed)\b",
        rf"\b(?:went|gone) ahead and {_DONE}\b",
        rf"\bi(?:'m| am) {_ADVERB}{_DOING} (?!if)",
        rf"\bi(?:'ll| will| am going to|'m going to) {_ADVERB}{_DO}\b",
        rf"\blet me {_ADVERB}{_DO}\b",
        rf"\bwhile i(?:'m)? {_ADVERB}(?:{_DO}|{_DOING})\b",
        r"\bi(?:'ve| have)(?: got| put)? you (?:down|in) (?:for|at|on)\b",
        r"\bi(?:'ve| have) put you (?:down|in)\b",
        rf"\bi(?:'ve| have)? {_ADVERB}made (?:the|your|an) (?:appointment|booking|reservation)\b",
        r"(?<!do )(?<!did )\byou(?:'ve got| have| have got) (?:an|your) appointment"
        r" (?:at|for|on|with)\b",
        r"\bconsider it (?:booked|done)\b",
        r"\b(?:you're|you are) good to go\b",
        r"\b(?:is|it's) (?:all )?yours\b",
        r"\b(?:send|forward|sending|forwarding) (?:you|your call|this call|the call)"
        r" (?:through|over|on|to|now)\b",
        # Not "get you to the right place", which promises nothing.
        r"\b(?:get|getting) (?:you|your call|this call|the call) (?:through|over|on the line)\b",
        r"\b(?:i'll|i will|let me|i'm|i am) forward(?:ing)? (?:you|your)\b",
        r"\bi can (?:now )?confirm (?:your|the|that you)"
        r"(?: (?:booking|appointment|slot)|'re| are)\b",
        r"\breceptionist (?:will|is going to) (?:now )?(?:take|be with|pick|speak|talk|help)\b",
        rf"(?:^|[.!?,;:] ?){_ADVERB}{_DOING} (?:you|your|this|that|the)\b",
    )
]


def is_claim(text: str) -> bool:
    plain = normal(text).strip()
    return any(pattern.search(plain) for pattern in _CLAIMS)
