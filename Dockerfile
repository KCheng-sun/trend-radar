# 基础镜像走 DaoCloud 镜像源（国内可达）；若已配置 Docker 镜像加速可改回 python:3.12-slim
FROM docker.m.daocloud.io/library/python:3.12-slim

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple .

ENV TZ=Asia/Shanghai
EXPOSE 8000
VOLUME /app/data

CMD ["python", "-m", "trendradar.main"]
