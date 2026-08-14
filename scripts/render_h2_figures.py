"""Render the ours-vs-AEI comparison as standalone figures for publication.

Emits SVG (and an HTML wrapper per figure, for rasterising). The interactive
page is not reused: its charts lean on hover to recover detail, which a static
reader does not have, so each figure here carries its own labels, caption and
provenance line and can be read on its own away from the surrounding prose.

Input is `out/h2_slopegraph.json` from `export_h2_slopegraph.py`.
"""

import argparse
import json
from html import escape
from pathlib import Path

# The interactive page's light palette, repeated rather than parsed out of its
# CSS -- these figures are published separately and should not silently change
# appearance if that page is restyled.
INK, MUTED, FAINT = "#191D1A", "#676E68", "#8E958D"
PAPER, CARD, RULE, HAIRLINE = "#EFF1ED", "#F5F7F3", "#CBD0C7", "#D9DDD4"
OURS, AEI = "#24666B", "#9A5620"
DIVERGING = ["#124F54", "#3D7E82", "#7FA9AA", "#C0A183", "#B67C42", "#8E4C14"]

# What the comparator series is called on the figures. The provenance footer
# always cites the AEI release regardless, so renaming this changes the label a
# reader sees, never the claim about where the numbers came from.
COMPARATOR_LABEL = "AEI"

SERIF = "Iowan Old Style, Palatino Linotype, Palatino, Georgia, serif"
SANS = "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, sans-serif"
MONO = "SF Mono, SFMono-Regular, Menlo, Consolas, monospace"


def esc(s) -> str:
    return escape(str(s), quote=True)


def text(x, y, s, *, size=11, fill=MUTED, family=SANS, anchor="start", weight=400,
         spacing=None, upper=False):
    body = str(s).upper() if upper else str(s)
    extra = f' letter-spacing="{spacing}"' if spacing else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" '
        f'fill="{fill}" text-anchor="{anchor}" font-weight="{weight}"{extra}>'
        f"{esc(body)}</text>"
    )


def colour_for(delta: float, scale: float) -> str:
    """Six diverging steps, matching the interactive page's bins exactly."""
    d = delta / scale
    if d <= -0.20:
        return DIVERGING[0]
    if d <= -0.10:
        return DIVERGING[1]
    if d < 0:
        return DIVERGING[2]
    if d < 0.10:
        return DIVERGING[3]
    if d < 0.20:
        return DIVERGING[4]
    return DIVERGING[5]


