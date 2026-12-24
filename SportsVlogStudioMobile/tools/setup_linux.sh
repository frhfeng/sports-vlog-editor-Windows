#!/usr/bin/env bash
set -e
sudo apt-get update
sudo apt-get install -y git zip unzip openjdk-17-jdk python3-venv python3-pip libffi-dev libssl-dev \
    liblzma-dev zlib1g-dev libncurses5-dev libncursesw5-dev libreadline-dev libsqlite3-dev \
    libgdbm-dev libbz2-dev libxml2-utils automake autoconf libtool pkg-config
python3 -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple --upgrade pip buildozer cython==0.29.36
cd "$(dirname "$0")/.."
export PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
export PIP_TRUSTED_HOST=pypi.tuna.tsinghua.edu.cn
yes | buildozer android debug
