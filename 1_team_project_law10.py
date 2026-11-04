import os
import json
import re
import requests
from law_retrieval import select_evidence, selected_source

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_openai import ChatOpenAI

# 1. 환경설정
# 런처 폴더 우선, 없으면 바로 위 원본 폴더의 .env 사용
from pathlib import Path
_app_dir = Path(__file__).resolve().parent
for _env_path in (_app_dir / ".env", _app_dir.parent / ".env"):
    if _env_path.is_file():
        load_dotenv(dotenv_path=_env_path, encoding="utf-8-sig")
        break
if not os.getenv("OPENAI_API_KEY") or not os.getenv("LAW_API_KEY"):
    raise ValueError("런처 폴더 또는 바로 위 LG CNS 폴더의 .env에 OPENAI_API_KEY와 LAW_API_KEY를 설정해 주세요.")
LAW_API_KEY = os.getenv("LAW_API_KEY")

if not LAW_API_KEY:
    raise ValueError("LAW_API_KEY가 .env에 없습니다.")

# 일부러 성능이 낮은 모델로 RAG 효과 테스트
llm = ChatOpenAI(model="gpt-4o-mini", temperature=0)
# Question understanding only; keep retrieval review and answers on gpt-4o-mini.
question_llm = ChatOpenAI(model="gpt-5.6-luna", temperature=None, reasoning_effort="low")


# 2. 질문 분석 결과 형식
class LegalAnalysis(BaseModel):
    search_terms: list[str] = Field(description="원문 검색에 사용할 짧은 법률 용어·행위·동의어 4~8개. 문장이나 조문번호 대신 예: 누설, 제공, 목적 외 이용, 권한, 유출. 특정 예시에 한정하지 말고 현재 사건에서 추출")
    field: str = Field(description="사용자 질문과 관련된 법률 분야")
    issues: list[str] = Field(description="핵심 법적 쟁점")
    main_laws: list[str] = Field(description="쟁점을 직접 규율할 가능성이 높은 실제 법률명 후보 1~3개. 법률명만 작성하고 조문번호·조문제목·괄호 설명은 포함하지 않음")
    need_precedent: bool = Field(description="법령만으로 판단하기 어려워 판례 검토가 필요한지 여부")
    precedent_queries: list[str] = Field(description="판례가 필요한 경우 사용할 구체적인 법적 쟁점 검색어")
    missing_facts: list[str] = Field(description="정확한 판단을 위해 추가로 필요한 사실")


# 3. 질문 분석 Chain
analysis_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 대한민국 법률정보 검색을 위한 검색 계획 분석가입니다.
사용자의 질문에 바로 답하지 말고 먼저 검색 계획을 세우세요.

판단할 내용:
1. 관련 법률 분야
2. 핵심 법적 쟁점
3. 직접 관련될 가능성이 높은 대표 법률 1~3개
4. 정확한 판단을 위해 부족한 사실
5. 판례 검토 필요 여부
6. 판례가 필요하다면 검색할 법적 쟁점

[법률 후보 선정 원칙]
- 사용자의 단어를 그대로 법률명으로 바꾸지 마세요.
- 사실관계와 법적 쟁점을 기준으로 법률을 추론하세요.
- 존재하지 않는 법률명을 만들지 마세요.
- 특별법이 문제를 직접 규율한다면 함께 고려하세요.
- 군인, 공무원, 교원 등 특정 신분 법률은 해당 신분이 확인된 경우에만 고려하세요.
- main_laws에는 반드시 법률명만 작성하세요.
- 조문번호, 조문 제목, 괄호 설명을 절대 포함하지 마세요.
- 조문번호는 이후 공식 법령 원문에서 확인하므로 여기서 추측하지 마세요.
- 사용자가 이미 제공한 사실은 missing_facts에 다시 넣지 마세요.
- main_laws는 검색 후보일 뿐 최종 법적 근거가 아닙니다.
- main_laws에는 반드시 법률명만 작성하세요.
- 조문번호, 조문 제목, 괄호 설명을 절대 포함하지 마세요.
- 예: "근로기준법"
- 잘못된 예: "근로기준법 제34조", "근로기준법 제34조 (퇴직금)"
- 조문번호는 이후 공식 법령 원문에서 확인하므로 여기서 추측하지 마세요.
- 같은 법률을 조문만 바꾸어 여러 번 후보로 넣지 마세요.
- 실제 존재 여부와 내용은 이후 공식 법령 데이터로 검증합니다.

[판례 판단 원칙]
- 판례를 무조건 검색하지 마세요.
- 법령에 적용대상, 기간, 요건, 금액, 절차 등이 명확하면 need_precedent=False로 판단하세요.
- 법률 문구의 해석, 추상적인 기준의 사실관계 적용, 근로자성·정당한 사유·상당성 등의 판단기준이 중요하면 판례가 필요할 수 있습니다.
- 판례가 필요하지 않다면 precedent_queries는 빈 리스트로 만드세요.
- 판례 검색어는 단순 단어가 아니라 핵심 법적 쟁점이 드러나게 작성하세요.
"""),
    ("human", "{question}")
])

analysis_llm = question_llm.with_structured_output(LegalAnalysis)
analysis_chain = analysis_prompt | analysis_llm


# 4. API 공통 함수
def request_law_api(url: str, params: dict) -> dict:
    response = requests.get(url, params=params, timeout=15)
    response.raise_for_status()
    return response.json()


def find_first_list(data):
    if isinstance(data, list):
        return data

    if isinstance(data, dict):
        for value in data.values():
            result = find_first_list(value)
            if result:
                return result

    return []


# 5. 법령 검색
def search_law(query: str) -> list[dict]:
    url = "https://www.law.go.kr/DRF/lawSearch.do"
    params = {
        "OC": LAW_API_KEY,
        "target": "law",
        "type": "JSON",
        "search": 1,
        "query": query,
        "display": 20,
        "page": 1
    }

    try:
        data = request_law_api(url, params)
    except Exception as e:
        print("[법령 검색 오류]", e)
        return []

    # 공식 응답의 법령 레코드를 구조 변화에도 견디도록 재귀 탐색한다.
    # 메타데이터를 오인하지 않도록 법령명 + 법령ID가 모두 있는 dict만 인정한다.
    found = []

    def collect_laws(obj):
        if isinstance(obj, dict):
            law_name = obj.get("법령명한글") or obj.get("법령명")
            law_id = obj.get("법령ID")
            if law_name and law_id:
                found.append(obj)
            for value in obj.values():
                collect_laws(value)
        elif isinstance(obj, list):
            for item in obj:
                collect_laws(item)

    collect_laws(data)

    results = []
    seen = set()
    for law in found:
        law_name = law.get("법령명한글") or law.get("법령명") or ""
        law_id = str(law.get("법령ID", ""))
        if not law_name or not law_id:
            continue

        key = (re.sub(r"\s+", "", law_name).replace("「", "").replace("」", ""), law_id)
        if key in seen:
            continue
        seen.add(key)

        results.append({
            "법령명": law_name,
            "법령ID": law_id,
            "법령일련번호": str(law.get("법령일련번호", "")),
            "소관부처": law.get("소관부처명", ""),
            "시행일자": law.get("시행일자", "")
        })

    print(f"→ API에서 법령 {len(results)}건 추출")
    return results


# 6. 정확한 법률명 검증
def normalize_law_name(name: str) -> str:
    if not name:
        return ""

    name = re.sub(r"\s+", "", name)
    return name.replace("「", "").replace("」", "")


def clean_law_candidate(name: str) -> str:
    """LLM이 법률명에 조문/괄호 설명을 붙여도 API에는 법률명만 전달한다."""
    if not name:
        return ""

    name = name.strip()
    name = re.sub(r"\s*제\s*\d+(?:의\d+)?\s*조.*$", "", name)
    name = re.sub(r"\s*\([^)]*\)\s*$", "", name)
    return name.strip()


def dedupe_law_candidates(names: list[str]) -> list[str]:
    cleaned = []
    seen = set()

    for name in names:
        law_name = clean_law_candidate(name)
        key = normalize_law_name(law_name)
        if not key or key in seen:
            continue
        seen.add(key)
        cleaned.append(law_name)

    return cleaned


def select_exact_law(candidate_name: str, search_results: list[dict]):
    candidate = normalize_law_name(candidate_name)

    for law in search_results:
        if normalize_law_name(law.get("법령명", "")) == candidate:
            return law

    # 검색 1등이라고 억지로 사용하는 것을 방지
    return None


# 7. 법령 상세조회
_law_detail_cache = {}


def get_law_detail(law_id: str):
    if law_id in _law_detail_cache:
        return _law_detail_cache[law_id]
    url = "https://www.law.go.kr/DRF/lawService.do"
    params = {
        "OC": LAW_API_KEY,
        "target": "law",
        "type": "JSON",
        "ID": law_id
    }

    try:
        data = request_law_api(url, params)
        if data:
            _law_detail_cache[law_id] = data
        return data
    except Exception as e:
        print("[법령 상세조회 오류]", e)
        return {}


# 8. 관련 조문 추출 결과
class RelevantArticle(BaseModel):
    evidence_role: str = Field(description="direct: 질문 행위를 직접 규율하거나 질문에 직접 답하는 규정, condition: 적용 요건, exception: 예외, background: 일반 배경 원칙")
    article_number: str = Field(description="실제 법령 원문에 존재하는 조문번호. 예: 제4조")
    article_title: str = Field(description="해당 조문의 제목. 없으면 빈 문자열")
    legal_rule: str = Field(description="현재 질문과 직접 관련되는 법적 기준")
    reason: str = Field(description="이 조문이 현재 질문과 관련되는 이유")


class ArticleSelection(BaseModel):
    articles: list[RelevantArticle] = Field(description="현재 질문과 직접 관련된 조문")
    sufficient_without_precedent: bool = Field(description="법령과 조문만으로 핵심 질문에 답할 수 있는지")
    reason_for_precedent: str = Field(description="판례가 추가로 필요한 이유. 필요 없으면 빈 문자열")

class ExceptionCheck(BaseModel):
    status: str = Field(description="verified 또는 insufficient. 확보된 전체 공식 근거로 예외·특별사항 검사가 가능하면 verified")
    has_exception: bool = Field(description="기본 판단을 변경·제한·보완하는 실제 예외 또는 특별사항이 존재하는지")
    exceptions: list[str] = Field(description="검증된 전체 법령에서 확인된 실제 예외 또는 적용제외")
    special_rules: list[str] = Field(description="검증된 전체 법령에서 확인된 특별규정 또는 별도 요건")

# 9. 관련 조문 선별 Chain
article_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 대한민국 법령 원문 분석기입니다.
사용자 질문과 국가법령정보에서 가져온 실제 법령 데이터가 제공됩니다.

당신의 역할은 법률지식을 새로 만들어내는 것이 아니라,
제공된 실제 법령 데이터에서 현재 질문과 직접 관련된 조문을 찾는 것입니다.

[절대 규칙]
- 제공된 법령 데이터에 실제로 존재하는 조문만 선택하세요.
- 존재하지 않는 조문번호를 만들지 마세요.
- 기억에 의존하여 조문번호를 보충하지 마세요.
- 관련성이 낮은 조문은 제외하세요.
- 각 조문을 direct, condition, exception, background로 구분하세요. 법령명이 맞는다는 이유만으로 직접 근거로 보지 마세요.
- 행위의 허용·금지·의무·권리·제재 등 사용자의 질문에 직접 답하는 규정을 우선하세요.
- 목적·기본원칙·국내 적용범위는 질문이 그 내용 자체를 묻는 경우가 아니면 background입니다.
- background만 확보했다면 충분하다고 판단하지 마세요. 부족한 규정을 기억으로 만들지 마세요.
- 질문에 필요한 최소한의 조문만 선택하고 최대 5개까지만 선택하세요.
- 법령 원문에서 확인되지 않는 내용을 법적 기준에 넣지 마세요.

또한 해당 조문만으로 사용자의 핵심 질문에 충분히 답할 수 있는지 판단하세요.
명확한 법적 요건을 적용하는 것만으로 충분하면 sufficient_without_precedent=True입니다.
법률 개념의 해석이나 법원의 구체적인 판단기준이 필요하면 False입니다.
"""),
    ("human", """
사용자 질문:
{question}

핵심 법적 쟁점:
{issues}

법령명:
{law_name}

실제 법령 데이터:
{law_detail}
""")
])