def average_ranks(values: list[float]) -> list[float]:
    """Descending average ranks: rank 1 is the largest share, ties share a rank."""
    order = sorted(range(len(values)), key=lambda i: -values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def frame(w: int, h: int, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
        f'width="{w}" height="{h}">'
        f'<rect width="{w}" height="{h}" fill="{PAPER}"/>{body}</svg>'
    )


def heading(w: int, title: str, subtitle: str) -> str:
    return (
        text(48, 52, title, size=26, fill=INK, family=SERIF)
        + text(48, 76, subtitle, size=13, fill=MUTED, family=SANS)
    )


def wrap(note: str, budget: int) -> list[str]:
    lines, current = [], ""
    for word in note.split(" "):
        candidate = f"{current} {word}".strip()
        if len(candidate) > budget and current:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def footer(w: int, h: int, note: str) -> str:
    """Provenance, wrapped to the figure width.

    Measured rather than assumed: at 10px the monospace stack runs about 6px
    per character, and an unwrapped line ran off the right edge of every
    figure narrower than the note.
    """
    lines = wrap(note, int((w - 96) / 6.0))
    out = [f'<line x1="48" x2="{w - 48}" y1="{h - 30 - 14 * len(lines)}" '
           f'y2="{h - 30 - 14 * len(lines)}" stroke="{HAIRLINE}"/>']
    for i, line in enumerate(lines):
        out.append(text(48, h - 14 - 14 * (len(lines) - 1 - i), line,
                        size=10, fill=FAINT, family=MONO))
    return "".join(out)


# --------------------------------------------------------------------------- #
# figure 1 and 2: the task slopegraphs
# --------------------------------------------------------------------------- #


def slopegraph(tasks, meta, *, mode: str) -> str:
    W, H = 900, 940
    axl, axr = 300, 600
    top, bot = 150, H - 190
    n = len(tasks)
    is_rank = mode == "rank"

    def y(v):
        frac = (v - 1) / (n - 1) if is_rank else (100 - v) / 100
        return top + frac * (bot - top)

    parts = [heading(
        W,
        "Rank, not level" if is_rank else "Two readings of the same 491 tasks",
        "Each task's position in each source's ordering, rank 1 = most augmentation"
        if is_rank
        else "Augmentation share per O*NET task, WildChat against AEI",
    )]

    ticks = [1, 100, 200, 300, 400, n] if is_rank else [100, 80, 60, 40, 20, 0]
    for t in ticks:
        yy = y(t)
        parts.append(f'<line x1="{axl}" x2="{axr}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{HAIRLINE}"/>')
        label = str(t) if is_rank else f"{t}%"
        parts.append(text(axl - 14, yy + 3.5, label, size=10.5, fill=FAINT, family=MONO, anchor="end"))
        parts.append(text(axr + 14, yy + 3.5, label, size=10.5, fill=FAINT, family=MONO, anchor="start"))

    for x, name, colour in ((axl, "WILDCHAT", OURS), (axr, "AEI", AEI)):
        parts.append(f'<line x1="{x}" x2="{x}" y1="{top}" y2="{bot}" stroke="{RULE}"/>')
        parts.append(text(x, top - 34, name, size=11, fill=colour, family=MONO,
                          anchor="middle", spacing="1.6"))
        parts.append(text(x, top - 18, "rank" if is_rank else "augmentation share",
                          size=10, fill=FAINT, family=MONO, anchor="middle"))

    scale = n if is_rank else 100

    # The rank view is an unreadable tangle when every line is drawn at equal
    # weight -- on screen, hovering rescues it. In print, the whole set is
    # dropped back to a wash and a handful of tasks are pulled out and named,
    # so the figure shows the same absence of structure but can be read.
    highlights = set()
    if is_rank:
        moved = sorted(tasks, key=lambda t: -abs(t["rOurs"] - t["rAei"]))[:5]
        held = sorted(tasks, key=lambda t: abs(t["rOurs"] - t["rAei"]))[:2]
        highlights = {t["id"] for t in moved + held}

    for t in tasks:
        v1 = t["rOurs"] if is_rank else t["ours"]
        v2 = t["rAei"] if is_rank else t["aei"]
        delta = (t["rOurs"] - t["rAei"]) if is_rank else (t["aei"] - t["ours"])
        colour = colour_for(delta, scale)
        y1, y2 = y(v1), y(v2)
        if is_rank and t["id"] not in highlights:
            parts.append(f'<line x1="{axl}" x2="{axr}" y1="{y1:.1f}" y2="{y2:.1f}" '
                         f'stroke="{colour}" stroke-width="0.9" opacity="0.13"/>')
        elif is_rank:
            parts.append(f'<line x1="{axl}" x2="{axr}" y1="{y1:.1f}" y2="{y2:.1f}" '
                         f'stroke="{colour}" stroke-width="2.2" opacity="0.95"/>')
            parts.append(f'<circle cx="{axl}" cy="{y1:.1f}" r="3.5" fill="{colour}"/>')
            parts.append(f'<circle cx="{axr}" cy="{y2:.1f}" r="3.5" fill="{colour}"/>')
        else:
            parts.append(f'<line x1="{axl}" x2="{axr}" y1="{y1:.1f}" y2="{y2:.1f}" '
                         f'stroke="{colour}" stroke-width="1.1" opacity="0.5"/>')

    if is_rank:
        placed = []
        for t in sorted((t for t in tasks if t["id"] in highlights), key=lambda t: t["rOurs"]):
            yy = y(t["rOurs"])
            # Each label is two lines -- the statement and the rank move -- so
            # the minimum separation is both of them, not one.
            while any(abs(yy - p) < 30 for p in placed):
                yy += 30
            placed.append(yy)
            name = t["statement"]
            name = name[:38].rstrip(" ,.") + "…" if len(name) > 38 else name
            parts.append(text(axl - 46, yy + 3.5, name, size=10, fill=INK, anchor="end"))
            parts.append(text(
                axl - 46, yy + 15, f'{int(t["rOurs"])} → {int(t["rAei"])}',
                size=9, fill=FAINT, family=MONO, anchor="end",
            ))

    caption = (
        f'ρ = {meta["rho"]:+.3f} (95% CI {meta["ci95"][0]:.2f} to {meta["ci95"][1]:+.2f}). '
        f"Named tasks are the five largest rank movements and the two smallest."
        if is_rank
        else f'{n} tasks · WildChat mean 32.5% vs AEI 48.1% · Spearman ρ = {meta["rho"]:+.3f}'
    )
    parts.append(text(48, H - 96, caption, size=11, fill=MUTED))
    parts.append(footer(W, H, meta["source_line"]))
    return frame(W, H, "".join(parts))


# --------------------------------------------------------------------------- #
# figure 3: the dumbbell
# --------------------------------------------------------------------------- #


def dumbbell(groups, meta) -> str:
    rows = sorted(groups, key=lambda g: -g["ours"])
    ROW_H = 30
    W = 1180
    top = 152
    H = top + len(rows) * ROW_H + 160
    label_r, n_r, plot_l, plot_r = 470, 512, 546, W - 108

    def x(v):
        return plot_l + (v / 100) * (plot_r - plot_l)

    parts = [heading(
        W,
        "Where the gap is widest",
        "Mean augmentation share by O*NET Generalized Work Activity, "
        f"WildChat against {COMPARATOR_LABEL}",
    )]

    for p in range(0, 101, 20):
        parts.append(f'<line x1="{x(p):.1f}" x2="{x(p):.1f}" y1="{top - 30}" y2="{H - 146}" '
                     f'stroke="{HAIRLINE}" stroke-dasharray="2 4"/>')
        parts.append(text(x(p), H - 124, f"{p}%", size=10.5, fill=FAINT, family=MONO, anchor="middle"))

    parts.append(text(n_r, top - 40, "TASKS", size=9.5, fill=MUTED, family=MONO,
                      anchor="end", spacing="1.4"))
    parts.append(text(plot_r + 18, top - 40, "GAP", size=9.5, fill=MUTED, family=MONO,
                      anchor="start", spacing="1.4"))
    parts.append(f'<circle cx="{plot_l + 4}" cy="{top - 44}" r="5" fill="{OURS}"/>')
    parts.append(text(plot_l + 16, top - 40, "WildChat", size=11, fill=INK))
    parts.append(f'<circle cx="{plot_l + 92}" cy="{top - 44}" r="5" fill="{AEI}"/>')
    parts.append(text(plot_l + 104, top - 40, COMPARATOR_LABEL, size=11, fill=INK))

    for i, g in enumerate(rows):
        cy = top + i * ROW_H + ROW_H / 2
        thin = g["n_tasks"] < 3
        op = "0.45" if thin else "1"
        label_fill = FAINT if thin else INK
        parts.append(f'<line x1="{x(min(g["ours"], g["aei"])):.1f}" '
                     f'x2="{x(max(g["ours"], g["aei"])):.1f}" y1="{cy:.1f}" y2="{cy:.1f}" '
                     f'stroke="{RULE}" stroke-width="2.5" stroke-linecap="round" opacity="{op}"/>')
        parts.append(f'<circle cx="{x(g["ours"]):.1f}" cy="{cy:.1f}" r="5.5" fill="{OURS}" '
                     f'stroke="{PAPER}" stroke-width="1.5" opacity="{op}"/>')
        parts.append(f'<circle cx="{x(g["aei"]):.1f}" cy="{cy:.1f}" r="5.5" fill="{AEI}" '
                     f'stroke="{PAPER}" stroke-width="1.5" opacity="{op}"/>')
        parts.append(text(label_r, cy + 4, g["name"], size=12, fill=label_fill, anchor="end"))
        parts.append(text(n_r, cy + 4, g["n_tasks"], size=9.5, fill=FAINT, family=MONO, anchor="end"))
        gap = g["aei"] - g["ours"]
        parts.append(text(plot_r + 18, cy + 4, f"{'+' if gap >= 0 else '−'}{abs(gap):.0f}",
                          size=9.5, fill=FAINT, family=MONO, anchor="start"))

    thin_n = sum(1 for g in rows if g["n_tasks"] < 3)
    parts.append(text(
        48, H - 96,
        f"Sorted by WildChat share. The {thin_n} activities resting on fewer than three tasks are "
        "drawn back — they carry a single task's sampling noise.",
        size=11, fill=MUTED,
    ))
    parts.append(footer(W, H, meta["source_line"]))
    return frame(W, H, "".join(parts))


# --------------------------------------------------------------------------- #
# figure 4: the distributions
# --------------------------------------------------------------------------- #


def histogram(tasks, meta) -> str:
    W, H = 1000, 570
    left, right, top, bot = 96, W - 60, 150, H - 190
    bins = 10

    def count(key):
        c = [0] * bins
        for t in tasks:
            c[min(bins - 1, int(t[key] / (100 / bins)))] += 1
        return c

    co, ca = count("ours"), count("aei")
    peak = max(co + ca)
    bin_w = (right - left) / bins

    parts = [heading(
        W,
        "Both sources spread tasks widely",
        "Number of O*NET tasks per ten-point band of augmentation share",
    )]

    for f in (0, 0.25, 0.5, 0.75, 1):
        yy = top + (1 - f) * (bot - top)
        parts.append(f'<line x1="{left}" x2="{right}" y1="{yy:.1f}" y2="{yy:.1f}" stroke="{HAIRLINE}"/>')
        parts.append(text(left - 12, yy + 3.5, round(f * peak), size=10.5, fill=FAINT,
                          family=MONO, anchor="end"))

    parts.append(text(left - 12, top - 16, "TASKS", size=9.5, fill=MUTED, family=MONO,
                      anchor="end", spacing="1.4"))
    parts.append(f'<rect x="{right - 150}" y="{top - 52}" width="10" height="10" fill="{OURS}"/>')
    parts.append(text(right - 134, top - 43, "WildChat", size=11, fill=INK))
    parts.append(f'<rect x="{right - 56}" y="{top - 52}" width="10" height="10" fill="{AEI}"/>')
    parts.append(text(right - 40, top - 43, "AEI", size=11, fill=INK))

    for i in range(bins):
        x0 = left + i * bin_w
        for counts, colour, offset in ((co, OURS, 0.10), (ca, AEI, 0.52)):
            h = (counts[i] / peak) * (bot - top)
            parts.append(f'<rect x="{x0 + bin_w * offset:.1f}" y="{bot - h:.1f}" '
                         f'width="{bin_w * 0.38:.1f}" height="{h:.1f}" fill="{colour}" opacity="0.8"/>')
        parts.append(text(x0 + bin_w / 2, bot + 20, f"{i * 10}–{i * 10 + 10}",
                          size=10, fill=FAINT, family=MONO, anchor="middle"))

    parts.append(text(
        48, H - 96,
        "WildChat sd 16.9 points against AEI's 19.0 — comparable spread, shifted about 16 points "
        "lower. Neither source is compressed against the 100% ceiling.",
        size=11, fill=MUTED,
    ))
    parts.append(footer(W, H, meta["source_line"]))
    return frame(W, H, "".join(parts))


# --------------------------------------------------------------------------- #


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="out/h2_slopegraph.json")
    ap.add_argument("--out-dir", default="out/figures")
    ap.add_argument("--background", help="figure background, e.g. #FFFFFF")
    ap.add_argument("--comparator-label", help='name for the AEI series, e.g. "Claude.ai May 2026"')
    ap.add_argument("--suffix", default="", help="appended to each filename, for variants")
    ap.add_argument("--only", help="comma-separated figure keys; default is all four")
    args = ap.parse_args()

    global PAPER, COMPARATOR_LABEL
    if args.background:
        PAPER = args.background
    if args.comparator_label:
        COMPARATOR_LABEL = args.comparator_label

    payload = json.loads(Path(args.data).read_text())
    tasks, groups, meta = payload["tasks"], payload["groups"], payload["meta"]

    ranks_ours = average_ranks([t["ours"] for t in tasks])
    ranks_aei = average_ranks([t["aei"] for t in tasks])
    for t, ro, ra in zip(tasks, ranks_ours, ranks_aei):
        t["rOurs"], t["rAei"] = ro, ra

    meta["source_line"] = (
        f'WildChat: {meta["n_tasks"]} O*NET tasks x {meta["quota"]} conversations, '
        f'judge openai/gpt-5.6-luna, equal-quota draw seed 20260810.  '
        f'Comparator: AEI release aei_claude_ai_2026-06-26, period 2026-05-01, '
        f'global, O*NET task level.'
    )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    builders = {
        "fig1-slopegraph-percentage": lambda: slopegraph(tasks, meta, mode="pct"),
        "fig2-slopegraph-rank": lambda: slopegraph(tasks, meta, mode="rank"),
        "fig3-dumbbell-work-activity": lambda: dumbbell(groups, meta),
        "fig4-distributions": lambda: histogram(tasks, meta),
    }

    wanted = [k.strip() for k in args.only.split(",")] if args.only else list(builders)
    unknown = [k for k in wanted if k not in builders]
    if unknown:
        raise SystemExit(f"unknown figure(s) {unknown}; choose from {list(builders)}")

    for key in wanted:
        svg = builders[key]()
        name = f"{key}{args.suffix}"
        (out_dir / f"{name}.svg").write_text(svg)
        (out_dir / f"{name}.html").write_text(
            f'<title>{name}</title><style>html,body{{margin:0;padding:0;'
            f"background:{PAPER};}}svg{{display:block;}}</style>{svg}"
        )
        w = svg.split('width="')[1].split('"')[0]
        h = svg.split('height="')[1].split('"')[0]
        print(f"{name:<40} {w} x {h}")


if __name__ == "__main__":
    main()
