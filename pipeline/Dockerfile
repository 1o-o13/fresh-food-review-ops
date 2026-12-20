FROM apache/airflow:3.4.1-python3.12
# 분류 코드의 패키지가 Airflow 패키지와 섞이지 않게 따로 둔다
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /home/airflow/venv && /home/airflow/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt
RUN curl -fsSL https://claude.ai/install.sh | bash -s 2.1.289
ENV PATH="/home/airflow/.local/bin:${PATH}" DISABLE_AUTOUPDATER=1
