import os
from pathlib import Path


def data_root():
    return Path(os.environ.get("RESEARCH_DATA", ".research-data")).resolve()


def blob_path(document_id):
    return data_root() / "originals" / f"{document_id}.pdf"


def image_path(artifact_key, page_number):
    return data_root() / "renders" / artifact_key / f"{page_number}.png"
