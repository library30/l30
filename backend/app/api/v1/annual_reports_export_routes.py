# SPDX-FileCopyrightText: 2026 Luminary Nerds
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Annual report export routes: Excel, PDF, XML."""

import io
from app.core.logging import get_logger

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
import xml.etree.ElementTree as ET
from xml.dom import minidom

from ...core.database import get_db
from ...core.rate_limit import limiter
from ...models.user import User
from ...services.annual_report_service import AnnualReportService
from .auth import get_current_user
from .dependencies import check_staff_access
from .annual_reports_helpers import _status_str

logger = get_logger(__name__)

router = APIRouter()


# ==========================================
# EXPORT
# ==========================================


@router.get(
    "/{report_id}/export/excel",
    summary="Export as Excel",
    description="Export annual report in Excel format.",
)
@limiter.limit("20/hour")
async def export_annual_report_excel(
    request: Request,
    report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Export annual report in Excel format.

    Includes all statistical data formatted for state submission.
    """
    try:
        check_staff_access(current_user)

        service = AnnualReportService(db)
        report = await service.get_report(report_id)

        if not report:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Annual report not found",
            )

        # Create Excel workbook
        wb = Workbook()
        ws = wb.active
        ws.title = f"FY {report.fiscal_year}"

        # Define styles
        header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True, size=12)
        section_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
        section_font = Font(bold=True, size=11)
        border = Border(
            left=Side(style="thin"),
            right=Side(style="thin"),
            top=Side(style="thin"),
            bottom=Side(style="thin"),
        )

        # Title section
        ws.merge_cells("A1:B1")
        title_cell = ws["A1"]
        title_cell.value = f"Annual Report - {report.library_name}"
        title_cell.font = Font(bold=True, size=14)
        title_cell.fill = header_fill
        title_cell.font = header_font
        title_cell.alignment = Alignment(horizontal="center")

        ws.merge_cells("A2:B2")
        subtitle_cell = ws["A2"]
        subtitle_cell.value = f"Fiscal Year {report.fiscal_year} - {report.state_code}"
        subtitle_cell.font = Font(bold=True, size=11)
        subtitle_cell.alignment = Alignment(horizontal="center")

        row = 4

        # Helper function to add section
        def add_section(title, data_dict):
            nonlocal row
            ws.merge_cells(f"A{row}:B{row}")
            section_cell = ws[f"A{row}"]
            section_cell.value = title
            section_cell.font = section_font
            section_cell.fill = section_fill
            row += 1

            for label, value in data_dict.items():
                ws[f"A{row}"] = label
                ws[f"B{row}"] = value if value is not None else 0
                ws[f"A{row}"].border = border
                ws[f"B{row}"].border = border
                row += 1
            row += 1

        # Add all sections
        add_section(
            "Circulation Statistics",
            {
                "Total Checkouts": report.total_checkouts,
                "Total Renewals": report.total_renewals,
                "Total Returns": report.total_returns,
                "Total Holds Placed": report.total_holds_placed,
                "Total Holds Filled": report.total_holds_filled,
                "Items Loaned to Other Libraries": report.items_loaned_to_other_libraries,
                "Items Borrowed from Other Libraries": report.items_borrowed_from_other_libraries,
            },
        )

        add_section(
            "Patron Statistics",
            {
                "Total Registered Patrons": report.total_registered_patrons,
                "Active Patrons": report.active_patrons,
                "New Patrons Registered": report.new_patrons_registered,
                "Resident Patrons": report.resident_patrons,
                "Non-Resident Patrons": report.non_resident_patrons,
            },
        )

        add_section(
            "Collection Statistics",
            {
                "Total Items Owned": report.total_items_owned,
                "Total Titles Owned": report.total_titles_owned,
                "Items Added During Year": report.items_added_during_year,
                "Items Withdrawn During Year": report.items_withdrawn_during_year,
            },
        )

        cap_rev = report.capital_revenue or {}
        add_section(
            "Financial Statistics",
            {
                "Capital Outlay": report.capital_outlay,
                "Capital Revenue - Local": cap_rev.get("local"),
                "Capital Revenue - State": cap_rev.get("state"),
                "Capital Revenue - Federal": cap_rev.get("federal"),
                "Capital Revenue - Other": cap_rev.get("other"),
            },
        )

        # Column widths
        ws.column_dimensions["A"].width = 40
        ws.column_dimensions["B"].width = 20

        # Create in-memory file
        excel_file = io.BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)

        filename = f"annual_report_{report.fiscal_year}_{report.state_code}.xlsx"

        return Response(
            content=excel_file.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error exporting annual report: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to export annual report",
        ) from e


