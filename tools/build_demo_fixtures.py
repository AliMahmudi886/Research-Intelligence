"""Regenerate the two redistributable, fictional PDF fixtures using ReportLab."""

from pathlib import Path

from reportlab.lib import colors
from reportlab.pdfgen import canvas


OUTPUT = Path(__file__).resolve().parents[1] / "api" / "demo_data"
PAPERS = {
    "atlas": (
        "Atlas: retrieval under controlled conditions",
        "Dataset: Mosaic synthetic evaluation corpus.",
        "Sample size: 120 generated examples.",
        "Protocol: Fixed held-out split with blinded review.",
        "Baseline: Exact keyword matching.",
        "Result: Precision = 78 %.",
        "Limitation: Long passages require additional review.",
    ),
    "beacon": (
        "Beacon: retrieval on a shifted corpus",
        "Dataset: Mosaic shifted synthetic evaluation corpus.",
        "Sample size: 80 generated examples.",
        "Protocol: Shifted held-out split with independent review.",
        "Baseline: Exact keyword matching.",
        "Result: Precision = 81 %.",
        "Limitation: Rare paraphrases require additional review.",
    ),
}


def render(name, title, rows):
    document = canvas.Canvas(str(OUTPUT / f"{name}.pdf"), pagesize=(612, 792), invariant=True, pageCompression=1)
    document.setTitle(title)
    document.setAuthor("Research Intelligence demo fixtures")
    document.setFillColor(colors.HexColor("#203851"))
    document.rect(0, 674, 612, 118, fill=1, stroke=0)
    document.setFillColor(colors.white)
    document.setFont("Helvetica-Bold", 20)
    document.drawString(55, 712, title)
    document.setFont("Helvetica", 12)
    document.drawString(55, 746, "RESEARCH INTELLIGENCE / SYNTHETIC DOCUMENT")
    document.setFillColor(colors.HexColor("#203851"))
    document.setFont("Helvetica", 12)
    for position, row in enumerate(rows):
        document.drawString(55, 620 - position * 34, row)
    document.drawString(55, 98, "Fictional methods, numbers and publications. For software demonstration only.")
    document.showPage()
    document.save()


if __name__ == "__main__":
    OUTPUT.mkdir(exist_ok=True)
    for key, (title, *lines) in PAPERS.items():
        render(key, title, ["Objective: Exercise the evidence review workflow.", "Method: Lexical retrieval and screening.", *lines])
