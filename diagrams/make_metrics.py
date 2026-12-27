"""Generate the figures of docs/metrics.md: metrics-*.svg.

Usage:  python3 diagrams/make_metrics.py [output directory]

Every number is an example computed with src/eval/metrics.py, not a result of the project.
"""

import sys
from math import log2
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.eval.metrics import (  # noqa: E402
    Retrieved,
    average,
    ndcg,
    recall,
    reciprocal_rank,
)

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
BLUE, INK, MUTED, GRID, EMPTY = "#2463B0", "#14284B", "#5B6B85", "#E3E8F0", "#EEF1F6"


def text(x, y, value, size=13, fill=INK, anchor="start", weight=400):
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
        f'text-anchor="{anchor}" font-weight="{weight}">{value}</text>'
    )


def line(x1, y1, x2, y2, stroke=GRID, width=1, dash=""):
    dashed = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
        f'stroke="{stroke}" stroke-width="{width}"{dashed}/>'
    )


def save(name, width, height, title, subtitle, body):
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" '
        'font-family="Inter, -apple-system, \'Segoe UI\', Helvetica, Arial, sans-serif">',
        f"<title>{title}</title>",
        f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
        text(32, 38, title, 18, weight=700),
        text(32, 60, subtitle, 13, MUTED),
        *body,
        "</svg>",
    ]
    (OUT / name).write_text("\n".join(svg) + "\n", encoding="utf-8")


def order():
    """Three lists with the same recall and precision at 10."""
    expected = frozenset("ABC")
    lists = [("List 1", (1, 2, 3)), ("List 2", (2, 4, 6)), ("List 3", (8, 9, 10))]
    left, cell, top, step = 100, 44, 124, 66
    columns = [("Recall@10", 620), ("Recall@5", 710), ("MRR", 790), ("nDCG@10", 870)]
    body = [text(left + cell * i + 19, top - 12, i + 1, 12, MUTED, "middle") for i in range(10)]
    body += [text(x, top - 12, name, 12, MUTED, "end", 600) for name, x in columns]
    for row, (name, hits) in enumerate(lists):
        y = top + row * step
        letters = dict(zip(hits, "ABC", strict=True))
        ranking = [Retrieved(frozenset(letters.get(i, ""))) for i in range(1, 11)]
        body.append(text(32, y + 25, name, 14, weight=600))
        for i in range(1, 11):
            x = left + cell * (i - 1)
            fill = BLUE if i in letters else EMPTY
            body.append(f'<rect x="{x}" y="{y}" width="38" height="38" rx="4" fill="{fill}"/>')
            if i in letters:
                body.append(text(x + 19, y + 25, letters[i], 15, "#FFFFFF", "middle", 700))
        values = [
            recall(ranking, expected, 10),
            recall(ranking, expected, 5),
            reciprocal_rank(ranking, expected, 10),
            ndcg(ranking, expected, 10),
        ]
        for (_, x), value in zip(columns, values, strict=True):
            body.append(text(x, y + 25, f"{value + 1e-9:.2f}", 15, anchor="end", weight=600))
    save(
        "metrics-order.svg", 902, 326,
        "Same results, different order",
        "Three lists of 10 results. A, B and C are the right ones; the grey ones are wrong.",
        body,
    )  # fmt: skip


def discount():
    """What a right result is worth in each position."""
    left, base, height, step = 72, 300, 190, 62
    body = []
    for tick in (0, 0.5, 1):
        y = base - height * tick
        body += [line(left, y, left + step * 10, y), text(left - 10, y + 4, tick, 12, MUTED, "end")]
    for i in range(1, 11):
        value = 1 / log2(i + 1)
        x, y = left + step * (i - 1) + 19, base - height * value
        body.append(
            f'<path d="M{x},{base} V{y + 4:.1f} q0,-4 4,-4 h16 q4,0 4,4 V{base} z" fill="{BLUE}"/>'
        )
        body.append(text(x + 12, y - 7, f"{value:.2f}", 12, anchor="middle"))
        body.append(text(x + 12, base + 19, i, 12, MUTED, "middle"))
    body.append(text(left + step * 5, base + 42, "Position in the list", 12, MUTED, "middle"))
    save(
        "metrics-discount.svg", 724, 362,
        "What a right result adds to DCG",
        "1 / log2(position + 1): the first position is worth more than three times the tenth.",
        body,
    )  # fmt: skip


def curve(name, title, subtitle, x_label, points, marks, x_max, x_ticks, y_max, y_ticks):
    left, right, top, base = 72, 690, 92, 300

    def at(x, y):
        return left + (right - left) * x / x_max, base - (base - top) * y / y_max

    body = []
    for tick in y_ticks:
        y = at(0, tick)[1]
        body += [line(left, y, right, y), text(left - 10, y + 4, f"{tick:.0%}", 12, MUTED, "end")]
    body += [text(at(x, 0)[0], base + 19, x, 12, MUTED, "middle") for x in x_ticks]
    path = " ".join(f"{x:.1f},{y:.1f}" for x, y in (at(*point) for point in points))
    body.append(
        f'<polyline points="{path}" fill="none" stroke="{BLUE}" stroke-width="2" '
        'stroke-linejoin="round"/>'
    )
    for (x, y), label in marks:
        px, py = at(x, y)
        body.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="5" fill="{BLUE}" stroke="#FFFFFF" '
            'stroke-width="2"/>'
        )
        end = px > right - 60  # near the edge the label goes to the left
        body.append(
            text(px + (4 if end else 8), py - 10, label, 13, anchor="end" if end else "start", weight=600)
        )
    body.append(text((left + right) / 2, base + 42, x_label, 12, MUTED, "middle"))
    save(name, 780, 362, title, subtitle, body)


def ceiling():
    """The best recall@10 that a perfect list can reach."""

    def best(relevant):
        perfect = [Retrieved(frozenset([i])) for i in range(10)]
        return recall(perfect, frozenset(range(relevant)), 10)

    curve(
        "metrics-recall-ceiling.svg",
        "The best possible recall@10",
        "A perfect list of 10 results, by number of relevant decisions. "
        "Capped recall@10 is 100 % in all of them.",
        "Relevant decisions of the question",
        [(n, best(n)) for n in range(1, 321)],
        [((n, best(n)), f"{n} relevant: {best(n):.0%}") for n in (10, 50, 315)],
        320, (1, 50, 100, 150, 200, 250, 300), 1, (0, 0.25, 0.5, 0.75, 1),
    )  # fmt: skip


def interval():
    """Half width of the interval when half of the questions score 1 and the other half 0."""

    def margin(n):
        result = average([0, 1] * (n // 2))
        return result.high - result.value

    curve(
        "metrics-interval.svg",
        "More questions, a narrower interval",
        "Margin of the 95 % interval when half of the questions score 1 and the other half 0, "
        "the widest case.",
        "Questions",
        [(n, margin(n)) for n in range(10, 401, 2)],
        [((n, margin(n)), f"{n}: ±{100 * margin(n):.0f} points") for n in (50, 100, 300)],
        400, (10, 50, 100, 200, 300, 400), 0.4, (0, 0.1, 0.2, 0.3, 0.4),
    )  # fmt: skip


if __name__ == "__main__":
    order()
    discount()
    ceiling()
    interval()
