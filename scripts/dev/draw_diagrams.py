"""Write six of the SVG diagrams in docs/design/diagrams/.

Two are drawn here: inside-pharma-eval and complexity-by-area. The other four
are made by replacing text in the SVGs in diagram_sources/: layers,
system-overview, current-imports and services.

The size and complexity numbers are typed in by hand. They were measured for
the architecture review, docs/design/architecture-review.md. Running this
script does not measure the code again.

Run it from any folder: uv run python scripts/dev/draw_diagrams.py
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "docs" / "design" / "diagrams"
SRC = HERE / "diagram_sources"
FONT = "-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif"


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class Paint:
    fill: str
    stroke: str = "none"


@dataclass(frozen=True)
class Style:
    size: float = 12
    color: str = "#444444"
    bold: bool = False
    anchor: str = "start"


@dataclass(frozen=True)
class Column:
    """One job in pharma_eval and the files that do it."""

    name: str
    job: str
    files: tuple[str, ...]


@dataclass(frozen=True)
class Area:
    """One bar: size in SLOC and the cognitive complexity of its functions."""

    name: str
    sloc: int
    mean: float
    over_15: int


@dataclass(frozen=True)
class Band:
    """A bar color for mean complexity below a limit."""

    color: str
    label: str
    below: float


GREEN = Paint("#d9eddc", "#008a17")
ORANGE = Paint("#fdeae0", "#f47230")
TEAL = Paint("#d9f4ef", "#00b894")
YELLOW = Paint("#fdf2d9", "#f2a600")

TITLE = Style(20, "#191919", bold=True)
SUBTITLE = Style(13, "#666666")
BODY = Style()
DARK = Style(12, "#191919")
MUTED = Style(12, "#666666")
SMALL = Style(11, "#666666")
SMALL_END = Style(11, "#666666", anchor="end")

COLUMNS = (
    Column(
        "agent",
        "Answers a question",
        (
            "graph.py, arms.py",
            "prompts.py, gateway.py",
            "tool_context.py",
            "tools/",
            "warehouse/sql_guard.py",
            "warehouse/governance.py",
            "warehouse/demo.py",
        ),
    ),
    Column("cases", "Defines what to ask", ("questions.py", "experiment.py")),
    Column(
        "scoring",
        "Grades the answers",
        ("evaluation/", "analysis.py", "reporting.py"),
    ),
    Column(
        "bench",
        "Runs the benchmark",
        (
            "benchmark.py",
            "candidate.py",
            "rehearsal.py",
            "live_q1.py",
            "q1_slice.py",
        ),
    ),
)

AREAS = (
    Area("pharma_eval top level", 6390, 4.95, 15),
    Area("pharma_semantic.databricks", 5468, 3.13, 10),
    Area("pharma_eval.warehouse", 3559, 2.23, 0),
    Area("pharma_semantic.shared", 3356, 2.71, 7),
    Area("pharma_data top level", 3086, 4.60, 9),
    Area("pharma_eval.evaluation", 2579, 6.19, 14),
    Area("pharma_load", 2302, 1.59, 0),
    Area("pharma_semantic.neo4j", 2174, 2.47, 4),
    Area("pharma_infra.databricks", 2168, 3.60, 4),
    Area("pharma_infra.fabric", 1854, 2.06, 2),
    Area("pharma_eval.tools", 1773, 3.92, 3),
    Area("pharma_data.golden", 1715, 1.08, 0),
    Area("pharma_eval.sf", 1651, 3.47, 1),
    Area("scripts/live", 1383, 2.79, 0),
    Area("scripts/questions", 1144, 4.45, 2),
    Area("pharma_infra.neo4j", 1016, 2.62, 0),
    Area("scripts top level", 857, 2.89, 1),
    Area("pharma_infra top level", 800, 4.17, 3),
    Area("scripts/dev", 647, 2.86, 0),
    Area("pharma_infra.core", 580, 2.06, 1),
    Area("pharma_settings", 353, 3.23, 1),
)

BANDS = (
    Band("#84b9f3", "under 2.5", 2.5),
    Band("#338ced", "2.5 to 3.5", 3.5),
    Band("#1b64be", "3.5 to 4.5", 4.5),
    Band("#0e3d7e", "over 4.5", 99),
)

# SLOC printed in the source layers.svg, and the number that replaces it.
LAYER_SLOC = (
    (23252, 15952),
    (7665, 7642),
    (6522, 4031),
    (6422, 6418),
    (4814, 4801),
    (3357, 3356),
    (2302, 2302),
    (353, 353),
)


class Svg:
    def __init__(self, width: int, height: int, title: str) -> None:
        self.width = width
        self.height = height
        self.title = title
        self.parts: list[str] = []

    def rect(self, box: Box, paint: Paint, rx: int = 8) -> None:
        self.parts.append(
            f"<rect x='{box.x}' y='{box.y}' width='{box.w}' height='{box.h}' "
            f"rx='{rx}' fill='{paint.fill}' stroke='{paint.stroke}' "
            "stroke-width='1.5'/>"
        )

    def text(self, x: float, y: float, text: str, style: Style = BODY) -> None:
        weight = 700 if style.bold else "normal"
        self.parts.append(
            f"<text x='{x}' y='{y}' font-size='{style.size}' "
            f"font-weight='{weight}' fill='{style.color}' "
            f"text-anchor='{style.anchor}'>{escape(text)}</text>"
        )

    def card(self, box: Box, paint: Paint, name: str, line: str) -> None:
        self.rect(box, paint)
        self.text(box.x + 12, box.y + 21, name, Style(14, "#191919", bold=True))
        self.text(box.x + 12, box.y + 39, line)

    def save(self, path: Path) -> None:
        title = escape(self.title)
        head = (
            "<svg xmlns='http://www.w3.org/2000/svg' "
            f"width='{self.width}' height='{self.height}' "
            f"viewBox='0 0 {self.width} {self.height}' font-family='{FONT}' "
            f"role='img' aria-label='{title}'><title>{title}</title>"
            "<defs><marker id='a' viewBox='0 0 10 10' refX='9' refY='5' "
            "markerWidth='7' markerHeight='7' orient='auto'>"
            "<path d='M0,0 L10,5 L0,10 z' fill='context-stroke'/></marker></defs>"
            "<rect width='100%' height='100%' fill='#ffffff'/>"
        )
        svg = head + "\n".join(self.parts) + "</svg>\n"
        path.write_text(svg, encoding="utf-8")


def read_source(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def inside_eval(out: Path) -> None:
    svg = Svg(980, 436, "Inside pharma_eval")
    svg.text(24, 36, "Four jobs live in one package today", TITLE)
    svg.text(
        24,
        58,
        "Each column is one job and the subpackage it becomes. "
        "Files are listed by where they are now.",
        SUBTITLE,
    )
    for i, column in enumerate(COLUMNS):
        x = 24 + 236 * i
        svg.rect(Box(x, 78, 224, 210), ORANGE)
        svg.text(x + 14, 102, column.name, Style(15, "#191919", bold=True))
        svg.text(x + 14, 121, column.job)
        for j, file in enumerate(column.files):
            svg.text(x + 14, 148 + 19 * j, file, DARK)
    svg.text(24, 316, "Files that leave the package", Style(13, "#191919", bold=True))
    svg.card(
        Box(24, 328, 244, 52),
        GREEN,
        "pharma_clients",
        "warehouse/sql, errors, principals, config",
    )
    svg.card(Box(280, 328, 164, 52), YELLOW, "pharma_settings", "warehouse_names.py")
    svg.card(Box(456, 328, 152, 52), YELLOW, "pharma_budget", "budget.py")
    svg.card(Box(620, 328, 152, 52), TEAL, "pharma_load", "fingerprints.py")
    svg.card(Box(784, 328, 172, 52), GREEN, "pharma_infra", "warehouse/stage_b_*.py")
    notes = (
        "Task D3 in the plan splits sf/ and snowflake_catalog.py. Compilation and "
        "catalog mapping go to pharma_semantic, fingerprints to pharma_load,",
        "connections to pharma_clients and deployment checks to pharma_infra.",
    )
    for i, note in enumerate(notes):
        svg.text(24, 404 + 17 * i, note, Style(12, "#777777"))
    svg.save(out / "inside-pharma-eval.svg")


def complexity(out: Path) -> None:
    svg = Svg(980, 150 + 24 * len(AREAS) + 34, "Size and complexity by area")
    svg.text(24, 36, "Size and complexity by area", TITLE)
    svg.text(
        24,
        58,
        "Bar length is size in SLOC. "
        "Shade is the mean cognitive complexity of the functions.",
        SUBTITLE,
    )
    svg.text(24, 92, "Mean complexity:", MUTED)
    for i, band in enumerate(BANDS):
        svg.rect(Box(136 + 110 * i, 81, 14, 14), Paint(band.color), rx=3)
        svg.text(156 + 110 * i, 92, band.label, MUTED)
    svg.text(904, 92, "Functions", SMALL_END)
    svg.text(904, 106, "over 15", SMALL_END)
    largest = max(area.sloc for area in AREAS)
    for i, area in enumerate(AREAS):
        y = 124 + 24 * i
        width = round(560 * area.sloc / largest, 1)
        color = next(band.color for band in BANDS if area.mean < band.below)
        svg.text(244, y + 13, area.name, Style(12, "#191919", anchor="end"))
        svg.rect(Box(254, y, width, 18), Paint(color), rx=3)
        svg.text(260 + width, y + 13, f"{area.sloc:,}", SMALL)
        over = Style(12, "#191919", bold=area.over_15 > 0, anchor="end")
        svg.text(904, y + 13, str(area.over_15), over)
    svg.text(
        24,
        svg.height - 16,
        "Hot spots: pharma_eval top level, pharma_eval.evaluation, "
        "the pharma_data generators and pharma_semantic.databricks.",
        MUTED,
    )
    svg.save(out / "complexity-by-area.svg")


def replace_all(name: str, svg: str, pairs: Sequence[tuple[str, str]]) -> str:
    for old, new in pairs:
        if old not in svg:
            raise ValueError(f"{name}: text to replace not found: {old}")
        svg = svg.replace(old, new)
    return svg


def patch(out: Path, name: str, pairs: Sequence[tuple[str, str]]) -> None:
    svg = replace_all(name, read_source(name), pairs)
    (out / name).write_text(svg, encoding="utf-8")


def layers(out: Path) -> None:
    name = "layers.svg"
    svg = read_source(name)
    old_largest, new_largest = LAYER_SLOC[0]
    for old, new in LAYER_SLOC:
        old_width = max(4.0, old * 200 / old_largest)
        new_width = max(4.0, new * 200 / new_largest)
        svg, bars = re.subn(
            rf"width='{old_width:.1f}'", f"width='{new_width:.1f}'", svg
        )
        svg, labels = re.subn(
            rf"<text x='{700 + old_width + 8:.1f}'([^>]*)>{old:,}<",
            rf"<text x='{700 + new_width + 8:.1f}'\1>{new:,}<",
            svg,
        )
        if bars < 1 or labels != 1:
            raise ValueError(f"{name}: {old:,} has {bars} bars and {labels} labels")
    svg, notes = re.subn(r"<text [^>]*>One allowed exception:[^<]*</text>", "", svg)
    if notes != 1:
        raise ValueError(f"{name}: expected 1 exception note, found {notes}")
    pairs = (
        ("scripts/dev, 11 CLIs", "scripts/dev, 8 commands"),
        (
            "pharma_eval: agents, tools, scoring, evaluation, reporting",
            "pharma_eval: agent, tools, runner, evaluation, reporting",
        ),
    )
    svg = replace_all(name, svg, pairs)
    (out / name).write_text(svg, encoding="utf-8")


def main(out: Path = OUT) -> None:
    inside_eval(out)
    complexity(out)
    layers(out)
    patch(
        out,
        "system-overview.svg",
        (
            (
                "11 CLI commands (pharma-data, pharma-load, pharma-dbx, "
                "pharma-neo, pharma-bench, ...)",
                "8 CLI commands (pharma-data, pharma-load, pharma-dbx, "
                "pharma-neo, pharma-candidate, ...)",
            ),
            ("scripts/live (25 guarded live actions)", "scripts/live (13 files)"),
            (">23.3K<", ">16.0K<"),
            ("questions: W (warehouse),", "questions: W, K (warehouse),"),
            (
                "Totals: src 48.2K SLOC, scripts 6.5K, tests 75.4K.",
                "Totals: src 40.8K SLOC, scripts 4.0K, tests 59.7K.",
            ),
        ),
    )
    patch(
        out,
        "current-imports.svg",
        (
            ("tool schemas (59", "tool schemas (40"),
            ("5,728 lines, 40+ files", "5,728 lines, 29 files"),
        ),
    )
    patch(
        out,
        "services.svg",
        (("pharma_eval (scoring, evaluation)", "pharma_eval (evaluation)"),),
    )


if __name__ == "__main__":
    main()
