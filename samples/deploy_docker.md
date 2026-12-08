# 用 Docker 部署内网服务

镜像构建、端口映射、日志与回滚的备忘。

## 构建与运行

```bash
docker build -t myapp:1.2.0 .
docker run -d --name myapp -p 8080:8080 \
  -e TZ=Asia/Shanghai \
  -v /data/myapp:/data \
  --restart unless-stopped myapp:1.2.0
```

镜像层缓存失效最常见的原因是 `COPY . .` 放在了 `pip install -r requirements.txt` 之前，
导致每次改代码都重新装依赖。先拷 requirements，再拷源码。

## 日志与排障

- `docker logs -f --tail 200 myapp` 看启动报错
- `docker stats` 看内存是否被 OOM killer 干掉（exit code 137）
- 容器内时区不对时，先确认 `TZ` 环境变量，再检查基础镜像有没有 tzdata

## 回滚

镜像 tag 不要用 `latest`，每次发布打版本号；
回滚就是 `docker stop` + `docker run` 回上一个 tag，三十秒内完成。
数据库迁移要能在旧版本代码上兼容，否则回滚会失败。
