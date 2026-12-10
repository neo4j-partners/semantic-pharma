"""Table spec for the generated pharma data: 29 Databricks and 14 Fabric tables.

The column lists, types and table comments follow docs/pharma-schema.md.
Databricks table and column names are lower case. Fabric names are upper case.
Types use Databricks SQL names.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import pyarrow as pa

from pharma_load.sqltypes import arrow_type as _sql_arrow_type
from pharma_load.sqltypes import parse_type
from pharma_semantic.shared.manifest import DATABRICKS_PREFIX, FABRIC_NAMESPACE
from pharma_semantic.shared.tool_contract import Platform

AS_OF = dt.date(2026, 9, 30)
FIRST_WEEK_END = dt.date(2025, 10, 3)
LAST_WEEK_END = dt.date(2026, 9, 25)
N_WEEKS = 52
WINDOW_START = dt.date(2026, 7, 3)
CLAIMS_START = dt.date(2025, 9, 27)
CLAIMS_WINDOW_START = dt.date(2026, 6, 27)
CALLS_END = dt.date(2026, 9, 29)
QUARTER = "2026Q3"
QUARTER_START = dt.date(2026, 7, 1)
FIRST4_END = dt.date(2026, 7, 24)
LAST4_START = dt.date(2026, 9, 4)
PRIOR4_START = dt.date(2026, 8, 7)
CALL_CUTOFF = AS_OF - dt.timedelta(days=90)

DATABRICKS = Platform.DATABRICKS.value
FABRIC = Platform.FABRIC.value


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    comment: str = ""


@dataclass(frozen=True)
class TableSpec:
    platform: str
    schema: str
    name: str
    columns: tuple[Column, ...]
    comment: str = ""
    primary_key: tuple[str, ...] = ()

    @property
    def namespace(self) -> str:
        if self.platform == DATABRICKS:
            return f"{DATABRICKS_PREFIX}.{self.schema}"
        if self.platform == FABRIC:
            return FABRIC_NAMESPACE
        raise ValueError(f"{self.key}: no source data lives on {self.platform}")

    @property
    def key(self) -> str:
        return f"{self.schema}.{self.name}"

    @property
    def path(self) -> str:
        return f"{self.platform}/{self.schema}/{self.name}.parquet"

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def arrow_schema(self) -> pa.Schema:
        return pa.schema([pa.field(c.name, arrow_type(c.type)) for c in self.columns])


def arrow_type(sql_type: str) -> pa.DataType:
    """Map a Databricks SQL type name to its arrow type."""
    return _sql_arrow_type(parse_type(sql_type))


def _cols(*items: str) -> tuple[Column, ...]:
    out = []
    for item in items:
        name, _, sql_type = item.partition(":")
        out.append(Column(name, sql_type or "STRING"))
    return tuple(out)


def _db(
    schema: str,
    name: str,
    columns: tuple[Column, ...],
    comment: str = "",
    pk: tuple[str, ...] = (),
) -> TableSpec:
    return TableSpec(DATABRICKS, schema, name, columns, comment, pk)


def _fab(name: str, columns: tuple[Column, ...], pk: tuple[str, ...] = ()) -> TableSpec:
    return TableSpec(FABRIC, "dbo", name, columns, "", pk)


_CLAIM_COLUMNS = _cols(
    "clm_id",
    "clm_dt:DATE",
    "prod_ndc11",
    "plan_id",
    "adj_stat",
    "rej_rsn_cd",
    "subst_ndc11",
    "oop_amt:DOUBLE",
    "buydn_amt:DOUBLE",
    "sec_pyr_flg",
    "pat_typ",
    "abndn_flg",
)
_FILLER_COLUMNS = _cols("id:BIGINT", "val1:DOUBLE", "val2:BIGINT", "note")
_PO_COLUMNS = _cols(
    "PO_ID",
    "SUPPLIER_ID",
    "MATERIAL_ID",
    "ORDER_DT:DATE",
    "PROMISED_SHIP_DT:DATE",
    "ACTUAL_SHIP_DT:DATE",
    "QTY:INT",
    "STATUS",
)

TABLES: tuple[TableSpec, ...] = (
    _db(
        "biz",
        "mkt_def_driver",
        _cols("prod_ndc11", "mkt_def", "eff_from:DATE", "eff_to:DATE", "src_file"),
        "Market definition business-driver file (loaded from spreadsheet).",
        ("prod_ndc11", "eff_from"),
    ),
    _db(
        "core",
        "product",
        _cols("prod_ndc11", "brand_nm", "pack_desc", "molecule", "co_flg"),
        pk=("prod_ndc11",),
    ),
    _db(
        "core",
        "account",
        _cols(
            "account_id",
            "account_nm",
            "parent_account_id",
            "acct_typ",
            "state",
            "zip3",
        ),
        "Accounts: IDN > hospital > clinic hierarchy via PARENT_ACCOUNT_ID.",
        ("account_id",),
    ),
    _db(
        "core",
        "prescriber",
        _cols(
            "prscrbr_me",
            "npi",
            "prscrbr_nm",
            "spclty",
            "decile:INT",
            "account_id",
            "terr_id",
        ),
        "Prescriber master with decile, affiliated account and territory.",
        ("prscrbr_me",),
    ),
    _db(
        "core",
        "territory",
        _cols("terr_id", "terr_nm", "district_id"),
        pk=("terr_id",),
    ),
    _db(
        "core",
        "rep_roster",
        _cols("rep_id", "rep_nm", "terr_id", "district_id", "team"),
        pk=("rep_id",),
    ),
    _db(
        "core",
        "call_act",
        _cols("call_id", "rep_id", "prscrbr_me", "call_dt:DATE", "call_typ"),
        "Rep call activity from CRM.",
        ("call_id",),
    ),
    _db(
        "core",
        "call_plan",
        _cols("rep_id", "prscrbr_me", "fqtr", "plan_calls:INT", "target_typ"),
        "Quarterly call plan (target lists) per rep and prescriber.",
        ("rep_id", "prscrbr_me", "fqtr"),
    ),
    _db(
        "core",
        "ic_goal",
        _cols("rep_id", "brand_nm", "fqtr", "trx_goal:INT"),
        "Incentive-compensation TRx goals per rep, brand and fiscal quarter.",
        ("rep_id", "brand_nm", "fqtr"),
    ),
    _db(
        "core",
        "payer_spine",
        _cols("plan_id", "plan_nm", "payer_id", "payer_nm", "pbm_nm", "chnl_cd"),
        "Plan -> payer -> PBM -> channel spine. One row per plan.",
        ("plan_id",),
    ),
    _db(
        "mart",
        "pyr_shr_wk",
        _cols(
            "wk_end_dt:DATE",
            "chnl_cd",
            "mkt_def",
            "brand_nm",
            "brand_trx:INT",
            "mkt_trx:INT",
            "shr_pct:DOUBLE",
        ),
        pk=("wk_end_dt", "chnl_cd", "mkt_def", "brand_nm"),
    ),
    _db(
        "mart",
        "pyr_shr_wk_old",
        _cols(
            "wk_end_dt:DATE",
            "chnl_cd",
            "brand_nm",
            "brnd_trx:INT",
            "tot_trx:INT",
            "share:DOUBLE",
            "last_refresh:DATE",
        ),
    ),
    _db(
        "raw_3p",
        "rxt_wkly",
        _cols(
            "wk_end_dt:DATE",
            "prscrbr_me",
            "prod_ndc11",
            "plan_id",
            "chnl_cd",
            "trx_qty:INT",
            "nrx_qty:INT",
        ),
        pk=("wk_end_dt", "prscrbr_me", "prod_ndc11", "plan_id"),
    ),
    _db("raw_3p", "clmlns_adj", _CLAIM_COLUMNS, pk=("clm_id",)),
    _db("raw_3p", "clmlns_adj_bkp_2025", _CLAIM_COLUMNS),
    _db(
        "raw_3p",
        "pathpt_lvl",
        _cols(
            "pat_key",
            "clm_dt:DATE",
            "prod_ndc11",
            "prscrbr_me",
            "plan_id",
            "abndn_flg",
        ),
    ),
    _db(
        "raw_3p",
        "fmly_map",
        _cols(
            "plan_id",
            "prod_ndc11",
            "cvg_tier",
            "pa_req_flg",
            "step_req_flg",
            "covered_lives:BIGINT",
        ),
        pk=("plan_id", "prod_ndc11"),
    ),
    _db(
        "ref",
        "rej_code",
        _cols("rej_rsn_cd", "rej_desc", "rej_grp"),
        pk=("rej_rsn_cd",),
    ),
    _db("ref", "chnl", _cols("chnl_cd", "chnl_nm"), pk=("chnl_cd",)),
    _db("ref", "cvg_tier", _cols("cvg_tier", "cvg_tier_desc"), pk=("cvg_tier",)),
    _db("sandbox", "old_decile_2024", _FILLER_COLUMNS),
    _db("sandbox", "kpi_bkp_0412", _FILLER_COLUMNS),
    _db("sandbox", "pull_for_jen", _FILLER_COLUMNS),
    _db("sandbox", "mm_flag_test", _FILLER_COLUMNS),
    _db("sandbox", "seg_model_out", _FILLER_COLUMNS),
    _db(
        "sandbox",
        "hub_pa_status",
        _cols("case_id", "prscrbr_me", "prod", "pa_status", "open_dt:DATE"),
    ),
    _db(
        "sandbox",
        "copay_card_test",
        _cols("clm_id", "oop_amt:DOUBLE", "buydn_amt:DOUBLE"),
    ),
    _db(
        "sandbox",
        "analyst_xyz_pull",
        _cols(
            "wk_end_dt:DATE",
            "prscrbr_me",
            "ndc",
            "plan_id",
            "chnl_cd",
            "trx:INT",
            "nrx:INT",
        ),
    ),
    _db(
        "sandbox",
        "lacrivia_shr_scratch",
        _cols("wk_end_dt:DATE", "trx_qty:INT", "tot:INT", "lac_shr:DOUBLE"),
    ),
    _fab(
        "MATERIAL",
        _cols("MATERIAL_ID", "MATERIAL_DESC", "MATERIAL_TYP", "PACK_SZ"),
        ("MATERIAL_ID",),
    ),
    _fab(
        "BOM",
        _cols(
            "PARENT_MATERIAL_ID",
            "CHILD_MATERIAL_ID",
            "QTY_PER:DECIMAL(18,6)",
            "EFF_FROM:DATE",
            "EFF_TO:DATE",
        ),
        ("PARENT_MATERIAL_ID", "CHILD_MATERIAL_ID", "EFF_FROM"),
    ),
    _fab(
        "BOM_FLAT_LEGACY",
        _cols(
            "FG_MATERIAL_ID",
            "COMPONENT_MATERIAL_ID",
            "SUPPLIER_ID",
            "LAST_SYNC_DT:DATE",
        ),
    ),
    _fab(
        "SUPPLIER",
        _cols("SUPPLIER_ID", "SUPPLIER_NM", "COUNTRY", "TIER:INT"),
        ("SUPPLIER_ID",),
    ),
    _fab(
        "SUPPLIER_MATERIAL",
        _cols("SUPPLIER_ID", "MATERIAL_ID", "QUALIFIED_FLG", "PRIMARY_FLG"),
        ("SUPPLIER_ID", "MATERIAL_ID"),
    ),
    _fab("PLANT", _cols("PLANT_ID", "PLANT_NM", "COUNTRY"), ("PLANT_ID",)),
    _fab(
        "PLANT_MATERIAL",
        _cols("PLANT_ID", "MATERIAL_ID"),
        ("PLANT_ID", "MATERIAL_ID"),
    ),
    _fab("MATERIAL_NDC_XREF", _cols("MATERIAL_ID", "NDC"), ("MATERIAL_ID",)),
    _fab("PURCH_ORD", _PO_COLUMNS, ("PO_ID",)),
    _fab("PURCH_ORD_ARCHIVE", _PO_COLUMNS),
    _fab("DC", _cols("DC_ID", "DC_NM", "REGION"), ("DC_ID",)),
    _fab(
        "DC_INV",
        _cols(
            "DC_ID",
            "MATERIAL_ID",
            "SNAPSHOT_DT:DATE",
            "ON_HAND_UNITS:INT",
            "SAFETY_STOCK_UNITS:INT",
        ),
        ("DC_ID", "MATERIAL_ID", "SNAPSHOT_DT"),
    ),
    _fab("WHSLR", _cols("WHSLR_ID", "WHSLR_NM", "REGION"), ("WHSLR_ID",)),
    _fab(
        "WHSLR_SHIP",
        _cols(
            "SHIP_ID",
            "DC_ID",
            "WHSLR_ID",
            "MATERIAL_ID",
            "SHIP_DT:DATE",
            "UNITS:INT",
        ),
        ("SHIP_ID",),
    ),
)

SPECS: dict[str, TableSpec] = {t.key: t for t in TABLES}

KNOWLEDGE_FILES: tuple[str, ...] = (
    "supply_contracts",
    "dc_service_regions",
    "list_prices",
    "lead_times",
    "approved_substitutes",
    "prior_decisions",
)


def week_ends() -> list[dt.date]:
    """The 52 week-ending Fridays from 2025-10-03 to 2026-09-25."""
    return [FIRST_WEEK_END + dt.timedelta(weeks=i) for i in range(N_WEEKS)]
