from enum import Enum


class PipelineStage(str, Enum):
    DETECT = "detect"
    OCR = "ocr"
    TRANSLATE = "translate"
    INPAINT = "inpaint"
    RENDER = "render"


class RegionType(str, Enum):
    BUBBLE = "bubble"
    CAPTION = "caption"
    SFX = "sfx"


class BlockType(str, Enum):
    TEXT = "text"
    PICTURE = "picture"
    RULER = "ruler"
    BARCODE = "barcode"


class ResourceType(str, Enum):
    GPU = "gpu"
    CPU = "cpu"
    NETWORK = "network"


class ProviderStatus(str, Enum):
    NOT_LOADED = "not_loaded"
    LOADING = "loading"
    READY = "ready"
    ERROR = "error"
