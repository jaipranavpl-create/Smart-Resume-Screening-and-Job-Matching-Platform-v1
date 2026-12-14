"""Pluggable job data source adapters for Pathway."""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


REQUIRED_JOB_FIELDS = (
    "id",
    "role",
    "organisation",
    "sector",
    "source_name",
    "source_url",
    "location",
    "required_skills",
    "preferred_skills",
    "minimum_qualification",
    "qualification_notes",
    "experience_required",
    "age_limit_note",
    "salary_note",
    "how_to_apply",
    "last_verified_date",
    "verified",
)


class JobSourceAdapter(ABC):
    """Base interface for pluggable private or government job sources."""

    name: str
    sector: str

    @abstractmethod
    def load(self) -> list[dict[str, Any]]:
        """Return normalized job template or vacancy dictionaries."""


class LocalJsonJobSourceAdapter(JobSourceAdapter):
    """Loads curated role/exam template entries from a local JSON file."""

    def __init__(self, path: Path, *, name: str, sector: str) -> None:
        self.path = Path(path)
        self.name = name
        self.sector = sector

    def load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return []
        items: list[dict[str, Any]] = []
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            normalized = {
                "id": str(entry.get("id", "")),
                "role": str(entry.get("role", "")),
                "organisation": str(entry.get("organisation", "")),
                "sector": str(entry.get("sector") or self.sector),
                "source_name": str(entry.get("source_name", "")),
                "source_url": str(entry.get("source_url", "")),
                "location": str(entry.get("location", "")),
                "required_skills": list(entry.get("required_skills") or []),
                "preferred_skills": list(entry.get("preferred_skills") or []),
                "minimum_qualification": str(entry.get("minimum_qualification", "")),
                "qualification_notes": str(entry.get("qualification_notes", "")),
                "experience_required": str(entry.get("experience_required", "")),
                "age_limit_note": str(entry.get("age_limit_note", "")),
                "salary_note": str(entry.get("salary_note", "")),
                "how_to_apply": str(entry.get("how_to_apply", "")),
                "last_verified_date": str(entry.get("last_verified_date", "")),
                # Seeded templates must never be marked verified=True automatically.
                "verified": bool(entry.get("verified", False)),
            }
            items.append(normalized)
        return items


class JobSourceRegistry:
    """Aggregates multiple pluggable job source adapters by sector."""

    def __init__(self, adapters: list[JobSourceAdapter] | None = None) -> None:
        self._adapters: list[JobSourceAdapter] = list(adapters or [])

    def register(self, adapter: JobSourceAdapter) -> None:
        self._adapters.append(adapter)

    def adapters(self) -> list[JobSourceAdapter]:
        return list(self._adapters)

    def load_sector(self, sector: str) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for adapter in self._adapters:
            if adapter.sector != sector:
                continue
            for item in adapter.load():
                item_id = item.get("id") or ""
                if item_id and item_id in seen_ids:
                    continue
                if item_id:
                    seen_ids.add(item_id)
                results.append(item)
        return results

    def load_all(self) -> dict[str, list[dict[str, Any]]]:
        return {
            "private": self.load_sector("private"),
            "govt": self.load_sector("govt"),
        }


def default_job_registry(data_dir: Path | None = None) -> JobSourceRegistry:
    base = Path(data_dir) if data_dir is not None else (Path(__file__).resolve().parent / "data")
    return JobSourceRegistry([
        LocalJsonJobSourceAdapter(base / "jobs_private.json", name="Pathway Private Role Templates", sector="private"),
        LocalJsonJobSourceAdapter(base / "jobs_govt.json", name="Pathway Indian Government Role Templates", sector="govt"),
    ])
