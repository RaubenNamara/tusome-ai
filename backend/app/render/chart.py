"""Charts drawn by code from data, so every label and number is exact."""

import io
import re

# What the model fills in: one row per label (a subject, a month...), with
# one value per series. Small models get "label: value" rows right far more
# often than parallel arrays of series.
SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": ["bar", "horizontal_bar", "line", "pie"]},
        "title": {"type": "string"},
        "x_label": {"type": "string"},
        "y_label": {"type": "string"},
        "series_names": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 4},
        "rows": {
            "type": "array",
            "minItems": 1,
            "maxItems": 24,
            "items": {
                "type": "object",
                "properties": {"label": {"type": "string"}, "values": {"type": "array", "items": {"type": "number"}, "minItems": 1, "maxItems": 4}},
                "required": ["label", "values"],
            },
        },
    },
    "required": ["type", "title", "series_names", "rows"],
}


def to_spec(raw: dict) -> dict:
    """The model's rows -> labels + series for drawing."""
    rows = raw.get("rows") or []
    # The values decide how many series there are; small models sometimes
    # list the row labels as series names too, which would add empty series.
    n = max([1] + [len(r.get("values") or []) for r in rows])
    names = raw.get("series_names") or []
    if len(names) != n:
        names = [raw.get("y_label") or "Value"] if n == 1 else names[:n]
    names = (names + [f"Series {k + 1}" for k in range(len(names), n)])[:n]
    return {
        "type": raw.get("type", "bar"),
        "title": raw.get("title", ""),
        "x_label": raw.get("x_label", ""),
        "y_label": raw.get("y_label", ""),
        "labels": [str(r.get("label", "")) for r in rows],
        "series": [{"name": names[k], "values": [(r.get("values") or [])[k] if k < len(r.get("values") or []) else 0 for r in rows]}
                   for k in range(n)],
    }

# Flat, distinct colours (Tusome green first); no gradients.
PALETTE = ["#0f2563", "#e0a106", "#3b6fd8", "#c2410c"]  # school navy first


def numbers_in(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in re.findall(r"-?\d[\d,]*\.?\d*", text) if n.replace(",", "").strip("-.")}


def is_estimate(spec: dict, request: str) -> bool:
    """True when the chart's numbers were not given by the user: the model
    supplied them from memory, so they must be checked."""
    given = numbers_in(request)
    values = [v for s in spec["series"] for v in s["values"]]
    return any(float(v) not in given for v in values)


def render(spec: dict, note: str | None = None) -> bytes:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [str(x) for x in spec["labels"]]
    series = [s for s in spec["series"] if s.get("values")]
    for s in series:  # pad or cut so every series matches the labels
        s["values"] = (list(s["values"]) + [0] * len(labels))[: len(labels)]
    kind = spec["type"]

    plt.rcParams.update({"font.family": "sans-serif", "font.size": 11, "axes.titleweight": "bold", "axes.titlesize": 14})
    fig, ax = plt.subplots(figsize=(9, 5.4), dpi=150)
    fig.patch.set_facecolor("white")
    if kind == "pie":
        vals = series[0]["values"]
        ax.pie(vals, labels=labels, colors=(PALETTE * 6)[: len(vals)], autopct="%1.0f%%", startangle=90,
               wedgeprops={"edgecolor": "white", "linewidth": 2}, textprops={"fontsize": 11})
        ax.axis("equal")
    else:
        n = len(series)
        idx = list(range(len(labels)))
        width = 0.8 / n
        for k, s in enumerate(series):
            color = PALETTE[k % len(PALETTE)]
            if kind == "line":
                ax.plot(labels, s["values"], marker="o", linewidth=2.4, color=color, label=s["name"])
            elif kind == "horizontal_bar":
                pos = [i + (k - (n - 1) / 2) * width for i in idx]
                bars = ax.barh(pos, s["values"], height=width * 0.9, color=color, label=s["name"])
                ax.bar_label(bars, padding=3, fontsize=9, fmt="%g")
            else:
                pos = [i + (k - (n - 1) / 2) * width for i in idx]
                bars = ax.bar(pos, s["values"], width=width * 0.9, color=color, label=s["name"])
                ax.bar_label(bars, padding=3, fontsize=9, fmt="%g")
        if kind == "horizontal_bar":
            ax.set_yticks(idx, labels)
            ax.invert_yaxis()
            ax.set_xlabel(spec.get("y_label") or "")
            ax.set_ylabel(spec.get("x_label") or "")
        else:
            if kind == "bar":
                ax.set_xticks(idx, labels, rotation=30 if max(len(x) for x in labels) > 8 else 0, ha="right" if max(len(x) for x in labels) > 8 else "center")
            ax.set_xlabel(spec.get("x_label") or "")
            ax.set_ylabel(spec.get("y_label") or "")
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.grid(axis="x" if kind == "horizontal_bar" else "y", color="#e4e7e3", linewidth=0.8)
        ax.set_axisbelow(True)
        top = max([v for s in series for v in s["values"]] + [0])
        if kind == "horizontal_bar":
            ax.set_xlim(right=top * 1.12 or 1)
        else:
            # Room above the tallest bar for its number and the legend.
            ax.set_ylim(top=top * (1.28 if n > 1 else 1.12) or 1)
        if n > 1:
            ax.legend(frameon=False, ncol=min(n, 4), loc="upper left")
    ax.set_title(spec.get("title") or "", loc="left", pad=14)
    if note:
        fig.text(0.01, 0.01, note, fontsize=9, color="#b42318" if "estimate" in note.lower() else "#6b766f")
    fig.tight_layout(rect=(0, 0.03 if note else 0, 1, 1))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="white")
    plt.close(fig)
    return buf.getvalue()
