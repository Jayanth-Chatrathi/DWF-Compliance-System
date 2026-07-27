"""Fixed-template PDF compliance report (reportlab).

Renders a DesignModel + PlanningRules + ComplianceReport into a professional, self-contained
PDF. The report is branded as an *automated analysis* produced by this system - it cites the
municipal certificate as the source of the rules but does not reproduce official letterheads or
seals, and carries a disclaimer that it is not an official determination.
"""

from .pdf import render_report

__all__ = ["render_report"]
