# -*- coding: utf-8 -*-

import json
import re
from html import unescape
from datetime import datetime, timezone


def clean_text(value):
    if value is None:
        return ""
    return str(value).strip()


def norm_space(value):
    return re.sub(
        r"\s+",
        " ",
        clean_text(value)
    ).strip()


def norm_title(value):
    text = clean_text(value)

    text = re.sub(
        r"^\s*Title\s*:\s*",
        "",
        text,
        flags=re.I
    )

    return norm_space(text)


def norm_url(value):
    text = clean_text(value)

    m = re.match(
        r"^\[[^\]]+\]\((https?://[^)]+)\)$",
        text
    )

    if m:
        text = m.group(1)

    return text.strip()


def unique_list(value):
    if not isinstance(value, list):
        return []

    result = []
    seen = set()

    for item in value:
        text = clean_text(item)

        if text and text not in seen:
            seen.add(text)
            result.append(text)

    return result


def parse_obj(value):
    if isinstance(value, dict):
        return value

    text = clean_text(value)

    if not text:
        raise ValueError("draft_json为空")

    if text.startswith("```"):
        text = re.sub(
            r"^```(?:json)?\s*",
            "",
            text,
            flags=re.I
        )
        text = re.sub(
            r"\s*```$",
            "",
            text
        )

    obj = json.loads(text)

    if isinstance(obj, str):
        obj = json.loads(obj)

    if not isinstance(obj, dict):
        raise ValueError(
            "draft_json根节点不是Object"
        )

    return obj


def parse_year(published_date):
    text = clean_text(published_date)

    m = re.search(
        r"(?:19|20)\d{2}",
        text
    )

    if not m:
        return None

    try:
        return int(m.group(0))
    except Exception:
        return None


def parse_authors(content):
    text = clean_text(content)

    m = re.search(
        r"Authors\s*:\s*(.*?)(?=\n\s*Abstract\s*:)",
        text,
        flags=re.I | re.S
    )

    if not m:
        return []

    block = norm_space(
        m.group(1)
    )

    if not block:
        return []

    authors = []

    for item in block.split(","):
        name = norm_space(item)

        if name and name not in authors:
            authors.append(name)

    return authors


def parse_doi(content):
    text = clean_text(content)

    matches = re.findall(
        r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+",
        text
    )

    if not matches:
        return None

    doi = matches[0]

    doi = doi.rstrip(
        ".,;)]}"
    )

    return doi or None


def parse_pub_note(content):
    text = clean_text(content)

    m = re.search(
        r"Comments\s*:\s*([^\n\r]+)",
        text,
        flags=re.I
    )

    if not m:
        return None

    note = norm_space(
        m.group(1)
    )

    return note or None