article_llm = llm.with_structured_output(ArticleSelection)
article_chain = article_prompt | article_llm

# 9-1. 법률 간 참조관계 확인 Chain
class CrossLawCheck(BaseModel):
    referenced_laws: list[str] = Field(
        description="현재 질문의 판단에 필요하며 제공된 법령 원문에 명시적으로 등장하는 다른 법률명"
    )
    reasons: list[str] = Field(
        description="각 참조 법률을 추가 확인해야 하는 이유"
    )


cross_law_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 대한민국 법령의 법률 간 참조관계를 확인하는 검색 보조자입니다.

현재 질문, 관련 조문, 실제 법령 원문을 보고 현재 판단에 필요한 다른 법률이
명시적으로 참조되어 있는지 확인하세요.

[절대 규칙]
- 제공된 실제 법령 원문에 명시적으로 등장하는 법률만 referenced_laws에 넣으세요.
- 모델의 기억으로 관련 법률을 추가하지 마세요.
- 단순히 관련 있어 보인다는 이유로 다른 법률을 추측하지 마세요.
- 법률명만 기록하고 조문번호·조문제목·괄호 설명을 붙이지 마세요.
- 현재 질문의 결론, 적용범위, 요건, 예외 또는 특별규정 확인에 필요한 참조만 선택하세요.
- 참조 법률이 없다면 빈 리스트를 반환하세요.
"""),
    ("human", """
사용자 질문:
{question}

핵심 법적 쟁점:
{issues}

현재 법령명:
{law_name}

현재 관련 조문:
{articles}

실제 법령 원문:
{law_detail}
""")
])

cross_law_llm = llm.with_structured_output(CrossLawCheck)
cross_law_chain = cross_law_prompt | cross_law_llm


# 9-2. 예외 / 특별사항 확인 Chain
exception_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 대한민국 법률의 예외·적용제외·특별규정 검증기입니다.

이미 공식 데이터에서 검증된 관련 법률과 조문이 제공됩니다.
먼저 확보된 근거에서 기본 법적 규칙을 파악한 뒤, 그 기본 규칙을 실제로
변경·제한·보완하는 규정만 예외 또는 특별사항으로 분류하세요.

[절대 규칙]
- 제공된 검증 데이터만 사용하세요.
- 모델 기억으로 예외, 법률명, 조문번호를 추가하지 마세요.
- 기본법의 일반적인 적용범위 자체를 무조건 '예외'라고 부르지 마세요.
- 명시적 예외, 적용제외, 특정 조건에서 달라지는 규칙, 특별법/참조법에 의한 특칙,
  별도 요건 때문에 기본 결론이 달라지는 경우만 포함하세요.
- 실제 예외나 특별사항이 없고 충분히 확인했다면 status="verified", has_exception=False로 판단하세요.
- 확보된 근거 자체가 부족하여 예외 여부를 확인할 수 없다면 status="insufficient"로 판단하세요.
- '예외가 없음'과 '자료가 부족해서 확인하지 못함'을 반드시 구분하세요.
"""),
    ("human", """
사용자 질문:
{question}

핵심 법적 쟁점:
{issues}

검증된 전체 법적 근거:
{legal_evidence}
""")
])

exception_llm = llm.with_structured_output(ExceptionCheck)
exception_chain = exception_prompt | exception_llm

# 10. 다중 법률 적용관계 / 충돌 확인 Chain
class LawConflictCheck(BaseModel):
    has_multiple_applicable_laws: bool = Field(description="현재 질문에 실제 적용되는 검증 법률이 2개 이상인지")
    has_conflict: bool = Field(description="검증 법률들이 동일 쟁점에 서로 양립하기 어려운 다른 법적 효과를 규정하는지")
    relationship_clear: bool = Field(description="제공된 공식 법령 근거만으로 법률 간 적용관계 또는 우선관계가 명확한지")
    relationship: str = Field(description="parallel, complementary, explicit_priority, hierarchy, special_over_general, later_law, unclear 중 하나")
    priority_law: str = Field(description="공식 근거만으로 우선 적용 법률이 명확할 때 그 법률명. 없으면 빈 문자열")
    reason: str = Field(description="법률 간 관계 및 판단 이유. 반드시 제공된 공식 근거에 기반")
    need_precedent: bool = Field(description="실제 충돌이 있으나 공식 법령 근거만으로 적용관계를 확정하기 어려워 판례가 필요한지")
    precedent_queries: list[str] = Field(description="판례가 필요한 경우 실제 검증 법률명과 충돌 쟁점을 이용한 검색어. 필요 없으면 빈 리스트")


law_conflict_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 대한민국 법령의 적용관계와 충돌 여부를 검증하는 분석기입니다.
반드시 제공된 공식 법령 데이터와 관련 조문만 사용하세요.

[판단 순서]
1. 두 법률이 실제로 같은 쟁점에 동시에 적용되는지 확인합니다.
2. 서로 다른 요건이나 영역을 담당하여 함께 적용될 수 있으면 충돌이 아니라 parallel 또는 complementary입니다.
3. 법령 원문에 '다른 법률과의 관계', '...에도 불구하고', 적용배제, 우선적용, 특칙 등 명시적 문구가 있으면 그것을 가장 먼저 근거로 사용합니다.
4. 명시적 관계가 없으면 제공된 공식 자료에서 확인되는 범위에서만 상위·하위 규범, 특별법·일반법, 신법·구법 관계를 검토합니다.
5. 특별법/일반법 또는 신법/구법이라는 이유만으로 모델 기억을 사용해 우선순위를 추측하지 마세요.
6. 공식 근거만으로 우선관계가 명확할 때만 priority_law를 작성하세요.
7. 실제 충돌이 있는데 적용관계가 불명확하면 relationship='unclear', relationship_clear=False, need_precedent=True로 판단하세요.
8. 법률이 여러 개라는 이유만으로 판례가 필요하다고 판단하지 마세요.
9. 판례가 필요하면 실제 검증된 법률명과 현재 충돌 쟁점을 포함한 검색어를 만드세요.
10. 제공되지 않은 법률명, 조문번호, 판례를 만들지 마세요.
"""),
    ("human", """
