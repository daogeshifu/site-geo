from __future__ import annotations

from fastapi import APIRouter

from app.models.responses import success_response
from app.services.audit.catalog import RULE_KINDS, RuleKind, catalog_for


router = APIRouter(prefix="/api/v1/rules", tags=["rules"])


@router.get("")
async def list_rule_catalogs() -> dict:
    """按 seo、geo、sgeo 返回当前站点诊断计分规则目录。"""
    return success_response({kind: catalog_for(kind) for kind in RULE_KINDS})


@router.get("/{kind}")
async def get_rule_catalog(kind: RuleKind) -> dict:
    """返回当前规则版本、目录指纹、维度权重（0–1）及各计分项的最高分。"""
    return success_response(catalog_for(kind))
