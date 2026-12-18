from collections.abc import Callable
from datetime import date
from decimal import Decimal

from fpdf import FPDF

from evals.cases import Case
from evals.scan import scan

BUYER_NAME = "GenZ's"
BUYER_ADDRESS = "Park Mall, Unit G-14, New Cairo"
BUYER_TAX_ID = "000-555-777"
INK = (25, 25, 25)
ACCENT = (33, 64, 154)
MUTED = (110, 110, 110)


def amount(value: Decimal | None) -> str:
    return "" if value is None else f"{value:,.2f}"


def quantity(value: Decimal) -> str:
    return f"{value.normalize():f}"


def dashed_tax_id(tax_id: str) -> str:
    return "-".join(tax_id[index : index + 3] for index in range(0, len(tax_id), 3))


def grouped_iban(iban: str) -> str:
    return " ".join(iban[index : index + 4] for index in range(0, len(iban), 4))


def long_date(value: date) -> str:
    return value.strftime("%d %b %Y")


def written_date(value: date) -> str:
    return f"{value.strftime('%B')} {value.day}, {value.year}"


def new_pdf(font: str) -> FPDF:
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font(font, size=10)
    pdf.set_text_color(*INK)
    return pdf


def write_note(pdf: FPDF, case: Case, font: str) -> None:
    if not case.note:
        return
    pdf.ln(4)
    pdf.set_font(font, "I", 8)
    pdf.multi_cell(0, 4, case.note)