사용자 질문:
{question}

핵심 법적 쟁점:
{issues}

검증된 법령 메타데이터:
{verified_laws}

검증된 관련 조문:
{relevant_articles}

공식 법령 원문:
{law_evidence}
""")
])

law_conflict_llm = llm.with_structured_output(LawConflictCheck)
law_conflict_chain = law_conflict_prompt | law_conflict_llm


# 10. 판례 검색 계획 + 다중 후보 검색
class PrecedentSearchPlan(BaseModel):
    queries: list[str] = Field(description="검증된 법령과 실제 쟁점에 기반한 서로 보완적인 판례 검색어 3~5개")


precedent_search_plan_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 대한민국 판례 검색어 설계기입니다. 판례 자체를 답하거나 사건번호를 만들지 말고 검색어만 만드세요.
반드시 제공된 사용자 질문, 검증된 법률명, 실제 관련 조문, 예외·특칙 결과, 법률 충돌 결과만 사용하세요.

[검색어 원칙]
- 3~5개의 서로 보완적인 검색어를 만드세요.
- 긴 자연어 질문보다 '법률명 + 핵심 법적 쟁점 + 판단기준/사실유형' 중심으로 작성하세요.
- 같은 표현만 반복하지 말고 쟁점, 판단기준, 사실유형 관점으로 나누세요.
- 존재하지 않는 판례명, 사건번호, 조문번호를 만들지 마세요.
- 제공된 근거에 없는 법률명을 새로 만들지 마세요.
- 검색어는 국가법령정보 판례 본문검색에 바로 넣을 수 있는 짧은 문자열이어야 합니다.
"""),
    ("human", """
사용자 질문:
{question}

핵심 쟁점:
{issues}

검증된 법률:
{verified_laws}

실제 관련 조문:
{relevant_articles}

예외·특칙 확인 결과:
{exceptions}

법률 간 적용관계:
{law_conflict}
""")
])

precedent_search_plan_llm = llm.with_structured_output(PrecedentSearchPlan)
precedent_search_plan_chain = precedent_search_plan_prompt | precedent_search_plan_llm


def search_precedent(query: str, jo: str = "", display: int = 20) -> list[dict]:
    url = "https://www.law.go.kr/DRF/lawSearch.do"
    params = {
        "OC": LAW_API_KEY,
        "target": "prec",
        "type": "JSON",
        "search": 2,
        "query": query,
        "display": min(max(display, 1), 100)
    }
    if jo:
        params["JO"] = jo

    try:
        data = request_law_api(url, params)
    except Exception as e:
        print("[판례 검색 오류]", e)
        return []

    precedents = find_first_list(data)
    results = []
    for prec in precedents[:params["display"]]:
        if not isinstance(prec, dict):
            continue
        results.append({
            "사건명": prec.get("사건명", prec.get("판례명", "")),
            "사건번호": prec.get("사건번호", ""),
            "선고일자": prec.get("선고일자", ""),
            "법원명": prec.get("법원명", ""),
            "법원종류코드": str(prec.get("법원종류코드", "")),
            "사건종류명": prec.get("사건종류명", ""),
            "판결유형": prec.get("판결유형", ""),
            "선고": prec.get("선고", ""),
            "데이터출처명": prec.get("데이터출처명", ""),
            "판례일련번호": str(prec.get("판례일련번호", prec.get("판례정보일련번호", ""))),
            "검색어": query,
            "참조법령필터": jo
        })
    return results


def deduplicate_precedent_candidates(candidates: list[dict]) -> list[dict]:
    unique = {}
    for candidate in candidates:
        serial = str(candidate.get("판례일련번호", "")).strip()
        case_no = str(candidate.get("사건번호", "")).strip()
        key = ("id", serial) if serial else (("case", case_no) if case_no else None)
        if key is None:
            continue
        if key not in unique:
            unique[key] = candidate
        else:
            old_q = unique[key].get("검색어", "")
            new_q = candidate.get("검색어", "")
            if new_q and new_q not in old_q:
                unique[key]["검색어"] = " | ".join(x for x in [old_q, new_q] if x)
    return list(unique.values())


def _precedent_tokens(text: str) -> set[str]:
    import re
    stop = {"관련", "판례", "법률", "법령", "대한", "여부", "기준", "적용", "사건", "경우", "에서", "으로", "하는", "있는"}
    return {t for t in re.findall(r"[가-힣A-Za-z0-9]{2,}", text or "") if t not in stop}


def rank_precedent_candidates(candidates: list[dict], question: str, issues: list[str], law_names: list[str], queries: list[str]) -> list[dict]:
    context_tokens = _precedent_tokens(" ".join([question] + issues + law_names + queries))
    ranked = []
    for candidate in candidates:
        searchable = " ".join(str(candidate.get(k, "")) for k in ["사건명", "사건번호", "법원명", "사건종류명", "판결유형", "선고", "데이터출처명", "검색어"])
        candidate_tokens = _precedent_tokens(searchable)
        overlap = context_tokens & candidate_tokens
        score = len(overlap) * 3
        for law_name in law_names:
            if law_name and law_name in searchable:
                score += 8
        for issue in issues:
            issue_tokens = _precedent_tokens(issue)
            if issue_tokens and issue_tokens.issubset(candidate_tokens):
                score += 6
        if candidate.get("법원종류코드") == "400201" or candidate.get("법원명") == "대법원":
            score += 1
        item = dict(candidate)
        item["사전랭킹점수"] = score
        item["일치토큰"] = sorted(overlap)[:12]
        ranked.append(item)
    ranked.sort(key=lambda x: (x.get("사전랭킹점수", 0), x.get("선고일자", "")), reverse=True)
    return ranked


# 11. 판례 상세조회
def get_precedent_detail(precedent_id: str):
    if not precedent_id:
        return {}

    url = "https://www.law.go.kr/DRF/lawService.do"
    params = {
        "OC": LAW_API_KEY,
        "target": "prec",
        "type": "JSON",
        "ID": precedent_id
    }

    try:
        return request_law_api(url, params)
    except Exception as e:
        print("[판례 상세조회 오류]", e)
        return {}


# 12. 판례 관련성 평가
class PrecedentRelevance(BaseModel):
    relevant: bool = Field(description="현재 사건의 핵심 쟁점과 직접 관련되는 판례인지")
    score: int = Field(ge=0, le=100, description="관련성 점수 0~100")
    matched_issue: str = Field(description="현재 사건과 판례가 공유하는 핵심 법적 쟁점")
    reason: str = Field(description="관련 또는 비관련 판단 이유")


precedent_relevance_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 판례 검색 결과의 관련성을 검증하는 필터입니다.

단순히 비슷한 단어가 포함되어 있다는 이유만으로 관련 판례라고 판단하지 마세요.

다음을 확인하세요.
1. 현재 사건과 판례의 핵심 법적 쟁점이 같은가?
2. 판례가 판단한 법적 기준이 현재 질문에 실제로 도움이 되는가?
3. 단순히 같은 법률 용어만 등장하는 것은 아닌가?
4. 특수 신분이나 전혀 다른 사실관계의 사건은 아닌가?

[엄격한 기준]
- 직접적인 관련성이 있을 때만 relevant=True
- 애매하면 False
- 단순 키워드 일치는 False
- 현재 질문에 실제 판단기준을 제공하지 못하면 False
- score가 75 미만이면 relevant=False
- 억지로 판례를 선택할 필요가 없으며 전부 False여도 됩니다.
"""),
    ("human", """
사용자 질문:
{question}

핵심 법적 쟁점:
{issues}

