"""Generate a human-readable recovery brief from an immutable saved plan."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

IST = timezone(timedelta(hours=5, minutes=30))
GREEN = colors.HexColor("#176b56")
INK = colors.HexColor("#182b27")
MUTED = colors.HexColor("#506762")
LINE = colors.HexColor("#dbe4dc")
PALE = colors.HexColor("#f1f6f2")


def money(amount):
    return "Pending" if amount is None else f"INR {amount:,}"


def when(value):
    if not value:
        return "Pending"
    return datetime.fromisoformat(value).astimezone(IST).strftime("%d %b %Y, %H:%M IST")


def generate_report(snapshot: dict) -> bytes:
    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=38,
        rightMargin=38,
        topMargin=44,
        bottomMargin=46,
        title="TravelRescue recovery summary",
    )
    normal = ParagraphStyle(
        "Body",
        fontName="Helvetica",
        fontSize=10,
        leading=14,
        textColor=INK,
        spaceAfter=5,
    )
    small = ParagraphStyle(
        "Small", parent=normal, fontSize=8.5, leading=11, textColor=MUTED
    )
    section = ParagraphStyle(
        "Section",
        parent=normal,
        fontName="Helvetica-Bold",
        fontSize=14,
        leading=18,
        spaceBefore=12,
        spaceAfter=7,
    )
    title = ParagraphStyle(
        "Title",
        parent=normal,
        fontName="Helvetica-Bold",
        fontSize=24,
        leading=30,
        spaceAfter=8,
    )
    label = ParagraphStyle(
        "Label", parent=small, fontName="Helvetica-Bold", textColor=GREEN
    )
    value = ParagraphStyle(
        "Value", parent=normal, fontName="Helvetica-Bold", fontSize=16, leading=21
    )
    header = ParagraphStyle(
        "TableHeader", parent=small, fontName="Helvetica-Bold", textColor=colors.white
    )
    story = []

    def para(text, style=normal):
        return Paragraph(
            escape(str(text).replace("₹", "INR ")).replace("\n", "<br/>"), style
        )

    def add(text, style=normal):
        story.append(para(text, style))

    def table(rows, widths, first_row_header=True):
        rendered = [
            [
                para(cell, header if first_row_header and i == 0 else small)
                for cell in row
            ]
            for i, row in enumerate(rows)
        ]
        tab = Table(
            rendered,
            colWidths=widths,
            repeatRows=1 if first_row_header else 0,
            hAlign="LEFT",
        )
        styles = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 8),
            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LINEBELOW", (0, 0), (-1, -1), 0.35, LINE),
        ]
        if first_row_header:
            styles += [
                ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
            ]
        tab.setStyle(TableStyle(styles))
        story.append(tab)

    request = snapshot["request"]
    case = request["case"]
    bookings = request["bookings"]
    decision = snapshot["decision"]
    choice = snapshot["selected"]
    guidance = snapshot.get("guidance", {})
    add("TRAVELRESCUE AI  /  SYNTHETIC REPLAY", label)
    add("Recovery summary", title)
    add(
        f"Case {case['case_id']}  |  Revision {snapshot['revision']}  |  Saved {when(snapshot['saved_at'])}",
        small,
    )
    add(
        "Preferred plan saved for review. No reservation, payment, claim or provider communication has occurred."
    )
    add("Preferred journey", section)
    add(f"{choice.get('mode', 'Original coach')}  |  {choice['id']}", value)
    add(
        f"Delhi departure {when(choice.get('departure'))}  |  Manali arrival {when(choice['arr'])}"
    )
    add(
        f"Recovery decision: {decision['state']}  |  Scheduled arrival {when(decision['scheduled_arrival'])}  |  Revised arrival {when(decision['revised_arrival'])}"
    )
    add(
        f"Simulated clock {when(decision['clock'])}  |  Delhi readiness {when(decision.get('readiness'))}",
        small,
    )
    metrics = Table(
        [
            [
                para("NEW PARTY SPEND", label),
                para("PREPAID AT RISK", label),
                para("POSSIBLE REFUND", label),
            ],
            [
                para(money(choice["cash_inr"]), value),
                para(money(choice["total_at_risk_inr"]), value),
                para(money(decision.get("potential_refund_inr")), value),
            ],
        ],
        colWidths=[doc.width / 3] * 3,
        hAlign="LEFT",
    )
    metrics.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), PALE),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.extend([Spacer(1, 7), metrics, Spacer(1, 5)])
    add(
        "A possible refund is subject to the fictional terms and supplier approval. It is excluded from cash required.",
        small,
    )
    add("Original reservations", section)
    rows = [["Booking", "Route / service", "Scheduled start and end", "Paid (party)"]]
    for booking in bookings:
        rows.append(
            [
                f"{booking['kind']} / {booking['id']}",
                booking["route"],
                f"{when(booking['start'])}\n{when(booking['end'])}",
                money(booking["paid_inr"]),
            ]
        )
    table(rows, [100, 135, doc.width - 305, 70])
    add("Follow-up and deadlines", section)
    add(
        f"Estimated hotel arrival {when(choice['hotel_arrival'])}. Room hold {when(case['hold_until'])}. "
        f"{'Request written confirmation.' if choice['hotel_contact'] else 'Within the supplied hold.'}"
    )
    activity = next(booking for booking in bookings if booking["kind"] == "Activity")
    add(
        f"Estimated activity readiness {when(choice['activity_ready'])}. Activity starts {when(activity['start'])}. "
        f"{'Contact the provider.' if choice['activity_at_risk'] else 'Reachable on the current estimate.'}"
    )
    if choice.get("expires"):
        add(
            f"Quote expiry {when(choice['expires'])}. Reconfirm availability before committing."
        )
    add(f"Coach refund cutoff {when(case['refund_cutoff'])}.")
    actions = guidance.get("next_actions", [])
    for index, action in enumerate(actions, 1):
        add(
            f"{index}. {action['text']}"
            + (
                f" Deadline {when(action['deadline'])}."
                if action.get("deadline")
                else ""
            )
        )
    add("Insurance review", section)
    add(
        f"Review state: {decision['policy_check'].replace('_', ' ')}. Fictional policy terms apply. Obtain matching policy and carrier evidence for human review. No payout is guaranteed."
    )
    add("Evidence and handoff", section)
    evidence_rows = [["Booking", "Receipt evidence retained"]]
    for booking in bookings:
        citations = booking.get("evidence", {})
        present = [
            f"{field}: p. {cite['page']}" for field, cite in citations.items() if cite
        ]
        missing = [
            field
            for field in ("id", "kind", "route", "start", "end", "party", "paid_inr")
            if not citations.get(field)
        ]
        summary = ", ".join(present) if present else "User-verified entry"
        if missing:
            summary += ". Manual or unresolved source: " + ", ".join(missing)
        evidence_rows.append([booking["id"], summary])
    table(evidence_rows, [118, doc.width - 118])
    add(
        f"Source provenance: {snapshot.get('source_provenance', 'Legacy saved plan')}. The matching JSON export contains complete receipt excerpts, original values, revision history and rule settings.",
        small,
    )
    for draft in guidance.get("provider_drafts", []):
        add(f"Draft for {draft['recipient']}: {draft['subject']}", section)
        add(draft["body"])

    def page_footer(canvas, document):
        width, _ = A4
        canvas.setStrokeColor(LINE)
        canvas.line(document.leftMargin, 34, width - document.rightMargin, 34)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(MUTED)
        canvas.drawString(
            document.leftMargin, 22, "TravelRescue AI | Fictional hackathon evidence"
        )
        canvas.drawRightString(
            width - document.rightMargin, 22, f"Page {document.page}"
        )

    doc.build(story, onFirstPage=page_footer, onLaterPages=page_footer)
    return output.getvalue()
