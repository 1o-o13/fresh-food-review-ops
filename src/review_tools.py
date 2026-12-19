"""에이전트가 쓰는 리뷰 검색·집계 도구 (MCP 서버).

agent.py가 실행한다. 리뷰 묶음 하나만 볼 수 있고, DB는 읽기 전용으로 연결한다.
"""
import sys
from typing import Annotated, Literal

import psycopg
from mcp.server.mcpserver import MCPServer
from psycopg.rows import dict_row
from pydantic import Field

from classify import CATEGORIES, TYPES
from load_db import DATABASE_URL
from suggest_action import ACTIONS

Category = Annotated[Literal[*CATEGORIES] | None, Field(description="상품 카테고리")]
Main = Annotated[Literal[*TYPES] | None, Field(description="주 불만 유형")]
Action = Annotated[Literal[*ACTIONS] | None, Field(description="제안된 고객 조치")]
GaveUp = Annotated[Literal["Y"] | None, Field(description="Y: 불만이 있지만 교환·환불을 포기한 고객만")]
Complaints = Annotated[bool, Field(description="true: 불만이 있는 식품 리뷰만. false: 식품이 아닌 리뷰와 만족한 리뷰도 포함")]
Keywords = Annotated[list[str] | None, Field(description="본문에서 찾을 낱말. 하나라도 들어 있으면 찾는다. "
                                                         "비슷한 말과 활용형의 공통 부분을 함께 넣는다 (예: 녹, 해동, 아이스팩)")]

server = MCPServer("reviews")
batch = sys.argv[1] if __name__ == "__main__" else ""


def where(**filters) -> tuple[str, dict]:
    parts, values = ["batch = %(batch)s"], {"batch": batch}
    if filters.pop("complaints_only"):
        parts.append("is_food = 'Y' AND has_complaint = 'Y'")
    words = [w.strip() for w in filters.pop("keywords") or [] if w.strip()]
    if words:
        parts.append("EXISTS (SELECT 1 FROM unnest(%(words)s::text[]) w WHERE strpos(lower(body), lower(w)) > 0)")
        values["words"] = words
    for column, value in filters.items():
        if value is not None:
            parts.append(f"{column} = %({column})s")
            values[column] = value
    return " AND ".join(parts), values


def query(sql: str, values: dict) -> list[dict]:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, options="-c default_transaction_read_only=on") as db:
        return db.execute(sql, values).fetchall()


@server.tool()
def search_reviews(complaints_only: Complaints, keywords: Keywords = None, category: Category = None, main: Main = None,
                   action: Action = None, gave_up: GaveUp = None,
                   limit: Annotated[int, Field(ge=1, le=100)] = 20,
                   offset: Annotated[int, Field(ge=0, description="앞에서 건너뛸 개수. 나머지를 이어 읽을 때 쓴다")] = 0) -> dict:
    """조건에 맞는 리뷰 원문을 찾는다. total은 조건에 맞는 전체 건수이고, reviews는 그중 별점이 낮은 순서로 limit개다."""
    cond, values = where(complaints_only=complaints_only, keywords=keywords, category=category, main=main,
                         action=action, gave_up=gave_up)
    total = query(f"SELECT count(*) AS n FROM review_current WHERE {cond}", values)[0]["n"]
    rows = query(f"SELECT code, rating, body, category, main, sub, action AS suggested_action FROM review_current WHERE {cond} "
                 "ORDER BY rating, code LIMIT %(limit)s OFFSET %(offset)s", {**values, "limit": limit, "offset": offset})
    found = {"total": total, "reviews": rows}
    if keywords and not total:
        found["note"] = "이 낱말이 든 리뷰가 없다. 고객이 다른 말로 썼을 수 있으니 keywords를 빼고 본문을 읽어 본다."
    return found


@server.tool()
def count_reviews(group_by: Literal["category", "main", "action", "rating"], complaints_only: Complaints,
                  keywords: Keywords = None, category: Category = None, main: Main = None,
                  action: Action = None, gave_up: GaveUp = None) -> dict:
    """조건에 맞는 리뷰를 group_by 값별로 센다. percent는 조건에 맞는 전체(total) 중 비율(%)이다."""
    cond, values = where(complaints_only=complaints_only, keywords=keywords, category=category, main=main,
                         action=action, gave_up=gave_up)
    rows = query(f"SELECT {group_by} AS value, count(*) AS count FROM review_current WHERE {cond} "
                 "GROUP BY 1 ORDER BY count DESC, 1", values)
    total = sum(r["count"] for r in rows)
    return {"total": total, "groups": [{**r, "percent": round(r["count"] / total * 100)} for r in rows]}


@server.tool()
def complaint_rates() -> list[dict]:
    """카테고리별 식품 리뷰 수(food), 불만 리뷰 수(complaints), 불만 비율(percent)."""
    return query("""SELECT category, count(*) AS food, count(*) FILTER (WHERE has_complaint = 'Y') AS complaints,
                           round(100.0 * count(*) FILTER (WHERE has_complaint = 'Y') / count(*))::int AS percent
                    FROM review_current WHERE batch = %(batch)s AND is_food = 'Y' GROUP BY 1 ORDER BY percent DESC, 1""",
                 {"batch": batch})


if __name__ == "__main__":
    server.run("stdio")