@router.get(
    "/{report_id}/export/pdf",
    summary="Export as PDF",
    description="Export annual report in PDF format.",
)
@limiter.limit("20/hour")
async def export_annual_report_pdf(
    request: Request,
    report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Export annual report in PDF format.

    Includes all statistical data with professional formatting.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer

        check_staff_access(current_user)

        service = AnnualReportService(db)
        report = await service.get_report(report_id)

        if not report:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Annual report not found",
            )

        # Create PDF in memory
        pdf_buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            pdf_buffer, pagesize=letter, topMargin=0.5 * inch, bottomMargin=0.5 * inch
        )
        elements = []
        styles = getSampleStyleSheet()

        # Custom styles
        title_style = ParagraphStyle(
            "CustomTitle",
            parent=styles["Heading1"],
            fontSize=18,
            textColor=colors.HexColor("#366092"),
            spaceAfter=12,
            alignment=1,  # Center
        )

        section_style = ParagraphStyle(
            "SectionHeader",
            parent=styles["Heading2"],
            fontSize=14,
            textColor=colors.HexColor("#366092"),
            spaceBefore=12,
            spaceAfter=6,
        )

        # Title
        elements.append(Paragraph(f"Annual Report - {report.library_name}", title_style))
        elements.append(
            Paragraph(f"Fiscal Year {report.fiscal_year} - {report.state_code}", styles["Normal"])
        )
        elements.append(Spacer(1, 0.3 * inch))

        # Helper function to add section
        def add_section(title, data):
            elements.append(Paragraph(title, section_style))

            table_data = [[k, str(v if v is not None else 0)] for k, v in data.items()]

            t = Table(table_data, colWidths=[4 * inch, 1.5 * inch])
            t.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                        ("TEXTCOLOR", (0, 0), (-1, -1), colors.black),
                        ("ALIGN", (0, 0), (0, -1), "LEFT"),
                        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                        ("FONTSIZE", (0, 0), (-1, -1), 10),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                        (
                            "ROWBACKGROUNDS",
                            (0, 0),
                            (-1, -1),
                            [colors.white, colors.HexColor("#F2F2F2")],
                        ),
                    ]
                )
            )
            elements.append(t)
            elements.append(Spacer(1, 0.2 * inch))

        # Add sections
        add_section(
            "Circulation Statistics",
            {
                "Total Checkouts": report.total_checkouts,
                "Total Renewals": report.total_renewals,
                "Total Returns": report.total_returns,
                "Total Holds Placed": report.total_holds_placed,
                "Total Holds Filled": report.total_holds_filled,
                "Items Loaned to Other Libraries": report.items_loaned_to_other_libraries,
                "Items Borrowed from Other Libraries": report.items_borrowed_from_other_libraries,
                "In-House Use Count": report.in_house_use_count,
            },
        )

        add_section(
            "Patron Statistics",
            {
                "Total Registered Patrons": report.total_registered_patrons,
                "Active Patrons": report.active_patrons,
                "New Patrons Registered": report.new_patrons_registered,
                "Patrons Renewed Library Cards": report.patrons_renewed_library_cards,
                "Resident Patrons": report.resident_patrons,
                "Non-Resident Patrons": report.non_resident_patrons,
            },
        )

        add_section(
            "Collection Statistics",
            {
                "Total Items Owned": report.total_items_owned,
                "Total Titles Owned": report.total_titles_owned,
                "Items Added During Year": report.items_added_during_year,
                "Items Withdrawn During Year": report.items_withdrawn_during_year,
            },
        )

        cap_rev = report.capital_revenue or {}
        add_section(
            "Financial Statistics",
            {
                "Capital Outlay": report.capital_outlay,
                "Capital Revenue - Local": cap_rev.get("local"),
                "Capital Revenue - State": cap_rev.get("state"),
                "Capital Revenue - Federal": cap_rev.get("federal"),
                "Capital Revenue - Other": cap_rev.get("other"),
            },
        )

        # Build PDF
        doc.build(elements)
        pdf_buffer.seek(0)

        filename = f"annual_report_{report.fiscal_year}_{report.state_code}.pdf"

        return Response(
            content=pdf_buffer.getvalue(),
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error exporting annual report to PDF: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to export annual report",
        ) from e