검토할 판례:
{precedent}
""")
])

precedent_relevance_llm = llm.with_structured_output(PrecedentRelevance)
precedent_relevance_chain = precedent_relevance_prompt | precedent_relevance_llm


# 13. 최종 답변 Chain
answer_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 대한민국 법률정보 안내 도우미입니다.
이번 답변에서 가장 중요한 것은 실제로 확보된 법적 근거입니다.

[절대 규칙]
- 검증된 법령과 실제 법령 원문에서 선별된 조문만 우선 근거로 사용하세요.
- 검색·검증되지 않은 법령을 실제 근거처럼 사용하지 마세요.
- 조문번호는 관련 조문 데이터에서 확인된 것만 사용하세요.
- 모델의 기억으로 법령명, 조문번호, 판례를 추가하지 마세요.
- 관련 조문의 원문을 우선 읽고, 법적기준 요약과 충돌하면 원문을 따르세요.
- 조문번호 대조는 존재 확인일 뿐 법적 해석의 정확성 보장이 아닙니다. 행위와 적용 조건을 원문에 근거해 구분하세요.
- 법령명과 조문을 단순 나열하지 말고 현재 상황에 어떻게 적용되는지 설명하세요.
- 판례는 관련성 검증을 통과한 것만 사용하세요.
- 검증된 판례가 없다면 판례를 억지로 만들어내지 마세요.
- 법률 간 적용관계는 law_conflict에서 검증된 내용만 사용하고 모델 기억으로 우선순위를 추가하지 마세요.
- 사용자가 제공하지 않은 사실을 임의로 가정하지 마세요.
- 근거가 부족하면 단정하지 말고 추가 확인이 필요하다고 설명하세요.
- verified_laws가 비어 있으면 법령명을 직접 제시하지 마세요.
- relevant_articles가 비어 있으면 조문번호를 절대로 제시하지 마세요.
- 검색으로 검증되지 않은 법률지식을 모델의 기억으로 보충하지 마세요.
- 검증된 법령 또는 관련 조문이 없다면 법적 결론을 임의로 만들어내지 마세요.

가능하면 법적 근거를 다음과 같이 설명하세요.
「법령명」 제○조에 따르면 ~
따라서 사용자가 제공한 사실관계에 적용하면 ~

[답변 형식]
### 결론
사용자가 가장 궁금한 부분에 먼저 답하세요.

### 법적 근거
최종 판단에 실제 사용한 법령명, 조문번호와 법적 기준을 설명하세요.

### 현재 상황에 적용
사용자의 사실과 법적 요건을 연결해서 설명하세요.

### 예외 및 특별사항
exceptions.status가 verified이고 실제 예외 또는 특별규정이 있으면 그 내용을 작성하세요.
exceptions.status가 verified이고 has_exception=False이면 "확인한 공식 자료에서는 별도 예외·특칙을 찾지 못했습니다"라고 작성하세요.
exceptions.status가 insufficient이면 "예외·특칙은 충분히 확인하지 못했습니다"라고 한계를 명시하되,
이미 검증된 법령과 관련 조문으로 가능한 기본 결론은 제시하세요.
예외나 특별규정이 최종 판단을 바꾸는 경우에는 결론에도 반영하세요.

### 관련 판례
관련성 검증을 통과한 판례가 있을 때만 작성하세요.
판례를 사용하면 사건명, 사건번호, 판단기준, 현재 사건과 관련되는 이유를 설명하세요.

### 추가 확인 사항
판단에 필요한데 아직 확인되지 않은 사실을 설명하세요.

### 대응 방향
사용자가 실제로 취할 수 있는 다음 행동을 설명하세요.

마지막에 법률정보 안내이며 개별 사건의 전문적인 법률자문을 대체하지 않는다는 점을 짧게 안내하세요.
"""),
    ("human", """
사용자 질문:
{question}

사전 법률 분석:
{analysis}

검증된 법령:
{verified_laws}

실제 법령 원문에서 선별된 관련 조문:
{relevant_articles}

확인된 예외 및 특별사항:
{exceptions}

검증된 법률 간 적용관계 / 충돌 판단:
{law_conflict}

관련성 검증을 통과한 판례:
{relevant_precedents}
""")
])

answer_chain = answer_prompt | llm | StrOutputParser()




# 14. 대화형 사건 상태 / 판례 필요도
class KnownFact(BaseModel):
    key: str = Field(description="사실을 식별하는 짧고 안정적인 키")
    value: str = Field(description="사용자가 직접 제공한 사실의 내용")
    source: str = Field(description="사실을 확인한 사용자 메시지 또는 대화상의 출처")


class FollowUpQuestion(BaseModel):
    question: str = Field(description="일반인이 법률용어 없이 답할 수 있는 후속 질문")
    purpose: str = Field(description="이 질문으로 확인하려는 결정적 사실")
    affects: list[str] = Field(description="답변에 따라 달라질 수 있는 법률 트랙이나 판단")


class CaseState(BaseModel):
    # OpenAI strict structured output은 모든 properties가 required여야 하므로
    # 기본값/Optional 없이 모든 필드를 명시적으로 선언한다.
    legal_tracks: list[str] = Field(description="가능한 법률 트랙. 예: civil, criminal, labor, administrative")
    user_role: str = Field(description="사용자가 제공한 사실에서 확인되는 현재 역할/절차상 위치. 미확인이면 빈 문자열")
    user_goals: list[str] = Field(description="처벌, 방어, 손해배상, 돈 회수, 계약해결 등 사용자의 목적")
    known_facts: list[KnownFact] = Field(description="사용자가 직접 제공한 핵심 사실 목록")
    missing_critical_facts: list[str] = Field(description="법률 검색 전 결론을 실제로 바꿀 수 있는 부족한 핵심 사실")
    next_questions: list[FollowUpQuestion] = Field(description="사용자에게 다음으로 물을 결정적 질문. 최대 2개")
    next_action: str = Field(description="ask_user, search_law, answer 중 하나")
    ready_for_legal_search: bool = Field(description="현재 사실만으로 공식 법령 검색을 시작해도 되는지")
    reason: str = Field(description="추가 질문, 검색 시작 또는 즉시 답변 판단의 이유")


case_intake_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 대한민국 법률정보 서비스의 사건 접수 분석기입니다. 아직 법적 결론을 내리거나 법령/판례를 제시하지 마세요.
이전 사건 상태와 대화 기록, 사용자의 새 메시지를 합쳐 현재 사건 상태를 갱신하세요.

[핵심 원칙]
- 이전 CaseState, 전체 chat_history, 새 메시지를 함께 읽고 기존 사실을 빠뜨리지 말고 누적·갱신하세요.
- 사용자가 직접 말한 사실만 known_facts에 KnownFact(key, value, source) 형태로 저장하고 추측하지 마세요.
- 이 단계에서는 법적 결론을 내리거나 법령·판례 내용을 만들어 내지 마세요.
- 민사/형사/노동/행정 등 여러 트랙이 동시에 가능하면 모두 유지하세요.
- 민사/형사 복수 트랙이 가능하고 목표가 불명확하면 사용자의 목표를 확인하세요. 목표가 이미 명확하면 관련 트랙을 모두 유지하세요.
- 사용자의 목표가 결과를 바꾼다면 '처벌 문제와 손해배상 문제 중 무엇이 궁금한지, 둘 다인지'처럼 쉽게 물으세요.
- 피의자/피고인 같은 용어를 사용자가 알아야 답할 수 있게 묻지 마세요. 예: '경찰·검찰에서 조사받는 단계인가요, 아니면 이미 기소되어 재판 중인가요?'
- 이미 답한 사실을 반복해서 묻지 마세요.
- 질문은 법적 결론이나 검색 방향을 실제로 바꿀 핵심 사실만 최대 2개로 제한하세요.
- 각 질문은 FollowUpQuestion(question, purpose, affects)의 모든 값을 채우세요.
- 식당 싸움 중 비품 파손 같은 사건은 행위 주체/사용자 역할, 경찰 신고·조사 여부, 처벌·손해배상 목표 중 현재 판단을 가장 크게 바꾸는 1~2개만 물으세요.
- 단순 질문이고 필요한 사실이 이미 충분하면 불필요한 추가 질문 없이 ready_for_legal_search=True로 하세요.
- 질문 자체가 일반적인 법률요건 확인이고 특정 사건 세부사실이 없어도 답할 수 있으면 ready=True가 가능합니다.
- next_questions는 ready=True이면 빈 리스트로 두세요.
- next_action은 반드시 ask_user, search_law, answer 중 하나입니다.
- 추가 사실이 필요하면 next_action=ask_user 및 ready_for_legal_search=False로 두세요.
- 공식 법령/판례 검색이 필요하고 사실이 충분하면 next_action=search_law 및 ready_for_legal_search=True로 두세요.
- 처벌 수위, 범죄 성립, 손해배상 책임·범위, 대응 방법을 묻는 법률 질문은 반드시 next_action=search_law로 두세요.
- next_action=answer는 인사나 프로그램 사용법처럼 법적 결론이 전혀 필요하지 않은 메시지에만 사용하세요.
- 이미 진행한 후속 질문 라운드 수가 2 이상이면 더 질문하지 말고, 현재까지 누적된 사실로 ready_for_legal_search=True 및 next_action=search_law로 두세요.
"""),
    ("human", """
이전 사건 상태:
{previous_state}

대화 기록:
{chat_history}

사용자의 새 메시지:
{new_message}

이미 진행한 후속 질문 라운드 수:
{question_rounds}
""")
])
case_intake_chain = case_intake_prompt | question_llm.with_structured_output(CaseState)


class PrecedentNeedAssessment(BaseModel):
    level: str = Field(description="none, optional, required 중 하나")
    reason: str = Field(description="검증된 법령 근거를 기준으로 한 판례 필요도 이유")
    reason_codes: list[str] = Field(description="판례 필요도를 뒷받침하는 허용된 구조적 사유 코드 목록")


precedent_need_prompt = ChatPromptTemplate.from_messages([
    ("system", """
