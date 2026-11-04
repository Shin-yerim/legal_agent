"""Local article retrieval. No model/API calls during ranking."""
import json
import math
import re


def _text(value):
    if isinstance(value, dict):
        return "\n".join(_text(v) for k, v in value.items()
                         if k in {"조문내용", "항", "항내용", "호", "호내용", "목", "목내용"})
    if isinstance(value, list):
        return "\n".join(_text(v) for v in value)
    return str(value or "")


def article_key(value):
    match = re.search(r"(?:제\s*)?(\d+)\s*조(?:\s*의\s*(\d+))?", str(value))
    return (int(match[1]), int(match[2] or 0)) if match else None


def extract_articles(data):
    records = {}
    def walk(node):
        if isinstance(node, dict):
            if "조문번호" in node and "조문내용" in node:
                # Chapter headings can also be returned as article units.
                if str(node.get("조문여부", "조문")) == "전문":
                    return
                body = _text(node).strip()
                number = str(node["조문번호"])
                branch = str(node.get("조문가지번호", "")).strip()
                if number.isdigit():
                    number = f"제{int(number)}조"
                    if branch.isdigit() and int(branch):
                        number += f"의{int(branch)}"
                key = article_key(number)
                if key and body:
                    records[key] = {"조문번호": number,
                                    "조문제목": str(node.get("조문제목", "")),
                                    "원문": body}
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(data)
    return records


def rank_articles(records, terms):
    stop = {"사용자", "질문", "관련", "법률", "여부", "대한", "있는", "어떤", "확인"}
    tokens = set()
    for term in terms:
        tokens.update(t for t in re.findall(r"[가-힣A-Za-z0-9]{2,}", term) if t not in stop)
    docs = list(records.values())
    bodies = [r["조문제목"] + "\n" + r["원문"] for r in docs]
    weights = {t: math.log(1 + len(docs) / (1 + sum(t in b for b in bodies))) for t in tokens}
    scored = []
    for rec, body in zip(docs, bodies):
        score = sum(weight * (3 * (t in rec["조문제목"]) + (t in body))
                    for t, weight in weights.items())
        if score:
            scored.append((score, rec))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [r for _, r in scored]


def candidate_pack(records, ranked, limit=16, budget=30000):
    # Keep complete articles, including items/subitems; never slice a JSON string.
    chosen, seen, size = [], set(), 2
    def add(rec):
        nonlocal size
        key = article_key(rec["조문번호"])
        cost = len(json.dumps(rec, ensure_ascii=False)) + 2
        if key not in seen and size + cost <= budget:
            chosen.append(rec)
            seen.add(key)
            size += cost
    for rec in ranked[:limit]:
        add(rec)
    # One-hop references within this law only. External references require
    # the existing cross-law stage and must not be resolved against this law.
    for rec in list(chosen):
        for sentence in re.split(r"[\n。]", rec["원문"]):
            if "「" in sentence or "법률" in sentence or "시행령" in sentence:
                continue
            for match in re.finditer(r"제\s*\d+\s*조(?:\s*의\s*\d+)?", sentence):
                linked = records.get(article_key(match[0]))
                if linked:
                    add(linked)
    for rec in records.values():
        if any(t in rec["조문제목"] for t in ("정의", "적용 범위", "적용범위", "적용 제외", "적용제외")):
            add(rec)
    return chosen


def select_evidence(chain, selection_type, detail, question, issues, search_terms,
                    law_name, retry_state):
    records = extract_articles(detail)
    ranked = rank_articles(records, list(search_terms) + list(issues))
    empty = lambda: selection_type(articles=[], sufficient_without_precedent=False,
                                  reason_for_precedent="직접 근거 조문을 확보하지 못함")
    if not records or not ranked:
        print("[조문 검색] 구조화된 원문 또는 검색어 일치 후보 없음:", law_name)
        return empty(), {}
    attempts = 2 if retry_state["remaining"] else 1
    for attempt in range(attempts):
        if attempt:
            retry_state["remaining"] -= 1
        pool = candidate_pack(records, ranked, limit=16 if not attempt else 32,
                              budget=30000 if not attempt else 40000)
        if attempt and pool == previous_pool:
            break
        previous_pool = pool
        by_key = {article_key(r["조문번호"]): r for r in pool}
        print("[조문 검색]", law_name, "전체", len(records), "후보", len(pool),
              "확대" if attempt else "최초")
        result = chain.invoke({"question": question,
                               "issues": json.dumps(issues, ensure_ascii=False),
                               "law_name": law_name,
                               "law_detail": json.dumps(pool, ensure_ascii=False)})
        # IDs and titles come from the API; model summaries are not verification.
        valid = []
        for article in result.articles[:5]:
            rec = by_key.get(article_key(article.article_number))
            if rec and article.evidence_role in {"direct", "condition", "exception"}:
                article.article_number = rec["조문번호"]
                article.article_title = rec["조문제목"]
                if not any(a.article_number == article.article_number for a in valid):
                    valid.append(article)
        if any(a.evidence_role == "direct" for a in valid):
            result.articles = valid
            return result, by_key
        print("[조문 검색] 일반 원칙/보조 규정만으로 근거 확보 완료 처리하지 않음")
    return empty(), {}


def selected_source(by_key, number):
    rec = by_key.get(article_key(number))
    return rec["원문"] if rec else ""
