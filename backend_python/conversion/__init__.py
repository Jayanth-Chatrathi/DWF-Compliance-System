"""CloudConvert-based conversion layer (DWG/DWF -> DXF + sidecar rasters).

Restored for the CloudConvert-first compliance flow (see backend_python/flow/). This is
independent of the Aspose.CAD path on `main`; it does not replace dwg/parser.py.
"""

from .cloudconvert import (
    CloudConvertClient,
    CloudConvertError,
    ConversionResult,
    classify_outputs,
)

__all__ = [
    "CloudConvertClient",
    "CloudConvertError",
    "ConversionResult",
    "classify_outputs",
]
