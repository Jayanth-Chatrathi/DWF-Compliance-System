"""Package init for the cad knowledge model."""

from .models import CADEntityType, CADEntity, BoundingBox, CLASSIFICATION_THRESHOLD
from .entities import Wall, Door, Window, Room, Dimension, Symbol, TextLabel
from .layers import LayerInfo, LayerPurpose, infer_layer_purpose, build_layer_table
from .spatial import bbox_from_points, detect_room_candidates, find_connected_lines
from .classifier import EntityClassifier
from .topology import analyse_topology, TopologyReport
from .knowledge import KnowledgeBuilder, CADKnowledgeModel, CADDocument

__all__ = [
    "CADEntityType", "CADEntity", "BoundingBox", "CLASSIFICATION_THRESHOLD",
    "Wall", "Door", "Window", "Room", "Dimension", "Symbol", "TextLabel",
    "LayerInfo", "LayerPurpose", "infer_layer_purpose", "build_layer_table",
    "bbox_from_points", "detect_room_candidates", "find_connected_lines",
    "EntityClassifier",
    "analyse_topology", "TopologyReport",
    "KnowledgeBuilder", "CADKnowledgeModel", "CADDocument",
]
