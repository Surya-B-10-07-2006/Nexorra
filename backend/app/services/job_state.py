"""Single source of stage names for the worker and the API."""

STAGES = [
    "removing_background",
    "recognizing",
    "generating",
    "postprocessing",
    "confidence",
    "uploading",
]

STAGE_PERCENT = {
    "removing_background": 15,
    "recognizing": 30,
    "generating": 65,
    "postprocessing": 78,
    "confidence": 88,
    "uploading": 95,
}

MAX_RETRIES = 3
STALE_AFTER_SECONDS = 300
OUTPUT_FILES = (
    "mask.png",
    "model.glb",
    "model_med.glb",
    "model_low.glb",
    "model.obj",
    "model.stl",
    "confidence.bin",
    "quality_report.json",
    "preview.png",
    "mesh_stats.json",
)
