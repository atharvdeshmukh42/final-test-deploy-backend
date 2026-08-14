"""Server-side report generation (PDF). One place all reports share styling."""

from app.reports.statement import contractor_statement, project_statement

__all__ = ["contractor_statement", "project_statement"]
