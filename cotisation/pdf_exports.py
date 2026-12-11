from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone
from django.utils.text import slugify
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _money(value):
    return f"{value:,}".replace(",", " ") + " F"


def _timestamp_suffix():
    return timezone.localtime().strftime("%d%m%Y_%H__h__%M")


def _build_filename(base_name):
    return f"{base_name}_{_timestamp_suffix()}.pdf"


def _export_dir(folder_name):
    target = Path(settings.BASE_DIR) / "exports" / folder_name
    target.mkdir(parents=True, exist_ok=True)
    return target


def _finalize_pdf(pdf_bytes, base_name, folder_name):
    filename = _build_filename(base_name)
    saved_path = _export_dir(folder_name) / filename
    saved_path.write_bytes(pdf_bytes)

    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    return response


def _base_doc(response, title, subtitle):
    styles = getSampleStyleSheet()
    title_style = styles["Heading1"]
    title_style.fontName = "Helvetica-Bold"
    title_style.fontSize = 16
    subtitle_style = styles["Normal"]
    subtitle_style.fontName = "Helvetica"
    subtitle_style.fontSize = 10
    subtitle_style.textColor = colors.HexColor("#6B7280")
    doc = SimpleDocTemplate(
        response,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )
    story = [Paragraph(escape(title), title_style), Spacer(1, 3 * mm), Paragraph(subtitle, subtitle_style), Spacer(1, 6 * mm)]
    return doc, story


def build_etat_semaine_pdf(cotisation, semaine_numero, semaine_lundi, semaine_dimanche, total_collecte, participants_data):
    buffer = BytesIO()
    c_nom = cotisation.nom if cotisation else "COTISATION"
    est_libre = bool(cotisation and cotisation.est_libre)
    if est_libre:
        title = f"{c_nom} - Etat des versements"
        subtitle = f"Cotisation libre - au {timezone.localdate().strftime('%d/%m/%Y')}"
    else:
        title = f"{c_nom} - Etat global de la semaine"
        subtitle = f"Semaine {semaine_numero} - du {semaine_lundi.strftime('%d/%m/%Y')} au {semaine_dimanche.strftime('%d/%m/%Y')}"
    doc, story = _base_doc(buffer, title, subtitle)

    story.append(Paragraph(f"Total collecte: {_money(total_collecte)}", getSampleStyleSheet()["Normal"]))
    story.append(Spacer(1, 4 * mm))

    rows = [["Participant", "Total paye", "Statut", "Montant du"]]
    for item in participants_data:
        if item["statut_code"] == "libre":
            statut = "Libre"
        elif item["statut_code"] == "jour":
            statut = "A jour"
        elif item["statut_code"] == "avance":
            statut = f"En avance de {item['statut_n']} sem."
        else:
            statut = f"En retard de {item['statut_n']} sem."
        rows.append([
            item["participant"].nom,
            _money(item["total_paye"]),
            statut,
            _money(item["montant_du"]),
        ])

    largeurs = [65 * mm, 33 * mm, 45 * mm, 30 * mm]
    if est_libre:
        rows = [ligne[:2] for ligne in rows]
        largeurs = [110 * mm, 55 * mm]
    table = Table(rows, colWidths=largeurs, repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EDEBE8")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8F7F5")]),
    ]))
    story.append(table)
    doc.build(story)
    return _finalize_pdf(buffer.getvalue(), "etat_global_semaine", "rapports_semaine")


