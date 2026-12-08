"""Read exact share classes and manager appointments from public product summaries."""

from __future__ import annotations

import re
from datetime import date
from hashlib import sha256
from io import BytesIO
from itertools import groupby, pairwise
from urllib.parse import parse_qs, urlsplit

from .base import FetchResult, ResearchProvider, SourceError, fund_operation_type
from .csrc_fund_filings import fund_notices

_SITE = "http://eid.csrc.gov.cn/fund/disclose/"
_HEADERS = {"Referer": _SITE + "index.html", "X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}
_DAY = r"(?:\d{4}年\d{1,2}月\d{1,2}日|\d{4}-\d{1,2}-\d{1,2})"
_SHARE_LABEL = re.compile(r"(?:下属基金代码|基金代码[A-Z](?:类)?)")
_NAME = re.compile(r"[\u3400-\u9fff·•]{2,12}")
_APPOINTMENT_DATE = "开始担任本基金基金经理的日期"
_NO_DATE = {"-", "—", "–", "--"}
_OPERATIONS = {"普通开放式": "开放式", "契约型、开放式": "契约型开放式", "契约型、封闭式": "契约型封闭式",
               "交易型开放式": "ETF", "上市开放式": "LOF"}


def _day(value: str) -> str | None:
    match = re.fullmatch(r"(\d{4})[年-](\d{1,2})[月-](\d{1,2})日?", "".join(value.split()))
    if not match:
        return None
    try:
        return date(*(int(part) for part in match.groups())).isoformat()
    except ValueError:
        return None


def _field(cells: list[list[str]], label: str) -> str:
    values = {value for row in cells for key, value in pairwise(row) if key == label}
    return next(iter(values)) if len(values) == 1 else ""


def _printed_appointments(cells: list[list[str]]) -> list[dict]:
    appointments = []
    for index, row in enumerate(cells):
        if not row or row[0] != "基金经理" or len(row) < 2:
            continue
        if row[1] == _APPOINTMENT_DATE:
            for detail in cells[index + 1:]:
                if not detail or not _NAME.fullmatch(detail[0]) or len(detail) < 2:
                    break
                began = _day(detail[1])
                if not began and detail[1] not in _NO_DATE:
                    break
                appointments.append({"manager_name": detail[0], "begin_date": began})
        elif _NAME.fullmatch(row[1]):
            previous = cells[index - 1] if index else []
            if len(row) < 3 or len(previous) < 2 or previous[-2] + row[2] != _APPOINTMENT_DATE:
                raise ValueError("经理姓名与任职日期未能在同一表格对应")
            began = _day(previous[-1])
            if not began and previous[-1] not in _NO_DATE:
                raise ValueError("基金经理任职日期无效")
            appointments.append({"manager_name": row[1], "begin_date": began})
    return appointments


def _parse_product_summary(text: str, notice: dict, share_code: str | None = None) -> tuple[dict[str, dict], list[dict]]:
    sections = re.split(r"一、\s*产品概况", text, maxsplit=1)
    if len(sections) != 2 or "基金产品资料概要" not in sections[0].replace(" ", ""):
        raise ValueError("缺少基金产品资料概要的产品概况")
    header = "".join(sections[0].split())
    date_sent = re.search(rf"送出日期[：:]({_DAY})", header)
    if not date_sent or _day(date_sent[1]) != notice["announcement_date"]:
        raise ValueError("概要原文送出日期与证监会公告索引不一致")
    compiled = re.search(rf"编制日期[：:]({_DAY})", header)
    compiled_at = _day(compiled[1]) if compiled else None
    if compiled_at and compiled_at > notice["announcement_date"]:
        raise ValueError("概要编制日期晚于公告送出日期")

    section = re.split(r"二、\s*基金投资与净值表现", sections[1], maxsplit=1)[0]
    lines = [line.strip() for line in section.splitlines() if line.strip()]
    cells = [[value.strip() for value in re.split(r"\s{2,}", line)] for line in lines]
    code = _field(cells, "基金代码")
    if code != notice["source_product_code"]:
        raise ValueError("概要原文的基金主代码与证监会公告索引不一致")
    codes = {}
    for line, row in enumerate(cells):
        for index, label in enumerate(row[:-1]):
            if _SHARE_LABEL.fullmatch(label) and re.fullmatch(r"\d{6}", row[index + 1]):
                name = " ".join(row[1:index]).strip() if index > 1 else ""
                suffix = re.fullmatch(r"基金代码([A-Z])(?:类)?", label)
                if suffix and line + 1 < len(cells) and cells[line + 1] == [suffix[1]] and not name.endswith(suffix[1]):
                    name += suffix[1]
                codes[row[index + 1]] = name
    codes = codes or {code: ""}
    if share_code is not None and share_code not in codes:
        return {}, []
    kind = _field(cells, "基金类型")
    if not kind:
        raise ValueError("该份额的基金类型未在概要表内取得")
    operation = _field(cells, "运作方式")
    currency = {"人民币": "CNY", "人民币元": "CNY", "美元": "USD", "港币": "HKD", "港元": "HKD"}.get(_field(cells, "交易币种"))
    # Notes such as “本产品为偏股混合型基金” are the publisher's description.
    # The reported type remains independent from vendor classification schemes.
    subtypes = set(re.findall(r"本(?:产品|基金)为(偏股混合型|偏债混合型|平衡混合型|灵活配置混合型)基金",
                             "".join(section.split())))
    subtype = next(iter(subtypes)) if len(subtypes) == 1 else None
    profile = {
        "fund_type": kind, "category": subtype or kind,
        "source_fund_subtype": subtype, "found_date": _day(_field(cells, "基金合同生效日")),
        "currency": currency, "operation_type": _OPERATIONS.get(operation) or fund_operation_type(operation),
        "operation_type_basis": "基金产品资料概要的运作方式", "source_operation_type": operation or None,
        "document_compiled_date": compiled_at,
    }
    product_name = _field(cells, "基金简称")
    return {share: {**profile, "name": name or product_name} for share, name in codes.items()}, _printed_appointments(cells)


def _product_code(provider: ResearchProvider, share_code: str, known_fund_id) -> tuple[str, str]:
    response = provider.request("POST", _SITE + "validate_fund.do", data={"cFundCode": share_code}, headers=_HEADERS)
    try:
        reply = response.json()
    except ValueError:
        raise SourceError(provider.name, "invalid_data", "证监会基金身份查询返回格式错误") from None
    identity = str(reply.get("fundId") or "") if isinstance(reply, dict) and reply.get("isSuccess") is True else ""
    if not identity:
        identity = known_fund_id()
    if not re.fullmatch(r"[1-9][0-9]*", identity):
        raise SourceError(provider.name, "identity", "证监会未确认该份额对应的基金主代码")
    response = provider.request("GET", _SITE + "fund_detail.do", params={"fundId": identity},
                                headers={"Accept": "text/html", "Referer": _SITE + "index.html"})
    codes = re.findall(r"""<td\b[^>]*\bid=["']sp_fundCode["'][^>]*>\s*([0-9]{6})\s*</td>""", response.text)
    if len(codes) != 1:
        raise SourceError(provider.name, "identity", "证监会未返回唯一可核对的基金主代码")
    return codes[0], identity


def _read_document(provider: ResearchProvider, notice: dict) -> tuple[str, str]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    response = provider.request("GET", notice["source_url"], headers={"Accept": "application/pdf"})
    raw = response.content
    if not raw.startswith(b"%PDF-") or len(raw) > 8_000_000:
        raise SourceError(provider.name, "invalid_data", "基金公告原文不是可读取的 PDF")
    try:
        pdf = PdfReader(BytesIO(raw))
        text = "\n".join(page.extract_text(extraction_mode="layout") for page in pdf.pages[:2])
    except (ValueError, PyPdfError) as exc:
        raise SourceError(provider.name, "invalid_data", f"基金公告原文未能读取（{notice['source_document_id']}）") from exc
    return text, sha256(raw).hexdigest()


def _read_summary(provider: ResearchProvider, notice: dict, share_code: str | None = None) -> tuple[dict[str, dict], list[dict]]:
    text, digest = _read_document(provider, notice)
    try:
        profiles, appointments = _parse_product_summary(text, notice, share_code)
    except ValueError as exc:
        raise SourceError(provider.name, "invalid_data", f"基金概要原文未通过核对（{notice['source_document_id']}）") from exc
    return {code: {**profile, "source_document_sha256": digest} for code, profile in profiles.items()}, appointments


def _manager_event(provider: ResearchProvider, notice: dict) -> list[dict]:
    text, digest = _read_document(provider, notice)
    compact = "".join(text.split())
    published = re.search(rf"公告送出日期[：:]({_DAY})", compact)
    parts = re.split(r"(?m)^\s*\d+[.、．]?\s*(新任|离任)基金经理的相关信息\s*$", text)
    basic = [re.split(r"\s{2,}", line.strip()) for line in parts[0].splitlines()]
    printed_code = _field(basic, "基金主代码") or _field(basic, "基金代码")
    if not published or _day(published[1]) != notice["announcement_date"] or printed_code != notice["source_product_code"]:
        raise ValueError("基金经理变更原文的代码或公告送出日与索引不一致")
    events = []
    for role, section in zip(parts[1::2], parts[2::2], strict=True):
        name_key = role + "基金经理姓名"
        cells = [re.split(r"\s{2,}", line.strip()) for line in section.splitlines()]
        name = _field(basic, name_key)
        effective = _day(_field(cells, "任职日期" if role == "新任" else "离任日期"))
        if not _NAME.fullmatch(name) or name != _field(cells, name_key) or not effective:
            raise ValueError("无法在经理变更原文对应姓名与生效日期")
        events.append({**notice, "name": name, "manager_name": name, "effective": effective,
                       "departure": role == "离任", "source_document_sha256": digest})
    if not events or any(_field(basic, role + "基金经理姓名") and not any(
        event["departure"] == (role == "离任") for event in events
    ) for role in ("新任", "离任")):
        raise ValueError("基金经理变更原文缺少完整的新任或离任信息")
    return events


def _apply_manager_event(appointments: dict, event: dict) -> None:
    name, effective = event["manager_name"], event["effective"]
    active = [key for key, person in appointments.items() if key[0] == name and not person.get("end_date")]
    if len(active) > 1:
        raise ValueError("公告与多个未结任期对应")
    if event["departure"]:
        ended = [key for key, person in appointments.items() if key[0] == name and person.get("end_date") == effective]
        if ended and not active:
            return
        key = active[0] if active else (name, None)
        started = key[1]
        if started and effective < started:
            raise ValueError("原文离任日期早于已知任职日期")
        appointments[key] = {**event, "begin_date": started, "end_date": effective}
    else:
        key = name, effective
        if active and key != active[0]:
            raise ValueError("新任公告与仍未结束的既有任期冲突")
        appointments[key] = {**event, "begin_date": effective}


def _event_for_snapshot(provider: ResearchProvider, notice: dict, cache: dict) -> list[dict]:
    key = notice["record_id"]
    if key not in cache:
        try:
            cache[key] = _manager_event(provider, notice)
        except (ValueError, SourceError) as exc:
            cache[key] = exc
    value = cache[key]
    if isinstance(value, Exception):
        raise value
    return value


def _manager_rows(provider: ResearchProvider, common: dict, appointments: list[dict], changes: list[dict],
                  event_cache: dict | None = None) -> tuple[list[dict], str | None]:
    stamp, symbol = common["profile_as_of"], common["symbol"]
    state = {(person["manager_name"], person["begin_date"]): {**common, **person, "name": person["manager_name"]}
             for person in appointments}
    snapshots = {}
    pending = None
    changes = sorted(changes, key=lambda row: row["announcement_date"])
    cache = {} if event_cache is None else event_cache
    for day, notices in groupby(changes, key=lambda row: row["announcement_date"]):
        if day > stamp and stamp not in snapshots:
            snapshots[stamp] = dict(state)
        next_state = dict(state)
        try:
            events = [event for notice in notices for event in _event_for_snapshot(provider, notice, cache)]
            for event in sorted(events, key=lambda item: item["effective"]):
                _apply_manager_event(next_state, event)
        except ValueError:
            pending = day
        except SourceError as exc:
            if exc.category != "invalid_data":
                raise
            pending = day
        else:
            state = next_state
        if day >= stamp or pending:
            snapshots[max(day, stamp)] = dict(state)
        if pending:
            break
    if not snapshots:
        snapshots[stamp] = state
    rows = []
    for day, people in snapshots.items():
        for (name, began), row in people.items():
            rows.append({
                **{key: value for key, value in row.items() if key not in {"effective", "departure"}},
                "symbol": symbol, "native_symbol": common["native_symbol"], "profile_as_of": day,
                "date": day, "date_role": "manager_snapshot_date", "manager_snapshot_date": day,
                "temporal_status": "current" if began else "unverified", "verification_pending_date": pending,
                "record_id": f"{row['record_id']}|{day}|{name}|{began or ''}",
            })
    return rows, pending


def _summary_conflicts(choices: list[tuple[dict, dict, list[dict]]]) -> bool:
    _, profile, people = choices[0]
    fields = ("name", "fund_type", "source_fund_subtype", "found_date", "operation_type", "currency")
    return any(any(other.get(key) != profile.get(key) for key in fields) or other_people != people
               for _, other, other_people in choices[1:])


def _share_summary(reference: dict, profile: dict, symbol: str) -> dict:
    return {**reference, "symbol": symbol, "native_symbol": symbol.split(".", 1)[0],
            "profile_as_of": reference["announcement_date"],
            "document_compiled_date": profile["document_compiled_date"],
            "source_document_sha256": profile["source_document_sha256"]}


def _archive_origin_is_official(notice: dict) -> bool:
    try:
        url = urlsplit(notice["source_url"])
        parameters = parse_qs(url.query)
    except (KeyError, TypeError, ValueError):
        return False
    return (url.scheme in {"http", "https"} and url.netloc == "eid.csrc.gov.cn"
            and url.path == "/fund/disclose/instance_show_pdf_id.do"
            and parameters.get("instanceid") == [notice["source_document_id"]]
            and set(parameters) <= {"instanceid", "uploadInfoDetailId"}
            and ("uploadInfoDetailId" not in parameters or
                 parameters["uploadInfoDetailId"] == [notice["source_document_detail_id"]]))


def fetch_archived_fund_summaries(provider: ResearchProvider, dataset: str, notices: list[dict], shares: dict,
                                  verified_through: date) -> FetchResult:
    identities = {(row["source_product_code"], row["source_fund_id"]) for row in notices}
    if len(identities) != 1 or not all(_archive_origin_is_official(row) for row in notices):
        raise SourceError(provider.name, "identity", "归档公告来源或基金身份未通过核对")
    product_code, fund_id = next(iter(identities))
    choices: dict[str, list[tuple[dict, dict, list[dict]]]] = {}
    notices = sorted(notices, key=lambda row: row["announcement_date"], reverse=True)
    for notice in notices:
        profiles, appointments = _read_summary(provider, notice)
        for code, profile in profiles.items():
            matches = choices.setdefault(code, [])
            if not matches or matches[0][0]["announcement_date"] == notice["announcement_date"]:
                matches.append((notice, profile, appointments))
    rows, failed = [], []
    ownership = []
    for code, matches in choices.items():
        symbols = shares.get(code, set())
        if len(symbols) != 1 or _summary_conflicts(matches):
            failed.append({"symbol": code, "category": "identity", "message": "份额未唯一登记或同日概要有冲突"})
            continue
        reference, profile, people = matches[0]
        ownership.append((_share_summary(reference, profile, next(iter(symbols))), profile, people))

    changes, event_cache = [], {}
    if dataset == "fund_managers" and ownership:
        first = min(date.fromisoformat(profile["document_compiled_date"] or common["profile_as_of"])
                    for common, profile, _ in ownership)
        changes = fund_notices(provider, product_code, "FC100050", first, verified_through)
        if any(row["source_fund_id"] != fund_id for row in changes):
            raise SourceError(provider.name, "identity", "归档概要与经理公告的基金身份不一致")
    for common, profile, people in ownership:
        if dataset == "fund_profiles":
            rows.append({**common, **profile, "date_role": "profile_as_of"})
            continue
        compiled = profile["document_compiled_date"] or common["profile_as_of"]
        selected = [event for event in changes if event["announcement_date"] >= compiled]
        managers, pending = _manager_rows(provider, common, people, selected, event_cache)
        rows.extend(managers)
        if pending or not managers:
            failed.append({"symbol": common["symbol"], "category": "manager_change", "message": "经理名单或变更公告仍待核实"})
    return FetchResult(rows, provider.name, {
        "from_archived_filings": True, "archive_documents": len(notices), "reported_shares": len(choices),
        "published_shares": len({row["symbol"] for row in rows}), "manager_change_notices": len(changes),
        "partial": bool(failed), "failed_symbols": failed,
    })


def fetch_fund_summary(provider: ResearchProvider, dataset: str, shares: dict, symbol: str, first: date, last: date,
                       known_fund_id) -> FetchResult:
    share_code = symbol.split(".", 1)[0]
    if not re.fullmatch(r"\d{6}", share_code) or shares.get(share_code) != {symbol}:
        raise SourceError(provider.name, "input", "请填写目录中唯一登记的完整基金份额代码")

    notices = fund_notices(provider, share_code, "FA011", first, last)
    if not notices:
        product, identity = _product_code(provider, share_code, known_fund_id)
        if product != share_code:
            notices = fund_notices(provider, product, "FA011", first, last)
            if any(row["source_fund_id"] != identity for row in notices):
                raise SourceError(provider.name, "identity", "公告与证监会基金档案的身份不一致")
    if len({row["source_fund_id"] for row in notices}) > 1:
        raise SourceError(provider.name, "identity", "公告区间内存在不同基金身份，请缩小查询区间")

    examined = 0
    notices.sort(key=lambda row: row["announcement_date"], reverse=True)
    for stamp, day_notices in groupby(notices, key=lambda row: row["announcement_date"]):
        choices = []
        for notice in day_notices:
            examined += 1
            if examined > 20:
                raise SourceError(provider.name, "coverage", "未能在最近 20 份概要内确认该份额，请缩小公告日期范围")
            profiles, appointments = _read_summary(provider, notice, share_code)
            if share_code in profiles:
                choices.append((notice, profiles[share_code], appointments))
        if not choices:
            continue
        reference, profile, appointments = choices[0]
        if _summary_conflicts(choices):
            raise SourceError(provider.name, "identity", "同一份额同日发布的产品概要存在不同资料，请核对公告原文")
        common = _share_summary(reference, profile, symbol)
        metadata = {"profile_as_of": stamp, "notice_documents_examined": examined,
                    "source_document_id": reference["source_document_id"]}
        if dataset == "fund_profiles":
            return FetchResult([{**common, **profile, "date_role": "profile_as_of"}], provider.name, metadata)

        compiled = date.fromisoformat(profile["document_compiled_date"] or stamp)
        changes = fund_notices(provider, reference["source_product_code"], "FC100050", compiled, last)
        if any(change["source_fund_id"] != reference["source_fund_id"] for change in changes):
            raise SourceError(provider.name, "identity", "经理变更公告与概要的基金身份不一致")
        rows, pending = _manager_rows(provider, common, appointments, changes)
        metadata["manager_change_notices"] = len(changes)
        if pending:
            metadata.update(partial=True, failed_symbols=[{
                "symbol": symbol, "category": "manager_change",
                "message": "基金经理变更公告有未能对应的原文，原概要名单保留为待核实",
            }])
        return FetchResult(rows, provider.name, metadata)
    raise SourceError(provider.name, "coverage", "所选区间的基金产品概要未列出该份额代码")
