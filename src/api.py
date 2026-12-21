"""리뷰 조회·집계·검토 API.

실행: uvicorn api:app --app-dir src     (화면: http://127.0.0.1:8000  문서: /docs)
로그인해야 쓸 수 있다. 계정은 python src/accounts.py set 아이디 로 만든다.
새 API는 app이 아니라 api에 붙인다. api에 붙은 주소는 모두 로그인을 확인한다.
"""
import os
import threading
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, StringConstraints

import accounts
import agent
from classify import CATEGORIES, TYPES, fix_output
from load_db import DATABASE_URL
from suggest_action import ACTIONS

CURRENT = "id, batch, code, rating, body, is_food, category, has_complaint, main, sub, action, gave_up, status"
CLASS_FIELDS = ("is_food", "category", "has_complaint", "main", "sub")
MAINS = [*TYPES, "없음"]
ALLOWED = {"is_food": ["Y", "N"], "category": CATEGORIES, "has_complaint": ["Y", "N"], "main": MAINS, "sub": MAINS,
           "action": ACTIONS, "gave_up": ["Y", "N"]}
STATUSES = ["미검토", "승인", "수정"]
WEB = Path(__file__).resolve().parents[1] / "web" / "dist"   # web에서 npm run build로 만든 화면

COOKIE = "session"
QUESTIONS_PER_DAY = int(os.environ.get("QUESTIONS_PER_DAY", "30"))   # 모든 계정을 합친 수
asking = threading.BoundedSemaphore(2)   # 질문 하나마다 claude 프로세스가 떠서, 작은 서버의 메모리가 모자라지 않게 한다

app = FastAPI(title="신선식품 리뷰 API")


def get_db(request: Request):
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        if request.method == "GET":   # 한 응답의 여러 집계가 같은 시점의 값을 보게 한다
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        yield conn


