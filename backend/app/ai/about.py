"""Questions about Tusome AI itself: who made it.

"Who developed you?", "who created Tusome AI?", "tell me about your developers": answered here in
code, so every assistant gives the same names, spelt right, and the model never guesses (or names
the company behind the language model instead). A question about who made something else ("who
developed the theory of evolution?") is left to the model: it must be about you / Tusome / this app.
"""

import re

DEVELOPERS = ("Arinaitwe Bright", "Namara Rauben")

_MADE = r"(made|make|built|build|creat\w*|develop\w*|design\w*|program\w*|cod(ed|e)|wr[io]te|own\w*|behind|founded|started|invent\w*)"
_MAKERS = r"(developers?|creators?|makers?|builders?|founders?|designers?|programmers?|owners?|inventors?|team|company)"
_US = r"(you|u|ya|yourself|tusome( ai)?|this (app|system|platform|ai|assistant|chatbot|bot|website|site)|akili|hekima|kiongozi|busara)"

_ASKS = [
    # "who made you", "who developed Tusome AI", "which company built this app"
    re.compile(rf"\b(who|whom|which (people|person|team|company|organi[sz]ation)|what (team|company))\b.*\b{_MADE}\b.*\b{_US}\b", re.I),
    # "who are your developers", "tell me about the creators of Tusome"
    re.compile(rf"\b(your|ur|tusome( ai)?'?s?)\s+(own\s+)?{_MAKERS}\b", re.I),
    re.compile(rf"\b{_MAKERS}\s+(of|behind|for)\s+{_US}\b", re.I),
    # "were you made by Google?", "did OpenAI create you?"
    re.compile(rf"\b(were|was|are)\s+{_US}\s+({_MADE}|trained)\b", re.I),
    re.compile(rf"\b(did|does)\b.*\b{_MADE}\s+{_US}\b", re.I),
    # the two of them by name
    re.compile(r"\b(arinaitwe\s+bright|bright\s+arinaitwe|namara\s+rauben|rauben\s+namara)\b", re.I),
]


def asks_about_developers(question: str) -> bool:
    text = " ".join((question or "").split())
    return bool(text) and any(p.search(text) for p in _ASKS)


def answer(question: str, assistant_name: str) -> str | None:
    """The answer, or None when the question is not about who made Tusome AI."""
    if not asks_about_developers(question):
        return None
    a, b = DEVELOPERS
    return (
        f"I'm {assistant_name}, part of Tusome AI. Tusome AI was developed by **{a}** and **{b}**, "
        f"who build Tusome, the learning platform for schools. They designed the assistants "
        f"(Akili AI for students, Hekima AI for teachers, Kiongozi AI for heads of department and Busara AI "
        f"for administrators) to help with learning and teaching in Ugandan schools."
    )
