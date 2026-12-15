from __future__ import annotations

from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


_REPLACEMENTS = str.maketrans(
    {
        "\u2013": "-",
        "\u2014": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u00a0": " ",
    }
)


def _plain(value) -> str:
    if value is None:
        return "-"
    text = str(value).translate(_REPLACEMENTS).strip()
    return text or "-"


def _paragraph(value, style):
    return Paragraph(escape(_plain(value)), style)


def _section_title(text, style):
    return Paragraph(escape(text), style)


def _info_table(rows, styles, *, widths=None):
    data = [
        [
            _paragraph(label, styles["table_label"]),
            _paragraph(value, styles["table_value"]),
        ]
        for label, value in rows
    ]
    table = Table(data, colWidths=widths or [46 * mm, 118 * mm], hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#E5E7EB")),
            ]
        )
    )
    return table


def _draw_page_footer(canvas, doc, *, preliminary=False):
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor("#D1D5DB"))
    canvas.setLineWidth(0.4)
    canvas.line(18 * mm, 14 * mm, A4[0] - 18 * mm, 14 * mm)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#6B7280"))
    canvas.drawString(18 * mm, 9 * mm, "PRELIMINARY - NOT FINALIZED" if preliminary else "Ajebo Fix - Confidential Vehicle Health Record")
    canvas.drawRightString(A4[0] - 18 * mm, 9 * mm, f"Page {doc.page}")
    canvas.restoreState()


