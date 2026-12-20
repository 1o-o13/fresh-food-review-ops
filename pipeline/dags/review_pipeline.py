"""새 리뷰 파일이 data/inbox에 들어오면 분류 → 조치 제안 → DB 저장까지 한다.

어느 단계에서 멈춰도 화면(http://127.0.0.1:8080)에서 그 단계를 Clear하면 끝낸 리뷰는 건너뛰고 이어서 한다.
"""
from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

PYTHON = "/home/airflow/venv/bin/python"

with DAG(
    "review_pipeline",
    description="새 리뷰 파일 → AI 분류 → 조치 제안 → DB 저장",
    schedule="*/10 * * * *",
    start_date=pendulum.datetime(2026, 12, 1, tz="Asia/Seoul"),
    catchup=False,
    max_active_runs=1,   # Claude 사용량과 결과 파일이 겹치지 않게 한 번에 한 묶음만
    default_args={"cwd": "/opt/project", "append_env": True,
                  "env": {"BATCH": "{{ ti.xcom_pull(task_ids='accept') or '' }}"}},
) as dag:
    # 새 파일이 없으면 99로 끝나고, 이후 단계는 건너뛴다. 마지막 출력 줄(묶음 이름)이 다음 단계로 넘어간다
    accept = BashOperator(task_id="accept", bash_command=f"{PYTHON} src/accept_inbox.py", skip_on_exit_code=99)
    # Claude 단계는 스크립트가 리뷰마다 3번까지 시도한다. 한도·로그인 문제는 다시 해도 같으므로 여기서는 재시도하지 않는다
    classify = BashOperator(
        task_id="classify", execution_timeout=timedelta(hours=2),
        bash_command=f'{PYTHON} src/classify.py --backend claude --model sonnet --prompt v3 --resume --input "data/weekly/$BATCH.csv"')
    suggest = BashOperator(task_id="suggest_action", execution_timeout=timedelta(hours=2),
                           bash_command=f'{PYTHON} src/suggest_action.py --batch "$BATCH"')
    load = BashOperator(task_id="load_db", retries=3, retry_delay=timedelta(minutes=1),
                        bash_command=f'{PYTHON} src/load_db.py --batch "$BATCH"')
    accept >> classify >> suggest >> load
