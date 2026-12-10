"""Columnar read model over repository records; source semantics stay upstream."""
from __future__ import annotations

import copy
from collections import defaultdict

import polars as pl

from .index_identity import canonical_index_symbol


class CatalogQuery:
    def __init__(self, records: list[dict], *, today: str, common_symbols: set[str]):
        self.records = sorted(records, key=lambda row: (row.get('market') or '', row['symbol']))
        columns = ('symbol', 'native_symbol', 'market', 'asset_type', 'category', 'fund_type',
                   'operation_type', 'invest_type', 'exchange', 'type', 'issuer_type')
        values = {key: [str(row.get(key) or '') for row in self.records] for key in columns}
        self.frame = pl.DataFrame(values, schema={key: pl.String for key in columns}).with_row_index('_row')
        eligible = [row.get('asset_type') != 'fund' or not row.get('date') or str(row['date']) <= today for row in self.records]
        self.frame = self.frame.with_columns(
            pl.Series('_eligible', eligible, dtype=pl.Boolean),
            pl.Series('_common', [row['symbol'] in common_symbols for row in self.records], dtype=pl.Boolean),
            pl.Series('_search', [
                f"{row.get('symbol', '')} {row.get('native_symbol', '')} {row.get('name', '')} {row.get('source_name', '')} {row.get('manager', '')} {row.get('management', '')} {row.get('issuer', '')}".casefold()
                for row in self.records
            ], dtype=pl.String),
            pl.Series('_symbol', [str(row.get('symbol', '')).casefold() for row in self.records], dtype=pl.String),
            pl.Series('_native', [str(row.get('native_symbol', '')).casefold() for row in self.records], dtype=pl.String),
        )
        self.categories: dict[str, set[str]] = defaultdict(set)
        self.exchanges: dict[tuple[str, str], set[str]] = defaultdict(set)
        investment_types = set()
        stocks = []
        for row, current in zip(self.records, eligible, strict=True):
            asset, market = str(row.get('asset_type') or ''), str(row.get('market') or '')
            category = str(row.get('category') or '')
            if category:
                self.categories[''].add(category)
                self.categories[asset].add(category)
            if asset == 'fund' and row.get('fund_type'):
                self.categories[asset].add(str(row['fund_type']))
            exchange = str(row.get('exchange') or '')
            if exchange:
                for key in (('', ''), (asset, ''), ('', market), (asset, market)):
                    self.exchanges[key].add(exchange)
            if asset == 'fund' and current and row.get('invest_type'):
                investment_types.add(str(row['invest_type']))
            if asset == 'stock' and market == 'US':
                stocks.append(row)
        self.investment_types = sorted(investment_types)
        self.issuer_classification = {
            'total': len(stocks), 'profiles_available': sum(bool(row.get('issuer_profile_verified')) for row in stocks),
            'classification_available': sum(bool(row.get('issuer_profile_verified') and row.get('issuer_industry')) for row in stocks),
            'sec_reits': sum(row.get('issuer_type') == 'reit' for row in stocks),
            'name_reit_labels': sum(row.get('type') == 'reit' for row in stocks),
        }

    def query(self, *, q: str, market: str, asset_type: str, category: str, operation: str,
              investment: str, invest_type: str, exchange: str, security_type: str,
              common_only: bool, offset: int, limit: int) -> dict:
        # IDX-ALIAS-01: 别名搜索词按官方代码匹配，结果行只展示官方对象。
        keyword = canonical_index_symbol(q).casefold()
        condition = pl.col('_eligible')
        for field, value in (('market', market), ('asset_type', asset_type), ('invest_type', invest_type), ('exchange', exchange)):
            if value:
                condition &= pl.col(field) == value
        if keyword:
            condition &= pl.col('_search').str.contains(keyword, literal=True)
        if category:
            condition &= (pl.col('category') == category) | (pl.col('fund_type') == category)
        if operation:
            condition &= (pl.col('operation_type') == operation) | ((pl.col('category').str.starts_with('QDII')) & pl.lit(operation == 'QDII'))
        if investment:
            condition &= pl.col('category').str.starts_with('QDII') & pl.lit(investment == 'QDII')
        if security_type:
            condition &= (pl.col('type') == security_type) | ((pl.col('issuer_type') == 'reit') & pl.lit(security_type == 'reit'))
        if common_only:
            condition &= pl.col('_common')
        selected = self.frame.filter(condition)
        total = selected.height
        if keyword:
            selected = selected.with_columns(
                (~((pl.col('_symbol') == keyword) | (pl.col('_native') == keyword))).cast(pl.Int8).alias('_priority'),
            ).sort(['_priority', 'market', 'symbol'], maintain_order=True)
        ids = selected.slice(offset, limit)['_row'].to_list()
        return {
            'items': [copy.deepcopy(self.records[index]) for index in ids], 'total': total,
            'categories': sorted(self.categories.get(asset_type, set())),
            'exchanges': sorted(self.exchanges.get((asset_type, market), set())),
            'investment_types': list(self.investment_types), 'issuer_classification': dict(self.issuer_classification),
        }