Db = Annotated[psycopg.Connection, Depends(get_db)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


def find_user(request: Request) -> str | None:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with psycopg.connect(DATABASE_URL) as db:   # 질문 API가 답을 기다리는 동안 연결을 잡지 않도록 따로 열고 닫는다
        row = db.execute("SELECT u.username FROM sessions s JOIN users u ON u.id = s.user_id "
                         "WHERE s.token_hash = %s AND s.expires_at > now()", (accounts.hash_token(token),)).fetchone()
    return row[0] if row else None


def require_user(username: Annotated[str | None, Depends(find_user)]) -> str:
    if username is None:
        raise HTTPException(401, "로그인이 필요해요")
    return username


User = Annotated[str, Depends(require_user)]
api = APIRouter(dependencies=[Depends(require_user)])


@app.exception_handler(psycopg.DataError)
def bad_value(_: Request, __: psycopg.DataError):
    return JSONResponse({"detail": "DB에 저장하거나 찾을 수 없는 값이에요"}, status_code=422)


@app.exception_handler(RequestValidationError)
def bad_request(_: Request, e: RequestValidationError):
    return JSONResponse({"detail": [{"loc": x["loc"], "msg": x["msg"]} for x in e.errors()]}, status_code=422)   # 비밀번호가 실릴 수 있어 입력값은 되돌려 주지 않는다


class Login(BaseModel):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    password: Annotated[str, Field(min_length=1, max_length=accounts.MAX_PASSWORD)]


@app.post("/login")
def login(db: Db, body: Login, request: Request, response: Response):
    try:
        token = accounts.log_in(db, body.username, body.password)
    except accounts.TooManyFails:
        raise HTTPException(429, f"여러 번 틀려서 잠시 막았어요. {accounts.FAIL_MINUTES}분 뒤에 다시 시도해 주세요")
    if token is None:
        raise HTTPException(401, "아이디나 비밀번호가 맞지 않아요")
    response.set_cookie(COOKIE, token, max_age=accounts.SESSION_HOURS * 3600, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https")
    return {"username": body.username}


@app.get("/me")
def me(username: Annotated[str | None, Depends(find_user)]):
    """로그인하지 않았으면 null. 화면이 로그인 창을 띄울지 정할 때 쓴다."""
    return {"username": username}


@app.post("/logout")
def logout(db: Db, request: Request, response: Response):
    db.execute("DELETE FROM sessions WHERE token_hash = %s", (accounts.hash_token(request.cookies.get(COOKIE, "")),))
    db.commit()
    response.delete_cookie(COOKIE)
    return {"username": None}


def check_batch(db: psycopg.Connection, batch: str) -> None:
    if not db.execute("SELECT 1 FROM batches WHERE name = %s", (batch,)).fetchone():
        raise HTTPException(404, f"리뷰 묶음 '{batch}'이 없어요")


def get_current(db: psycopg.Connection, review_id: int) -> dict:
    row = db.execute(f"SELECT {CURRENT} FROM review_current WHERE id = %s", (review_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"리뷰 {review_id}번이 없어요")
    return row


def lock_review(db: psycopg.Connection, review_id: int) -> dict:
    db.execute("SELECT 1 FROM reviews WHERE id = %s FOR UPDATE", (review_id,))   # 같은 리뷰를 동시에 고치면 차례로 처리
    return get_current(db, review_id)


@api.get("/options")
def options(db: Db):
    """화면의 선택 칸에 넣을 값"""
    batches = [r["name"] for r in db.execute("SELECT name FROM batches ORDER BY id DESC")]
    return {"batches": batches, "status": STATUSES, **ALLOWED}


@api.get("/reviews")
def list_reviews(db: Db, batch: str,
                 category: Literal[*CATEGORIES] | None = None,
                 main: Literal[*MAINS] | None = None,
                 action: Literal[*ACTIONS] | None = None,
                 status: Literal[*STATUSES] | None = None,
                 limit: Annotated[int, Query(ge=1, le=100)] = 20,
                 offset: Annotated[int, Query(ge=0)] = 0):
    check_batch(db, batch)
    filters = {k: v for k, v in {"batch": batch, "category": category, "main": main,
                                  "action": action, "status": status}.items() if v}
    where = " AND ".join(f"{k} = %({k})s" for k in filters)
    total = db.execute(f"SELECT count(*) AS n FROM review_current WHERE {where}", filters).fetchone()["n"]
    items = db.execute(f"SELECT {CURRENT} FROM review_current WHERE {where} ORDER BY id LIMIT %(limit)s OFFSET %(offset)s",
                       {**filters, "limit": limit, "offset": offset}).fetchall()
    return {"total": total, "items": items}


@api.get("/reviews/{review_id}")
def get_review(db: Db, review_id: int):
    """current=수정이 반영된 지금 값, ai=AI가 낸 원래 값, corrections=수정 기록"""
    one = lambda sql: db.execute(sql, (review_id,)).fetchone()  # noqa: E731
    return {
        "current": get_current(db, review_id),
        "ai": {"classification": one(f"SELECT prompt_version, {', '.join(CLASS_FIELDS)}, reason FROM classifications WHERE review_id = %s"),
               "action": one("SELECT action, gave_up, reason FROM actions WHERE review_id = %s")},
        "corrections": db.execute("SELECT field, before, after, reason, source, created_at FROM corrections "
                                  "WHERE review_id = %s ORDER BY id", (review_id,)).fetchall(),
        "approval": one("SELECT source, created_at FROM approvals WHERE review_id = %s"),
    }


@api.get("/stats")
def stats(db: Db, batch: str):
    """주간 리포트와 같은 기준: 불만은 식품 리뷰 중에서만 센다."""
    check_batch(db, batch)
    q = lambda sql: db.execute(sql, (batch,)).fetchall()  # noqa: E731
    complaint = "is_food = 'Y' AND has_complaint = 'Y'"
    return {
        **q(f"""SELECT count(*) AS total, count(*) FILTER (WHERE is_food = 'Y') AS food,
                       count(*) FILTER (WHERE {complaint}) AS complaints,
                       count(*) FILTER (WHERE gave_up = 'Y') AS gave_up
                FROM review_current WHERE batch = %s""")[0],
        "by_type": q(f"SELECT main, count(*) AS count FROM review_current WHERE batch = %s AND {complaint} "
                     "GROUP BY main ORDER BY count DESC, main"),
        "by_category": q(f"SELECT category, count(*) AS food, count(*) FILTER (WHERE {complaint}) AS complaints "
                         "FROM review_current WHERE batch = %s AND is_food = 'Y' GROUP BY category ORDER BY food DESC, category"),
        "by_action": q(f"SELECT COALESCE(action, '조치 미정') AS action, count(*) AS count FROM review_current "
                       f"WHERE batch = %s AND {complaint} GROUP BY 1 ORDER BY count DESC, 1"),
        "by_status": q("SELECT status, count(*) AS count FROM review_current WHERE batch = %s GROUP BY status ORDER BY status"),
    }


class Change(BaseModel):
    field: Literal[*ALLOWED]
    before: str | None   # 아직 조치가 정해지지 않은 리뷰는 null
    after: str


class Correction(BaseModel):
    changes: Annotated[list[Change], Field(min_length=1)]
    reason: Text


@api.post("/reviews/{review_id}/corrections", status_code=201)
def add_correction(db: Db, user: User, review_id: int, body: Correction):
    """함께 바뀌어야 하는 칸(식품여부·카테고리·유형 등)은 changes에 한 번에 보낸다."""
    now = lock_review(db, review_id)
    after = dict(now)
    if len({c.field for c in body.changes}) != len(body.changes):
        raise HTTPException(422, "같은 칸을 두 번 고칠 수 없어요")
    for c in body.changes:
        if c.after not in ALLOWED[c.field] or c.after == c.before:
            raise HTTPException(422, f"{c.field}: '{c.after}'(으)로 고칠 수 없어요")
        if now[c.field] != c.before:
            raise HTTPException(409, f"그사이 다른 수정이 저장됐어요(지금 값: {now[c.field]}). 최신 값을 불러온 뒤 다시 확인해 주세요")
        after[c.field] = c.after
    broken = fix_output({k: after[k] for k in CLASS_FIELDS}, "v3")["auto_fixed"]   # AI 결과에 쓰는 규칙을 사람 수정에도 적용
    if broken:
        raise HTTPException(422, f"분류 기준에 맞지 않는 조합이에요: {broken}")
    if after["has_complaint"] == "N" and after["sub"] != "없음":
        raise HTTPException(422, "불만이 없으면 부 불만은 '없음'이어야 해요")
    if {"action", "gave_up"} & {c.field for c in body.changes} and (after["is_food"], after["has_complaint"]) != ("Y", "Y"):
        raise HTTPException(422, "불만이 있는 식품 리뷰에만 조치를 정할 수 있어요")
    with db.cursor() as cur:
        cur.executemany("INSERT INTO corrections (review_id, field, before, after, reason, source) VALUES (%s, %s, %s, %s, %s, %s)",
                        [(review_id, c.field, c.before, c.after, body.reason, user) for c in body.changes])
    saved = get_current(db, review_id)
    db.commit()   # 저장이 확정된 뒤에 성공 응답을 보낸다
    return saved


@api.post("/reviews/{review_id}/approval", status_code=201)
def approve(db: Db, user: User, review_id: int):
    """AI 결과가 맞다고 확인한 기록. 이미 검토한 리뷰는 거절한다."""
    status = lock_review(db, review_id)["status"]
    if status != "미검토":
        raise HTTPException(409, f"이미 검토한 리뷰예요({status}). 새로 불러와 확인해 주세요")
    db.execute("INSERT INTO approvals (review_id, source) VALUES (%s, %s)", (review_id, user))
    saved = get_current(db, review_id)
    db.commit()
    return saved


@api.delete("/reviews/{review_id}/approval")
def cancel_approval(db: Db, review_id: int):
    """잘못 누른 승인을 되돌린다."""
    if lock_review(db, review_id)["status"] != "승인":
        raise HTTPException(409, "승인 상태인 리뷰만 되돌릴 수 있어요")
    db.execute("DELETE FROM approvals WHERE review_id = %s", (review_id,))
    saved = get_current(db, review_id)
    db.commit()
    return saved


class Question(BaseModel):
    batch: str
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=300)]


def count_question(db: psycopg.Connection, username: str) -> None:
    db.execute("SELECT pg_advisory_xact_lock(hashtext('questions'))")   # 동시에 물어도 수를 정확히 센다
    today = db.execute("SELECT count(*) FROM questions WHERE asked_at >= "
                       "date_trunc('day', now(), 'Asia/Seoul')").fetchone()[0]
    if today >= QUESTIONS_PER_DAY:
        raise HTTPException(429, f"오늘 받을 수 있는 질문 {QUESTIONS_PER_DAY}개를 모두 썼어요. 내일 다시 물어봐 주세요")
    db.execute("INSERT INTO questions (username) VALUES (%s)", (username,))


@api.post("/ask")
def ask(body: Question, user: User):
    """에이전트가 리뷰를 조회해 답한다. cited는 근거로 든 리뷰의 원문이다."""
    if not asking.acquire(blocking=False):
        raise HTTPException(503, "다른 질문에 답하고 있어요. 잠시 뒤에 다시 물어봐 주세요")
    try:
        with psycopg.connect(DATABASE_URL) as db:   # 답을 기다리는 동안 DB 연결을 잡아 두지 않는다
            check_batch(db, body.batch)
            count_question(db, user)
        answer = agent.ask(body.question, body.batch, DATABASE_URL)
    except agent.AgentError as e:
        raise HTTPException(503, str(e))
    finally:
        asking.release()
    codes = [c for p in answer["points"] for c in p["reviews"]]
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as db:
        cited = db.execute(f"SELECT {CURRENT} FROM review_current WHERE batch = %s AND code = ANY(%s)", (body.batch, codes)).fetchall()
    return {**answer, "cited": {r["code"]: r for r in cited}}


app.include_router(api)


class WebFiles(StaticFiles):
    def file_response(self, *args, **kwargs):
        res = super().file_response(*args, **kwargs)
        res.headers["Cache-Control"] = "no-cache"   # 새로 빌드하면 바로 새 화면이 열리게, 쓰기 전에 바뀌었는지 확인한다
        return res


if WEB.exists():   # 위의 API 주소가 먼저이고, 나머지 주소는 화면 파일로 연결한다
    app.mount("/", WebFiles(directory=WEB, html=True))