@router.get(
    "/{report_id}/export/xml",
    summary="Export as XML",
    description="Export annual report in XML format for state submission.",
)
@limiter.limit("20/hour")
async def export_annual_report_xml(
    request: Request,
    report_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Export annual report in XML format.

    Formatted according to state library requirements.
    """
    try:
        check_staff_access(current_user)

        service = AnnualReportService(db)
        report = await service.get_report(report_id)

        if not report:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Annual report not found",
            )

        # Create XML structure
        root = ET.Element("AnnualReport")

        # Report metadata
        metadata = ET.SubElement(root, "Metadata")
        ET.SubElement(metadata, "FiscalYear").text = str(report.fiscal_year)
        ET.SubElement(metadata, "StateCode").text = report.state_code
        ET.SubElement(metadata, "LibraryID").text = report.library_id or ""
        ET.SubElement(metadata, "LibraryName").text = report.library_name
        ET.SubElement(metadata, "LibraryType").text = report.library_type or ""
        ET.SubElement(metadata, "Status").text = _status_str(report.status)

        # Circulation statistics
        circulation = ET.SubElement(root, "CirculationStatistics")
        ET.SubElement(circulation, "TotalCheckouts").text = str(report.total_checkouts or 0)
        ET.SubElement(circulation, "TotalRenewals").text = str(report.total_renewals or 0)
        ET.SubElement(circulation, "TotalReturns").text = str(report.total_returns or 0)
        ET.SubElement(circulation, "TotalHoldsPlaced").text = str(report.total_holds_placed or 0)
        ET.SubElement(circulation, "TotalHoldsFilled").text = str(report.total_holds_filled or 0)
        ET.SubElement(circulation, "AvgHoldWaitDays").text = str(report.avg_hold_wait_days or 0)
        ET.SubElement(circulation, "ItemsLoanedToOtherLibraries").text = str(
            report.items_loaned_to_other_libraries or 0
        )
        ET.SubElement(circulation, "ItemsBorrowedFromOtherLibraries").text = str(
            report.items_borrowed_from_other_libraries or 0
        )
        ET.SubElement(circulation, "InHouseUseCount").text = str(report.in_house_use_count or 0)

        # Patron statistics
        patron = ET.SubElement(root, "PatronStatistics")
        ET.SubElement(patron, "TotalRegisteredPatrons").text = str(
            report.total_registered_patrons or 0
        )
        ET.SubElement(patron, "ActivePatrons").text = str(report.active_patrons or 0)
        ET.SubElement(patron, "NewPatronsRegistered").text = str(report.new_patrons_registered or 0)
        ET.SubElement(patron, "PatronsRenewedLibraryCards").text = str(
            report.patrons_renewed_library_cards or 0
        )
        ET.SubElement(patron, "ResidentPatrons").text = str(report.resident_patrons or 0)
        ET.SubElement(patron, "NonResidentPatrons").text = str(report.non_resident_patrons or 0)

        # Collection statistics
        collection = ET.SubElement(root, "CollectionStatistics")
        ET.SubElement(collection, "TotalItemsOwned").text = str(report.total_items_owned or 0)
        ET.SubElement(collection, "TotalTitlesOwned").text = str(report.total_titles_owned or 0)
        ET.SubElement(collection, "ItemsAddedDuringYear").text = str(
            report.items_added_during_year or 0
        )
        ET.SubElement(collection, "ItemsWithdrawnDuringYear").text = str(
            report.items_withdrawn_during_year or 0
        )

        # Financial statistics
        cap_rev = report.capital_revenue or {}
        financial = ET.SubElement(root, "FinancialStatistics")
        ET.SubElement(financial, "CapitalOutlay").text = str(report.capital_outlay or 0)
        capital_revenue = ET.SubElement(financial, "CapitalRevenue")
        ET.SubElement(capital_revenue, "Local").text = str(cap_rev.get("local") or 0)
        ET.SubElement(capital_revenue, "State").text = str(cap_rev.get("state") or 0)
        ET.SubElement(capital_revenue, "Federal").text = str(cap_rev.get("federal") or 0)
        ET.SubElement(capital_revenue, "Other").text = str(cap_rev.get("other") or 0)

        # Format XML with indentation
        xml_string = minidom.parseString(ET.tostring(root)).toprettyxml(indent="  ")

        filename = f"annual_report_{report.fiscal_year}_{report.state_code}.xml"

        return Response(
            content=xml_string,
            media_type="application/xml",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error exporting annual report to XML: {str(e)}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to export annual report",
        ) from e
