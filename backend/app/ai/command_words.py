"""Answer the question the way it is asked.

Exam questions in Uganda (and most curricula) start with a command word
that sets the kind of answer: "State" wants bare facts, "Explain" wants
reasons, "Calculate" wants working. Small models tend to explain
everything, so the command word is detected here in code and turned into a
strict instruction for that one answer.
"""

import re

# (pattern at the start of the question, instruction). First match wins, so
# longer phrases come before single words.
RULES: list[tuple[str, str]] = [
    # "Now give the answers to the above": answer earlier questions in this conversation.
    (r"(now\s+)?(please\s+)?(provide|give|show|write|send)(\s+me)?\s+(the\s+|all\s+the\s+)?"
     r"(answers?|solutions?|working|marking guide)|"
     r"(now\s+)?(please\s+)?(answer|solve|work out|do)\s+(the|these|those|all|them|each|it|question|qn)|"
     r"answers?\s+(to|for|of)\s+(the|these|those|all)",
     "The user wants the answers to the questions earlier in this conversation. Answer EVERY question, in the "
     "same order and with the same numbers. For each calculation show the working step by step, check the "
     "result (for example substitute it back), then give the final answer in bold. Keep each solution short."),
    (r"what is meant by|what do you understand by|define|definition of",
     "The question asks for a DEFINITION. Give a precise definition in one or two sentences. No explanation, "
     "examples or extra detail unless asked."),
    (r"state|name|list|mention|give|identify|outline the names of|write down",
     "The question says STATE (or name, list, give). Give only the facts asked for: short points, one per line, "
     "with no explanation, reasons or examples. If it asks for a number of points (for example 'state two'), "
     "give exactly that many."),
    (r"calculate|solve|find|work out|evaluate|simplify|determine|compute|convert|how (much|many|far|long)",
     "The question asks you to CALCULATE. Show the working step by step, one step per line, with units, then "
     "write the final answer clearly on its own line, starting with 'Answer:'. No long explanations."),
    (r"compare|distinguish|differentiate|contrast|(what (is|are) the )?differences? between|how (does|do) .+ differ",
     "The question asks you to COMPARE. Give the differences (and similarities if asked) point by point; a "
     "small table with one row per point works well. Keep each point short."),
    (r"discuss|examine|assess|to what extent|evaluate the",
     "The question says DISCUSS. Give the main points for and against, each briefly explained, then a short "
     "conclusion."),
    (r"describe|outline",
     "The question says DESCRIBE (or outline). Give the main features or the steps in order, briefly, without "
     "explaining why."),
    (r"explain|why|account for|give reasons|suggest (a )?reasons?|how does|how do|how is|how are",
     "The question says EXPLAIN. Give the reasons or how it works, clearly and in a logical order. Use short "
     "paragraphs or points; add an example only if it helps."),
    (r"what is|what are|who (is|was|were)|when|where|which",
     "This is a direct question. Answer it directly in one to three sentences. Add detail only if the question "
     "asks for it."),
]
_COMPILED = [(re.compile(rf"^\s*(?:\d+[.)]\s*)?(?:\([a-z]\)\s*)?(?:{p})\b", re.I), msg) for p, msg in RULES]


def instruction_for(question: str) -> str | None:
    """The answer instruction for the question's command word, if it has one."""
    # Use the last sentence that looks like the actual question.
    for part in reversed(re.split(r"(?<=[.?!])\s+|\n+", question.strip())):
        part = part.strip()
        if not part:
            continue
        for rx, msg in _COMPILED:
            if rx.search(part):
                return msg
    return None
