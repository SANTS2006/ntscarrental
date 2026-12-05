"""PDF rendering (ReportLab). All text is XML-escaped before it reaches Paragraph markup."""
import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_styles = getSampleStyleSheet()


def _p(text, style="BodyText"):
    return Paragraph(escape(str(text)).replace("\n", "<br/>"), _styles[style])


def _table(rows):
    t = Table([[_p(k), _p(v)] for k, v in rows], colWidths=[55 * mm, 115 * mm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def render(title: str, sections: list) -> bytes:
    """sections: [(heading, [(label, value)] | str)]"""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=title, leftMargin=18 * mm, rightMargin=18 * mm)
    story = [_p(title, "Title")]
    for heading, body in sections:
        story += [Spacer(1, 4 * mm), _p(heading, "Heading3")]
        story.append(_table(body) if isinstance(body, list) else _p(body))
    doc.build(story)
    return buf.getvalue()


def agreement_pdf(agreement) -> bytes:
    c = agreement.content
    cur = c["currency"]
    sigs = [(s.role.title(), f"{s.typed_name} at {s.created_at:%Y-%m-%d %H:%M UTC} (IP {s.ip_address or 'n/a'})")
            for s in agreement.signatures.all()] or [("Signatures", "Not yet signed")]
    mileage = f"{c['mileage_allowance_km']} km" if c["mileage_allowance_km"] else "Unlimited"
    return render(f"Rental Agreement {agreement.number}", [
        ("Rental company", [("Name", c["company"]["name"]), ("Address", c["company"]["address"]),
                            ("Phone / email", f"{c['company']['phone']} {c['company']['email']}")]),
        ("Customer and driver", [("Name", c["customer"]["name"]), ("Contact", f"{c['customer']['phone']} {c['customer']['email']}"),
                                 ("Licence", f"{c['driver'].get('licence_number', '')} (expires {c['driver'].get('licence_expiry', '')})")]),
        ("Vehicle", [("Vehicle", f"{c['vehicle']['name']} {c['vehicle']['year']}"),
                     ("Registration", c["vehicle"]["registration_number"]), ("VIN", c["vehicle"]["vin"] or "-")]),
        ("Rental", [("Reservation", c["reservation"]), ("Pickup", c["pickup_location"]), ("Return", c["return_location"]),
                    ("From", c["start_at"]), ("To", c["end_at"]), ("Duration", f"{c['days']} day(s)"),
                    ("Rental price", f"{cur} {c['rental_price']}"), ("Security deposit", f"{cur} {c['security_deposit']}")]),
        ("Charges and cover", [("Mileage allowance", mileage), ("Excess mileage per km", f"{cur} {c['excess_mileage_charge_per_km']}"),
                               ("Late return per day", f"{cur} {c['late_return_charge_per_day']}"),
                               ("Insurance", f"{c['insurance']['insurer'] or '-'} {c['insurance']['policy_number']}")]),
        ("Fuel policy", c["fuel_policy"]), ("Damage liability", c["damage_liability"]),
        ("Cancellation terms", c["cancellation_terms"]), ("Terms and conditions", c["terms"]),
        ("Signatures", sigs),
        ("Integrity", f"Content SHA-256: {agreement.content_hash}"),
    ])


def _damage(items):
    return "\n".join(f"{d['area']}: {d['description']}" for d in items) or "None recorded"


def handover_pdf(h) -> bytes:
    r = h.reservation
    return render(f"Vehicle Handover {r.reference}", [
        ("Rental", [("Vehicle", f"{r.vehicle.name} ({r.vehicle.registration_number})"), ("Customer", r.customer.full_name),
                    ("Date", f"{h.created_at:%Y-%m-%d %H:%M UTC}"), ("Staff", h.performed_by.full_name)]),
        ("Condition", [("Mileage", f"{h.mileage_km} km"), ("Fuel", f"{h.fuel_level}/8"), ("Existing damage", _damage(h.existing_damage)),
                       ("Accessories", ", ".join(h.accessories) or "None"), ("Notes", h.notes or "-")]),
        ("Customer acknowledgement", [("Name", h.customer_ack_name)]),
    ])


def return_pdf(x) -> bytes:
    r = x.reservation
    h = r.handover
    return render(f"Return Inspection {r.reference}", [
        ("Rental", [("Vehicle", f"{r.vehicle.name} ({r.vehicle.registration_number})"), ("Customer", r.customer.full_name),
                    ("Returned", f"{x.returned_at:%Y-%m-%d %H:%M UTC}"), ("Staff", x.performed_by.full_name)]),
        ("Before and after", [("Mileage", f"{h.mileage_km} km -> {x.mileage_km} km"), ("Fuel", f"{h.fuel_level}/8 -> {x.fuel_level}/8"),
                              ("Damage at collection", _damage(h.existing_damage)), ("New damage", _damage(x.new_damage)),
                              ("Exterior", x.exterior_notes or "-"), ("Interior", x.interior_notes or "-")]),
        ("Additional charges", [(c["label"], f"{r.currency} {c['amount']}") for c in x.charges] or "None"),
    ])
