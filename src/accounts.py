"""운영 도구 계정. 가입 화면은 없고 관리자가 명령으로 만든다.

실행: python src/accounts.py set 아이디      (새로 만들거나 비밀번호 바꾸기)
      python src/accounts.py remove 아이디
"""
import argparse
import getpass
import hashlib
import hmac
import secrets

import psycopg

SESSION_HOURS = 12
MAX_FAILS, FAIL_MINUTES = 5, 15   # 같은 아이디로 15분 안에 5번 틀리면 잠시 막는다
MIN_PASSWORD, MAX_PASSWORD = 10, 200


class TooManyFails(Exception):
    pass


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=5).hex()}"


NO_USER = hash_password(secrets.token_hex())   # 없는 아이디도 같은 시간이 걸리게 해서 아이디가 있는지 알 수 없게 한다


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def set_password(db: psycopg.Connection, username: str, password: str) -> None:
    user = db.execute("INSERT INTO users (username, password_hash) VALUES (%s, %s) "
                      "ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash RETURNING id",
                      (username, hash_password(password))).fetchone()
    db.execute("DELETE FROM sessions WHERE user_id = %s", user)   # 비밀번호를 바꾸면 열려 있던 로그인을 모두 끊는다


def log_in(db: psycopg.Connection, username: str, password: str) -> str | None:
    """맞으면 새 로그인 토큰, 틀리면 None. DB에는 토큰의 해시만 남긴다."""
    with db.transaction(), db.cursor(row_factory=psycopg.rows.tuple_row) as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (username,))   # 동시에 여러 번 시도해도 횟수를 정확히 센다
        cur.execute("DELETE FROM login_failures WHERE failed_at < now() - make_interval(mins => %s)", (FAIL_MINUTES,))
        cur.execute("DELETE FROM sessions WHERE expires_at < now()")
        if cur.execute("SELECT count(*) FROM login_failures WHERE username = %s", (username,)).fetchone()[0] >= MAX_FAILS:
            raise TooManyFails
        user_id, saved = cur.execute("SELECT id, password_hash FROM users WHERE username = %s",
                                     (username,)).fetchone() or (None, NO_USER)
        if not hmac.compare_digest(hash_password(password, bytes.fromhex(saved.split("$")[0])), saved):
            cur.execute("INSERT INTO login_failures (username) VALUES (%s)", (username,))
            return None
        cur.execute("DELETE FROM login_failures WHERE username = %s", (username,))
        token = secrets.token_urlsafe(32)
        cur.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (%s, %s, now() + make_interval(hours => %s))",
                    (hash_token(token), user_id, SESSION_HOURS))
        return token


if __name__ == "__main__":
    from load_db import DATABASE_URL, create_tables

    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["set", "remove"])
    ap.add_argument("username")
    args = ap.parse_args()
    name = args.username.strip()
    if not 1 <= len(name) <= 50:
        raise SystemExit("아이디는 1~50자로 적어 주세요")
    with psycopg.connect(DATABASE_URL) as conn:
        create_tables(conn)
        conn.commit()   # 비밀번호 입력을 기다리는 동안 테이블을 잠그지 않는다
        if args.command == "remove":
            found = conn.execute("DELETE FROM users WHERE username = %s", (name,)).rowcount
            print("계정을 지웠어요. 검토 기록은 남아 있어요" if found else "그런 아이디가 없어요")
        else:
            first = getpass.getpass("비밀번호(입력해도 화면에 안 보여요): ")
            if not MIN_PASSWORD <= len(first) <= MAX_PASSWORD:
                raise SystemExit(f"비밀번호는 {MIN_PASSWORD}~{MAX_PASSWORD}자로 정해 주세요")
            if first != getpass.getpass("한 번 더: "):
                raise SystemExit("두 비밀번호가 달라요. 저장하지 않았어요")
            set_password(conn, name, first)
            print(f"'{name}' 계정을 저장했어요")