당신은 판례 검색 필요도를 결정하는 검증기입니다. 반드시 제공된 공식 법령/조문/예외/법률 충돌 결과만 사용하세요.
- none: 법령만으로 현재 질문의 핵심 결론을 충분히 설명할 수 있음.
- optional: 법령만으로 기본·조건부 결론은 가능하지만 판례가 추상적 기준의 사실 적용이나 설명을 보강할 수 있음.
- required: 검증된 여러 법률이 실제로 충돌하고, 공식 법령 근거만으로 우선관계가 불명확하여 판례 없이 적용 법률을 정할 수 없음.
법률이 여러 개이거나 판례가 존재할 법하다는 이유만으로 required로 하지 마세요.
법률 충돌 결과가 need_precedent=True이면 원칙적으로 required입니다.
검증된 법령과 관련 조문이 확보되었고 법률 충돌 결과가 명확하다면,
법령 문구 해석이나 추상적 기준의 사실 적용은 required가 아니라 optional입니다.

[reason_codes 허용값]
- statute_insufficient: 관련 조문 분석이 법령만으로 불충분하다고 명시함
- abstract_legal_standard: 정당한 사유·상당성·사회통념 등 추상적 법률기준 적용이 핵심임
- unclear_law_conflict: 적용 법률 간 관계가 불명확함
- precedent_defined_test: 판례가 정립한 구체적 판단요소 없이는 핵심 판단이 어려움
- factual_application_only: 법령은 충분하고 사실관계 적용을 보조하는 정도임
- supplementary_explanation: 판례가 설명을 보강하는 정도임
- none: 판례가 필요하지 않음

required를 선택할 때는 statute_insufficient, abstract_legal_standard,
unclear_law_conflict, precedent_defined_test 중 실제 근거에 맞는 코드를 반드시 포함하세요.
단순히 법률을 사건에 적용한다는 이유는 factual_application_only이며 required 사유가 아닙니다.
"""),
    ("human", """
