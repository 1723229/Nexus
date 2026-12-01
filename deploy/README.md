# Nexus 部署

面向 Linux 服务器的一键部署与更新部署。镜像在构建机上构建并推送到私有仓库(Harbor 等),服务器只 pull。所有持久化数据都在 `DATA_ROOT`(默认 `/data/nexus`)下。

## 目录

```text
deploy/
  docker-compose.yml     # 全部服务,镜像来自私有仓库,无 build
  .env.example           # 配置模板;install.sh 据此生成 .env
  nginx/default.conf     # 前端静态文件 + /api /oauth /admin 反代(SSE 不缓冲)
  frontend/Dockerfile    # 前端构建并交给 nginx 托管
  scripts/
    build-push.sh        # 构建机:构建 api、api-migrate、web 并推送
    install.sh           # 新机器一键部署
    update.sh            # 更新部署(含备份、迁移、健康检查、失败回切)
    backup.sh restore.sh # 备份与恢复
    lib.sh               # 公共函数
```

## 数据目录

```text
/data/nexus/
  postgres/    # PostgreSQL 数据
  redis/       # Redis AOF
  minio/       # 对象存储(上传文件)
  workspaces/  # run 工作区,api 与 worker 共享(RUNNER_WORKSPACE_ROOT=/data/workspaces)
  logs/        # 应用日志(LOG_FILE_PATH=/data/logs/app.log)
  backups/     # backup.sh 的输出
  config/      # env.backup、previous_tag、.initialized
```

## 在构建机上构建并推送

```bash
docker login harbor.example.com
REGISTRY=harbor.example.com IMAGE_NAMESPACE=nexus ./deploy/scripts/build-push.sh 0.1.0
```

必须使用固定版本号,脚本拒绝 `latest`,否则 update.sh 无法按 tag 回切。

## 新机器一键部署

服务器需要 Docker 和 compose v2 插件、openssl,并以 root 运行(要创建 `/data/nexus` 并 chown)。

```bash
git clone <repo> && cd FastAPI-boilerplate/deploy
export REGISTRY_USER=... REGISTRY_PASSWORD=...     # 或自行 docker login
./scripts/install.sh --registry harbor.example.com --namespace nexus --tag 0.1.0 \
  --environment staging --url http://10.0.0.5
```

install.sh 依次:生成 `.env` 与随机密钥 → 建数据目录 → pull → 起 postgres、redis、minio → 迁移 → 初始化默认 tier 与首个管理员 → 起全部服务 → 等 `/health/ready`。重复执行时保留已有 `.env`,不会重新生成密钥。

管理员账号是 `ADMIN_USERNAME`,密码在 `deploy/.env` 的 `ADMIN_PASSWORD`。

### staging 与 production

- `staging`:纯 http、IP 或内网可用,`SESSION_SECURE_COOKIES=false`。
- `production`:启动校验器要求 https 的 `FRONTEND_URL`、强 `SECRET_KEY`、非默认数据库密码,并禁用 `CREATE_TABLES_ON_STARTUP`。需要域名和 TLS(在 nginx 或前置网关终止),install.sh 在 URL 不是 https 时会拒绝。

## 更新部署

```bash
./scripts/update.sh 0.1.1
```

顺序:备份 → 记录当前 tag → pull → 迁移 → 重建 → 等待就绪。pull 或迁移失败时旧版本继续服务。健康检查失败时自动切回上一个 tag,但**数据库不会回滚**,因为迁移不保证可逆;旧代码跑不起来时,用脚本打印的备份目录执行 `restore.sh`。

## 备份与恢复

```bash
./scripts/backup.sh            # 数据库 + .env + workspaces + minio,保留最近 BACKUP_KEEP 份(默认 7)
./scripts/backup.sh --db-only
./scripts/restore.sh /data/nexus/backups/20261130-120000
```

`SECRET_KEY` 加密已保存的 provider 凭据,**更换后这些凭据无法解密**。它随 `.env` 一起备份,恢复时只取备份里的 `SECRET_KEY`,其他密码仍用本机的。files 部分在服务运行时拷贝,要完全一致请先停栈。

## 端口与安全

- 对外只有 `HTTP_PORT`(默认 80)。postgres、redis、api 不发布端口;MinIO 控制台只绑 `127.0.0.1:9001`。
- api 只信任 compose 子网(`INTERNAL_SUBNET`)的转发头,`TRUSTED_PROXY_HOPS=1`。
- `deploy/.env` 含全部密钥,已加入 `.gitignore`,权限 600。

## 前置条件与尚未验证的部分

以下内容我没有在真实服务器上跑过,上线前请逐项确认:

1. **迁移基线**:`backend/migrations/versions/` 目前没有任何 revision,`alembic upgrade head` 会报错。必须先在空库上 autogenerate 并提交一个基线 revision,install.sh 才能走通。
2. **ACP 运行时**:镜像里没有 node、npx 和 dsh,默认 provider `dsh` 在容器里无法启动,需要在 Dockerfile 里补运行时或单独做镜像。
3. **MinIO 镜像 tag**(`minio/minio`、`minio/mc`)取自参考项目和记忆,请确认 tag 在你的仓库或 Docker Hub 上存在。
4. 只做过 `bash -n` 语法检查和 `docker compose config`,脚本本身没有实际执行过。
