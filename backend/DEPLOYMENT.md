# 生产部署说明

## 最小配置

生产环境复制 `backend/.env.example` 为 `backend/.env`，至少设置：

```env
APP_ENV=production
JWT_SECRET=<至少32字符的随机密钥>
CORS_ORIGINS=https://app.example.com
ALLOWED_HOSTS=app.example.com
TRUSTED_PROXY_IPS=127.0.0.1
DEMO_USER_ENABLED=false
RATE_LIMIT_DISABLED=false
```

随机密钥可使用：

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## 反向代理

应用只应从受信任的反向代理接收 `X-Forwarded-For`。把代理的真实 IP 或网段填入
`TRUSTED_PROXY_IPS`，多个值用逗号分隔；例如 `10.0.0.0/8,127.0.0.1`。

不要在生产环境使用 `*`：

- `CORS_ORIGINS`
- `ALLOWED_HOSTS`
- `TRUSTED_PROXY_IPS`

## 启动检查

后端启动时会在数据库初始化前拒绝不安全的生产配置：

```bash
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8100
```

启动前可运行纯配置验收：

```bash
python production_security_test.py
```

## 数据与扩展

当前版本使用单实例 SQLite WAL；多实例部署前应迁移到共享数据库，并把进程内限流器替换为
Redis 等共享限流器。不要在多实例模式下假设内存限流桶全局一致。