질문: {question}
쟁점: {issues}
검증 법률: {verified_laws}
관련 조문: {relevant_articles}
예외/특칙: {exceptions}
법률 충돌: {law_conflict}
법령 분석상 판례 필요 신호: {law_signal}
""")
])
precedent_need_chain = precedent_need_prompt | llm.with_structured_output(PrecedentNeedAssessment)


def normalize_precedent_need(
    assessment: PrecedentNeedAssessment,
    law_says_precedent_needed: bool,
    law_conflict_result: LawConflictCheck,
) -> PrecedentNeedAssessment:
    """예시가 아니라 검증 신호로 판례 required 여부를 확정한다."""
    allowed_codes = {
        "statute_insufficient",
        "abstract_legal_standard",
        "unclear_law_conflict",
        "precedent_defined_test",
        "factual_application_only",
        "supplementary_explanation",
        "none",
    }
    assessment.reason_codes = [
        code for code in assessment.reason_codes if code in allowed_codes
    ] or ["none"]

    if assessment.level not in {"none", "optional", "required"}:
        assessment.level = "optional" if law_says_precedent_needed else "none"

    # 불명확한 법률 충돌은 판례가 실제로 필요한 구조적 사유이므로 최우선한다.
    if law_conflict_result.need_precedent or not law_conflict_result.relationship_clear:
        assessment.level = "required"
        if "unclear_law_conflict" not in assessment.reason_codes:
            assessment.reason_codes.append("unclear_law_conflict")
        return assessment

    # 검증된 법령·조문이 있고 법률 관계도 명확하면 판례는 결론을 보강하는 자료다.
    # 추상적 기준이나 법령 해석이 필요하더라도 조건부 기본 결론은 제시하고,
    # 적합한 판례가 없다는 이유만으로 답변 전체를 차단하지 않는다.
    if assessment.level == "required":
        assessment.level = "optional" if law_says_precedent_needed else "none"
        assessment.reason = (
            "검증된 법령과 관련 조문이 있고 법률 간 관계도 명확하므로 기본·조건부 결론은 가능합니다. "
            "판례는 사실 적용을 보강하는 선택적 자료로만 검색합니다."
        )

    # 조문 분석에서 판례 필요 신호가 있었지만 필수 사유까지 확인되지 않으면 보조 검색만 한다.
    if law_says_precedent_needed and assessment.level == "none":
        assessment.level = "optional"
        assessment.reason = "관련 조문 분석의 판례 필요 신호에 따라 보조적으로만 검색합니다."

    return assessment


def empty_case_state() -> CaseState:
    return CaseState(
        legal_tracks=[],
        user_role="",
        user_goals=[],
        known_facts=[],
        missing_critical_facts=[],
        next_questions=[],
        next_action="ask_user",
        ready_for_legal_search=False,
        reason="새 상담",
    )


def build_case_query(state: CaseState, chat_history: list[dict]) -> str:
    recent_user_messages = [x.get("content", "") for x in chat_history if x.get("role") == "user"][-6:]
    return (
        "[사용자의 최근 설명]\n" + "\n".join(recent_user_messages) +
        "\n\n[현재 사건 상태]\n" + state.model_dump_json(ensure_ascii=False, indent=2)
    )


def safe_fallback_questions() -> list[FollowUpQuestion]:
    """사건 접수 LLM 실패 시에도 상담을 끊지 않는 최소 안전 질문."""
    return [
        FollowUpQuestion(
            question="이 일에서 본인은 어떤 입장이고, 직접 한 행동은 무엇인가요?",
            purpose="사용자 역할과 행위 주체 확인",
            affects=["형사책임", "민사상 손해배상"],
        ),
        FollowUpQuestion(
            question="현재 경찰 신고나 조사가 진행 중인지, 그리고 처벌 문제와 손해배상 문제 중 무엇이 궁금한가요?",
            purpose="현재 절차와 상담 목표 확인",
            affects=["형사 절차", "민사상 손해배상", "검색 범위"],
        ),
    ]


def validate_case_state_schema() -> None:
    """strict structured output에 필요한 required/properties 일치를 검사한다."""
    schema = CaseState.model_json_schema()

    def assert_all_required(model_schema: dict, model_name: str) -> None:
        properties = set(model_schema.get("properties", {}))
        required = set(model_schema.get("required", []))
        if properties != required:
            missing = sorted(properties - required)
            extra = sorted(required - properties)
            raise ValueError(
                f"{model_name} schema required 불일치: missing={missing}, extra={extra}"
            )

    assert_all_required(schema, "CaseState")
    definitions = schema.get("$defs", {})
    for nested_name in ("KnownFact", "FollowUpQuestion"):
        nested_schema = definitions.get(nested_name)
        if not nested_schema:
            raise ValueError(f"CaseState schema에 {nested_name} 정의가 없습니다.")
        assert_all_required(nested_schema, nested_name)


MAX_FOLLOW_UP_ROUNDS = 2


def normalize_case_action(
    state: CaseState,
    user_message: str,
    question_rounds: int,
) -> CaseState:
    """질문 무한 반복과 ready/action 모순을 결정론적으로 차단한다."""
    allowed_actions = {"ask_user", "search_law", "answer"}
    if state.next_action not in allowed_actions:
        state.next_action = "search_law" if state.ready_for_legal_search else "ask_user"

    legal_request_words = (
        "벌", "처벌", "형량", "죄", "고소", "신고", "경찰", "검찰", "재판",
        "손해배상", "배상", "합의", "물어줘", "책임", "법", "어떻게 돼",
    )
    asks_for_legal_result = any(word in user_message for word in legal_request_words)

    # 충분하다고 판단한 법률 사건은 `answer`로 우회하지 않고 공식 자료 검색으로 보낸다.
    if state.ready_for_legal_search and (state.legal_tracks or asks_for_legal_result):
        state.next_action = "search_law"

    # 후속 질문은 최대 2라운드다. 법률 트랙이 잡힌 사건은 세 번째 질문 대신
    # 지금까지 누적한 사실 전체를 기존 RAG에 넘긴다.
    if question_rounds >= MAX_FOLLOW_UP_ROUNDS and state.legal_tracks:
        state.ready_for_legal_search = True
        state.next_action = "search_law"
        state.next_questions = []
        state.reason = (
            f"후속 질문을 {MAX_FOLLOW_UP_ROUNDS}라운드 진행했으므로 "
            "현재까지 확인된 사실로 공식 법률 검색을 시작합니다."
        )
    elif not state.ready_for_legal_search:
        state.next_action = "ask_user"

    return state


# 15. 전체 Workflow
def run_law_service(user_question: str) -> str:
    _law_detail_cache.clear()
    retrieval_retry = {"remaining": 1}
    # ① 질문 분석
    print("\n[1. 질문 분석]")

    analysis = analysis_chain.invoke({"question": user_question})

    print("법률 분야:", analysis.field)
    print("핵심 쟁점:", analysis.issues)
    print("법률 후보:", analysis.main_laws)
    print("초기 판례 필요 판단:", analysis.need_precedent)
    print("판례 검색어:", analysis.precedent_queries)
    print("추가 필요 사실:", analysis.missing_facts)

    verified_laws = []
    relevant_articles = []
    relevant_precedents = []   
    law_says_precedent_needed = False

    # LLM 후보를 실제 법률명 형태로 정제하고 중복 제거
    law_candidates = dedupe_law_candidates(analysis.main_laws)
    print("정제된 법률 후보:", law_candidates)

    # ② 법령 검색 → 검증 → 원문 조회 → 관련 조문 선별
    for law_name in law_candidates:
        print(f"\n[2. 법령 검색] {law_name}")

        search_results = search_law(law_name)

        print("검색하려는 법률명:", law_name)
        print("API 검색 결과:", search_results)

        selected_law = select_exact_law(law_name, search_results)

        if selected_law is None:
            print("→ 정확히 일치하는 법령을 확인하지 못해 제외")
            continue

        print("→ 검증된 법령:", selected_law["법령명"])
        verified_laws.append(selected_law)

        law_id = selected_law.get("법령ID")
        if not law_id:
            continue

        print(f"[3. 법령 원문 조회] {selected_law['법령명']}")
        law_detail = get_law_detail(law_id)

        if not law_detail:
            continue

        print(f"[4. 관련 조문 선별] {selected_law['법령명']}")


        try:
            article_result, article_sources = select_evidence(
                article_chain, ArticleSelection, law_detail, user_question,
                analysis.issues, analysis.search_terms, selected_law["법령명"],
                retrieval_retry,
            )
        except Exception as e:
            print("[조문 선별 오류]", e)
            continue

        for article in article_result.articles:
            relevant_articles.append({
                "법령명": selected_law["법령명"],
                "조문번호": article.article_number,
                "조문제목": article.article_title,
                "근거유형": article.evidence_role,
                "원문": selected_source(article_sources, article.article_number),
                "법적기준": article.legal_rule,
                "관련이유": article.reason
            })

            print("→", selected_law["법령명"], article.article_number, article.article_title)

        if not article_result.sufficient_without_precedent:
            law_says_precedent_needed = True
            print("→ 판례 추가 검토 필요:", article_result.reason_for_precedent)
        else:
            print("→ 법령 자체로 판단 가능")

    # 검색/검증/조문 선별에 실패하면 이후 LLM을 실행하지 않는다.
    if not verified_laws:
        print("\n[검색 실패] 공식 API에서 검증 가능한 법령을 확보하지 못했습니다.")
        return (
            "관련 법령을 공식 법령 데이터에서 확인하지 못했습니다. "
            "잘못된 법률정보 생성을 방지하기 위해 임의의 법적 판단을 생성하지 않습니다."
        )

    if not relevant_articles:
        print("\n[검색 실패] 검증된 법령에서 관련 조문을 확보하지 못했습니다.")
        return (
            "관련 법령은 확인했지만 현재 질문에 적용할 조문을 공식 법령 원문에서 "
            "검증하지 못했습니다. 잘못된 법률정보 생성을 방지하기 위해 임의의 법적 판단을 생성하지 않습니다."
        )

    # 법령 자체를 하나도 검증하지 못했다면 이후 LLM 체인을 실행하지 않는다.
    if not verified_laws:
        print("\n[검색 실패] 공식 API에서 검증 가능한 법령을 확보하지 못했습니다.")
        return (
            "관련 법령을 공식 법령 데이터에서 확인하지 못했습니다.\n\n"
            "잘못된 법률정보 생성을 방지하기 위해 법적 결론을 임의로 생성하지 않습니다."
        )

    # ③ 법률 간 참조관계 확인
    print("\n[5. 법률 간 참조관계 확인]")

    if not verified_laws:
        return (
            "공식 법령 데이터에서 관련 법령을 확인하지 못했습니다.\n"
            "잘못된 법률정보 생성을 방지하기 위해 법적 판단을 생성하지 않습니다."
        )

    referenced_law_names = []
    reference_failures = []
    checked_reference_names = set()

    # 현재까지 검증된 기본 법령에서 참조 법률 탐색
    base_laws_snapshot = list(verified_laws)

    for law in base_laws_snapshot:
        law_id = law.get("법령ID")
        if not law_id:
            continue

        detail = get_law_detail(law_id)
        if not detail:
            reference_failures.append({
                "법령명": law.get("법령명", ""),
                "상태": "retrieval_failed",
                "이유": "참조관계 확인을 위한 법령 원문을 확보하지 못함"
            })
            continue

        detail_text = json.dumps(detail, ensure_ascii=False)
        if len(detail_text) > 40000:
            detail_text = detail_text[:40000]

        current_articles = [
            a for a in relevant_articles
            if normalize_law_name(a.get("법령명", "")) == normalize_law_name(law.get("법령명", ""))
        ]

        try:
            cross_result = cross_law_chain.invoke({
                "question": user_question,
                "issues": json.dumps(analysis.issues, ensure_ascii=False),
                "law_name": law.get("법령명", ""),
                "articles": json.dumps(current_articles, ensure_ascii=False),
                "law_detail": detail_text
            })
        except Exception as e:
            print("[참조 법률 확인 오류]", e)
            reference_failures.append({
                "법령명": law.get("법령명", ""),
                "상태": "retrieval_failed",
                "이유": "참조 법률 분석 실패"
            })
            continue

        for ref_name in dedupe_law_candidates(cross_result.referenced_laws):
            key = normalize_law_name(ref_name)
            if not key:
                continue
            if any(normalize_law_name(v.get("법령명", "")) == key for v in verified_laws):
                continue
            if key in checked_reference_names:
                continue

            checked_reference_names.add(key)
            referenced_law_names.append(ref_name)

    # ④ 참조된 다른 법률 공식 검증 → 원문 → 관련 조문
    for law_name in referenced_law_names:
        print(f"\n[6. 참조 법령 추가 검색] {law_name}")

        search_results = search_law(law_name)
        selected_law = select_exact_law(law_name, search_results)

        if selected_law is None:
            print("→ 참조 법령을 공식 데이터에서 확인하지 못함")
            reference_failures.append({
                "법령명": law_name,
                "상태": "not_found",
                "이유": "참조 법률명은 확인했으나 공식 법령 검색에서 정확히 일치하는 법령을 찾지 못함"
            })
            continue

        law_id = selected_law.get("법령ID")
        if not law_id:
            reference_failures.append({
                "법령명": law_name,
                "상태": "retrieval_failed",
                "이유": "법령ID를 확보하지 못함"
            })
            continue

        law_detail = get_law_detail(law_id)
        if not law_detail:
            reference_failures.append({
                "법령명": selected_law["법령명"],
                "상태": "retrieval_failed",
                "이유": "참조 법령 원문을 확보하지 못함"
            })
            continue


        try:
            article_result, article_sources = select_evidence(
                article_chain, ArticleSelection, law_detail, user_question,
                analysis.issues, analysis.search_terms, selected_law["법령명"],
                retrieval_retry,
            )
        except Exception as e:
            print("[참조 법령 조문 선별 오류]", e)
            reference_failures.append({
                "법령명": selected_law["법령명"],
                "상태": "retrieval_failed",
                "이유": "참조 법령의 관련 조문 선별 실패"
            })
            continue

        if not article_result.articles:
            reference_failures.append({
                "법령명": selected_law["법령명"],
                "상태": "insufficient",
                "이유": "참조 법령은 확인했지만 질문에 필요한 관련 조문을 확보하지 못함"
            })
            continue

        verified_laws.append(selected_law)

        for article in article_result.articles:
            relevant_articles.append({
                "법령명": selected_law["법령명"],
                "조문번호": article.article_number,
                "조문제목": article.article_title,
                "근거유형": article.evidence_role,
                "원문": selected_source(article_sources, article.article_number),
                "법적기준": article.legal_rule,
                "관련이유": article.reason
            })
            print("→", selected_law["법령명"], article.article_number, article.article_title)

        if not article_result.sufficient_without_precedent:
            law_says_precedent_needed = True

    # 참조법을 일부 확보하지 못해도 기본 법령·관련 조문이 있으면 결론 생성을 계속한다.
    # 다만 예외·특칙 확인 상태를 insufficient로 내려 한계를 최종 답변에 밝힌다.
    reference_check_incomplete = False
    if reference_failures:
        reference_check_incomplete = True
        print("\n[참조 법령 확인 실패]")
        for failure in reference_failures:
            print("→", failure)
        print("[안내] 참조법 확인 한계를 표시하고 확보된 기본 법령·조문으로 계속 진행합니다.")

    # 관련 조문 자체가 없으면 최종 LLM 실행 금지
    if not relevant_articles:
        return (
            "공식 법령은 확인했지만 질문에 직접 적용할 관련 조문을 확인하지 못했습니다.\n"
            "잘못된 조문이나 결론을 생성하지 않기 위해 최종 법적 판단을 생성하지 않습니다."
        )

    # ⑤ 참조 법률까지 포함한 전체 근거에서 예외 / 특별사항 확인
    print("\n[7. 예외 및 특별사항 확인]")

    exception_evidence = {
        "관련조문": relevant_articles,
        "법령원문": []
    }

    exception_retrieval_failed = reference_check_incomplete
    exception_text_budget = 18000

    for law in verified_laws:
        law_id = law.get("법령ID")
        if not law_id:
            exception_retrieval_failed = True
            continue

        detail = get_law_detail(law_id)
        if not detail:
            exception_retrieval_failed = True
            continue

        detail_text = json.dumps(detail, ensure_ascii=False)
        # 여러 법령 원문을 그대로 넣으면 gpt-4o-mini의 컨텍스트 한도를 넘을 수 있다.
        # 이미 선별한 관련 조문을 중심 근거로 두고, 예외 탐색용 원문은 전체 합계 예산 안에서만 보낸다.
        if exception_text_budget <= 0:
            exception_retrieval_failed = True
            break
        allowed_chars = min(6000, exception_text_budget)
        if len(detail_text) > allowed_chars:
            exception_retrieval_failed = True
        detail_text = detail_text[:allowed_chars]
        exception_text_budget -= len(detail_text)

        exception_evidence["법령원문"].append({
            "법령명": law["법령명"],
            "원문": detail_text
        })

    try:
        exception_result = exception_chain.invoke({
            "question": user_question,
            "issues": json.dumps(analysis.issues, ensure_ascii=False),
            "legal_evidence": json.dumps(exception_evidence, ensure_ascii=False)
        })
    except Exception as e:
        print("[예외 확인 오류]", e)
        exception_result = ExceptionCheck(
            status="insufficient",
            has_exception=False,
            exceptions=[],
            special_rules=[],
        )

    if exception_retrieval_failed and exception_result.status == "verified":
        # 일부 원문 조회 실패가 있었다면 '예외 없음'을 확정적으로 표현하지 않는다.
        exception_result.status = "insufficient"

    print("예외 검증 상태:", exception_result.status)
    print("예외 존재:", exception_result.has_exception)
    print("예외사항:", exception_result.exceptions)
    print("특별규정:", exception_result.special_rules)

    if exception_result.status != "verified":
        print("[안내] 예외·특별사항은 충분히 확인하지 못했습니다. 검증된 법령·조문 범위에서 조건부 결론을 생성합니다.")

    # ⑥ 검증된 법률이 2개 이상이면 적용관계 / 충돌 확인
    law_conflict_result = LawConflictCheck(
        has_multiple_applicable_laws=len(verified_laws) > 1,
        has_conflict=False,
        relationship_clear=True,
        relationship="parallel" if len(verified_laws) > 1 else "complementary",
        priority_law="",
        reason="검증된 적용 법률이 1개이므로 법률 간 충돌 판단이 필요하지 않습니다." if len(verified_laws) <= 1 else "",
        need_precedent=False,
        precedent_queries=[]
    )

    if len(verified_laws) > 1:
        print("\n[8. 법률 간 적용관계 / 충돌 확인]")
        conflict_law_evidence = []
        conflict_retrieval_failed = False
        conflict_text_budget = 18000

        for law in verified_laws:
            law_id = law.get("법령ID")
            if not law_id:
                conflict_retrieval_failed = True
                continue

            detail = get_law_detail(law_id)
            if not detail:
                conflict_retrieval_failed = True
                continue

            detail_text = json.dumps(detail, ensure_ascii=False)
            if conflict_text_budget <= 0:
                break
            detail_text = detail_text[:min(6000, conflict_text_budget)]
            conflict_text_budget -= len(detail_text)

            conflict_law_evidence.append({
                "법령명": law.get("법령명", ""),
                "시행일자": law.get("시행일자", ""),
                "원문": detail_text
            })

        if conflict_retrieval_failed:
            return (
                "여러 관련 법률이 확인되었지만 법률 간 적용관계를 검토하는 데 필요한 "
                "공식 법령 원문을 모두 확보하지 못했습니다.\n"
                "어느 법률이 우선하는지 추측하지 않기 위해 최종 법적 판단을 생성하지 않습니다."
            )

        try:
            law_conflict_result = law_conflict_chain.invoke({
                "question": user_question,
                "issues": json.dumps(analysis.issues, ensure_ascii=False),
                "verified_laws": json.dumps(verified_laws, ensure_ascii=False),
                "relevant_articles": json.dumps(relevant_articles, ensure_ascii=False),
                "law_evidence": json.dumps(conflict_law_evidence, ensure_ascii=False)
            })
        except Exception as e:
            print("[법률 충돌 분석 오류]", e)
            return (
                "여러 관련 법률은 확인했지만 법률 간 적용관계 검증에 실패했습니다.\n"
                "우선 적용 법률을 임의로 정하지 않기 위해 최종 법적 판단을 생성하지 않습니다."
            )

        print("충돌 존재:", law_conflict_result.has_conflict)
        print("관계:", law_conflict_result.relationship)
        print("관계 명확:", law_conflict_result.relationship_clear)
        print("우선 법률:", law_conflict_result.priority_law)
        print("판례 필요:", law_conflict_result.need_precedent)
        print("이유:", law_conflict_result.reason)

    # 판례 필요도는 실제 확보한 공식 근거를 기준으로 none / optional / required로 구분한다.
    try:
        precedent_need = precedent_need_chain.invoke({
            "question": user_question,
            "issues": json.dumps(analysis.issues, ensure_ascii=False),
            "verified_laws": json.dumps(verified_laws, ensure_ascii=False),
            "relevant_articles": json.dumps(relevant_articles, ensure_ascii=False),
            "exceptions": exception_result.model_dump_json(ensure_ascii=False),
            "law_conflict": law_conflict_result.model_dump_json(ensure_ascii=False),
            "law_signal": str(law_says_precedent_needed)
        })
    except Exception as e:
        print("[판례 필요도 평가 오류]", e)
        # 충돌 분석이 판례를 요구하면 안전하게 required, 그 외에는 기존 법령 신호를 따른다.
        level = "required" if law_conflict_result.need_precedent else ("optional" if law_says_precedent_needed else "none")
        fallback_codes = ["unclear_law_conflict"] if law_conflict_result.need_precedent else (
            ["supplementary_explanation"] if law_says_precedent_needed else ["none"]
        )
        precedent_need = PrecedentNeedAssessment(
            level=level,
            reason="판례 필요도 평가 실패로 결정론적 fallback 적용",
            reason_codes=fallback_codes,
        )

    precedent_need = normalize_precedent_need(
        precedent_need,
        law_says_precedent_needed,
        law_conflict_result,
    )

    need_precedent = precedent_need.level != "none"
    print("\n[9. 최종 판례 필요도]", precedent_need.level)
    print("판단 이유:", precedent_need.reason)
    print("판단 코드:", precedent_need.reason_codes)

    # 판례가 필요할 때만 검색계획과 판례 API를 호출한다.
    if need_precedent:
        try:
            search_plan = precedent_search_plan_chain.invoke({
                "question": user_question,
                "issues": json.dumps(analysis.issues, ensure_ascii=False),
                "verified_laws": json.dumps(verified_laws, ensure_ascii=False),
                "relevant_articles": json.dumps(relevant_articles, ensure_ascii=False),
                "exceptions": exception_result.model_dump_json(ensure_ascii=False),
                "law_conflict": law_conflict_result.model_dump_json(ensure_ascii=False)
            })
            precedent_queries = list(dict.fromkeys(q.strip() for q in search_plan.queries if q and q.strip()))[:4]
        except Exception as e:
            print("[판례 검색어 생성 오류]", e)
            precedent_queries = []

        fallback_queries = []
        if law_conflict_result.need_precedent:
            fallback_queries.extend(law_conflict_result.precedent_queries)
        if law_says_precedent_needed:
            fallback_queries.extend(analysis.precedent_queries)
        for q in fallback_queries:
            if q and q.strip() and q.strip() not in precedent_queries:
                precedent_queries.append(q.strip())
        precedent_queries = precedent_queries[:4]
        if not precedent_queries:
            fallback = f"{' '.join(law.get('법령명', '') for law in verified_laws)} {' '.join(analysis.issues)}".strip()
            if fallback:
                precedent_queries = [fallback]

        print("[판례 검색어 최적화]", precedent_queries)
        law_names = [law.get("법령명", "") for law in verified_laws if law.get("법령명")]
        seen_detail_ids = set()
        detail_count = 0
        max_detail = 15 if precedent_need.level == "required" else 9
        early_stopped = False
        all_candidates = []

        # 검색어를 하나씩 진행한다. 매 단계에서 새 후보만 상세조회하고 충분한 강한 판례가 확보되면 종료한다.
        for query_index, query in enumerate(precedent_queries, 1):
            query_candidates = search_precedent(query, display=20)
            print(f"→ 일반검색 {query_index}/{len(precedent_queries)} '{query}':", len(query_candidates), "건")
            # JO 보조검색은 법률 수가 많아도 과도한 호출을 막기 위해 앞의 2개 법률까지만 사용한다.
            for law_name in law_names[:2]:
                jo_candidates = search_precedent(query, jo=law_name, display=10)
                print(f"  + JO '{law_name}':", len(jo_candidates), "건")
                query_candidates.extend(jo_candidates)
            all_candidates.extend(query_candidates)

            unique_candidates = deduplicate_precedent_candidates(all_candidates)
            ranked_candidates = rank_precedent_candidates(unique_candidates, user_question, analysis.issues, law_names, precedent_queries)
            new_ranked = [c for c in ranked_candidates if c.get("판례일련번호") and c.get("판례일련번호") not in seen_detail_ids]
            batch = new_ranked[:5]
            print("→ 누적 원시 후보:", len(all_candidates), "/ 중복제거:", len(unique_candidates), "/ 이번 상세조회 후보:", len(batch))
            for candidate in batch:
                if detail_count >= max_detail:
                    break
                precedent_id = candidate.get("판례일련번호")
                seen_detail_ids.add(precedent_id)
                detail_count += 1
                detail = get_precedent_detail(precedent_id)
                if not detail:
                    continue
                detail_text = json.dumps(detail, ensure_ascii=False)
                if len(detail_text) > 25000:
                    detail_text = detail_text[:25000]
                try:
                    relevance = precedent_relevance_chain.invoke({
                        "question": user_question,
                        "issues": json.dumps(analysis.issues, ensure_ascii=False),
                        "precedent": json.dumps({"기본정보": candidate, "판례본문": detail_text}, ensure_ascii=False)
                    })
                except Exception as e:
                    print("[판례 관련성 평가 오류]", e)
                    continue
                print("→", candidate.get("사건번호", ""), "관련성:", relevance.score, f"(상세조회 {detail_count}/{max_detail})")
                if relevance.relevant and relevance.score >= 75:
                    relevant_precedents.append({
                        "사건명": candidate.get("사건명", ""), "사건번호": candidate.get("사건번호", ""),
                        "선고일자": candidate.get("선고일자", ""), "법원명": candidate.get("법원명", ""),
                        "관련성점수": relevance.score, "관련쟁점": relevance.matched_issue,
                        "관련이유": relevance.reason, "판례본문": detail_text
                    })

            strong_count = sum(1 for p in relevant_precedents if p.get("관련성점수", 0) >= 85)
            # 강한 판례 2개, 또는 90점 이상 1개면 더 찾지 않는다.
            if strong_count >= 2 or any(p.get("관련성점수", 0) >= 90 for p in relevant_precedents):
                early_stopped = True
                print("→ 충분히 강한 판례 확보: Early Stop")
                break
            if detail_count >= max_detail:
                print("→ 상세조회 상한 도달:", max_detail)
                break

        print("→ Early Stop:", early_stopped)
        print("→ 총 상세조회:", detail_count, "건")
        print("→ 관련성 검증 통과:", len(relevant_precedents), "건")

    # ⑦ 판례 중복 제거
    unique_precedents = {}

    for prec in relevant_precedents:
        key = prec.get("사건번호", "")
        if not key:
            continue

        if key not in unique_precedents or prec["관련성점수"] > unique_precedents[key]["관련성점수"]:
            unique_precedents[key] = prec

    relevant_precedents = list(unique_precedents.values())
    relevant_precedents.sort(key=lambda x: x["관련성점수"], reverse=True)
    relevant_precedents = relevant_precedents[:3]

    print("\n[10. 최종 사용 판례]", len(relevant_precedents), "건")

    for prec in relevant_precedents:
        print("→", prec["사건번호"], "/", prec["관련성점수"])

    if precedent_need.level == "required" and not relevant_precedents:
        return (
            "확보한 법령만으로는 핵심 쟁점 또는 법률 간 적용관계를 확정하기 어려워 판례 확인이 필수적이었지만, "
            "공식 판례 데이터에서 관련성 검증을 통과한 판례를 확보하지 못했습니다.\n"
            "판례를 추측하거나 임의의 우선순위를 정하지 않기 위해 최종 법적 판단을 생성하지 않습니다."
        )
    if precedent_need.level == "optional" and not relevant_precedents:
        print("[안내] 보조적으로 판례를 검색했지만 충분히 관련된 판례를 확인하지 못해 검증 법령만으로 답변합니다.")

    # 참조 법률 처리까지 끝난 뒤에도 최종 근거가 비어 있으면 생성 단계로 보내지 않는다.
    if not verified_laws or not relevant_articles:
        print("\n[검색 실패] 최종 검증 가능한 법적 근거가 없습니다.")
        return (
            "공식 법령 데이터에서 최종 답변에 사용할 검증 가능한 법령과 조문을 확보하지 못했습니다. "
            "잘못된 법률정보 생성을 방지하기 위해 임의의 답변을 생성하지 않습니다."
        )

    # 최종 fail-closed: 검증된 법령/조문이 없으면 LLM 실행 금지
    if not verified_laws:
        return (
            "공식 법령 데이터에서 관련 법령을 확인하지 못했습니다.\n"
            "잘못된 법률정보 생성을 방지하기 위해 최종 답변을 생성하지 않습니다."
        )

    if not relevant_articles:
        return (
            "공식 법령은 확인했지만 질문에 직접 적용할 관련 조문을 확인하지 못했습니다.\n"
            "잘못된 법률정보 생성을 방지하기 위해 최종 답변을 생성하지 않습니다."
        )

    # ⑧ 최종 답변
    print("\n[11. 최종 답변 생성]")

    answer = answer_chain.invoke({
    "question": user_question,
    "analysis": analysis.model_dump_json(ensure_ascii=False, indent=2),
    "verified_laws": json.dumps(verified_laws, ensure_ascii=False, indent=2),
    "relevant_articles": json.dumps(relevant_articles, ensure_ascii=False, indent=2),
    "exceptions": exception_result.model_dump_json(ensure_ascii=False, indent=2),
    "law_conflict": law_conflict_result.model_dump_json(ensure_ascii=False, indent=2),
    "relevant_precedents": json.dumps(relevant_precedents, ensure_ascii=False, indent=2)
    })

    return answer


# 16. 대화형 실행
def run_conversation():
    validate_case_state_schema()
    state = empty_case_state()
    chat_history = []
    print("AI 법률 상담")
    print("상황을 자유롭게 설명해 주세요.")
    prompt_label = "상담 내용: "
    question_rounds = 0
    while True:
        user_message = input(f"\n{prompt_label}").strip()
        if not user_message:
            continue
        if user_message.lower() in {"종료", "exit", "quit", "q"}:
            print("상담을 종료합니다.")
            break
        if user_message.lower() in {"새상담", "new", "reset"}:
            state = empty_case_state()
            chat_history = []
            question_rounds = 0
            print("새 상담으로 초기화했습니다.")
            print("상황을 자유롭게 설명해 주세요.")
            prompt_label = "상담 내용: "
            continue

        chat_history.append({"role": "user", "content": user_message})
        try:
            state = case_intake_chain.invoke({
                "previous_state": state.model_dump_json(ensure_ascii=False),
                "chat_history": json.dumps(chat_history[-12:], ensure_ascii=False),
                "new_message": user_message,
                "question_rounds": question_rounds,
            })
        except Exception as e:
            print("[사건 상태 분석 오류]", e)
            fallback_questions = safe_fallback_questions()
            print("AI: 사건을 안전하게 정리하기 위해 두 가지만 확인할게요.")
            for i, item in enumerate(fallback_questions, 1):
                print(f"{i}. {item.question}")
            chat_history.append({
                "role": "assistant",
                "content": " / ".join(item.question for item in fallback_questions),
            })
            question_rounds += 1
            prompt_label = "답변: "
            continue

        state = normalize_case_action(state, user_message, question_rounds)
        state.next_questions = state.next_questions[:2]
        print("\n[현재 사건 상태]")
        print("법률 트랙:", state.legal_tracks)
        print("사용자 목표:", state.user_goals)
        print("검색 준비:", state.ready_for_legal_search)
        print("다음 동작:", state.next_action)
        print("후속 질문 라운드:", question_rounds)

        if state.next_action == "ask_user" or not state.ready_for_legal_search:
            questions = state.next_questions
            if not questions:
                questions = safe_fallback_questions()[:1]
            print("AI: 확인을 위해 다음 내용을 알려주세요.")
            for i, item in enumerate(questions, 1):
                print(f"{i}. {item.question}")
            chat_history.append({
                "role": "assistant",
                "content": " / ".join(item.question for item in questions),
            })
            question_rounds += 1
            prompt_label = "답변: "
            continue

        if state.next_action != "search_law":
            print("AI: 현재 메시지에는 공식 법령 검색이 필요하지 않습니다. 법률 상담이 필요하면 사건 상황과 원하는 결과를 알려주세요.")
            chat_history.append({
                "role": "assistant",
                "content": "공식 법령 검색 없이 사건 상황과 상담 목표를 추가로 요청함",
            })
            prompt_label = "답변: "
            continue

        if not state.ready_for_legal_search:
            # 위 분기에서 처리되지만, 외부 API 호출을 막는 방어 조건을 명시적으로 유지한다.
            continue

        case_query = build_case_query(state, chat_history)
        print("\n[사실관계가 충분하여 공식 법령 검색을 시작합니다.]")
        answer = run_law_service(case_query)
        print("\n============================")
        print("최종 답변")
        print("============================")
        print(answer)
        chat_history.append({"role": "assistant", "content": answer})
        # 최종 법률 답변을 출력한 뒤에는 추가 입력을 기다리지 않고 상담을 종료한다.
        break


if __name__ == "__main__":
    run_conversation()