def normalize_content_text(value):
    text = unescape(clean_text(value))
    text = re.sub(
        r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>",
        " ",
        text,
        flags=re.I | re.S
    )
    text = re.sub(r"<[^>]+>", "\n", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


def clean_abstract_candidate(value):
    text = norm_space(value)
    if not text:
        return None

    # Remove known publisher navigation that may precede the real abstract.
    text = re.sub(
        r"^(?:(?:Introduction|Related\s+work|Methods?|Results?|Discussion|"
        r"Supporting\s+information|References|Figures|Citation)\s+)+"
        r"Abstract\s*[:：]?\s*",
        "",
        text,
        flags=re.I
    )

    # Do not promote page chrome or publication metadata into evidence text.
    text = re.split(
        r"\b(?:The\s+code\s+is\s+publicly\s+available|"
        r"Figures\s+Citation:|Citation:|Editor:|Received:|Accepted:|"
        r"Published:|Competing\s+interests:|Data\s+Availability:)\b",
        text,
        maxsplit=1,
        flags=re.I
    )[0]
    text = norm_space(text)
    return text or None


def parse_abstract(content):
    text = normalize_content_text(content)
    if not text:
        return None

    end_marker = (
        r"\n\s*(?:"
        r"其他语种文摘|来源|DOI|关键词|Keywords?|Key\s+words?|"
        r"引言|Introduction|\d+\.?\s*Introduction|"
        r"语种|文献类型|ISSN|学科|基金|文献收藏号|"
        r"Copyright|PMID|PMCID|Cite\s+as|Comments|Subjects|"
        r"Full\s+Text"
        r")\s*[:：]?"
    )

    patterns = [
        r"(?:^|\n)\s*(?:文摘|摘要|Abstract)\s*[:：]\s*"
        r"(.*?)(?=" + end_marker + r"|$)",
        r"(?:^|\n)\s*(?:文摘|摘要|Abstract)\s*\n+"
        r"(.*?)(?=" + end_marker + r"|$)"
    ]

    for pattern in patterns:
        matches = list(re.finditer(pattern, text, flags=re.I | re.S))
        for match in reversed(matches):
            abstract = clean_abstract_candidate(match.group(1))
            if abstract:
                return abstract

    return None

def now_iso():
    return datetime.now(
        timezone.utc
    ).isoformat()


def main(
    draft_json: str,
    verify_results: list,
    expected_acq_id: str
):
    errors = []
    warnings = []
    rejected = []

    expected_acq_id = clean_text(
        expected_acq_id
    )

    if not isinstance(
        verify_results,
        list
    ):
        verify_results = []

    # -------------------------
    # 1. 解析N32草稿
    # -------------------------

    try:
        draft = parse_obj(
            draft_json
        )
    except Exception as exc:
        msg = (
            "VerifiedSource草稿解析失败: "
            + clean_text(exc)
        )

        return {
            "source_plan_ok": False,
            "source_quality": "invalid",
            "needs_repair": True,
            "error_code": "N33_DRAFT_INVALID",
            "error_message": msg,
            "verified_count": 0,
            "rejected_count": 0,
            "verified_sources": [],
            "verified_sources_json": "[]",
            "rejected_sources_json": "[]",
            "clean_verified_json": "{}",
            "errors_json": json.dumps(
                [msg],
                ensure_ascii=False
            ),
            "warnings_json": "[]"
        }

    # -------------------------
    # 2. 顶层合同
    # -------------------------

    if clean_text(
        draft.get("stage")
    ) != "verified_source_structuring":
        errors.append("stage非法")

    actual_acq_id = clean_text(
        draft.get(
            "acquisition_request_id"
        )
    )

    if actual_acq_id != expected_acq_id:
        errors.append(
            "acquisition_request_id不一致"
        )

    if clean_text(
        draft.get("next_stage")
    ) != "verified_source_validation":
        errors.append(
            "next_stage非法"
        )

    boundary = draft.get(
        "evidence_boundary",
        {}
    )

    expected_boundary = {
        "verified_source_draft_only": True,
        "evidence_items_created": False,
        "claims_created": False,
        "research_gap_confirmed": False,
        "novelty_confirmed": False
    }
    if not isinstance(boundary, dict):
        errors.append(
            "evidence_boundary不是Object"
        )
    else:
        for key, value in (
            expected_boundary.items()
        ):
            if boundary.get(key) is not value:
                errors.append(
                    "evidence_boundary非法: "
                    + key
                )

    # -------------------------
    # 3. 构建N31真实结果索引
    # -------------------------

    result_map = {}

    for result in verify_results:
        if not isinstance(result, dict):
            continue

        task_id = clean_text(
            result.get(
                "verification_task_id"
            )
        )

        if task_id:
            result_map[task_id] = result

    # -------------------------
    # 4. 校验N32数组
    # -------------------------

    draft_sources = draft.get(
        "verified_sources",
        []
    )

    if not isinstance(
        draft_sources,
        list
    ):
        draft_sources = []
        errors.append(
            "verified_sources不是Array"
        )

    try:
        declared_count = int(
            draft.get(
                "verified_source_count",
                len(draft_sources)
            )
        )
    except Exception:
        declared_count = -1

    if declared_count != len(
        draft_sources
    ):
        errors.append(
            "verified_source_count与数组长度不一致"
        )

    clean_sources = []
    seen_candidate_ids = set()
    seen_urls = set()

    # -------------------------
    # 4.1 保留N32已经明确拒绝的Candidate
    # -------------------------

    draft_rejected = draft.get(
        "rejected_candidates",
        []
    )

    if not isinstance(
        draft_rejected,
        list
    ):
        draft_rejected = []

    if not draft_rejected:
        legacy_rejected = draft.get(
            "rejected_sources",
            []
        )
        if isinstance(
            legacy_rejected,
            list
        ):
            draft_rejected = legacy_rejected

    for item in draft_rejected:

        if not isinstance(
            item,
            dict
        ):
            errors.append(
                "rejected_candidates存在非Object项"
            )
            continue

        candidate_id = clean_text(
            item.get(
                "candidate_id"
            )
        )

        task_id = clean_text(
            item.get(
                "verification_task_id"
            )
        )

        if not candidate_id or not task_id:
            errors.append(
                "RejectedCandidate缺少candidate_id或verification_task_id"
            )
            continue

        rejected.append({
            "candidate_id": candidate_id,
            "verification_task_id": task_id,
            "reason_code": clean_text(
                item.get(
                    "reason_code"
                )
            ),
            "reason": clean_text(
                item.get(
                    "reason"
                )
            )
        })

    # -------------------------
    # 5. 对每个草稿重新核验真实Document
    # -------------------------

    for source in draft_sources:

        if not isinstance(source, dict):
            errors.append(
                "verified_sources存在非Object项"
            )
            continue

        candidate_id = clean_text(
            source.get("candidate_id")
        )

        task_id = clean_text(
            source.get(
                "verification_task_id"
            )
        )

        source_id = clean_text(
            source.get("source_id")
        )

        if not candidate_id or not task_id:
            errors.append(
                "VerifiedSource缺少candidate_id或verification_task_id"
            )
            continue

        if candidate_id in seen_candidate_ids:
            errors.append(
                "candidate_id重复: "
                + candidate_id
            )
            continue

        result = result_map.get(
            task_id
        )

        if result is None:
            errors.append(
                candidate_id
                + "引用不存在的verification_task_id"
            )
            continue

        if clean_text(
            result.get("candidate_id")
        ) != candidate_id:
            errors.append(
                candidate_id
                + "与N31 candidate_id不一致"
            )
            continue

        if not bool(
            result.get("search_success")
        ):
            rejected.append({
                "candidate_id": candidate_id,
                "verification_task_id": task_id,
                "reason_code": "search_failed",
                "reason": "候选核验搜索失败"
            })
            continue

        candidate_title = norm_title(
            result.get(
                "candidate_title"
            )
        )

        candidate_url = norm_url(
            result.get(
                "candidate_url"
            )
        )

        raw_data = result.get(
            "raw_search_data",
            {}
        )

        if not isinstance(raw_data, dict):
            raw_data = {}

        documents = raw_data.get(
            "documents",
            []
        )

        if not isinstance(documents, list):
            documents = []

        exact_doc = None

        for doc in documents:
            if not isinstance(doc, dict):
                continue

            doc_title = norm_title(
                doc.get("name")
            )

            doc_url = norm_url(
                doc.get("url")
            )

            if (
                doc_title == candidate_title
                and doc_url == candidate_url
            ):
                exact_doc = doc
                break

        if exact_doc is None:
            rejected.append({
                "candidate_id": candidate_id,
                "verification_task_id": task_id,
                "reason_code": (
                    "exact_match_not_found"
                ),
                "reason": (
                    "未在N31 documents中找到"
                    "标题和URL同时精确匹配的来源"
                )
            })
            continue

        # ---------------------
        # 6. 从真实Document重新提取
        # ---------------------

        raw_content = clean_text(
            exact_doc.get("content")
        )

        title = norm_title(
            exact_doc.get("name")
        )

        url = norm_url(
            exact_doc.get("url")
        )

        published_date = clean_text(
            exact_doc.get(
                "published_date"
            )
        )

        venue = clean_text(
            exact_doc.get("site_name")
        )

        authors = parse_authors(
            raw_content
        )

        year = parse_year(
            published_date
        )

        doi = parse_doi(
            raw_content
        )

        publication_note = (
            parse_pub_note(
                raw_content
            )
        )

        abstract_text = (
            parse_abstract(
                raw_content
            )
        )

        # ---------------------
        # 7. 检查LLM草稿是否偏离
        # ---------------------

        if norm_title(
            source.get("title")
        ) != title:
            warnings.append(
                candidate_id
                + " N32 title与真实Document不一致，"
                "已使用真实Document重建"
            )

        if norm_url(
            source.get("url")
        ) != url:
            warnings.append(
                candidate_id
                + " N32 URL与真实Document不一致，"
                "已使用真实Document重建"
            )

        draft_doi = clean_text(
            source.get("doi")
        ) or None

        if draft_doi != doi:
            warnings.append(
                candidate_id
                + " N32 DOI与真实Document提取结果不一致，"
                "已使用真实Document重建"
            )

        draft_authors = unique_list(
            source.get(
                "authors",
                []
            )
        )

        if draft_authors != authors:
            warnings.append(
                candidate_id
                + " N32 authors与真实Document提取结果不一致，"
                "已使用真实Document重建"
            )

        # ---------------------
        # 8. VerifiedSource最低门控
        # ---------------------

        metadata_page_checked = True
        title_url_match = True

        authors_checked = (
            len(authors) > 0
        )

        year_checked = (
            year is not None
        )

        venue_checked = bool(
            venue
        )

        if doi is None:
            title_doi_match = None
        else:
            title_doi_match = True

        if abstract_text:
            content_access_status = (
                "metadata_and_abstract_available"
            )
        elif raw_content:
            content_access_status = (
                "metadata_available"
            )
        else:
            content_access_status = (
                "metadata_only"
            )

        metadata_complete = (
                metadata_page_checked
                and title_url_match
                and (
                        title_doi_match is True
                        or doi is None
                )
                and year_checked
                and venue_checked
                and bool(
            content_access_status
        )
                and bool(url)
        )

        if not metadata_complete:
            missing = []

            if not year_checked:
                missing.append("year")

            if not venue_checked:
                missing.append("venue")

            rejected.append({
                "candidate_id": candidate_id,
                "verification_task_id": task_id,
                "reason_code": (
                    "metadata_incomplete"
                ),
                "reason": (
                        "VerifiedSource最低元数据不足: "
                        + ",".join(missing)
                )
            })

            continue

        if not authors_checked:
            warnings.append(
                candidate_id
                + " 作者元数据未在真实核验结果中提取到；"
                + "保留为作者未核验的VerifiedSource"
            )

        # ---------------------
        # 9. 最终确定性VerifiedSource
        # ---------------------

        clean_source = {
            "source_id": "",
            "candidate_id": candidate_id,
            "verification_task_id": task_id,

            "title": title,
            "authors": authors,
            "year": year,
            "published_date": (
                published_date
            ),
            "venue_or_publisher": venue,
            "publication_note": (
                publication_note
            ),
            "doi": doi,
            "url": url,

            "source_category": clean_text(
                result.get(
                    "source_category"
                )
            ),

            "matched_query_ids": (
                unique_list(
                    result.get(
                        "matched_query_ids",
                        []
                    )
                )
            ),

            "matched_search_task_ids": (
                unique_list(
                    result.get(
                        "matched_search_task_ids",
                        []
                    )
                )
            ),

            "target_question_ids": (
                unique_list(
                    result.get(
                        "target_question_ids",
                        []
                    )
                )
            ),

            "abstract_text": (
                abstract_text
            ),

            "metadata_page_checked": True,
            "title_url_match": True,
            "title_doi_match": (
                title_doi_match
            ),
            "authors_checked": (
                authors_checked
            ),
            "year_checked": (
                year_checked
            ),
            "venue_checked": (
                venue_checked
            ),

            "content_access_status": (
                content_access_status
            ),
            "verification_source_url": url,

            # 只有N33可写最终核验时间
            "verified_at": now_iso(),

            # 与公共EvidenceItem语义保持一致
            "verification_status": (
                "verified_metadata"
            ),

            "verification_basis": (
                "exact_title_url_and_metadata_check"
            )
        }

        if url in seen_urls:
            warnings.append(
                candidate_id
                + "重复VerifiedSource URL，已删除"
            )
            continue

        seen_candidate_ids.add(
            candidate_id
        )

        seen_urls.add(url)

        clean_sources.append(
            clean_source
        )

    # -------------------------
    # 10. 连续重编号
    # -------------------------

    for idx, source in enumerate(
        clean_sources,
        start=1
    ):
        source[
            "source_id"
        ] = "SRC-VER-%02d" % idx

    # -------------------------
    # 11. 确保每个N31任务都有结论
    # -------------------------

    handled_task_ids = set()

    for source in clean_sources:
        handled_task_ids.add(
            source[
                "verification_task_id"
            ]
        )

    for item in rejected:
        handled_task_ids.add(
            clean_text(
                item.get(
                    "verification_task_id"
                )
            )
        )

    for task_id, result in (
        result_map.items()
    ):
        if task_id in handled_task_ids:
            continue

        rejected.append({
            "candidate_id": clean_text(
                result.get(
                    "candidate_id"
                )
            ),
            "verification_task_id": (
                task_id
            ),
            "reason_code": (
                "draft_missing_candidate"
            ),
            "reason": (
                "N32未对该核验任务生成"
                "VerifiedSource或RejectedCandidate"
            )
        })

    # -------------------------
    # 12. 最终质量状态
    # -------------------------

    if errors:
        source_plan_ok = False
        source_quality = "invalid"
        needs_repair = True
        error_code = (
            "N33_SOURCE_PLAN_INVALID"
        )
        error_message = errors[0]

    elif len(clean_sources) == 0:
        source_plan_ok = True
        source_quality = (
            "no_verified_source"
        )
        needs_repair = False
        error_code = ""
        error_message = ""

    else:
        source_plan_ok = True
        source_quality = "usable"
        needs_repair = False
        error_code = ""
        error_message = ""

    clean_plan = {
        "stage": (
            "verified_source_validation"
        ),
        "acquisition_request_id": (
            expected_acq_id
        ),
        "verification_task_count": len(
            verify_results
        ),
        "verified_source_count": len(
            clean_sources
        ),
        "rejected_source_count": len(
            rejected
        ),
        "verified_sources": (
            clean_sources
        ),
        "rejected_sources": (
            rejected
        ),
        "evidence_boundary": {
            "verified_sources_only": True,
            "evidence_items_created": False,
            "claims_created": False,
            "research_gap_confirmed": False,
            "novelty_confirmed": False
        },
        "next_stage": (
            "verified_source_quality_routing"
        )
    }

    return {
        "source_plan_ok": (
            source_plan_ok
        ),
        "source_quality": (
            source_quality
        ),
        "needs_repair": (
            needs_repair
        ),
        "error_code": (
            error_code
        ),
        "error_message": (
            error_message
        ),
        "verified_count": len(
            clean_sources
        ),
        "rejected_count": len(
            rejected
        ),
        "verified_sources": (
            clean_sources
        ),
        "verified_sources_json": json.dumps(
            clean_sources,
            ensure_ascii=False
        ),
        "rejected_sources_json": json.dumps(
            rejected,
            ensure_ascii=False
        ),
        "clean_verified_json": json.dumps(
            clean_plan,
            ensure_ascii=False
        ),
        "errors_json": json.dumps(
            errors,
            ensure_ascii=False
        ),
        "warnings_json": json.dumps(
            warnings,
            ensure_ascii=False
        )
    }
