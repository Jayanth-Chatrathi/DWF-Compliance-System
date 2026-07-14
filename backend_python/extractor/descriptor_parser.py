"""Parse descriptor XML files for W2D resource context."""

from dataclasses import dataclass
from typing import Dict, List, Optional
import re

from .xml_parser import XMLParser


@dataclass
class W2DResourceContext:
    href: str
    object_id: Optional[str] = None
    units: Optional[str] = None
    transform: Optional[List[float]] = None
    sheet_name: Optional[str] = None


class DescriptorParser:
    """Parses ePlot descriptor.xml files for W2D context metadata."""

    def __init__(self, xml_files: Dict[str, str]):
        self.xml_files = xml_files

    def parse_w2d_contexts(self) -> Dict[str, W2DResourceContext]:
        contexts: Dict[str, W2DResourceContext] = {}
        for path, content in self.xml_files.items():
            if not path.lower().endswith("descriptor.xml"):
                continue

            units = self._extract_units(content)
            sheet_name = self._extract_page_name(content)

            for tag in re.findall(r"<[^>]*mime=[\"']application/x-w2d[\"'][^>]*>", content, re.IGNORECASE):
                href = XMLParser.extract_attribute(tag, "href")
                if not href:
                    continue
                normalized_href = self._normalize_href(href)
                contexts[normalized_href] = W2DResourceContext(
                    href=normalized_href,
                    object_id=XMLParser.extract_attribute(tag, "objectId"),
                    units=units,
                    transform=self._parse_transform(XMLParser.extract_attribute(tag, "transform")),
                    sheet_name=sheet_name,
                )

        return contexts

    @staticmethod
    def _normalize_href(href: str) -> str:
        return href.replace("\\", "/")

    @staticmethod
    def _extract_units(content: str) -> Optional[str]:
        match = re.search(r"<ePlot:Paper\b[^>]*>", content, re.IGNORECASE)
        if not match:
            match = re.search(r"<ePlot:Paper\b[^>]*/>", content, re.IGNORECASE)
        if not match:
            return None
        return XMLParser.extract_attribute(match.group(0), "units")

    @staticmethod
    def _extract_page_name(content: str) -> Optional[str]:
        match = re.search(r"<ePlot:(?:Page|Global)\b[^>]*>", content, re.IGNORECASE)
        if not match:
            return None
        return XMLParser.extract_attribute(match.group(0), "name")

    @staticmethod
    def _parse_transform(raw_transform: Optional[str]) -> Optional[List[float]]:
        if not raw_transform:
            return None
        values: List[float] = []
        for value in raw_transform.split():
            try:
                values.append(float(value))
            except ValueError:
                return None
        return values or None
