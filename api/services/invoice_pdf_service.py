"""Small PDF renderer for persisted subscription invoices.

Only database-backed invoice fields are included. This does not invent taxes,
company registration numbers, or a Paystack-hosted document.
"""
from decimal import Decimal
from unicodedata import normalize


def _pdf_text(value):
    ascii_value = normalize('NFKD', str(value)).encode('ascii', 'replace').decode('ascii')
    return ascii_value.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')


def render_subscription_invoice(invoice):
    if invoice.status != 'paid' or invoice.amount_paid <= Decimal('0'):
        raise ValueError('Only settled invoices can be downloaded.')

    def date(value):
        return value.strftime('%d %b %Y') if value else 'Not recorded'

    plan = getattr(invoice.subscription, 'plan', None) if invoice.subscription else None
    lines = [
        ('SynkUp', 22, 740),
        ('SUBSCRIPTION PAYMENT RECORD', 15, 702),
        (f'Invoice: {invoice.number or invoice.invoice_id}', 11, 656),
        (f'Organisation: {invoice.organization.name}', 11, 630),
        (f'Plan: {plan.plan.title() if plan else "Subscription"}', 11, 604),
        (f'Billing cycle: {invoice.subscription.billing_cycle.title() if invoice.subscription else "Not recorded"}', 11, 578),
        (f'Issued: {date(invoice.issued_at)}', 11, 552),
        (f'Paid: {date(invoice.paid_at)}', 11, 526),
        (f'Period: {date(invoice.period_start)} - {date(invoice.period_end)}', 11, 500),
        (f'Amount due: {invoice.currency} {invoice.amount_due:,.2f}', 12, 445),
        (f'Amount paid: {invoice.currency} {invoice.amount_paid:,.2f}', 12, 415),
        ('Status: PAID', 12, 385),
        (f'Payment reference: {invoice.provider_invoice_ref}', 10, 335),
        ('Generated from the verified SynkUp billing record.', 9, 270),
    ]
    commands = ['BT', '/F1 11 Tf']
    for label, size, y in lines:
        commands.extend((f'/F1 {size} Tf', f'1 0 0 1 50 {y} Tm', f'({_pdf_text(label)}) Tj'))
    commands.append('ET')
    stream = '\n'.join(commands).encode('ascii')
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
        b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream',
    ]
    pdf = bytearray(b'%PDF-1.4\n')
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f'{index} 0 obj\n'.encode() + obj + b'\nendobj\n')
    startxref = len(pdf)
    pdf.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for offset in offsets[1:]:
        pdf.extend(f'{offset:010d} 00000 n \n'.encode())
    pdf.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{startxref}\n%%EOF\n'.encode())
    return bytes(pdf)
