# 서버에 올리기 (AWS Lightsail)

서버 한 대(메모리 2GB)에 화면·API, DB, HTTPS 접속(Caddy)을 올립니다. 리뷰 분류와 Airflow는 내 PC에서 돌리고 결과만 보냅니다.

| 서버에 있는 것 | 하는 일 |
|---|---|
| `caddy` | 외부에서 들어오는 유일한 문. HTTPS 인증서를 스스로 받고 갱신 |
| `web` | 화면과 API, 질문 에이전트(Claude Code를 API 키로 실행) |
| `db` | PostgreSQL. 외부에서 접속할 수 없음 |

명령은 모두 내 PC의 PowerShell에서, 프로젝트 폴더에서 실행합니다.

## 1. 직접 준비할 것
1. **Claude API 키:** [Claude Console](https://platform.claude.com)에서 크레딧을 충전하고 키를 만듭니다. **월 사용 한도도 함께 정합니다.** 하루 질문 수 제한과 별개로 비용을 막아 주는 마지막 장치입니다.
2. **Lightsail 서버:** 서울 리전, Linux, OS만(Ubuntu 24.04), 2GB 상품. 고정 IP를 붙이고, 네트워크에서 80번과 443번을 엽니다. 22번(SSH)은 내 IP만 허용하는 편이 안전합니다.
3. **주소:** HTTPS에는 도메인이 필요합니다. 무료로 시작하려면 [DuckDNS](https://www.duckdns.org)에 로그인해 이름을 정하고, 그 이름의 IP를 서버의 고정 IP로 바꿉니다(예: `이름.duckdns.org`).
   - 산 도메인으로 바꿀 때는 그 도메인의 A 레코드를 고정 IP로 연결하고, 서버 `.env`의 `SITE_ADDRESS`를 고친 뒤 `docker compose up -d`를 다시 실행합니다.
4. **SSH 설정:** Lightsail에서 받은 키 파일을 `C:\Users\내이름\.ssh`에 두고, 같은 폴더의 `config` 파일에 적습니다.
   ```
   Host fresh-review
     HostName 고정IP
     User ubuntu
     IdentityFile ~/.ssh/받은키.pem
   ```

## 2. 처음 한 번
```powershell
git -c core.autocrlf=false archive -o app.tar HEAD deploy src web requirements.txt data/weekly data/predictions
scp app.tar fresh-review:
ssh fresh-review "mkdir -p app && tar xf app.tar -C app && bash app/deploy/setup.sh"
ssh -t fresh-review "nano app/deploy/.env"      # API 키와 주소 적기 (DB 비밀번호는 이미 채워져 있음)
ssh fresh-review "cd app/deploy && docker compose up -d --build --wait"
ssh fresh-review "cd app/deploy && docker compose exec -T web python src/load_db.py --batch week_batch_300"
ssh -t fresh-review "cd app/deploy && docker compose exec web python src/accounts.py set 아이디"
```

## 3. 그다음부터
**코드를 고쳤을 때** (커밋한 내용만 올라갑니다)
```powershell
git -c core.autocrlf=false archive -o app.tar HEAD deploy src web requirements.txt
scp app.tar fresh-review:
ssh fresh-review "tar xf app.tar -C app && cd app/deploy && docker compose up -d --build --wait"
```

**새 리뷰 묶음을 분류했을 때:** 파일이 서로 맞는지 확인한 뒤 보내고 서버 DB에 넣습니다. 이미 있는 묶음은 덮어쓰지 않습니다.
```powershell
.venv\Scripts\python src\send_batch.py --batch 묶음이름 --server fresh-review
```

**DB 백업** (승인·수정 기록은 서버 DB에만 있습니다)
```powershell
ssh fresh-review "cd app/deploy && docker compose exec -T db pg_dump -U reviews -Fc reviews > backup.dump"
scp fresh-review:app/deploy/backup.dump .
```

**그만 쓸 때:** Lightsail은 서버를 멈춰도 요금이 나옵니다. 백업한 뒤 서버와 고정 IP를 **삭제**합니다.
