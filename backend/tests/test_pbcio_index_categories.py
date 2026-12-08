from app.custom.pbcio.service import _classify_index_category


def test_classifies_broad_industry_and_theme_index_names():
    assert _classify_index_category("沪深300") == "宽基"
    assert _classify_index_category("中证A500") == "宽基"
    assert _classify_index_category("工业指数") == "行业"
    assert _classify_index_category("上证能源") == "行业"
    assert _classify_index_category("180金融") == "行业"
    assert _classify_index_category("红利指数") == "主题"
    assert _classify_index_category("央企创新") == "主题"


def test_leaves_unrecognised_names_uncategorised():
    assert _classify_index_category("国债指数") == "待分类"
    assert _classify_index_category("") == "待分类"