def build_participant_pdf(participant, cotisation, statut_code, statut_n, total_paye, semaines_dues, semaines_payees, montant_du, paiements):
    participant_slug = slugify(participant.nom) or "participant"
    buffer = BytesIO()
    c_nom = cotisation.nom if cotisation else "COTISATION"
    est_libre = bool(cotisation and cotisation.est_libre)
    m_hebdo = cotisation.montant_hebdo if cotisation else 500
    title = f"{c_nom} - Releve participant : {participant.nom}"
    subtitle = "Cotisation libre (sans délai)" if est_libre else f"Cotisation hebdomadaire : {m_hebdo} FCFA"
    doc, story = _base_doc(buffer, title, subtitle)

    if statut_code == "libre":
        statut = "Libre"
    elif statut_code == "jour":
        statut = "A jour"
    elif statut_code == "avance":
        statut = f"En avance de {statut_n} sem."
    else:
        statut = f"En retard de {statut_n} sem."

    resume = [
        ["Statut", statut],
        ["Total paye", _money(total_paye)],
    ]
    if not est_libre:
        resume += [
            ["Semaines dues", str(semaines_dues)],
            ["Semaines payees", str(semaines_payees)],
            ["Montant du", _money(montant_du)],
        ]
    resume_table = Table(resume, colWidths=[45 * mm, 70 * mm])
    resume_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (1, 0), (1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F8F7F5")),
    ]))
    story.append(resume_table)
    story.append(Spacer(1, 6 * mm))

    history = [["Date", "Montant", "Semaines couvertes"]]
    for paiement in paiements:
        couvertes = paiement.semaines_couvertes()
        history.append([
            paiement.date_paiement.strftime("%d/%m/%Y"),
            _money(paiement.montant),
            "-" if couvertes is None else str(couvertes),
        ])

    history_table = Table(history, colWidths=[45 * mm, 50 * mm, 40 * mm], repeatRows=1)
    history_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EDEBE8")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("ALIGN", (1, 1), (1, -1), "RIGHT"),
        ("ALIGN", (2, 1), (2, -1), "RIGHT"),
    ]))
    story.append(Paragraph("Historique des paiements", getSampleStyleSheet()["Heading3"]))
    story.append(history_table)

    doc.build(story)
    return _finalize_pdf(buffer.getvalue(), f"releve_{participant_slug}", "rapports_participant")


def build_caisse_pdf(cotisation, total_entre, total_depense, solde, depenses, date_debut=None, date_fin=None):
    buffer = BytesIO()
    periode = "Periode complete"
    if date_debut and date_fin:
        periode = f"Periode du {date_debut.strftime('%d/%m/%Y')} au {date_fin.strftime('%d/%m/%Y')}"
    c_nom = cotisation.nom if cotisation else "COTISATION"
    title = f"{c_nom} - Rapport caisse"
    doc, story = _base_doc(buffer, title, periode)

    kpi_rows = [
        ["Total entre", _money(total_entre)],
        ["Total depense", _money(total_depense)],
        ["Solde actuel", _money(solde)],
    ]
    kpi_table = Table(kpi_rows, colWidths=[50 * mm, 55 * mm])
    kpi_table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (1, 0), (1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 11),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D1D5DB")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F8F7F5")),
    ]))
    story.append(kpi_table)
    story.append(Spacer(1, 6 * mm))

    rows = [["Date", "Description", "Categorie", "Montant"]]
    for depense in depenses:
        rows.append([
            depense.date.strftime("%d/%m/%Y"),
            depense.description,
            depense.get_categorie_display(),
            _money(depense.montant),
        ])

    depenses_table = Table(rows, colWidths=[28 * mm, 80 * mm, 37 * mm, 28 * mm], repeatRows=1)
    depenses_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EDEBE8")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("ALIGN", (3, 1), (3, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8F7F5")]),
    ]))
    story.append(Paragraph("Depenses", getSampleStyleSheet()["Heading3"]))
    story.append(depenses_table)

    doc.build(story)
    return _finalize_pdf(buffer.getvalue(), "rapport_caisse", "rapports_caisse")


def build_mouvements_pdf(cotisation, paiements, depenses):
    buffer = BytesIO()
    c_nom = cotisation.nom if cotisation else "COTISATION"
    title = f"{c_nom} - Journal des mouvements"
    subtitle = "Tous les paiements et toutes les depenses"
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )
    styles = getSampleStyleSheet()
    story = [Paragraph(escape(title), styles["Heading1"]), Spacer(1, 2 * mm), Paragraph(subtitle, styles["Normal"]), Spacer(1, 5 * mm)]

    rows = [["Date", "Type", "Participant / Motif", "Montant"]]

    merged = []
    for paiement in paiements:
        merged.append((paiement.date_paiement, "paiement", paiement))
    for depense in depenses:
        merged.append((depense.date, "depense", depense))
    merged.sort(key=lambda x: x[0], reverse=True)

    for movement_date, movement_type, obj in merged:
        if movement_type == "paiement":
            label = f"Paiement - {obj.participant.nom}"
            montant = _money(obj.montant)
        else:
            label = f"Depense - {obj.description}"
            montant = "-" + _money(obj.montant)
        rows.append([
            movement_date.strftime("%d/%m/%Y"),
            movement_type.capitalize(),
            label,
            montant,
        ])

    table = Table(rows, colWidths=[35 * mm, 35 * mm, 170 * mm, 35 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EDEBE8")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("ALIGN", (3, 1), (3, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8F7F5")]),
    ]))
    story.append(table)
    doc.build(story)
    return _finalize_pdf(buffer.getvalue(), "journal_mouvements", "rapports_mouvements")