def build_assessment_pdf(*, report: dict) -> bytes:
    """Render one owner-safe finalized assessment report as a real PDF file."""

    preliminary = report.get("preliminary", False)
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=22 * mm,
        title="Preliminary Vehicle Health & Risk Report" if preliminary else "Vehicle Health & Risk Report",
        author="Ajebo Fix",
        subject="Preliminary, incomplete assessment" if preliminary else "Finalized professional vehicle assessment",
    )

    base = getSampleStyleSheet()
    styles = {
        "title": ParagraphStyle(
            "AuraTitle",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=21,
            leading=25,
            textColor=colors.HexColor("#111827"),
            alignment=TA_CENTER,
            spaceAfter=8,
        ),
        "subtitle": ParagraphStyle(
            "AuraSubtitle",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=10,
            leading=14,
            textColor=colors.HexColor("#6B7280"),
            alignment=TA_CENTER,
            spaceAfter=18,
        ),
        "section": ParagraphStyle(
            "AuraSection",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=18,
            textColor=colors.HexColor("#111827"),
            spaceBefore=10,
            spaceAfter=8,
        ),
        "body": ParagraphStyle(
            "AuraBody",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=10,
            leading=15,
            textColor=colors.HexColor("#1F2937"),
            spaceAfter=7,
        ),
        "muted": ParagraphStyle(
            "AuraMuted",
            parent=base["BodyText"],
            fontName="Helvetica",
            fontSize=9,
            leading=13,
            textColor=colors.HexColor("#6B7280"),
            spaceAfter=6,
        ),
        "table_label": ParagraphStyle(
            "AuraTableLabel",
            parent=base["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=12,
            textColor=colors.HexColor("#6B7280"),
        ),
        "table_value": ParagraphStyle(
            "AuraTableValue",
            parent=base["BodyText"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=13,
            textColor=colors.HexColor("#111827"),
        ),
    }

    story = []
    title = report["title_page"]
    overview = report["vehicle_overview"]
    health = report["current_health_status"]
    risk = report["risk"]

    story.append(_paragraph("AJEBO FIX   /   AURA", styles["section"]))
    if report.get("illustrated"):
        story.append(_paragraph("ILLUSTRATED COPY · Current approved photographs", styles["table_label"]))
    story.append(_paragraph("Preliminary Vehicle Health & Risk Report" if preliminary else "Vehicle Health & Risk Report", styles["title"]))
    if preliminary:
        story.append(_paragraph("PRELIMINARY - NOT FINALIZED. Assessment and investigations are still in progress. Findings and recommendations may change. This is not a clearance or repair authorization.", styles["table_value"]))
    story.append(
        _paragraph(
            "Professional assessment summary for informed ownership decisions.",
            styles["subtitle"],
        )
    )
    story.append(
        _info_table(
            [
                ("Powered by", title.get("powered_by", "Ajebo Fix")),
                ("Report reference", report.get("reference")),
                ("Version", report.get("version")),
                *( [("Assessment recorded", title["assessment_date"])] if title.get("assessment_date") else [] ),
                (
                    "Issued on",
                    title["issued_date"].strftime("%Y-%m-%d %H:%M WAT" if preliminary else "%Y-%m-%d")
                    if title.get("issued_date")
                    else "-",
                ),
                ("Vehicle VIN", title.get("vehicle_vin")),
                ("Location", title.get("location")),
                ("Advisor" if preliminary else "Finalized by", title.get("professional")),
                ("Engine", title.get("engine_number")),
                ("Mileage", title.get("current_mileage")),
            ],
            styles,
        )
    )

    story.append(Spacer(1, 12 * mm))
    story.append(_paragraph("Confidential professional vehicle record. Receipt of this report is not repair authorization or a quotation.", styles["muted"]))
    story.append(PageBreak())
    story.append(_section_title("1. Vehicle Overview", styles["section"]))
    story.append(
        _info_table(
            [
                (
                    "Vehicle",
                    " ".join(
                        _plain(part)
                        for part in (
                            overview.get("brand"),
                            overview.get("model"),
                            overview.get("year"),
                        )
                        if part is not None
                    ),
                ),
                ("Engine Type", overview.get("engine_type")),
                ("Transmission", overview.get("transmission")),
                ("Usage Pattern", overview.get("usage_pattern")),
                (
                    "Ownership Duration",
                    f"{overview['ownership_duration']} days"
                    if overview.get("ownership_duration") is not None
                    else "-",
                ),
            ],
            styles,
        )
    )

    story.append(_section_title("Scope and limitations", styles["section"]))
    story.append(_paragraph(title.get("scope"), styles["body"]))
    story.append(_paragraph(title.get("limitations"), styles["body"]))
    story.append(_section_title("2. Current Health Status", styles["section"]))
    story.append(
        _info_table(
            list(report.get("systems", health).items()),
            styles,
        )
    )
    story.append(
        _paragraph(
            "Health status reflects professional assessment and monitoring. "
            "It does not constitute a mechanical diagnosis.",
            styles["muted"],
        )
    )

    story.append(_section_title("Vehicle Risk Score", styles["section"]))
    story.append(
        _info_table(
            [
                ("Risk Level", risk.get("label")),
                ("Risk Score", f"{risk['score']}/100" if risk.get("score") is not None else "Incomplete - no full risk score"),
            ],
            styles,
        )
    )

    story.append(_section_title("3. Identified Risks", styles["section"]))
    if report["identified_risks"]:
        for index, item in enumerate(report["identified_risks"], start=1):
            story.append(_paragraph(f"Risk {index}", styles["table_value"]))
            story.append(
                _info_table(
                    [
                        ("Description", item.get("description")),
                        ("Likely Cause", item.get("likely_cause")),
                        ("Potential Consequence", item.get("potential_consequence")),
                    ],
                    styles,
                )
            )
            story.append(Spacer(1, 4 * mm))
    else:
        story.append(_paragraph("No additional risks documented. Review inspection limits.", styles["muted"]))

    urgency = report["urgency_classification"]
    story.append(_section_title("4. Urgency Classification", styles["section"]))
    story.append(
        _info_table(
            [
                ("Immediate Attention", ", ".join(urgency.get("immediate_attention") or []) or "None"),
                ("Monitoring Closely", ", ".join(urgency.get("monitoring_closely") or []) or "None"),
                (
                    "Preventive Recommendations",
                    ", ".join(urgency.get("preventive_recommendations") or []) or "None",
                ),
            ],
            styles,
        )
    )

    story.append(_section_title("5. Cost vs Consequence Analysis", styles["section"]))
    story.append(_paragraph(report["cost_vs_consequence"].get("summary"), styles["body"]))

    story.append(_section_title("6. Recommended Treatment Paths", styles["section"]))
    if report["treatment_paths"]:
        for option in report["treatment_paths"]:
            heading = f"Option {_plain(option.get('option_code'))}: {_plain(option.get('title'))}"
            story.append(_paragraph(heading, styles["table_value"]))
            story.append(_paragraph(option.get("description"), styles["body"]))
    else:
        story.append(_paragraph("No treatment paths documented.", styles["muted"]))

    recommendation = report["professional_recommendation"]
    story.append(_section_title("7. Professional Recommendation", styles["section"]))
    story.append(_paragraph(recommendation.get("statement"), styles["body"]))
    story.append(
        _paragraph(
            f"Advisor: {_plain(recommendation.get('advisor'))}",
            styles["muted"],
        )
    )

    field = report.get("protocol")
    if field:
        story.append(PageBreak())
        story.append(_section_title("Inspection coverage & professional review", styles["section"]))
        story.append(_paragraph(f"{field['assessed']} of {field['applicable']} applicable items assessed, {field['excluded']} excluded.", styles["body"]))
        story.append(_paragraph("Limited to documented checks. This report does not certify roadworthiness.", styles["muted"]))
        for line in field["lines"]:
            story.append(_paragraph(line["label"] + " / " + line["date"][:10] + " / Professional #" + str(line["author"]), styles["table_label"]))
            story.append(_paragraph(line["text"], styles["body"]))
    if report.get("findings"):
        story.append(PageBreak())
        story.append(_section_title("Evidence-led findings and restoration", styles["section"]))
        for finding in report["findings"]:
            story.append(_paragraph(f"{finding['system']} - {finding['classification']}", styles["table_label"]))
            for key, label in (("area", "Area"), ("statement", "Finding"), ("kind", "Evidence type"), ("measurement", "Measurement"), ("evidence", "Evidence reference"), ("recommendation", "Recommendation"), ("restoration_options", "Options"), ("priority", "Priority"), ("provider", "Provider"), ("recorded_at", "Recorded")):
                if finding.get(key):
                    story.append(_paragraph(f"{label}: {finding[key]}", styles["table_value"]))
            for media_id, image_bytes in finding.get("illustrations", []):
                from reportlab.platypus import Image as ReportImage, KeepTogether
                story.append(KeepTogether([ReportImage(BytesIO(image_bytes), width=155*mm, height=90*mm, kind="proportional"),
                    _paragraph(f"{finding['system']} / Evidence #{media_id}", styles["muted"])]))
            story.append(Spacer(1, 4 * mm))
    if report.get("addenda"):
        story.append(PageBreak())
        story.append(_section_title("8. Corrections & Addenda", styles["section"]))
        story.append(
            _paragraph(
                "Dated professional additions to the assessment record. Later entries may clarify or supersede earlier observations.",
                styles["muted"],
            )
        )
        for addendum in report["addenda"]:
            category = _plain(addendum.get("category")).replace("_", " ").title()
            recorded = (
                addendum["created_at"].strftime("%Y-%m-%d %H:%M")
                if addendum.get("created_at")
                else "-"
            )
            story.append(_paragraph(category, styles["table_value"]))
            story.append(
                _info_table(
                    [
                        ("Recorded", recorded),
                        ("Advisor", addendum.get("advisor")),
                        ("Reason", addendum.get("reason")),
                    ],
                    styles,
                )
            )
            story.append(_paragraph(addendum.get("statement"), styles["body"]))
            story.append(Spacer(1, 4 * mm))

    story.append(Spacer(1, 6 * mm))
    story.append(
        _paragraph(
            "This report reflects professional assessment conducted by Ajebo Fix. "
            "It is intended to support informed decision-making and long-term vehicle care.",
            styles["muted"],
        )
    )

    document.build(
        story,
        onFirstPage=lambda canvas, doc: _draw_page_footer(canvas, doc, preliminary=preliminary),
        onLaterPages=lambda canvas, doc: _draw_page_footer(canvas, doc, preliminary=preliminary),
    )
    return buffer.getvalue()
