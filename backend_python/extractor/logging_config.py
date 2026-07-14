"""
Logging configuration for DWF extraction.

Provides structured logging for file discovery, relationships, and extraction progress.
"""

import logging
import logging.handlers
from pathlib import Path
from typing import Optional


def setup_extraction_logger(
    name: str = "dwf_extractor",
    log_file: Optional[str] = None,
    log_level: int = logging.INFO,
) -> logging.Logger:
    """
    Setup logger for DWF extraction with console and optional file handlers.
    
    Args:
        name: Logger name
        log_file: Path to log file (optional)
        log_level: Logging level
        
    Returns:
        Configured logger instance
    """
    logger = logging.getLogger(name)
    logger.setLevel(log_level)

    # Remove existing handlers to avoid duplication
    logger.handlers.clear()

    # Console handler with INFO level
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_formatter = logging.Formatter(
        '[%(asctime)s] %(levelname)-8s: %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    console_handler.setFormatter(console_formatter)
    logger.addHandler(console_handler)

    # File handler with DEBUG level if log file specified
    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,  # 10MB
            backupCount=5
        )
        file_handler.setLevel(logging.DEBUG)
        file_formatter = logging.Formatter(
            '[%(asctime)s] %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(file_formatter)
        logger.addHandler(file_handler)

    return logger


class ExtractionLogger:
    """Specialized logger for DWF extraction operations."""

    def __init__(self, logger: logging.Logger):
        """Initialize with a logger instance."""
        self.logger = logger

    def file_discovered(self, filename: str, file_type: str, size_bytes: int) -> None:
        """Log discovery of a file."""
        self.logger.debug(f"File discovered: {filename} ({file_type}, {size_bytes} bytes)")

    def file_extracted(self, filename: str, destination: str) -> None:
        """Log extraction of a file."""
        self.logger.debug(f"File extracted: {filename} -> {destination}")

    def relationship_found(self, source: str, target: str, rel_type: str) -> None:
        """Log discovery of a relationship between files."""
        self.logger.debug(f"Relationship: {source} --[{rel_type}]--> {target}")

    def sheet_discovered(self, sheet_name: str, sheet_id: str, resource_count: int) -> None:
        """Log discovery of a drawing sheet."""
        self.logger.info(f"Sheet discovered: '{sheet_name}' ({sheet_id}) with {resource_count} resources")

    def resource_classified(self, filename: str, resource_type: str, mime_type: str) -> None:
        """Log classification of a resource."""
        self.logger.debug(f"Resource classified: {filename} -> {resource_type} ({mime_type})")

    def namespace_found(self, uri: str, prefix: str, file_count: int) -> None:
        """Log discovery of a namespace."""
        self.logger.debug(f"Namespace found: {uri} (prefix: {prefix or 'default'}) in {file_count} files")

    def extraction_started(self, file_path: str) -> None:
        """Log start of extraction."""
        self.logger.info(f"Starting extraction: {file_path}")

    def extraction_completed(self, file_path: str, duration_ms: float) -> None:
        """Log completion of extraction."""
        self.logger.info(f"Extraction completed in {duration_ms:.2f}ms: {file_path}")

    def extraction_error(self, error: str) -> None:
        """Log extraction error."""
        self.logger.error(f"Extraction error: {error}")

    def extraction_warning(self, warning: str) -> None:
        """Log extraction warning."""
        self.logger.warning(f"Extraction warning: {warning}")
