"""State and SQL names for the tables in one workspace."""

from dataclasses import dataclass, field
import re
import unicodedata
from pathlib import Path

from core.analyzer import AnalysisReport
from core.cleaner import PipelineManager
from core.data_loader import LoadResult


@dataclass
class WorkspaceTable:
    name: str
    source: LoadResult
    pipeline: PipelineManager = field(default_factory=PipelineManager)
    report: AnalysisReport | None = None
    knn_features: list[str] | None = None
    search: str = ""
    chart_search: str = ""
    analysis_page: int = 0
    sort_column: int = -1
    sort_descending: bool = False

    def __post_init__(self):
        self.pipeline.load_dataset(self.source.df)


def workspace_name(source: LoadResult, used_names: set[str]) -> str:
    label = source.sheet_name or Path(source.file_path).stem
    label = label.lower().replace("ı", "i")
    ascii_label = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^a-z0-9]+", "_", ascii_label).strip("_") or "tablo"
    if base[0].isdigit() or base.startswith("sqlite_"):
        base = f"tablo_{base}"
    name = base
    number = 2
    while name in used_names:
        name = f"{base}_{number}"
        number += 1
    return name