def classic(case: Case) -> FPDF:
    pdf = new_pdf("Helvetica")
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, "TAX INVOICE", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(110, 6, case.vendor.name)
    header = [
        ("Invoice No.", case.invoice_number),
        ("Invoice Date", case.invoice_date and case.invoice_date.isoformat()),
        ("Due Date", case.due_date and case.due_date.isoformat()),
        ("PO Number", case.po_number),
    ]
    pdf.set_font("Helvetica", size=9)
    pdf.ln(6)
    pdf.cell(110, 5, case.vendor.address)
    pdf.ln(5)
    pdf.cell(110, 5, f"Tax ID: {dashed_tax_id(case.vendor.tax_id)}")
    pdf.ln(8)
    for label, value in header:
        if value:
            pdf.set_x(120)
            pdf.set_font("Helvetica", "B", 9)
            pdf.cell(30, 5, label)
            pdf.set_font("Helvetica", size=9)
            pdf.cell(0, 5, value, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(0, 5, "Bill To", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=9)
    pdf.cell(0, 5, f"{BUYER_NAME}, {BUYER_ADDRESS}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, f"Tax ID: {BUYER_TAX_ID}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, f"Currency: {case.currency}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    with pdf.table(
        col_widths=(90, 20, 35, 35), text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT")
    ) as table:
        table.row(("Description", "Qty", "Unit Price", "Amount"))
        for line in case.lines:
            table.row(
                (
                    line.description,
                    quantity(line.quantity),
                    amount(line.unit_price),
                    amount(line.line_total),
                )
            )
    pdf.ln(4)
    totals = [("Subtotal", case.subtotal), ("VAT 14%", case.tax_amount), ("Total", case.total)]
    for label, value in totals:
        if value is not None:
            pdf.set_x(120)
            pdf.set_font("Helvetica", "B" if label == "Total" else "", 10)
            pdf.cell(40, 6, label)
            pdf.cell(30, 6, amount(value), align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    pdf.set_font("Helvetica", size=9)
    pdf.cell(0, 5, f"Bank transfer to IBAN: {grouped_iban(case.vendor.iban)}")
    write_note(pdf, case, "Helvetica")
    return pdf


def modern(case: Case) -> FPDF:
    pdf = new_pdf("Helvetica")
    pdf.set_text_color(*ACCENT)
    pdf.set_font("Helvetica", "B", 22)
    pdf.cell(0, 12, case.vendor.name, new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(*MUTED)
    pdf.set_font("Helvetica", size=9)
    pdf.cell(
        0,
        5,
        f"{case.vendor.address}  |  Tax Registration {case.vendor.tax_id}",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_text_color(*INK)
    pdf.ln(6)
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, "Invoice", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=10)
    facts = [
        ("Invoice #", case.invoice_number),
        ("Issued", case.invoice_date and long_date(case.invoice_date)),
        ("Payment due", case.due_date and long_date(case.due_date)),
        ("Order Ref", case.po_number),
        ("Billed to", f"{BUYER_NAME} (Tax Reg. {BUYER_TAX_ID})"),
    ]
    for label, value in facts:
        if value:
            pdf.set_text_color(*MUTED)
            pdf.cell(35, 6, label)
            pdf.set_text_color(*INK)
            pdf.cell(0, 6, value, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    widths = (95, 20, 35, 40)
    pdf.set_fill_color(*ACCENT)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 10)
    for width, title in zip(widths, ("Item", "Qty", "Price", "Total"), strict=True):
        pdf.cell(width, 8, title, fill=True, align="L" if title == "Item" else "R")
    pdf.ln(8)
    pdf.set_text_color(*INK)
    pdf.set_font("Helvetica", size=10)
    for index, line in enumerate(case.lines):
        pdf.set_fill_color(242, 244, 250)
        fill = index % 2 == 1
        values = (
            line.description,
            quantity(line.quantity),
            f"EGP {amount(line.unit_price)}" if line.unit_price is not None else "",
            f"EGP {amount(line.line_total)}",
        )
        for width, value in zip(widths, values, strict=True):
            pdf.cell(width, 7, value, fill=fill, align="L" if width == 95 else "R")
        pdf.ln(7)
    pdf.ln(4)
    totals = [("Net", case.subtotal), ("Tax (14%)", case.tax_amount), ("Amount due", case.total)]
    for label, value in totals:
        if value is not None:
            pdf.set_x(115)
            pdf.set_font("Helvetica", "B" if label == "Amount due" else "", 11)
            pdf.cell(35, 7, label)
            pdf.cell(40, 7, f"EGP {amount(value)}", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)
    pdf.set_font("Helvetica", size=9)
    pdf.set_text_color(*MUTED)
    pdf.cell(0, 5, f"IBAN {case.vendor.iban}")
    pdf.set_text_color(*INK)
    write_note(pdf, case, "Helvetica")
    return pdf


def compact(case: Case) -> FPDF:
    pdf = new_pdf("Courier")
    pdf.set_left_margin(45)
    pdf.set_x(45)
    width = 120

    def row(text: str = "", style: str = "") -> None:
        pdf.set_font("Courier", style, 9)
        pdf.cell(width, 4.5, text, new_x="LMARGIN", new_y="NEXT")

    row(case.vendor.name.upper(), "B")
    row(case.vendor.address)
    row(f"Tax Reg. No. {case.vendor.tax_id}")
    row("-" * 48)
    if case.invoice_number:
        row(f"Inv: {case.invoice_number}")
    if case.invoice_date:
        row(f"Date: {case.invoice_date.strftime('%d/%m/%Y')}")
    if case.due_date:
        row(f"Due: {case.due_date.strftime('%d/%m/%Y')}")
    if case.po_number:
        row(f"Ord: {case.po_number}")
    row(f"Customer: {BUYER_NAME}")
    row("-" * 48)
    for line in case.lines:
        row(line.description)
        price = amount(line.unit_price) if line.unit_price is not None else "?"
        row(f"   {quantity(line.quantity)} x {price} = {amount(line.line_total)}")
    row("-" * 48)
    row(f"Subtotal {amount(case.subtotal):>30}")
    row(f"VAT 14%  {amount(case.tax_amount):>30}")
    if case.total is not None:
        row(f"Total EGP {amount(case.total):>29}", "B")
    row("-" * 48)
    row(f"IBAN: {case.vendor.iban}")
    write_note(pdf, case, "Courier")
    return pdf


def letter(case: Case) -> FPDF:
    pdf = new_pdf("Times")
    pdf.set_font("Times", size=11)
    pdf.cell(0, 6, BUYER_NAME, new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, BUYER_ADDRESS, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    if case.invoice_date:
        pdf.cell(0, 6, written_date(case.invoice_date), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.cell(0, 6, "Dear GenZ's purchasing team,", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    reference = f" against your order {case.po_number}" if case.po_number else ""
    number = f" number {case.invoice_number}" if case.invoice_number else ""
    pdf.multi_cell(
        0,
        6,
        f"Please find below our invoice{number} for the goods and services supplied"
        f"{reference}. All amounts are in Egyptian pounds (EGP).",
    )
    pdf.ln(4)
    with pdf.table(
        col_widths=(95, 20, 35, 35),
        text_align=("LEFT", "CENTER", "RIGHT", "RIGHT"),
        borders_layout="HORIZONTAL_LINES",
    ) as table:
        table.row(("Particulars", "Units", "Rate", "Value"))
        for line in case.lines:
            table.row(
                (
                    line.description,
                    quantity(line.quantity),
                    amount(line.unit_price),
                    amount(line.line_total),
                )
            )
    pdf.ln(4)
    pdf.cell(0, 6, f"Sub-total: {amount(case.subtotal)}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(
        0, 6, f"Value added tax at 14%: {amount(case.tax_amount)}", new_x="LMARGIN", new_y="NEXT"
    )
    if case.total is not None:
        pdf.set_font("Times", "B", 11)
        pdf.cell(0, 6, f"Total due (EGP): {amount(case.total)}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Times", size=11)
    if case.due_date:
        pdf.cell(
            0, 6, f"Payment due by {written_date(case.due_date)}.", new_x="LMARGIN", new_y="NEXT"
        )
    pdf.ln(6)
    pdf.cell(0, 6, "Yours faithfully,", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Times", "B", 11)
    pdf.cell(0, 6, case.vendor.name, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Times", size=9)
    pdf.multi_cell(
        0,
        5,
        f"{case.vendor.address}. Tax number {dashed_tax_id(case.vendor.tax_id)}. "
        f"Bank account (IBAN): {grouped_iban(case.vendor.iban)}",
    )
    write_note(pdf, case, "Times")
    return pdf


LAYOUT_RENDERERS: dict[str, Callable[[Case], FPDF]] = {
    "classic": classic,
    "modern": modern,
    "compact": compact,
    "letter": letter,
}


def render(case: Case) -> bytes:
    if case.blank:
        pdf = new_pdf("Helvetica")
    else:
        pdf = LAYOUT_RENDERERS[case.layout](case)
    data = bytes(pdf.output())
    return scan(data, case.id) if case.scanned else data
