"""Reviewed links between CSRC NAV disclosures and catalogue registrations."""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError, model_validator

FUND_NAV_REGISTRATIONS_FILE = "csrc_fund_nav_registrations.json"
_RegisteredSymbol = Annotated[str, Field(pattern=r"^[0-9]{6}\.(OF|SH|SZ)$")]


def _printed_name(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


class FundNavRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fund_id: str = Field(pattern=r"^[1-9][0-9]*$")
    symbol: _RegisteredSymbol
    listed_symbol: _RegisteredSymbol | None = None
    first_date: date
    last_date: date
    share_form: str = Field(pattern=r"^[0-9]{4}-[0-9]{4}$")
    share_name: str = Field(min_length=1, max_length=200)
    evidence_url: HttpUrl

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        if not self.symbol.endswith(".OF") or self.first_date > self.last_date:
            raise ValueError("基金净值登记的场外代码或有效期无效")
        if self.listed_symbol and self.listed_symbol not in {self.code + ".SH", self.code + ".SZ"}:
            raise ValueError("场内登记须使用已经核验的同码份额")
        if not _printed_name(self.share_name) or self.evidence_url.username or self.evidence_url.password:
            raise ValueError("基金净值登记的披露名称或证据地址无效")
        return self

    @property
    def code(self) -> str:
        return self.symbol[:6]

    @property
    def symbols(self) -> set[str]:
        return {self.symbol, self.listed_symbol} if self.listed_symbol else {self.symbol}

    def matches(self, fund_id: str, form: str, share_name: str) -> bool:
        return (fund_id == self.fund_id and form == self.share_form
                and _printed_name(share_name) == _printed_name(self.share_name))


class FundNavRegistrations(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    registrations: tuple[FundNavRegistration, ...] = ()

    @model_validator(mode="after")
    def validate_intervals(self) -> Self:
        through: dict[str, date] = {}
        for link in sorted(self.registrations, key=lambda item: (item.code, item.first_date)):
            if link.code in through and link.first_date <= through[link.code]:
                raise ValueError("同一基金代码的登记核验证据有效期重叠")
            through[link.code] = link.last_date
        return self


def read_fund_nav_registrations(directory: Path) -> FundNavRegistrations:
    try:
        return FundNavRegistrations.model_validate_json(
            (directory / FUND_NAV_REGISTRATIONS_FILE).read_text(encoding="utf-8"),
        )
    except FileNotFoundError:
        return FundNavRegistrations()
    except (ValidationError, OSError, UnicodeError) as exc:
        raise ValueError("证监会公募净值登记核验文件不可读或格式无效") from exc
