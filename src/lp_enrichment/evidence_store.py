from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .models import EvidenceBundle, EvidenceRecord, MasterRow
from .utils import ensure_parent, normalize_website, slugify


def evidence_path_for_row(evidence_dir: Path, row: MasterRow) -> Path:
    return evidence_dir / f"{slugify(row.entity_name)}.json"


def load_evidence_bundle(path: Path) -> EvidenceBundle:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return EvidenceBundle(
        entity_name=payload["entity_name"],
        normalized_entity_name=payload["normalized_entity_name"],
        website=payload.get("website", ""),
        collected_at=payload["collected_at"],
        resolved_via=payload.get("resolved_via", "input"),
        warnings=[str(item) for item in payload.get("warnings", [])],
        trace=dict(payload.get("trace", {})),
        evidence=[
            EvidenceRecord(
                evidence_id=item["evidence_id"],
                entity_name=item.get("entity_name", payload["entity_name"]),
                canonical_website=item.get("canonical_website", payload.get("website", "")),
                source_type=item["source_type"],
                source_label=item.get("source_label", item.get("source_type", "")),
                url=item["url"],
                title=item.get("title", ""),
                snippet=item.get("snippet", ""),
                collected_at=item.get("collected_at", payload["collected_at"]),
                published_at=item.get("published_at", ""),
                domain=item.get("domain", ""),
                evidence_summary=item.get("evidence_summary", item.get("snippet", "")),
                relevant_fields=[str(field) for field in item.get("relevant_fields", [])],
                raw_excerpt=item.get("raw_excerpt", item.get("snippet", "")),
                confidence=item.get("confidence", "Low"),
                quality=item.get("quality", item.get("confidence", "Low")),
                extracted_claim=item.get("extracted_claim", ""),
                source_reference=dict(item.get("source_reference", {})),
            )
            for item in payload.get("evidence", [])
        ],
    )


def save_evidence_bundle(
    path: Path,
    row: MasterRow,
    evidence: list[EvidenceRecord],
    *,
    canonical_website: str,
    resolved_via: str,
    warnings: list[str],
    trace: dict | None = None,
) -> EvidenceBundle:
    ensure_parent(path)
    bundle = EvidenceBundle(
        entity_name=row.entity_name,
        normalized_entity_name=slugify(row.entity_name),
        website=canonical_website or normalize_website(row.website),
        collected_at=datetime.now(timezone.utc).isoformat(),
        resolved_via=resolved_via,
        warnings=warnings,
        trace=dict(trace or {}),
        evidence=evidence,
    )
    path.write_text(json.dumps(bundle.to_dict(), indent=2), encoding="utf-8")
    return bundle
