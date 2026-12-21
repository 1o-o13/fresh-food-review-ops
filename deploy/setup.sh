#!/bin/bash
# 새 Ubuntu 서버에서 한 번 실행한다: bash app/deploy/setup.sh
set -euo pipefail
cd "$(dirname "$0")"
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 docker-buildx
sudo usermod -aG docker "$USER"
if [ ! -f /swapfile ]; then   # 메모리 2GB로는 화면을 빌드할 때 모자랄 수 있어 디스크 2GB를 보조로 쓴다
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab > /dev/null
fi
if [ ! -f .env ]; then
  (umask 077; sed "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 24)/" .env.example > .env)
fi
echo "준비가 끝났어요. 로그아웃했다가 다시 접속한 뒤 deploy/.env의 빈칸을 채워 주세요."
