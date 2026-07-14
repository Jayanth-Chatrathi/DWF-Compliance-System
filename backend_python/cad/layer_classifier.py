"""DWF Layer-based Entity Classification - FIX #3

Provides layer name pattern matching to classify entities as walls, doors, windows, etc.
even when geometric analysis fails due to corrupted/missing coordinate data.

This is a FALLBACK mechanism: When geometry-based classification can't determine
entity type, we examine the DWF layer name for architectural hints.

Standard DWF layer naming conventions (from AutoCAD AIA standards):
  A-WALL-EXTR   Exterior walls
  A-WALL-INTR   Interior walls  
  A-DOOR-EXTR   Exterior doors
  A-DOOR-INTR   Interior doors
  A-WIND-EXTR   Exterior windows
  A-WIND-INTR   Interior windows
  A-ROOM        Rooms (areas)
  A-AREA        Similar to rooms
  A-SPACE       Open spaces/zones
  A-SYMM-DOOR   Door symbols
  A-SYMM-FUTN   Furniture symbols
  A-ANNO-DIMS   Dimension annotations
  A-ANNO-NOTE   Text/note annotations
  A-HATCH-*     Hatch patterns (fill areas)
"""

import re
from typing import Optional, Tuple


# Pattern database for layer name → entity type + confidence score
# Confidence ranges from 0.0 to 1.0 (higher = more certain)
LAYER_CLASSIFICATION_RULES = {
    # WALLS - Highest priority
    r'A[_-]?WALL(?:[_-](?:EXTR|EXT|EXTERIOR|INTR|INT|INTERIOR|INTL))?': 
        ('WALL', 0.70),
    r'A[_-]?WALL[_-]?(?:EXT|EXTR|EXTERIOR)': 
        ('WALL', 0.75),
    r'A[_-]?WALL[_-]?(?:INT|INTR|INTERIOR|INTL)': 
        ('WALL', 0.70),
    r'C[_-]?WALL': 
        ('WALL', 0.65),
    r'(?:WALL|WALLS|WALLLINE)': 
        ('WALL', 0.50),
    
    # DOORS
    r'A[_-]?DOOR(?:[_-](?:EXTR|EXT|EXTERIOR|INTR|INT|INTERIOR|INTL))?': 
        ('DOOR', 0.75),
    r'A[_-]?DOOR[_-]?(?:EXT|EXTR|EXTERIOR)': 
        ('DOOR', 0.80),
    r'A[_-]?DOOR[_-]?(?:INT|INTR|INTERIOR|INTL)': 
        ('DOOR', 0.75),
    r'A[_-]?SYMM[_-]?DOOR': 
        ('DOOR', 0.70),
    r'(?:DOOR|DOORS)': 
        ('DOOR', 0.55),
    
    # WINDOWS
    r'A[_-]?WIND(?:[_-]?(?:OW)?)?(?:[_-](?:EXTR|EXT|EXTERIOR|INTR|INT|INTERIOR|INTL))?': 
        ('WINDOW', 0.75),
    r'A[_-]?WINDOW(?:[_-](?:EXTR|EXT|EXTERIOR|INTR|INT|INTERIOR|INTL))?': 
        ('WINDOW', 0.75),
    r'A[_-]?WIND[_-]?(?:EXT|EXTR|EXTERIOR)': 
        ('WINDOW', 0.80),
    r'A[_-]?WIND[_-]?(?:INT|INTR|INTERIOR|INTL)': 
        ('WINDOW', 0.75),
    r'(?:WINDOW|WINDOWS)': 
        ('WINDOW', 0.55),
    
    # ROOMS & SPACES
    r'A[_-]?ROOM(?:[_-]?ID)?': 
        ('ROOM', 0.70),
    r'A[_-]?SPACE': 
        ('ROOM', 0.65),
    r'A[_-]?AREA': 
        ('ROOM', 0.60),
    r'(?:ROOM|SPACE|AREA)': 
        ('ROOM', 0.50),
    
    # DIMENSIONS
    r'A[_-]?(?:ANNO[_-])?DIM(?:ENSION)?S?': 
        ('DIMENSION', 0.80),
    r'(?:DIM|DIMENSION|DIMENSIONS)': 
        ('DIMENSION', 0.60),
    
    # TEXT/ANNOTATIONS
    r'A[_-]?ANNO[_-]?(?:NOTE|TEXT)': 
        ('TEXT', 0.75),
    r'A[_-]?TEXT': 
        ('TEXT', 0.70),
    r'(?:TEXT|NOTES|ANNO)': 
        ('TEXT', 0.50),
    
    # HATCHES (filled patterns)
    r'A[_-]?HATCH': 
        ('HATCH', 0.70),
    r'A[_-]?PATT': 
        ('HATCH', 0.60),
    r'(?:HATCH|PATTERN)': 
        ('HATCH', 0.50),
    
    # SYMBOLS (furniture, equipment, etc.)
    r'A[_-]?SYMM[_-](?:FUTN|FURN|FURNITURE)': 
        ('SYMBOL', 0.70),
    r'A[_-]?SYMM': 
        ('SYMBOL', 0.65),
    r'BLOCK': 
        ('SYMBOL', 0.50),
}


def classify_by_layer(layer_name: str) -> Tuple[Optional[str], float, str]:
    """
    Classify an entity by its DWF layer name.
    
    Args:
        layer_name: The DWF layer name from the entity
        
    Returns:
        Tuple of (entity_type, confidence, matched_pattern)
        where entity_type is one of: WALL, DOOR, WINDOW, ROOM, DIMENSION, TEXT, HATCH, SYMBOL
        and confidence is 0.0-1.0 indicating match certainty
        Returns (None, 0.0, '') if no match found
    """
    if not layer_name or not isinstance(layer_name, str):
        return None, 0.0, ''
    
    # Try each pattern in order (more specific patterns first)
    for pattern, (entity_type, confidence) in LAYER_CLASSIFICATION_RULES.items():
        if re.search(pattern, layer_name, re.IGNORECASE):
            return entity_type, confidence, pattern
    
    return None, 0.0, ''


def get_layer_hint_evidence(layer_name: str) -> Tuple[str, float]:
    """
    Get evidence string for why a layer name maps to an entity type.
    
    Returns: (evidence_text, confidence_adjustment)
    """
    etype, confidence, pattern = classify_by_layer(layer_name)
    
    if not etype:
        return 'no_layer_classification', 0.0
    
    evidence = f'layer_classification_{etype.lower()}'
    return evidence, confidence


if __name__ == '__main__':
    # Test examples
    test_layers = [
        'A-WALL',
        'A-WALL-EXT',
        'A-DOOR-INT',
        'A-WINDOW',
        'A-ROOM',
        'A-ANNO-DIMS',
        'A-HATCH-FLOOR',
        'LAYER-42',
        'CONSTRUCTION',
        'C-WALL',
        'A-SYMM-DOOR',
    ]
    
    print("Layer Classification Test Results:")
    print("-" * 70)
    for layer in test_layers:
        etype, conf, pattern = classify_by_layer(layer)
        status = "✓" if etype else "✗"
        print(f"{status} {layer:30} → {etype or 'UNKNOWN':12} (conf={conf:.2f})")
