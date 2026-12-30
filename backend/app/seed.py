"""Seed provider configurations from config/routing.json (idempotent)."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from .config import BACKEND_DIR
from .db import session_scope
from .models import ProviderConfiguration

ROUTING_FILE = BACKEND_DIR / "config" / "routing.json"

# Old default seed models that are retired at the provider. On server start these rows
# are moved to the current model from routing.json so old databases keep working.
RETIRED_MODELS = {
    ("gemini", "gemini-2.5-flash"),
    ("groq", "llama-3.3-70b-versatile"),
    ("openrouter", "meta-llama/llama-3.3-70b-instruct:free"),
}


def seed_providers() -> None:
    with session_scope() as session:
        rows = list(session.scalars(select(ProviderConfiguration)))
        try:
            data = json.loads(Path(ROUTING_FILE).read_text(encoding="utf-8"))
        except Exception:
            data = {"providers": []}
        defaults = {item["provider"]: item for item in data.get("providers", [])}
        existing: set[str] = {
            f"{r.provider}|{r.model}" for r in rows if (r.provider, r.model) not in RETIRED_MODELS
        }
        for row in rows:
            if (row.provider, row.model) not in RETIRED_MODELS:
                continue
            item = defaults.get(row.provider)
            if item is None:
                existing.add(f"{row.provider}|{row.model}")
                continue
            new_key = f"{row.provider}|{item['model']}"
            if new_key in existing:
                # A current row already exists; remove the old retired row.
                session.delete(row)
                continue
            # Move the retired default row to the current model and default values.
            row.model = item["model"]
            row.display_name = item.get("display_name", row.display_name)
            row.model_groups = list(item.get("model_groups", row.model_groups))
            row.priority = int(item.get("priority", row.priority))
            row.group_priority = dict(item.get("group_priority", row.group_priority))
            row.enabled = bool(item.get("enabled", row.enabled))
            row.paid = bool(item.get("paid", row.paid))
            row.health_status = "ok"
            row.cooldown_until = None
            row.last_error = None
            row.last_error_at = None
            existing.add(new_key)
        for item in data.get("providers", []):
            key = f"{item['provider']}|{item['model']}"
            if key in existing:
                continue
            existing.add(key)
            session.add(
                ProviderConfiguration(
                    provider=item["provider"],
                    model=item["model"],
                    display_name=item.get("display_name", f"{item['provider']} {item['model']}"),
                    model_groups=item.get("model_groups", []),
                    priority=int(item.get("priority", 50)),
                    group_priority=dict(item.get("group_priority", {})),
                    enabled=bool(item.get("enabled", True)),
                    paid=bool(item.get("paid", False)),
                    input_cost_per_million=item.get("input_cost_per_million"),
                    output_cost_per_million=item.get("output_cost_per_million"),
                    rpm=item.get("rpm"),
                    rpd=item.get("rpd"),
                    tpm=item.get("tpm"),
                    tpd=item.get("tpd"),
                    concurrency_limit=item.get("concurrency_limit"),
                    monthly_credit_limit=item.get("monthly_credit_limit"),
                )
            )
        # Make sure the mock provider always exists so mock mode works on old databases.
        if not any(k.startswith("mock|") for k in existing):
            session.add(
                ProviderConfiguration(
                    provider="mock",
                    model="novaryx-mock-v1",
                    display_name="Mock provider (offline demo and tests)",
                    model_groups=["orchestrator", "research", "architect", "critique"],
                    priority=90,
                    group_priority={"orchestrator": 90, "research": 90, "architect": 90, "critique": 90},
                    enabled=True,
                    paid=False,
                    input_cost_per_million=0,
                    output_cost_per_million=0,
                    rpm=120,
                    rpd=2000,
                    concurrency_limit=4,
                )
            )
