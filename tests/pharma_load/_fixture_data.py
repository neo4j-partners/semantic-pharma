"""Build the loader tests' Parquet files and manifest."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from pharma_load.content_hash import table_content_hash


@dataclass
class FixtureTable:
    platform: str
    namespace: str
    name: str
    comment: str
    columns: list[tuple[str, str, str]]
    data: pa.Table

    @property
    def rel_path(self) -> str:
        schema = self.namespace.split(".")[1]
        return f"{self.platform}/{schema}/{self.name}.parquet"


def _ts(iso: str) -> datetime:
    return datetime.fromisoformat(iso).replace(tzinfo=UTC)


def default_tables() -> list[FixtureTable]:
    utc_us = pa.timestamp("us", tz="UTC")
    return [
        FixtureTable(
            "databricks",
            "pharma_demo.core",
            "product",
            "Product master. One row per NDC, including the client's own.",
            [
                ("ndc11", "STRING", "11-digit NDC without dashes"),
                ("product_name", "STRING", ""),
                ("launch_date", "DATE", "First ship date"),
                ("list_price", "DECIMAL(12,2)", ""),
            ],
            pa.table(
                {
                    "ndc11": pa.array(["00101010105", "99101010105", "00002322730"]),
                    "product_name": pa.array(["Ozivant 10 mg", None, "Ozivant 20 mg"]),
                    "launch_date": pa.array(
                        [date(2019, 3, 1), date(2021, 7, 15), date(2019, 3, 1)]
                    ),
                    "list_price": pa.array(
                        [Decimal("412.50"), Decimal("0.00"), Decimal("825.00")],
                        pa.decimal128(12, 2),
                    ),
                }
            ),
        ),
        FixtureTable(
            "databricks",
            "pharma_demo.raw_3p",
            "rxt_wkly",
            "",
            [
                ("ndc11", "STRING", ""),
                ("week_ending", "DATE", ""),
                ("trx", "BIGINT", ""),
                ("nrx", "INT", ""),
            ],
            pa.table(
                {
                    "ndc11": pa.array(
                        ["00101010105", "00101010105", "99101010105", "00002322730"]
                    ),
                    "week_ending": pa.array(
                        [
                            date(2026, 9, 18),
                            date(2026, 9, 25),
                            date(2026, 9, 25),
                            date(2026, 9, 25),
                        ]
                    ),
                    "trx": pa.array([1200, 1250, 30, 4_000_000_000], pa.int64()),
                    "nrx": pa.array([300, None, 2, 41], pa.int32()),
                }
            ),
        ),
        FixtureTable(
            "databricks",
            "pharma_demo.mart",
            "dc_fill_rate",
            "Weekly fill rate by distribution center.",
            [
                ("dc_id", "STRING", ""),
                ("week_ending", "DATE", ""),
                ("fill_rate", "DOUBLE", "Share of ordered units shipped on time."),
                ("on_time", "BOOLEAN", ""),
                ("units", "DECIMAL(18,4)", ""),
                ("updated_at", "TIMESTAMP", ""),
            ],
            pa.table(
                {
                    "dc_id": pa.array(["DC-01", "DC-02", "DC-03"]),
                    "week_ending": pa.array([date(2026, 9, 25)] * 3),
                    "fill_rate": pa.array([0.9731, None, 1.0]),
                    "on_time": pa.array([True, False, None]),
                    "units": pa.array(
                        [Decimal("1520.2500"), None, Decimal("-3.0000")],
                        pa.decimal128(18, 4),
                    ),
                    "updated_at": pa.array(
                        [
                            _ts("2026-09-30T23:59:59"),
                            _ts("2026-09-30T06:00:00"),
                            None,
                        ],
                        utc_us,
                    ),
                }
            ),
        ),
        FixtureTable(
            "fabric",
            "SUPPLY_DEMO.dbo",
            "MATERIAL_NDC_XREF",
            "",
            [
                ("MATERIAL_ID", "STRING", ""),
                ("NDC", "STRING", ""),
                ("EFF_FROM", "DATE", ""),
            ],
            pa.table(
                {
                    "MATERIAL_ID": pa.array(["M-1001", "M-1002", "M-2001"]),
                    "NDC": pa.array(
                        ["00101-0101-05", "99101-0101-05", "00002-3227-30"]
                    ),
                    "EFF_FROM": pa.array(
                        [date(2019, 1, 1), date(2021, 6, 1), date(2019, 1, 1)]
                    ),
                }
            ),
        ),
        FixtureTable(
            "fabric",
            "SUPPLY_DEMO.dbo",
            "DC_INV",
            "",
            [
                ("DC_ID", "STRING", ""),
                ("MATERIAL_ID", "STRING", ""),
                ("SNAPSHOT_DATE", "DATE", ""),
                ("ON_HAND", "BIGINT", ""),
                ("ON_HOLD", "INT", ""),
            ],
            pa.table(
                {
                    "DC_ID": pa.array(["DC-01", "DC-02", "DC-01", "DC-03"]),
                    "MATERIAL_ID": pa.array(["M-1001", "M-1001", "M-1002", "M-2001"]),
                    "SNAPSHOT_DATE": pa.array([date(2026, 9, 30)] * 4),
                    "ON_HAND": pa.array([12000, 0, 450, 98000], pa.int64()),
                    "ON_HOLD": pa.array([0, 0, None, 1200], pa.int32()),
                }
            ),
        ),
        FixtureTable(
            "fabric",
            "SUPPLY_DEMO.dbo",
            "BOM",
            "",
            [
                ("PARENT_MATERIAL", "STRING", ""),
                ("COMPONENT_MATERIAL", "STRING", ""),
                ("QTY_PER", "DECIMAL(18,6)", ""),
                ("EFF_FROM", "DATE", ""),
                ("EFF_TO", "DATE", ""),
                ("IS_ACTIVE", "BOOLEAN", ""),
                ("LOADED_AT", "TIMESTAMP", ""),
            ],
            pa.table(
                {
                    "PARENT_MATERIAL": pa.array(["M-1001", "M-1001", "M-2001"]),
                    "COMPONENT_MATERIAL": pa.array(["API-77", "EXC-03", "API-77"]),
                    "QTY_PER": pa.array(
                        [Decimal("0.010000"), Decimal("1.250000"), Decimal("0.020000")],
                        pa.decimal128(18, 6),
                    ),
                    "EFF_FROM": pa.array([date(2019, 1, 1)] * 3),
                    "EFF_TO": pa.array(
                        [date(9999, 12, 31), date(2024, 12, 31), date(9999, 12, 31)]
                    ),
                    "IS_ACTIVE": pa.array([True, False, True]),
                    "LOADED_AT": pa.array([_ts("2026-09-30T02:15:00")] * 3, utc_us),
                }
            ),
        ),
    ]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_fixture(root: Path, tables: Sequence[FixtureTable] | None = None) -> Path:
    """Write parquet, one knowledge file and a manifest in the pinned format."""
    data_dir = root / "data"
    entries = []
    for table in tables if tables is not None else default_tables():
        path = data_dir / table.rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table.data, path)
        entries.append(
            {
                "platform": table.platform,
                "namespace": table.namespace,
                "name": table.name,
                "path": table.rel_path,
                "row_count": table.data.num_rows,
                "content_hash": table_content_hash(
                    [(name, sql_type) for name, sql_type, _ in table.columns],
                    table.data,
                ),
                "comment": table.comment,
                "columns": [
                    {"name": name, "type": sql_type, "comment": comment}
                    for name, sql_type, comment in table.columns
                ],
            }
        )
    knowledge_path = data_dir / "knowledge" / "lead_times.json"
    knowledge_path.parent.mkdir(parents=True, exist_ok=True)
    knowledge_path.write_text(json.dumps({"API-77": {"lead_time_days": 120}}))
    knowledge = [
        {
            "name": "lead_times",
            "path": "knowledge/lead_times.json",
            "content_hash": _sha256(knowledge_path),
        }
    ]
    body = {"tables": entries, "knowledge": knowledge}
    manifest_hash = hashlib.sha256(
        json.dumps(body, sort_keys=True).encode()
    ).hexdigest()
    manifest = {
        "seed": 42,
        "as_of": "2026-09-30",
        "manifest_hash": manifest_hash,
        **body,
    }
    manifest_path = data_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return manifest_path
