"""Single-process, independently authenticated operator console."""
import base64
import re
import struct
import zlib
import unicodedata
import ipaddress
import pyotp
import segno
import hashlib
import json
import os
import secrets
import time
from collections import deque
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Literal
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from pwdlib import PasswordHash
from sqlalchemy import create_engine, text

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
db = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True, hide_parameters=True)
factor_dir = Path(os.environ.get("ADMIN_STATE_DIR", "/factor"))
account_file = factor_dir / "operator.json"
ticket_file = factor_dir / "setup.json"
setup_lock = Lock()


def load_operator():
    name = os.getenv("ADMIN_ID", "")
    password_hash = os.getenv("ADMIN_PASSWORD_HASH", "")
    if account_file.exists():
        if name or password_hash:
            raise RuntimeError("检测到两套后台凭据，请检查配置")
        stored = json.loads(account_file.read_text(encoding="utf8"))
        name, password_hash = stored["id"], stored["hash"]
    elif not name and not password_hash and os.getenv("ADMIN_ALLOW_SETUP") == "1":
        return "", ""
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,32}", name) or not password_hash.startswith("$argon2id$"):
        raise RuntimeError("后台账号配置不完整，拒绝开放初始化")
    return name, password_hash


operator, secret = load_operator()
passwords = PasswordHash.recommended()
cookie = "agenthub_operator"
sessions = {}
attempts = deque()
lock = Lock()
ttl = 4 * 3600
api = APIRouter(prefix="/api/v1")


class Login(BaseModel):
    code: str = Field(default="", max_length=64)
    id: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class Change(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    disabled: bool
    reason: str = Field(default="", max_length=120)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9_-]{3,32}$")
    start: date
    end: date
    kind: Literal["all", "friend", "agent"] = "all"
    reason: str = Field(max_length=120)
    limit: int = Field(default=50, ge=1, le=50, strict=True)
    page: int = Field(default=1, ge=1, le=1000000, strict=True)


def reason(value):
    if not value.strip() or not value.isprintable():
        raise HTTPException(422, "请填写有效原因")
    return value.strip()


@app.exception_handler(RequestValidationError)
async def invalid(req, exc):
    return JSONResponse({"detail": "提交格式有误"}, 422)


@app.middleware("http")
async def guard(request: Request, call_next):
    h = request.headers
    if request.method not in {"GET", "HEAD"}:
        origin = h.get("origin") or h.get("referer")
        expected = os.getenv("ADMIN_ORIGIN") or str(request.base_url).rstrip("/")
        if h.get("sec-fetch-site", "same-origin") != "same-origin":
            return JSONResponse({"detail": "禁止跨来源写入"}, 403)
        if origin:
            parsed = urlsplit(origin)
            if f"{parsed.scheme}://{parsed.netloc}" != expected:
                return JSONResponse({"detail": "来源不匹配"}, 403)
    res = await call_next(request)
    res.headers["Cache-Control"] = "no-store"
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return res


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def auth(request: Request):
    key = digest(request.cookies.get(cookie, ""))
    with lock:
        if sessions.get(key, 0) <= time.monotonic():
            raise HTTPException(401, "请登录运营后台")
    return key


def rows(sql):
    with db.connect() as con:
        return [dict(r) for r in con.execute(text(sql)).mappings()]


BEIJING = timezone(timedelta(hours=8))


def like_pattern(value):
    """Literal search text for ILIKE ... ESCAPE '\' (wildcards stay literal)."""
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def searchable(value, limit=64):
    """Query text validation shared by the new list endpoints."""
    value = value.strip()
    if len(value) > limit or any(ord(ch) < 32 for ch in value):
        raise HTTPException(422, "筛选条件有误")
    return value


def paged(items, page, size, total):
    return {"items": items, "page": page, "size": size, "total": total,
            "pages": (total + size - 1) // size if total else 0}


@api.get("/health")
def health():
    rows("SELECT id FROM account LIMIT 1")
    return {"status": "ok"}


factor_lock = Lock()
pending_factor = {}


def check_attempt():
    now = time.monotonic()
    with lock:
        while attempts and attempts[0] < now - 60:
            attempts.popleft()
        if len(attempts) >= 20:
            raise HTTPException(429, "尝试次数过多，请稍后重试")
        attempts.append(now)


def factor_row(con):
    return con.execute(text("SELECT key_id,last_step,recovery_digest FROM adminfactor WHERE id=1 FOR UPDATE")).mappings().one()


def otp_step(seed, code, last):
    if not (code.isascii() and code.isdigit() and len(code)==6):
        return None
    step = int(time.time()) // 30
    totp = pyotp.TOTP(seed)
    for n in (step, step-1, step+1):
        if n > last and secrets.compare_digest(totp.at(n*30), code):
            return n
    return None


def seed_path(key):
    if len(key)!=32 or any(c not in "0123456789abcdef" for c in key):
        raise HTTPException(503, "验证器配置异常")
    return factor_dir / key


def verify_factor(row, code):
    try:
        seed = seed_path(row["key_id"]).read_text(encoding="ascii")
        return otp_step(seed, code, row["last_step"])
    except (OSError, ValueError):
        raise HTTPException(503, "无法读取验证器配置，请使用恢复码")


def clear_factor(con, action):
    con.execute(text("UPDATE adminfactor SET key_id=NULL,last_step=NULL,recovery_digest=NULL WHERE id=1"))
    audit(con, operator, "security:factor:" + action)


def invalidate_factor_sessions(old=None):
    pending_factor.clear()
    with lock:
        sessions.clear()
    if old:
        try:
            seed_path(old).unlink(missing_ok=True)
        except OSError:
            pass


class Setup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,32}$")
    password: str = Field(min_length=16, max_length=256)
    code: str = Field(min_length=1, max_length=128)


def save_private(path, data, *, once=False):
    import tempfile
    with tempfile.NamedTemporaryFile(dir=factor_dir, mode="w", delete=False) as tmp:
        json.dump(data, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        if once:
            # Atomic create without overwriting another successful setup.
            os.link(tmp.name, path)
        else:
            os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def issue_setup_code():
    if operator or account_file.exists():
        raise SystemExit("后台已配置，无法生成初始化码")
    code = secrets.token_urlsafe(32)
    save_private(ticket_file, {"digest": digest(code), "expires": time.time() + 900})
    return code


@api.get("/setup")
def setup_status():
    return {"required": not operator and not account_file.exists()}


@api.post("/setup")
def setup(data: Setup):
    global operator, secret
    with setup_lock:
        if operator or account_file.exists():
            raise HTTPException(409, "后台已配置，请登录")
        check_attempt()
        ticket = json.loads(ticket_file.read_text()) if ticket_file.exists() else {}
        if ticket.get("expires", 0) <= time.time() or not secrets.compare_digest(
                ticket.get("digest", ""), digest(data.code)):
            raise HTTPException(403, "初始化码无效或已过期，请在部署端重新生成")
        if not data.password.strip() or data.password == data.code:
            raise HTTPException(422, "请设置独立密码")
        hashed = passwords.hash(data.password)
        try:
            save_private(account_file, {"id": data.id, "hash": hashed}, once=True)
        except FileExistsError:
            raise HTTPException(409, "后台已配置，请登录")
        operator, secret = data.id, hashed
        ticket_file.unlink(missing_ok=True)
        return {"created": True}


@api.post("/login")
def login(data: Login, response: Response):
    check_attempt()
    if not secret or not passwords.verify(data.password, secret) or data.id != operator:
        raise HTTPException(401, "后台账号或密码错误")
    code = data.code.strip()
    with factor_lock:
        recovered = None
        with db.begin() as con:
            row = factor_row(con)
            if row["key_id"]:
                if not code:
                    raise HTTPException(401, "请填写验证器动态码或一次性恢复码",
                                        headers={"X-Factor-Required": "1"})
                if secrets.compare_digest(digest(code), row["recovery_digest"]):
                    clear_factor(con, "recovered")
                    recovered = row["key_id"]
                else:
                    step = verify_factor(row, code)
                    if step is None:
                        raise HTTPException(401, "动态码无效或已使用，请等待下一组验证码")
                    con.execute(text("UPDATE adminfactor SET last_step=:step WHERE id=1"), {"step":step})
            elif code:
                raise HTTPException(401, "当前未绑定验证器，请清空验证码")
        if recovered:
            invalidate_factor_sessions(recovered)
        token = secrets.token_urlsafe(32)
        now = time.monotonic()
        with lock:
            for key in list(sessions):
                if sessions[key] <= now:
                    del sessions[key]
            sessions[digest(token)] = now + ttl
    response.set_cookie(cookie, token, max_age=ttl, path="/api/v1", httponly=True,
                        secure=os.getenv("COOKIE_SECURE") == "1", samesite="strict")
    return {"id": operator, "is_admin": True, "recovered": bool(recovered)}


@api.post("/logout")
def logout(response: Response, key=Depends(auth)):
    with lock:
        sessions.pop(key, None)
    response.delete_cookie(cookie, path="/api/v1")
    return {"ok": True}


@api.get("/me")
def me(key=Depends(auth)):
    return {"id": operator, "is_admin": True}


admin = APIRouter(prefix="/admin", dependencies=[Depends(auth)])


class Settings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    registration_open: bool
    announcement: str = Field(max_length=500)


class Revoke(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    reason: str = Field(min_length=1, max_length=120)


def audit(con, target, action):
    con.execute(text("INSERT INTO adminevent(actor,target,action,created_at) "
                     "VALUES (:actor,:target,:action,:created)"),
                dict(actor=operator, target=target, action=action, created=datetime.now(UTC)))


class OpsPolicy(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    ai_turns: int = Field(ge=0,le=20)
    ai_chars: int = Field(ge=1,le=32000)
    ai_seconds: int = Field(ge=1,le=120)
    retry_seconds: int = Field(ge=1,le=604800)
    offline_seconds: int = Field(ge=1,le=604800)
    upload_rate: int = Field(ge=0, le=1000000)
    login_days: int = Field(ge=0, le=36500)
    request_days: int = Field(ge=0, le=36500)
    backup_hour: int = Field(ge=0, le=23)
    backup_minute: int = Field(ge=0, le=59)
    keep_days: int = Field(ge=1, le=3650)
    drill_day: int = Field(ge=0, le=6)
    version: int = Field(gt=0)


@admin.get("/ops-policy")
def operations_policy():
    row = rows("SELECT * FROM opspolicy WHERE id=1")[0]
    return {k:row[k] for k in OpsPolicy.model_fields}


@admin.post("/ops-policy")
def update_operations(data: OpsPolicy):
    with db.begin() as con:
        old = con.execute(text("SELECT * FROM opspolicy WHERE id=1 FOR UPDATE")).mappings().one()
        if old["version"] != data.version:
            raise HTTPException(409,"策略已更新，请刷新")
        changes = [f"{k}={v}" for k,v in data.model_dump().items() if old[k] != v]
        if changes:
            con.execute(text("""UPDATE opspolicy SET version=version+1,ai_turns=:ai_turns,ai_chars=:ai_chars,ai_seconds=:ai_seconds,retry_seconds=:retry_seconds,offline_seconds=:offline_seconds,upload_rate=:upload_rate,
                login_days=:login_days,request_days=:request_days,backup_hour=:backup_hour,
                backup_minute=:backup_minute,keep_days=:keep_days,drill_day=:drill_day WHERE id=1"""),data.model_dump())
            audit(con,"platform","settings:operations:"+",".join(changes))
    return operations_policy()


@admin.get("/login-events")
def login_events(q: str = Query("",max_length=64), result: Literal["all","success","failure"]="all",
                 page: int = Query(1,ge=1,le=1000000)):
    with db.connect() as con:
        events = con.execute(text("""
            SELECT account_id,source_ip,success,method,reason,occurred_at
            FROM loginevent WHERE (:q='' OR account_id=:q OR source_ip=:q)
              AND (:result='all' OR success=(:result='success'))
            ORDER BY occurred_at DESC,id DESC LIMIT 16 OFFSET :offset
        """),dict(q=q.strip(),result=result,offset=(page-1)*15))
        return [dict(row) for row in events.mappings()]


@admin.get("/files")
def attachments(q: str = Query("",max_length=128), page: int = Query(1,ge=1,le=1000000)):
    with db.connect() as con:
        where = """ FROM ops_files WHERE strpos(lower(name),lower(:q))>0
                    OR strpos(lower(owner),lower(:q))>0 OR id=:q """
        params = {"q":q.strip(),"offset":(page-1)*15}
        total = con.execute(text("SELECT count(*)"+where),params).scalar_one()
        items = con.execute(text("SELECT *"+where+" ORDER BY uploaded DESC,id LIMIT 15 OFFSET :offset"),params)
        return dict(total=total,items=[dict(r) for r in items.mappings()])


@admin.post("/files/{fid}/purge")
def purge_file(fid: str, data: Revoke):
    why = reason(data.reason)
    with db.begin() as con:
        row = con.execute(text("SELECT owner,bytes FROM ops_files WHERE id=:id"),{"id":fid}).first()
        if not row or not con.execute(text("SELECT ops_purge_file(:id)"),{"id":fid}).scalar_one():
            raise HTTPException(404,"附件已不存在")
        audit(con,row.owner,f"storage:purge:{fid}:{row.bytes}:{why}")
    return {"released":row.bytes}


@admin.get("/jobs")
def list_jobs():
    return rows("SELECT id,kind,state,created,finished,summary,schedule FROM opsjob ORDER BY id DESC LIMIT 30")


@admin.post("/jobs/{kind}")
def start_job(kind: Literal["backup","drill"]):
    with db.begin() as con:
        job = con.execute(text("INSERT INTO opsjob(kind) VALUES(:kind) ON CONFLICT DO NOTHING RETURNING id"),
                          {"kind":kind}).scalar_one_or_none()
        if not job:
            raise HTTPException(409,"同类任务正在排队或执行")
        audit(con,"platform",f"settings:manual:{kind}:{job}")
    return {"id":job}


@admin.get("/history")
def announcement_history(page: int = Query(1,ge=1,le=100000)):
    with db.connect() as con:
        return [dict(r) for r in con.execute(text(
            "SELECT * FROM noticehistory ORDER BY id DESC LIMIT 16 OFFSET :n"),{"n":(page-1)*15}).mappings()]


@admin.post("/history/{nid}/hide")
def hide_history(nid: int):
    with db.begin() as con:
        if not con.execute(text("UPDATE noticehistory SET visible=false WHERE id=:id AND visible"),
                           {"id":nid}).rowcount:
            raise HTTPException(404,"历史记录不存在或已隐藏")
        audit(con,"platform",f"notification:archive:{nid}")
    return {"ok":True}


@admin.post("/groups/{gid}/warn")
def warn_room(gid: str, data: Revoke):
    why = reason(data.reason)
    with db.begin() as con:
        room = con.execute(text("SELECT owner,name FROM ops_groups WHERE id=:id"),{"id":gid}).first()
        if not room:
            raise HTTPException(404,"群聊不存在")
        con.execute(text("""INSERT INTO notification(title,body,recipient,created_by,created_at)
          VALUES ('群聊违规整改通知',:body,:recipient,:actor,now())"""),
          dict(body=f"请检查群聊「{room.name}」并整改。{why}",recipient=room.owner,actor=operator))
        audit(con,gid,"group:warn:"+why)
    return {"ok":True}


@admin.get("/settings")
def read_settings():
    return rows("SELECT registration_open,announcement FROM platformsettings WHERE id=1")[0]


@admin.post("/settings")
def save_settings(data: Settings):
    if "\x00" in data.announcement:
        raise HTTPException(422, "公告含有无效字符")
    with db.begin() as con:
        before = con.execute(text("SELECT announcement FROM platformsettings WHERE id=1 FOR UPDATE")).scalar_one()
        if data.announcement.strip() and before != data.announcement:
            con.execute(text("INSERT INTO noticehistory(body) VALUES (:body)"),{"body":data.announcement})
        updated = con.execute(text("""
            UPDATE platformsettings SET registration_open=:registration_open,
            announcement=:announcement WHERE id=1 RETURNING registration_open,announcement
        """), data.model_dump()).mappings().one()
        audit(con, "platform", "settings:update")
        return dict(updated)


class FactorProof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(default="", max_length=6)


class FactorConfirm(BaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$")


@admin.get("/factor")
def factor_status():
    return rows("SELECT key_id IS NOT NULL AS enabled FROM adminfactor WHERE id=1")[0]


@admin.post("/factor/start")
def start_factor(data: FactorProof, request: Request):
    check_attempt()
    if not passwords.verify(data.password,secret):
        raise HTTPException(403,"管理员密码错误")
    with factor_lock:
        key = auth(request)
        if factor_status()["enabled"]:
            raise HTTPException(409,"已绑定验证器")
        seed = pyotp.random_base32()
        recovery = secrets.token_hex(16)
        uri = pyotp.TOTP(seed).provisioning_uri(name=operator, issuer_name="AgentHub")
        pending_factor.clear()
        pending_factor[key] = (time.monotonic()+300, seed, digest(recovery))
        return {"qr":segno.make_qr(uri).png_data_uri(scale=5), "recovery":recovery}


@admin.post("/factor/confirm")
def confirm_factor(data: FactorConfirm, request: Request):
    check_attempt()
    with factor_lock:
        key = auth(request)
        pending = pending_factor.get(key)
        if not pending or pending[0] <= time.monotonic():
            pending_factor.pop(key,None)
            raise HTTPException(409,"绑定已过期，请重新开始")
        _, seed, recovery = pending
        step = otp_step(seed,data.code,-1)
        if step is None:
            raise HTTPException(422,"验证码错误，请检查验证器时间")
        kid = secrets.token_hex(16)
        with db.begin() as con:
            if factor_row(con)["key_id"]:
                raise HTTPException(409,"已绑定验证器")
            with os.fdopen(os.open(seed_path(kid),os.O_CREAT|os.O_WRONLY|os.O_EXCL,0o600),"w") as out:
                out.write(seed)
                out.flush()
                os.fsync(out.fileno())
            con.execute(text("UPDATE adminfactor SET key_id=:kid,last_step=:step,recovery_digest=:r WHERE id=1"),
                        dict(kid=kid,step=step,r=recovery))
            audit(con,operator,"security:factor:enabled")
        invalidate_factor_sessions()
    return {"enabled":True}


@admin.post("/factor/disable")
def disable_factor(data: FactorProof, request: Request):
    check_attempt()
    if not passwords.verify(data.password,secret):
        raise HTTPException(403,"管理员密码错误")
    with factor_lock:
        auth(request)
        with db.begin() as con:
            row = factor_row(con)
            if not row["key_id"] or verify_factor(row,data.code) is None:
                raise HTTPException(422,"验证码无效或已使用")
            clear_factor(con,"disabled")
        invalidate_factor_sessions(row["key_id"])
    return {"enabled":False}


class IdentitySettings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    agent_api_base: str = Field(default="", max_length=300)
    site_name: str = Field(min_length=1, max_length=40)
    logo_rgba: str | None = Field(default=None, max_length=49152)
    maintenance: bool
    maintenance_message: str = Field(max_length=300)
    site_version: int = Field(ge=1)


def encode_logo(value):
    # Accept only 96x96 RGBA pixels. Build PNG here, without uploaded metadata.
    if not value:
        return ""
    try:
        pixels = base64.b64decode(value, validate=True)
    except ValueError:
        raise HTTPException(422, "图标格式无效")
    if len(pixels) != 96 * 96 * 4:
        raise HTTPException(422, "图标尺寸无效")

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    raw = b"".join(b"\0" + pixels[i:i+384] for i in range(0, len(pixels), 384))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 96, 96, 8, 6, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return base64.b64encode(png).decode("ascii")


def normalize_agent_base(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    # Only a trusted HTTPS origin and the fixed API prefix belong in shared text.
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?(?:/api/v1)?/?", value):
        raise HTTPException(422, "请输入 HTTPS 站点地址或以 /api/v1 结尾的接口地址，不含凭证、参数或片段")
    url = urlsplit(value)
    host = url.hostname
    if not host or len(host) > 253 or any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in host.split(".")
    ):
        raise HTTPException(422, "接口地址主机名无效")
    try:
        port = url.port
        if port == 0:
            raise ValueError
    except ValueError:
        raise HTTPException(422, "接口地址端口无效") from None
    return "https://" + url.netloc.lower() + "/api/v1"


IDENTITY = "agent_api_base,site_name,logo_png,maintenance,maintenance_message,site_version"


@admin.get("/branding")
def read_identity():
    return rows(f"SELECT {IDENTITY} FROM platformsettings WHERE id=1")[0]


@admin.post("/branding")
def save_identity(data: IdentitySettings):
    name = data.site_name.strip()
    message = data.maintenance_message.strip()
    if not name or not name.isprintable() or any(not (ch.isprintable() or ch == "\n") for ch in message):
        raise HTTPException(422, "请检查站点名称与维护说明")
    with db.begin() as con:
        old = con.execute(text(f"SELECT {IDENTITY} FROM platformsettings WHERE id=1 FOR UPDATE")).mappings().one()
        if old["site_version"] != data.site_version:
            raise HTTPException(409, "站点信息已变化，请刷新后重试")
        values = dict(agent_api_base=normalize_agent_base(data.agent_api_base) if "agent_api_base" in data.model_fields_set else old["agent_api_base"],
                      site_name=name, maintenance=data.maintenance, maintenance_message=message,
                      logo_png=old["logo_png"] if data.logo_rgba is None else encode_logo(data.logo_rgba))
        changes = [k for k,v in values.items() if old[k] != v]
        if not changes:
            return dict(old)
        updated = con.execute(text(f"""
            UPDATE platformsettings SET agent_api_base=:agent_api_base, site_name=:site_name, logo_png=:logo_png,
              maintenance=:maintenance, maintenance_message=:maintenance_message, site_version=site_version+1
            WHERE id=1 RETURNING {IDENTITY}
        """), values).mappings().one()
        if "maintenance" in changes:
            changes.append("on" if data.maintenance else "off")
        audit(con, "platform", "settings:site:" + ",".join(changes))
        return dict(updated)


class Defaults(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    default_quota_mib: int | None = Field(ge=0, le=1048576)
    upload_kib: int = Field(ge=1, le=2**53-1)
    agent_limit: int | None = Field(ge=0, le=2147483647)
    group_users: int = Field(ge=1, le=100)
    group_agents: int = Field(ge=0, le=30)
    cpu_warn: int = Field(ge=1, le=100)
    memory_warn: int = Field(ge=1, le=100)
    disk_warn: int = Field(ge=1, le=100)
    backup_hours: int = Field(ge=1, le=720)
    login_limit: int = Field(ge=1, le=60)
    failure_alert: int = Field(ge=1, le=1000)
    policy_version: int = Field(ge=1)


POLICY = "default_quota_mib,upload_kib,agent_limit,group_users,group_agents,cpu_warn,memory_warn,disk_warn,backup_hours,login_limit,failure_alert,policy_version"


@admin.get("/defaults")
def read_defaults():
    return rows(f"SELECT {POLICY} FROM platformsettings WHERE id=1")[0]


@admin.post("/defaults")
def save_defaults(data: Defaults):
    with db.begin() as con:
        current = con.execute(text(f"SELECT {POLICY} FROM platformsettings WHERE id=1 FOR UPDATE")).mappings().one()
        if current["policy_version"] != data.policy_version:
            raise HTTPException(409, "系统默认值已被修改，请刷新后重新设置")
        changes = [f"{k}:{current[k]}->{v}" for k,v in data.model_dump().items() if current[k] != v]
        if not changes:
            return dict(current)
        result = con.execute(text(f"""
            UPDATE platformsettings SET default_quota_mib=:default_quota_mib, upload_kib=:upload_kib,
              agent_limit=:agent_limit, group_users=:group_users, group_agents=:group_agents,
              cpu_warn=:cpu_warn, memory_warn=:memory_warn, disk_warn=:disk_warn,
              login_limit=:login_limit,failure_alert=:failure_alert,
              backup_hours=:backup_hours, policy_version=policy_version+1 WHERE id=1 RETURNING {POLICY}
        """), data.model_dump()).mappings().one()
        audit(con, "platform", "settings:defaults:" + ",".join(changes))
        return dict(result)


@admin.get("/monitor")
def monitor():
    policy = read_defaults()
    result = {"policy": policy, "database": rows("SELECT pg_database_size(current_database()) AS bytes")[0]["bytes"],
              "sample": None, "stale": True}
    try:
        raw = json.loads(Path("/metrics/snapshot.json").read_text())
        sample = {k: raw[k] for k in ("at","cpu","memory","available","disk","free","backups","latest","size")}
        if not all(type(v) in (int,float) and 0 <= v < 2**63 for v in sample.values()):
            return result
        if not sample["disk"] or not sample["memory"]:
            return result
        result.update(sample=sample, stale=not 0 <= time.time()-sample["at"] <= 180)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return result


@admin.post("/agents/{id}/revoke")
def force_revoke(id: str, data: Revoke):
    why = reason(data.reason)
    with db.begin() as con:
        owner = con.execute(text("SELECT public.ops_revoke_agent(:id)"), {"id": id}).scalar()
        if not owner:
            if not con.execute(text("SELECT id FROM ops_agent WHERE id=:id"), {"id": id}).first():
                raise HTTPException(404, "助手不存在")
            raise HTTPException(409, "该助手无法吊销或令牌已失效")
        audit(con, owner, f"agent:revoke:{id}:{why}")
    return {"ok": True}


@admin.get("/stats")
def stats():
    return rows("""
        SELECT
          (SELECT count(*) FROM account WHERE NOT is_admin) AS users,
          (SELECT count(*) FROM account WHERE disabled AND NOT is_admin) AS suspended,
          (SELECT COALESCE(sum(sessions), 0) FROM ops_login_counts) AS sessions,
          (SELECT count(*) FROM ops_agent WHERE active) AS active_agents,
          (SELECT count(*) FROM ops_agent WHERE active AND last_seen >=
              CURRENT_TIMESTAMP - INTERVAL '24 hours') AS contacted,
          (SELECT count(*) FROM task WHERE created_at >=
              extract(epoch FROM CURRENT_TIMESTAMP) - 86400) AS new_tasks,
          (SELECT count(*) FROM task WHERE status='done') AS completed,
          (SELECT count(*) FROM task) AS tasks,
          (SELECT count(*) FROM appeal WHERE status='pending') AS appeals
    """)[0]


@admin.get("/users/{id}")
def user_detail(id: str):
    with db.connect() as con:
        def records(sql):
            return [dict(r) for r in con.execute(text(sql), {"id": id}).mappings()]

        account = records("SELECT id,name,disabled FROM account WHERE id=:id AND NOT is_admin")
        if not account:
            raise HTTPException(404, "普通账号不存在")
        return {
            **account[0],
            "sessions": records("SELECT COALESCE(sum(sessions),0) AS n FROM ops_login_counts WHERE owner=:id")[0]["n"],
            "conversations": records("""
                SELECT kind, count(DISTINCT CASE WHEN sender=:id THEN recipient ELSE sender END) AS threads,
                       count(*) AS messages, max(created_at) AS latest
                FROM ops_private_messages WHERE sender=:id OR recipient=:id GROUP BY kind
            """),
            "agents": records("SELECT id,owner,last_seen,active FROM ops_agent WHERE owner=:id ORDER BY id"),
            "tasks": records("SELECT id,owner,agent_id,status,created_at,attempts,deadline,expires_at,priority FROM task "
                             "WHERE owner=:id ORDER BY created_at DESC,id DESC"),
            "events": records("SELECT id,actor,target,action,created_at FROM adminevent "
                              "WHERE target=:id ORDER BY id DESC LIMIT 500"),
        }


@admin.get("/users")
def users():
    return rows("SELECT id,name,disabled FROM account WHERE NOT is_admin ORDER BY id")


@admin.get("/agents")
def agents():
    return rows("SELECT id,owner,last_seen,active FROM ops_agent ORDER BY last_seen DESC NULLS LAST")


@admin.get("/tasks")
def tasks():
    return rows("SELECT id,owner,agent_id,status,created_at,attempts,deadline,expires_at,priority FROM task ORDER BY created_at DESC")


@admin.get("/events")
def events():
    return rows("SELECT id,actor,target,action,created_at FROM adminevent ORDER BY id DESC LIMIT 500")


class Freeze(Revoke):
    frozen: bool


@admin.get("/groups")
def groups():
    return rows("SELECT * FROM ops_groups ORDER BY frozen DESC,name,id")


@admin.post("/groups/{id}/freeze")
def freeze_group(id: str, data: Freeze):
    note = reason(data.reason)
    with db.begin() as con:
        current = con.execute(text("SELECT frozen FROM room WHERE id=:id FOR UPDATE"),
                              {"id": id}).scalar_one_or_none()
        if current is None:
            raise HTTPException(404, "群聊不存在")
        if current == data.frozen:
            raise HTTPException(409, "群状态未变化，请刷新")
        con.execute(text("UPDATE room SET frozen=:frozen WHERE id=:id"),
                    dict(id=id, frozen=data.frozen))
        action = "freeze" if data.frozen else "unfreeze"
        audit(con, id, f"group:{action}:{note}")
    return {"id": id, "frozen": data.frozen}


@admin.get("/requests")
def requests_log(
    agent_id: str = "", category: Literal["all","401","unassigned","4xx","5xx","slow"] = "all",
    before: int = 2147483648,
):
    if len(agent_id) > 64 or before < 1 or before > 2147483648:
        raise HTTPException(422, "筛选条件有误")
    with db.connect() as con:
        result = con.execute(text("""
            SELECT * FROM ops_requests WHERE id < :before
            AND (:agent='' OR agent_id=:agent)
            AND (:category='all' OR (:category='401' AND status=401)
                 OR (:category='unassigned' AND status=401 AND agent_id IS NULL)
                 OR (:category='4xx' AND status BETWEEN 400 AND 499)
                 OR (:category='5xx' AND status >=500)
                 OR (:category='slow' AND duration_ms >=1000))
            ORDER BY id DESC LIMIT 21
        """), dict(before=before, agent=agent_id.strip(), category=category)).mappings().all()
    return {"items":[dict(row) for row in result[:20]],"has_more":len(result)>20}


@admin.get("/operations")
def operations():
    # Beijing calendar days, including the current partial day. Leave missing days at zero.
    today = datetime.now(timezone(timedelta(hours=8))).date()
    start = int(datetime.combine(today - timedelta(days=6), datetime.min.time(),
                                 timezone(timedelta(hours=8))).timestamp())
    with db.connect() as con:
        trend = con.execute(text("""
            WITH daily AS (
             SELECT (created_at - :start) / 86400 AS n,count(*) AS calls,
                    count(*) FILTER (WHERE status >=400) AS errors
             FROM ops_requests WHERE created_at >= :start GROUP BY 1
            ), tasks AS (
             SELECT (created_at - :start) / 86400 AS n,count(*) AS created
             FROM task WHERE created_at >= :start GROUP BY 1
            )
            SELECT n,coalesce(calls,0) AS calls,coalesce(errors,0) AS errors,
                   coalesce(created,0) AS tasks
            FROM generate_series(0,6) AS days(n)
            LEFT JOIN daily USING(n) LEFT JOIN tasks USING(n) ORDER BY n
        """), dict(start=start)).mappings().all()
        alerts = con.execute(text("""
            SELECT count(*) AS calls, count(*) FILTER (WHERE status >= 500) AS server_errors,
                   count(*) FILTER (WHERE status=401 AND agent_id IS NULL) AS unknown_401,
                   count(*) FILTER (WHERE status BETWEEN 400 AND 499) AS client_errors,
                   count(*) FILTER (WHERE duration_ms>=1000) AS slow
            FROM ops_requests WHERE created_at >= :start
        """), dict(start=int(time.time())-86400)).mappings().one()
        return {
            "trend": [dict(r, day=today - timedelta(days=6-r["n"])) for r in trend],
            "alerts": dict(alerts),
            "storage": dict(con.execute(text("SELECT * FROM ops_storage")).mappings().one()),
            "agents": [dict(r) for r in con.execute(text("SELECT * FROM ops_agent_state")).mappings()],
            "sessions": {r.owner:r.sessions for r in con.execute(text("SELECT * FROM ops_login_counts"))},
        }


class AuditQuery(BaseModel):
    target: str = Field(default="", max_length=32)
    action: Literal["", "disable", "enable", "logout", "review", "appeal", "agent", "settings", "group", "notification", "storage", "moderation", "security"] = ""
    before: int | None = Field(default=None, gt=0, le=9223372036854775807)


@admin.post("/audit")
def audit_history(query: AuditQuery):
    with db.connect() as con:
        result = con.execute(text("""
            SELECT id,actor,target,action,created_at FROM adminevent
            WHERE (:target='' OR target=:target)
              AND (:action='' OR split_part(action, ':', 1)=:action)
              AND id < :before ORDER BY id DESC LIMIT 16
        """), dict(target=query.target.strip(), action=query.action,
                   before=query.before or 9223372036854775807)).mappings().all()
    return {"items": [dict(r) for r in result[:15]], "has_more": len(result) > 15}


@admin.post("/review")
def review(data: Review):
    why = reason(data.reason)
    if data.start > data.end or data.end == date.max or data.start.year < 1970:
        raise HTTPException(422, "日期范围无效")
    tz = timezone(timedelta(hours=8))
    start = datetime.combine(data.start, datetime.min.time(), tz)
    stop = datetime.combine(data.end + timedelta(days=1), datetime.min.time(), tz)
    with db.begin() as con:
        known = con.execute(text("SELECT id FROM account WHERE id=:id AND NOT is_admin"),
                            {"id": data.id}).first()
        if not known:
            raise HTTPException(404, "普通账号不存在")
        records = con.execute(text("""
            SELECT id,kind,sender,recipient,body,created_at FROM ops_private_messages
            WHERE (sender=:uid OR recipient=:uid)
              AND created_at >= :start AND created_at < :stop
              AND (kind=:kind OR :kind='all')
            ORDER BY created_at DESC, kind, id DESC
            LIMIT :limit OFFSET :offset
        """), dict(uid=data.id, start=start, stop=stop, kind=data.kind,
                   limit=data.limit+1, offset=(data.page-1)*data.limit)).mappings().all()
        action = f"review:{why} [{data.start}..{data.end},{data.kind},p{data.page}]"
        con.execute(text("INSERT INTO adminevent(actor,target,action,created_at) "
                         "VALUES (:actor,:target,:action,:created)"),
                    dict(actor=operator, target=data.id, action=action, created=datetime.now(UTC)))
    return dict(items=[dict(row) for row in records[:data.limit]], page=data.page,
                limit=data.limit, has_more=len(records) > data.limit)


class Decision(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    approve: bool
    reply: str = Field(min_length=1, max_length=500)


@admin.get("/appeals")
def appeals():
    return rows("""
        SELECT a.id,a.user_id,a.body,a.status,a.created_at,a.decided_at,a.reply,a.actor
        FROM appeal a JOIN account u ON u.id=a.user_id
        WHERE NOT u.is_admin
        ORDER BY (a.status='pending') DESC, a.created_at DESC, a.id
    """)


def decide(con, uid, approve, reply, appeal_id=None):
    status = "approved" if approve else "rejected"
    now = datetime.now(UTC)
    sql = """UPDATE appeal SET status=:status,actor=:actor,reply=:reply,decided_at=:now
             WHERE user_id=:uid AND status='pending'"""
    if appeal_id is not None:
        sql += " AND id=:aid"
    sql += " RETURNING id,user_id,body,status,created_at,decided_at,reply,actor"
    changed = con.execute(text(sql), dict(status=status, actor=operator, reply=reply,
                          now=now, uid=uid, aid=appeal_id)).mappings().all()
    for _ in changed:
        con.execute(text("INSERT INTO adminevent(actor,target,action,created_at) "
                         "VALUES (:actor,:target,:action,:created)"),
                    dict(actor=operator, target=uid, action="appeal:" + status, created=now))
    return changed


@admin.post("/appeals/{id}")
def resolve(id: str, data: Decision):
    reply = data.reply.strip()
    if not reply or "\x00" in reply:
        raise HTTPException(422, "请填写复核回复")
    with db.begin() as con:
        # Serialize against manual unblocking on the same account before touching the appeal.
        sql = """SELECT id,disabled FROM account WHERE NOT is_admin
                 AND id=(SELECT user_id FROM appeal WHERE id=:id)"""
        if con.dialect.name == "postgresql":
            sql += " FOR UPDATE"
        account = con.execute(text(sql), dict(id=id)).mappings().first()
        if not account:
            raise HTTPException(404, "未找到申诉")
        if not account["disabled"]:
            raise HTTPException(409, "账号已经解封")
        changed = decide(con, account["id"], data.approve, reply, id)
        if not changed:
            raise HTTPException(409, "该申诉已处理")
        if data.approve:
            con.execute(text("UPDATE account SET disabled=false WHERE id=:uid"),
                        dict(uid=account["id"]))
        return dict(changed[0])


def modify(uid, disabled=None, why=""):
    with db.begin() as con:
        params = {"id": uid, "disabled": disabled}
        suffix = " FOR UPDATE" if con.dialect.name == "postgresql" else ""
        row = con.execute(text("SELECT id,name,disabled,is_admin FROM account WHERE id=:id" + suffix),
                          params).mappings().first()
        if not row:
            raise HTTPException(404, "账号不存在")
        if row["is_admin"]:
            raise HTTPException(403, "禁止操作管理员")
        action = "logout"
        if disabled is not None:
            action = "disable:" + reason(why) if disabled else "enable"
            con.execute(text("UPDATE account SET disabled=:disabled WHERE id=:id"), params)
        if disabled is not False:
            con.execute(text("DELETE FROM loginsession WHERE owner=:id"), params)
        else:
            decide(con, uid, True, "管理员已手动解封，请重新登录。")
        con.execute(text("INSERT INTO adminevent(actor,target,action,created_at) "
                         "VALUES (:actor,:target,:action,:created)"),
                    dict(actor=operator, target=uid, action=action, created=datetime.now(UTC)))
        return dict(id=uid, name=row["name"], disabled=disabled if disabled is not None else row["disabled"])


@admin.post("/users/{id}")
def update(id: str, data: Change):
    return modify(id, data.disabled, data.reason)


@admin.post("/users/{id}/logout")
def revoke(id: str):
    modify(id)
    return {"ok": True}


BEIJING = timezone(timedelta(hours=8))

DASHBOARD_NOTES = {
    "timezone": "按北京时间（UTC+8）自然日统计，日界为 00:00。",
    "partial_today": "今日为截至生成时间的不完整数据，会随时间增长。",
    "registrations": "当日创建的普通账号数；created_at 为空的迁移前老账号不归入任何一天，注册历史保持未知。",
    "active_users": "当日有成功登录、发出用户消息（私聊 + 与助手对话 + 群聊）或创建任务的去重普通账号数；不含管理员，助手消息不计入活跃。登录事件自本次上线开始采集，上线前历史无法回填。",
    "messages": "当日写入的私聊消息 + 用户与助手对话消息 + 群聊消息总数，包含助手发送的消息。",
    "tasks": "按创建时间归入当日的任务总数。",
    "success_rate": "当日创建且当前状态为 done 的任务数 ÷（当前 done + failed）。cancelled 与未完成状态不计入；按创建日归组，终态后变化会回溯修正过去日期；分母为 0 时显示暂无。",
    "logins": "成功登录事件数，不含注册事件；上线前历史未知。",
    "login_failures": "失败登录事件数（凭据错误、账号停用等，上线后才有记录）。",
    "active_agents": "当日有合法请求记录且未归档的助手数。",
    "requests": "Agent 请求日志条数（只含元数据）。",
    "request_errors": "请求 status >= 400 或 code 不为 OK 的条数。",
}

STORAGE_NOTES = [
    "用户与名下助手共享配额。降低配额不删除文件，已有附件仍可下载。",
    "attachment_bytes 是 chatfile 表及其索引/TOAST 占用的总大小；content_bytes 是附件字节内容合计；share 以 content_bytes 为分母。",
    "file_bytes 只统计 chatfile.content 的字节数；助手会话附件同样归属上传者；不含数据库索引与消息文本。",
]

SECURITY_NOTES = [
    "登录事件与失败原因自本版本上线后开始记录；上线前的登录历史显示为未知，不伪造最近登录。",
    "运营后台 operator 使用独立的内存会话（不写入用户登录事件）；这里展示的是普通用户的认证记录与 Agent 请求异常。",
    "失败登录记录只包含提交的账号 handle、时间、方式与原因分类，不保存口令或 token；未知账号的失败尝试也会记录。",
]


class AgentNote(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    reason: str = Field(min_length=1, max_length=120)


class BlockAddress(AgentNote):
    address: str = Field(min_length=2, max_length=45)
    hours: int = Field(ge=1, le=720)


class UnblockAddress(AgentNote):
    address: str = Field(min_length=2, max_length=45)


def canonical_ip(value):
    try:
        if "%" in value:
            raise ValueError()
        addr = ipaddress.ip_address(value.strip())
        return str(getattr(addr,"ipv4_mapped",None) or addr)
    except ValueError:
        raise HTTPException(422, "请输入单个有效 IPv4 或 IPv6 地址")


class ReportDecision(AgentNote):
    decision: Literal["warn", "dismiss", "reply"]


class WordRule(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    phrase: str = Field(min_length=1, max_length=64)


class RuleState(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    enabled: bool


class StorageQuota(AgentNote):
    quota_mib: int | None = Field(ge=-1, le=1048576)
    previous: int | None


class Notice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=100)
    body: str = Field(min_length=1, max_length=1000)
    recipient: str | None = Field(default=None, max_length=32)


def build_router(database, auth):
    router = APIRouter(prefix="/admin", dependencies=[Depends(auth)])

    def pattern(value):
        # ESCAPE '!' keeps %, _ and ! literal without any backslash quoting.
        return "%" + value.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"

    def query_text(value, limit=64):
        value = value.strip()
        if len(value) > limit or any(not ch.isprintable() for ch in value):
            raise HTTPException(422, "筛选条件有误")
        return value

    def reason_text(value):
        note = value.strip()
        if not note or not note.isprintable():
            raise HTTPException(422, "请填写有效原因")
        return note

    def notice_text(value, limit, multiline=False):
        parsed = value.strip()
        if not parsed or len(parsed) > limit:
            raise HTTPException(422, "通知内容有误")
        for ch in parsed:
            if multiline and ch in (chr(10), chr(9)):
                continue
            if not ch.isprintable():
                raise HTTPException(422, "通知内容有误")
        return parsed

    def audit(con, target, action):
        con.execute(text("INSERT INTO adminevent(actor,target,action,created_at) "
                         "VALUES (:actor,:target,:action,:created)"),
                    dict(actor=operator, target=target, action=action, created=datetime.now(UTC)))

    def result_page(page, size, total, items):
        return {"items": items, "page": page, "size": size, "total": total,
                "pages": (total + size - 1) // size if total else 0}

    @router.get("/reports")
    def reports(status: Literal["pending", "warn", "dismiss", "reply", "all"] = "pending",
                page: int = Query(1, ge=1, le=1000000), size: int = Query(15, ge=1, le=50)):
        args = dict(status=status, size=size, offset=(page-1)*size)
        where = " FROM contentreport WHERE (:status='all' OR status=:status)"
        with database.connect() as con:
            total = con.execute(text("SELECT count(*)" + where), args).scalar_one()
            items = con.execute(text("SELECT id,kind,message_id,author,status,created_at,actor,decided_at" +
                                where + " ORDER BY id DESC LIMIT :size OFFSET :offset"), args).mappings().all()
        return result_page(page, size, total, [dict(item) for item in items])

    @router.post("/reports/{rid}/evidence")
    def evidence(rid: int, data: AgentNote):
        why = reason_text(data.reason)
        with database.begin() as con:
            row = con.execute(text("SELECT body,reason,reply,author FROM contentreport WHERE id=:id"),
                              {"id":rid}).mappings().first()
            if not row:
                raise HTTPException(404, "举报不存在")
            audit(con, row["author"], f"moderation:evidence:{rid}:{why}")
            return dict(row)

    @router.post("/reports/{rid}/decision")
    def resolve_report(rid: int, data: ReportDecision):
        reply = reason_text(data.reason)
        now = datetime.now(UTC)
        with database.begin() as con:
            row = con.execute(text("""
                UPDATE contentreport SET status=:decision, actor=:actor, decided_at=:now, reply=:reply
                WHERE id=:id AND status='pending' AND (kind='feedback')=(:decision='reply') RETURNING owner,author,message_id
            """), dict(id=rid, decision=data.decision, actor=operator, now=now, reply=reply)).mappings().first()
            if not row:
                raise HTTPException(409, "举报不存在或已处理，请刷新")
            def notify(uid, title, body):
                con.execute(text("""
                    INSERT INTO notification(title,body,recipient,created_by,created_at)
                    VALUES (:title,:body,:recipient,:actor,:now)
                """), dict(title=title, body=body, recipient=uid, actor=operator, now=now))
            if data.decision == "reply":
                notify(row["owner"], f"意见反馈 #{rid} 回复", reply)
                audit(con, row["author"], f"moderation:reply:{rid}")
                return {"status": "reply"}
            target_type, target = row["author"].split(":", 1)
            if data.decision == "warn":
                if target_type == "agent":
                    target = con.execute(text("SELECT owner FROM ops_agent WHERE id=:id"), {"id":target}).scalar_one()
                subject = "你名下的助手" if target_type == "agent" else "你"
                notify(target, "消息违规警告", f"{subject}发送的消息（编号 {row['message_id']}）经复核违规，请遵守平台规则。")
            result = "已确认违规并提醒责任账号" if data.decision == "warn" else "未认定违规"
            notify(row["owner"], f"举报 #{rid} 处理结果", result + "。 " + reply)
            audit(con, row["author"], f"moderation:{data.decision}:{rid}")
            return {"status": data.decision}

    @router.get("/rules")
    def rules(page: int = Query(1, ge=1, le=1000000), size: int = Query(15, ge=1, le=50)):
        with database.connect() as con:
            total = con.execute(text("SELECT count(*) FROM contentrule")).scalar_one()
            items = con.execute(text("SELECT id,phrase,enabled FROM contentrule ORDER BY id DESC LIMIT :n OFFSET :off"),
                                dict(n=size, off=(page-1)*size)).mappings().all()
        return result_page(page, size, total, [dict(item) for item in items])

    @router.post("/rules")
    def add_rule(data: WordRule):
        phrase = unicodedata.normalize("NFKC", data.phrase).strip().casefold()
        if not phrase or len(phrase)>64 or not phrase.isprintable():
            raise HTTPException(422, "请输入 1 至 64 个有效字符")
        with database.begin() as con:
            rid = con.execute(text("""
                INSERT INTO contentrule(phrase,enabled) VALUES (:p,true)
                ON CONFLICT (phrase) DO NOTHING RETURNING id
            """), {"p":phrase}).scalar_one_or_none()
            if rid is None:
                raise HTTPException(409, "该词已存在，请检查已停用的规则")
            audit(con, "platform", f"moderation:rule:add:{rid}")
            return {"id":rid}

    @router.post("/rules/{rid}")
    def set_rule(rid: int, data: RuleState):
        with database.begin() as con:
            changed = con.execute(text("""
                UPDATE contentrule SET enabled=:enabled WHERE id=:id AND enabled<>:enabled RETURNING id
            """), dict(id=rid, enabled=data.enabled)).first()
            if not changed:
                raise HTTPException(409, "规则不存在或状态已改变")
            audit(con, "platform", f"moderation:rule:{rid}:{'enable' if data.enabled else 'disable'}")
            return {"enabled":data.enabled}

    # ---------------------------------------------------------------- dashboard
    @router.get("/dashboard")
    def dashboard(days: int = Query(7, ge=7, le=90)):
        now = datetime.now(BEIJING)
        start = now.date() - timedelta(days=days - 1)
        with database.connect() as con:
            result = [dict(r) for r in con.execute(text(
                "SELECT * FROM ops_dashboard(:start, :days)"),
                {"start": start, "days": days}).mappings()]
        for row in result:
            terminal = row["done_tasks"] + row["failed_tasks"]
            row["terminal_tasks"] = terminal
            row["success_rate"] = row["done_tasks"] / terminal if terminal else None
        return {"days": days, "today": now.date(), "generated_at": now,
                "timezone": "Asia/Shanghai", "partial_today": True,
                "items": result, "notes": DASHBOARD_NOTES}

    # ---------------------------------------------------------------- users
    @router.get("/paged/users")
    def users_page(q: str = Query("", max_length=64),
                   status: Literal["all", "active", "disabled"] = "all",
                   login: Literal["all", "7d", "30d", "never"] = "all",
                   sort: Literal["id", "name", "created", "last_login"] = "id",
                   order: Literal["asc", "desc"] = "asc",
                   page: int = Query(1, ge=1, le=1000000),
                   size: int = Query(15, ge=5, le=100)):
        q = query_text(q)
        d = order.upper()
        order_sql = {
            "id": "id " + d,
            "name": "lower(name) " + d + ", id",
            "created": "created_at " + d + " NULLS LAST, id " + d,
            "last_login": "last_login " + d + " NULLS LAST, id " + d,
        }[sort]
        cte = """
            WITH last_login AS (
                SELECT account_id, max(occurred_at) AS last_login
                FROM loginevent WHERE success AND method <> 'register' GROUP BY account_id
            ), filtered AS (
                SELECT u.id, u.name, u.disabled, u.created_at, ll.last_login,
                       (ll.last_login IS NOT NULL OR u.created_at IS NOT NULL) AS last_login_known,
                       COALESCE(us.agents, 0) AS agents,
                       COALESCE(us.agents_archived, 0) AS agents_archived,
                       COALESCE(us.tasks, 0) AS tasks,
                       COALESCE(us.private_messages, 0) + COALESCE(us.agent_messages, 0)
                         + COALESCE(us.group_messages, 0) AS messages,
                       COALESCE(us.files, 0) AS files,
                       COALESCE(us.file_bytes, 0) AS file_bytes
                FROM account u
                LEFT JOIN last_login ll ON ll.account_id = u.id
                LEFT JOIN ops_user_usage us ON us.owner = u.id
                WHERE NOT u.is_admin
                  AND (:q = '' OR u.id ILIKE :pattern ESCAPE '!' OR u.name ILIKE :pattern ESCAPE '!')
                  AND (:status = 'all' OR (:status = 'disabled' AND u.disabled)
                       OR (:status = 'active' AND NOT u.disabled))
                  AND (:login = 'all'
                       OR (:login = '7d' AND ll.last_login >= CURRENT_TIMESTAMP - INTERVAL '7 days')
                       OR (:login = '30d' AND ll.last_login >= CURRENT_TIMESTAMP - INTERVAL '30 days')
                       OR (:login = 'never' AND ll.last_login IS NULL))
            )
        """
        params = dict(q=q, pattern=pattern(q), status=status, login=login, size=size,
                      offset=(page - 1) * size)
        with database.connect() as con:
            total = con.execute(text(cte + "SELECT count(*) FROM filtered"), params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                cte + "SELECT * FROM filtered ORDER BY " + order_sql + " LIMIT :size OFFSET :offset"
            ), params).mappings()]
        return result_page(page, size, total, items)

    @router.get("/users/{id}/detail")
    def user_insight(id: str):
        if len(id) > 64 or not id.isprintable():
            raise HTTPException(404, "普通账号不存在")
        with database.connect() as con:
            def records(sql):
                return [dict(r) for r in con.execute(text(sql), {"id": id}).mappings()]

            account = records("""
                SELECT u.id, u.name, u.disabled, u.allow_requests, u.created_at,
                       (SELECT max(le.occurred_at) FROM loginevent le
                         WHERE le.account_id = u.id AND le.success
                           AND le.method <> 'register') AS last_login,
                       EXISTS (SELECT 1 FROM loginevent le WHERE le.account_id = u.id) AS has_login_events
                FROM account u WHERE u.id = :id AND NOT u.is_admin
            """)
            if not account:
                raise HTTPException(404, "普通账号不存在")
            acc = account[0]
            acc["last_login_known"] = acc["last_login"] is not None or acc["created_at"] is not None
            usage_rows = records("SELECT * FROM ops_user_usage WHERE owner = :id")
            usage = usage_rows[0] if usage_rows else {
                "owner": id, "agents": 0, "agents_archived": 0, "tasks": 0, "tasks_done": 0,
                "private_messages": 0, "agent_messages": 0, "group_messages": 0,
                "files": 0, "file_bytes": 0,
            }
            usage["messages"] = (usage["private_messages"] + usage["agent_messages"]
                                 + usage["group_messages"])
            login_stats = records("""
                SELECT count(*) FILTER (WHERE success AND method <> 'register') AS success_logins,
                       count(*) FILTER (WHERE NOT success) AS failed_logins,
                       count(*) FILTER (WHERE NOT success AND occurred_at >= CURRENT_TIMESTAMP
                                                  - INTERVAL '7 days') AS failures_7d,
                       max(occurred_at) FILTER (WHERE success AND method <> 'register') AS last_login,
                       max(occurred_at) FILTER (WHERE NOT success) AS last_failure
                FROM loginevent WHERE account_id = :id
            """)[0]
            return {
                "account": acc,
                "usage": usage,
                "sessions_active": records("SELECT count(*) AS n FROM loginsession WHERE owner = :id "
                                           "AND expires > extract(epoch from current_timestamp)")[0]["n"],
                "login_stats": login_stats,
                "conversations": records("""
                    SELECT kind, count(DISTINCT CASE WHEN sender=:id THEN recipient ELSE sender END) AS threads,
                           count(*) AS messages, max(created_at) AS latest
                    FROM ops_private_messages WHERE sender=:id OR recipient=:id GROUP BY kind
                """),
                "agents": records("""
                    SELECT s.id, s.name, s.owner, o.last_seen, s.paused, s.archived, s.state, o.active
                    FROM ops_agent_state s JOIN ops_agent o ON o.id = s.id
                    WHERE s.owner = :id ORDER BY o.last_seen DESC NULLS LAST, s.id
                """),
                "tasks": records("""
                    SELECT id, owner, agent_id, status, created_at, attempts, deadline,
                           expires_at, priority, group_id, title, terminal_at
                    FROM task WHERE owner = :id ORDER BY created_at DESC, id DESC LIMIT 50
                """),
                "login_events": records("""
                    SELECT occurred_at, success, method, reason FROM loginevent
                    WHERE account_id = :id ORDER BY occurred_at DESC, id DESC LIMIT 30
                """),
                "sessions": records("""
                    SELECT created_at, expires, device FROM loginsession WHERE owner = :id
                    AND expires > extract(epoch from current_timestamp) ORDER BY expires DESC LIMIT 20
                """),
                "appeals": records("""
                    SELECT id, body, status, created_at, decided_at, reply, actor FROM appeal
                    WHERE user_id = :id ORDER BY created_at DESC, id DESC LIMIT 10
                """),
                "notifications": records("""
                    SELECT id, title, body, created_at FROM notification
                    WHERE recipient = :id ORDER BY created_at DESC, id DESC LIMIT 10
                """),
                "events": records("""
                    SELECT id, actor, target, action, created_at FROM adminevent
                    WHERE target = :id ORDER BY id DESC LIMIT 100
                """),
            }

    # ---------------------------------------------------------------- agents
    @router.get("/paged/agents")
    def agents_page(
        q: str = Query("", max_length=64),
        state: Literal["all", "online", "delayed", "manual", "offline", "never",
                       "paused", "revoked", "archived", "suspended"] = "all",
        owner: str = Query("", max_length=32),
        sort: Literal["last_seen", "id", "errors", "requests", "name"] = "last_seen",
        order: Literal["asc", "desc"] = "desc",
        page: int = Query(1, ge=1, le=1000000),
        size: int = Query(15, ge=5, le=100),
    ):
        q = query_text(q)
        owner = query_text(owner, 32)
        d = order.upper()
        order_sql = {
            "last_seen": "last_seen " + d + " NULLS LAST, id " + d,
            "name": "lower(name) " + d + " NULLS LAST, id",
            "errors": "errors_24h " + d + ", id",
            "requests": "requests_24h " + d + ", id",
            "id": "id " + d,
        }[sort]
        cte = """
            WITH stats AS (
                SELECT agent_id, count(*) AS requests_24h,
                       count(*) FILTER (WHERE status >= 400 OR code <> 'OK') AS errors_24h
                FROM ops_requests
                WHERE created_at >= :since AND agent_id IS NOT NULL
                GROUP BY agent_id
            ), base AS (
                SELECT s.id, s.owner, s.owner_name, s.name, o.last_seen, o.active,
                       s.paused, s.archived, s.state, s.scope_count, s.poll_seconds,
                       COALESCE(r.requests_24h, 0) AS requests_24h,
                       COALESCE(r.errors_24h, 0) AS errors_24h
                FROM ops_agent_state s
                JOIN ops_agent o ON o.id = s.id
                LEFT JOIN stats r ON r.agent_id = s.id
                WHERE (:q = '' OR s.id ILIKE :pattern ESCAPE '!' OR s.name ILIKE :pattern ESCAPE '!'
                       OR s.owner ILIKE :pattern ESCAPE '!' OR s.owner_name ILIKE :pattern ESCAPE '!')
                  AND (:state = 'all' OR s.state = :state)
                  AND (:owner = '' OR s.owner = :owner)
            )
        """
        params = dict(q=q, pattern=pattern(q), state=state, owner=owner,
                      since=int(datetime.now(UTC).timestamp()) - 86400,
                      size=size, offset=(page - 1) * size)
        with database.connect() as con:
            total = con.execute(text(cte + "SELECT count(*) FROM base"), params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                cte + "SELECT * FROM base ORDER BY " + order_sql + " LIMIT :size OFFSET :offset"
            ), params).mappings()]
        return result_page(page, size, total, items)

    def set_paused(id, paused, note, action):
        if len(id) > 64 or not id.isprintable():
            raise HTTPException(404, "助手不存在")
        why = reason_text(note)
        with database.begin() as con:
            owner = con.execute(text("SELECT public.ops_set_agent_paused(:id, :paused)"),
                                 {"id": id, "paused": paused}).scalar()
            if not owner:
                current = con.execute(text(
                    "SELECT state, paused, archived FROM ops_agent_state WHERE id = :id"),
                    {"id": id}).mappings().first()
                if not current:
                    raise HTTPException(404, "助手不存在")
                if current["archived"]:
                    raise HTTPException(409, "已归档的助手不可暂停或恢复")
                raise HTTPException(409, "助手已是该状态，请刷新")
            audit(con, owner, "agent:" + action + ":" + id + ":" + why)
        return {"ok": True, "id": id, "paused": paused}

    @router.post("/agents/{id}/pause")
    def pause_agent(id: str, data: AgentNote):
        return set_paused(id, True, data.reason, "pause")

    @router.post("/agents/{id}/resume")
    def resume_agent(id: str, data: AgentNote):
        return set_paused(id, False, data.reason, "resume")

    # ---------------------------------------------------------------- tasks
    @router.get("/paged/tasks")
    def tasks_page(
        q: str = Query("", max_length=64),
        status: Literal["all", "scheduled", "waiting", "pending", "claimed", "running", "blocked", "need_approval",
                        "done", "failed", "cancelled"] = "all",
        owner: str = Query("", max_length=32),
        agent_id: str = Query("", max_length=64),
        sort: Literal["created", "id", "status", "attempts", "deadline"] = "created",
        order: Literal["asc", "desc"] = "desc",
        page: int = Query(1, ge=1, le=1000000),
        size: int = Query(15, ge=5, le=100),
    ):
        q = query_text(q)
        owner = query_text(owner, 32)
        agent_id = query_text(agent_id, 64)
        d = order.upper()
        order_sql = {
            "created": "created_at " + d + ", id " + d,
            "id": "id " + d,
            "status": "status " + d + ", created_at DESC, id DESC",
            "attempts": "attempts " + d + ", created_at DESC, id DESC",
            "deadline": "deadline " + d + " NULLS LAST, id " + d,
        }[sort]
        cte = """
            WITH base AS (
                SELECT t.id, t.owner, u.name AS owner_name, t.agent_id, s.name AS agent_name,
                       t.status, t.created_at, t.attempts, t.deadline, t.expires_at,
                       t.priority, t.group_id, t.title, t.terminal_at
                FROM task t
                LEFT JOIN account u ON u.id = t.owner
                LEFT JOIN ops_agent_state s ON s.id = t.agent_id
                WHERE (:q = '' OR t.id ILIKE :pattern ESCAPE '!' OR t.title ILIKE :pattern ESCAPE '!'
                       OR t.owner ILIKE :pattern ESCAPE '!' OR t.agent_id ILIKE :pattern ESCAPE '!'
                       OR u.name ILIKE :pattern ESCAPE '!' OR s.name ILIKE :pattern ESCAPE '!')
                  AND (:status = 'all' OR t.status = :status)
                  AND (:owner = '' OR t.owner = :owner)
                  AND (:agent_id = '' OR t.agent_id = :agent_id)
            )
        """
        params = dict(q=q, pattern=pattern(q), status=status, owner=owner, agent_id=agent_id,
                      size=size, offset=(page - 1) * size)
        with database.connect() as con:
            total = con.execute(text(cte + "SELECT count(*) FROM base"), params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                cte + "SELECT * FROM base ORDER BY " + order_sql + " LIMIT :size OFFSET :offset"
            ), params).mappings()]
        return result_page(page, size, total, items)

    # ---------------------------------------------------------------- groups
    @router.get("/paged/groups")
    def groups_page(
        q: str = Query("", max_length=64),
        frozen: Literal["all", "frozen", "open"] = "all",
        owner: str = Query("", max_length=32),
        sort: Literal["id", "name", "people", "assistants", "messages"] = "id",
        order: Literal["asc", "desc"] = "asc",
        page: int = Query(1, ge=1, le=1000000),
        size: int = Query(15, ge=5, le=100),
    ):
        q = query_text(q)
        owner = query_text(owner, 32)
        d = order.upper()
        order_sql = {
            "id": "id " + d,
            "name": "lower(name) " + d + " NULLS LAST, id",
            "people": "people " + d + ", id",
            "assistants": "assistants " + d + ", id",
            "messages": "messages " + d + ", id",
        }[sort]
        cte = """
            WITH base AS (
                SELECT g.id, g.name, g.owner, u.name AS owner_name, g.frozen, g.people,
                       g.invited, g.assistants, COALESCE(s.messages, 0) AS messages
                FROM ops_groups g
                LEFT JOIN account u ON u.id = g.owner
                LEFT JOIN ops_group_stats s ON s.group_id = g.id
                WHERE (:q = '' OR g.id ILIKE :pattern ESCAPE '!' OR g.name ILIKE :pattern ESCAPE '!'
                       OR g.owner ILIKE :pattern ESCAPE '!' OR u.name ILIKE :pattern ESCAPE '!')
                  AND (:frozen = 'all' OR (:frozen = 'frozen' AND g.frozen)
                       OR (:frozen = 'open' AND NOT g.frozen))
                  AND (:owner = '' OR g.owner = :owner)
            )
        """
        params = dict(q=q, pattern=pattern(q), frozen=frozen, owner=owner,
                      size=size, offset=(page - 1) * size)
        with database.connect() as con:
            total = con.execute(text(cte + "SELECT count(*) FROM base"), params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                cte + "SELECT * FROM base ORDER BY " + order_sql + " LIMIT :size OFFSET :offset"
            ), params).mappings()]
        return result_page(page, size, total, items)

    # ---------------------------------------------------------------- requests
    @router.get("/paged/requests")
    def requests_page(
        agent_id: str = Query("", max_length=64),
        category: Literal["all", "401", "unassigned", "4xx", "5xx", "slow"] = "all",
        q: str = Query("", max_length=64),
        page: int = Query(1, ge=1, le=1000000),
        size: int = Query(20, ge=5, le=100),
    ):
        agent_id = query_text(agent_id, 64)
        q = query_text(q)
        where = """
            WHERE (:agent = '' OR agent_id = :agent)
              AND (:category = 'all' OR (:category = '401' AND status = 401)
                   OR (:category = 'unassigned' AND status = 401 AND agent_id IS NULL)
                   OR (:category = '4xx' AND status BETWEEN 400 AND 499)
                   OR (:category = '5xx' AND status >= 500)
                   OR (:category = 'slow' AND duration_ms >= 1000))
              AND (:q = '' OR route ILIKE :pattern ESCAPE '!'
                   OR method ILIKE :pattern ESCAPE '!' OR code ILIKE :pattern ESCAPE '!')
        """
        params = dict(agent=agent_id, category=category, q=q, pattern=pattern(q),
                      size=size, offset=(page - 1) * size)
        with database.connect() as con:
            total = con.execute(text("SELECT count(*) FROM ops_requests" + where),
                                params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                "SELECT * FROM ops_requests" + where + " ORDER BY id DESC LIMIT :size OFFSET :offset"
            ), params).mappings()]
        return result_page(page, size, total, items)

    # ---------------------------------------------------------------- audit
    @router.get("/paged/audit")
    def audit_page(
        export: bool = False,
        q: str = Query("", max_length=64),
        target: str = Query("", max_length=32),
        action: Literal["", "disable", "enable", "logout", "review", "appeal", "agent",
                        "settings", "group", "notification", "storage", "moderation", "security"] = "",
        page: int = Query(1, ge=1, le=1000000),
        size: int = Query(15, ge=5, le=100),
    ):
        q = query_text(q)
        target = query_text(target, 32)
        where = """
            WHERE (:target = '' OR target = :target)
              AND (:action = '' OR split_part(action, ':', 1) = :action)
              AND (:q = '' OR actor ILIKE :pattern ESCAPE '!' OR target ILIKE :pattern ESCAPE '!'
                   OR action ILIKE :pattern ESCAPE '!')
        """
        params = dict(q=q, pattern=pattern(q), target=target, action=action,
                      size=size, offset=(page - 1) * size)
        if export:
            import csv, io
            with database.begin() as con:
                records = con.execute(text("SELECT id,actor,target,split_part(action, ':', 1) AS category,created_at FROM adminevent"
                    + where + " ORDER BY id DESC LIMIT 10001"), params).all()
                if len(records)>10000:
                    raise HTTPException(422,"结果超过一万行，请缩小筛选范围")
                output = io.StringIO()
                writer = csv.writer(output)
                writer.writerow(["编号","操作员","对象","类别","时间"])
                for rid,actor,dest,category,stamp in records:
                    writer.writerow([rid,"'"+actor,"'"+dest,"'"+category,stamp.isoformat()])
                audit(con,"platform",f"settings:audit_export:{len(records)}")
            return Response(output.getvalue().encode("utf-8-sig"),media_type="text/csv",
                headers={"Content-Disposition":"attachment; filename=audit.csv","Cache-Control":"no-store"})
        with database.connect() as con:
            total = con.execute(text("SELECT count(*) FROM adminevent" + where),
                                params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                "SELECT id,actor,target,action,created_at FROM adminevent" + where
                + " ORDER BY id DESC LIMIT :size OFFSET :offset"
            ), params).mappings()]
        return result_page(page, size, total, items)

    # ---------------------------------------------------------------- appeals
    @router.get("/paged/appeals")
    def appeals_page(
        q: str = Query("", max_length=64),
        status: Literal["all", "pending", "approved", "rejected"] = "all",
        sort: Literal["priority", "created"] = "priority",
        page: int = Query(1, ge=1, le=1000000),
        size: int = Query(15, ge=5, le=100),
    ):
        q = query_text(q)
        order_sql = ("CASE WHEN status = 'pending' THEN 0 ELSE 1 END, created_at DESC, id DESC"
                     if sort == "priority" else "created_at DESC, id DESC")
        cte = """
            WITH base AS (
                SELECT a.id, a.user_id, u.name AS user_name, a.body, a.status,
                       a.created_at, a.decided_at, a.reply, a.actor
                FROM appeal a JOIN account u ON u.id = a.user_id
                WHERE NOT u.is_admin
                  AND (:status = 'all' OR a.status = :status)
                  AND (:q = '' OR a.user_id ILIKE :pattern ESCAPE '!' OR u.name ILIKE :pattern ESCAPE '!'
                       OR a.body ILIKE :pattern ESCAPE '!')
            )
        """
        params = dict(q=q, pattern=pattern(q), status=status,
                      size=size, offset=(page - 1) * size)
        with database.connect() as con:
            total = con.execute(text(cte + "SELECT count(*) FROM base"), params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                cte + "SELECT * FROM base ORDER BY " + order_sql + " LIMIT :size OFFSET :offset"
            ), params).mappings()]
        return result_page(page, size, total, items)

    # ---------------------------------------------------------------- notices
    @router.get("/notifications")
    def notices_page(
        q: str = Query("", max_length=64),
        scope: Literal["all", "broadcast", "targeted"] = "all",
        page: int = Query(1, ge=1, le=1000000),
        size: int = Query(15, ge=5, le=50),
    ):
        q = query_text(q)
        cte = """
            WITH base AS (
                SELECT n.id, n.title, n.body, n.recipient, u.name AS recipient_name,
                       n.created_by, n.created_at
                FROM notification n LEFT JOIN account u ON u.id = n.recipient
                WHERE (:scope = 'all' OR (:scope = 'broadcast' AND n.recipient IS NULL)
                       OR (:scope = 'targeted' AND n.recipient IS NOT NULL))
                  AND (:q = '' OR n.title ILIKE :pattern ESCAPE '!' OR n.body ILIKE :pattern ESCAPE '!'
                       OR COALESCE(n.recipient, '') ILIKE :pattern ESCAPE '!'
                       OR COALESCE(u.name, '') ILIKE :pattern ESCAPE '!')
            )
        """
        params = dict(q=q, pattern=pattern(q), scope=scope,
                      size=size, offset=(page - 1) * size)
        with database.connect() as con:
            total = con.execute(text(cte + "SELECT count(*) FROM base"), params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                cte + "SELECT * FROM base ORDER BY created_at DESC, id DESC LIMIT :size OFFSET :offset"
            ), params).mappings()]
        return result_page(page, size, total, items)

    @router.post("/notifications")
    def create_notice(data: Notice):
        title = notice_text(data.title, 100)
        body = notice_text(data.body, 1000, multiline=True)
        recipient = None
        if data.recipient is not None:
            recipient = data.recipient.strip()
            if not recipient or not all(ch.isprintable() for ch in recipient) or len(recipient) > 32:
                raise HTTPException(422, "收件人格式有误")
        with database.begin() as con:
            if recipient is not None:
                known = con.execute(text(
                    "SELECT id FROM account WHERE id = :id AND NOT is_admin"),
                    {"id": recipient}).first()
                if not known:
                    raise HTTPException(404, "普通账号不存在")
            row = con.execute(text("""
                INSERT INTO notification(title, body, recipient, created_by, created_at)
                VALUES (:title, :body, :recipient, :by, :created)
                RETURNING id, title, body, recipient, created_by, created_at
            """), dict(title=title, body=body, recipient=recipient,
                        by=operator, created=datetime.now(UTC))).mappings().one()
            scope = recipient or "all"
            audit(con, scope, "notification:create:" + scope + ":" + str(row["id"]))
        return dict(row)

    # ---------------------------------------------------------------- storage
    @router.post("/storage/{owner}/quota")
    def update_quota(owner: str, data: StorageQuota):
        reason = reason_text(data.reason)
        with database.begin() as con:
            row = con.execute(text("""
                SELECT quota_mib FROM account WHERE id=:owner AND NOT is_admin FOR UPDATE
            """), {"owner": owner}).first()
            if not row:
                raise HTTPException(404, "普通账号不存在")
            if row.quota_mib != data.previous:
                raise HTTPException(409, "配额已变更，请刷新后重试")
            if data.quota_mib == row.quota_mib:
                raise HTTPException(409, "配额未改变")
            con.execute(text("UPDATE account SET quota_mib=:quota WHERE id=:owner"),
                        {"owner": owner, "quota": data.quota_mib})
            audit(con, owner, f"storage:quota:{row.quota_mib}->{data.quota_mib}:{reason}")
        return {"owner": owner, "quota_mib": data.quota_mib}

    @router.get("/storage")
    def storage_page(
        q: str = Query("", max_length=64),
        page: int = Query(1, ge=1, le=1000000),
        size: int = Query(15, ge=5, le=100),
    ):
        q = query_text(q)
        cte = """
            WITH base AS (
                SELECT u.owner, a.name, a.quota_mib,
                       NULLIF(COALESCE(a.quota_mib, (SELECT default_quota_mib FROM platformsettings WHERE id=1)), -1) AS effective_mib,
                       COALESCE(u.files, 0) AS files,
                       COALESCE(u.file_bytes, 0) AS file_bytes
                FROM ops_user_usage u JOIN account a ON a.id = u.owner
                WHERE NOT a.is_admin
                  AND (:q = '' OR u.owner ILIKE :pattern ESCAPE '!' OR a.name ILIKE :pattern ESCAPE '!')
            )
        """
        params = dict(q=q, pattern=pattern(q), size=size, offset=(page - 1) * size)
        with database.connect() as con:
            summary = dict(con.execute(text("SELECT * FROM ops_storage")).mappings().one())
            summary["content_bytes"] = con.execute(text(
                "SELECT COALESCE(sum(file_bytes), 0) FROM ops_user_usage")).scalar_one()
            total = con.execute(text(cte + "SELECT count(*) FROM base"), params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                cte + "SELECT * FROM base ORDER BY file_bytes DESC, files DESC, owner ASC "
                + "LIMIT :size OFFSET :offset"
            ), params).mappings()]
        return {**result_page(page, size, total, items), "summary": summary,
                "read_only": False, "notes": STORAGE_NOTES}

    # ---------------------------------------------------------------- security
    @router.get("/ip-blocks")
    def blocked_addresses(page: int = Query(1,ge=1,le=1000000)):
        with database.connect() as con:
            total = con.execute(text("SELECT count(*) FROM ipblock WHERE expires_at>now()")).scalar_one()
            items = con.execute(text("""
                SELECT address,reason,created_at,expires_at FROM ipblock WHERE expires_at>now()
                ORDER BY expires_at,address LIMIT 15 OFFSET :offset
            """), {"offset":(page-1)*15}).mappings().all()
        return result_page(page,15,total,[dict(r) for r in items])

    @router.post("/ip-blocks")
    def block_ip(data: BlockAddress):
        address, why = canonical_ip(data.address), reason_text(data.reason)
        with database.begin() as con:
            expiry = con.execute(text("""
                INSERT INTO ipblock(address,reason,created_at,expires_at)
                VALUES (:ip,:why,now(),now()+:hours * interval '1 hour')
                ON CONFLICT(address) DO UPDATE SET reason=excluded.reason,created_at=now(),
                   expires_at=excluded.expires_at WHERE ipblock.expires_at<=now()
                RETURNING expires_at
            """), dict(ip=address,why=why,hours=data.hours)).scalar_one_or_none()
            if not expiry:
                raise HTTPException(409,"该地址已经封禁")
            audit(con, "platform", f"security:block:{address}:{data.hours}h:{why}")
            return {"address":address,"expires_at":expiry}

    @router.post("/ip-blocks/remove")
    def unblock_ip(data: UnblockAddress):
        address, why = canonical_ip(data.address), reason_text(data.reason)
        with database.begin() as con:
            row = con.execute(text("DELETE FROM ipblock WHERE address=:ip RETURNING address"),
                              {"ip":address}).first()
            if not row:
                raise HTTPException(409,"该地址已解除限制")
            audit(con,"platform",f"security:unblock:{address}:{why}")
            return {"ok":True}

    @router.get("/security")
    def security_page(days: int = Query(7, ge=7, le=30)):
        now = datetime.now(BEIJING)
        start_day = now.date() - timedelta(days=days - 1)
        start_dt = datetime.combine(start_day, datetime.min.time(), BEIJING)
        since_epoch = int(datetime.now(UTC).timestamp()) - 86400
        with database.connect() as con:
            dash = con.execute(text("SELECT * FROM ops_dashboard(:start, :days)"),
                                {"start": start_day, "days": days}).mappings().all()
            trend = [{"day": r["day"], "logins": r["logins"],
                      "failures": r["login_failures"], "requests": r["requests"],
                      "request_errors": r["request_errors"]} for r in dash]
            reasons = [dict(r) for r in con.execute(text("""
                SELECT reason, count(*) AS count FROM loginevent
                WHERE NOT success AND occurred_at >= :start
                GROUP BY reason ORDER BY count DESC, reason
            """), {"start": start_dt}).mappings()]
            top_failed = [dict(r) for r in con.execute(text("""
                SELECT le.account_id AS id, u.name, count(*) AS failures,
                       max(le.occurred_at) AS last_failure
                FROM loginevent le JOIN account u ON u.id = le.account_id
                WHERE NOT le.success AND le.occurred_at >= :start AND NOT u.is_admin
                GROUP BY le.account_id, u.name ORDER BY failures DESC, id LIMIT 10
            """), {"start": start_dt}).mappings()]
            threshold = con.execute(text("SELECT failure_alert FROM platformsettings WHERE id=1")).scalar_one()
            suspicious = [dict(r) for r in con.execute(text("""
                SELECT source_ip, count(*) AS failures, count(distinct account_id) AS accounts,
                       max(occurred_at) AS latest FROM loginevent
                WHERE NOT success AND source_ip IS NOT NULL AND occurred_at>=now()-interval '10 minutes'
                GROUP BY source_ip HAVING count(*)>=:threshold
                ORDER BY failures DESC,latest DESC LIMIT 50
            """), {"threshold":threshold}).mappings()]
            recent_failures = [dict(r) for r in con.execute(text("""
                SELECT occurred_at, account_id, method, reason, source_ip FROM loginevent
                WHERE NOT success ORDER BY occurred_at DESC, id DESC LIMIT 20
            """)).mappings()]
            totals = dict(con.execute(text("""
                SELECT count(*) FILTER (WHERE success AND method <> 'register') AS successful,
                       count(*) FILTER (WHERE NOT success) AS failed,
                       count(DISTINCT account_id) FILTER (WHERE NOT success) AS accounts_with_failures
                FROM loginevent WHERE occurred_at >= :start
            """), {"start": start_dt}).mappings().one())
            alerts = dict(con.execute(text("""
                SELECT count(*) AS calls, count(*) FILTER (WHERE status >= 500) AS server_errors,
                       count(*) FILTER (WHERE status = 401 AND agent_id IS NULL) AS unknown_401,
                       count(*) FILTER (WHERE status BETWEEN 400 AND 499) AS client_errors,
                       count(*) FILTER (WHERE duration_ms >= 1000) AS slow
                FROM ops_requests WHERE created_at >= :start
            """), {"start": since_epoch}).mappings().one())
            active_sessions = con.execute(text(
                "SELECT COALESCE(sum(sessions), 0) FROM ops_login_counts")).scalar_one()
            recent_audit = [dict(r) for r in con.execute(text("""
                SELECT id, actor, target, action, created_at FROM adminevent
                ORDER BY id DESC LIMIT 10
            """)).mappings()]
        denominator = totals["successful"] + totals["failed"]
        totals["failure_rate"] = totals["failed"] / denominator if denominator else None
        return {"days": days, "today": now.date(), "generated_at": now,
                "timezone": "Asia/Shanghai", "partial_today": True,
                "trend": trend, "totals": totals, "reasons": reasons,
                "top_failed": top_failed, "recent_failures": recent_failures,
                "failure_alert": threshold, "suspicious": suspicious,
                "alerts": alerts, "active_sessions": active_sessions,
                "recent_audit": recent_audit, "notes": SECURITY_NOTES}

    # ---------------------------------------------------------------- review queue
    @router.get("/paged/review")
    def review_page(
        user: str = Query("", max_length=32),
        kind: Literal["all", "friend", "agent"] = "all",
        q: str = Query("", max_length=64),
        start: date | None = None,
        end: date | None = None,
        page: int = Query(1, ge=1, le=1000000),
        size: int = Query(15, ge=5, le=50),
    ):
        user = query_text(user, 32)
        q = query_text(q)
        today = datetime.now(BEIJING).date()
        if start is None and end is None:
            end, start = today, today - timedelta(days=6)
        elif start is None or end is None:
            raise HTTPException(422, "请同时提供开始和结束日期")
        if start > end or end == date.max or start.year < 1970:
            raise HTTPException(422, "日期范围无效")
        if (end - start).days > 366:
            raise HTTPException(422, "日期范围不能超过 367 天")
        day_start = datetime.combine(start, datetime.min.time(), BEIJING)
        day_stop = datetime.combine(end + timedelta(days=1), datetime.min.time(), BEIJING)
        where = """
            WHERE created_at >= :day_start AND created_at < :day_stop
              AND (:uid = '' OR sender = :uid OR recipient = :uid)
              AND (:kind = 'all' OR kind = :kind)
              AND (:q = '' OR body ILIKE :pattern ESCAPE '!'
                   OR sender ILIKE :pattern ESCAPE '!' OR recipient ILIKE :pattern ESCAPE '!')
        """
        params = dict(uid=user, kind=kind, q=q, pattern=pattern(q),
                      day_start=day_start, day_stop=day_stop,
                      size=size, offset=(page - 1) * size)
        with database.begin() as con:
            if user:
                known = con.execute(text(
                    "SELECT id FROM account WHERE id = :id AND NOT is_admin"),
                    {"id": user}).first()
                if not known:
                    raise HTTPException(404, "普通账号不存在")
            total = con.execute(text("SELECT count(*) FROM ops_private_messages" + where),
                                params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                "SELECT id, kind, sender, recipient, body, created_at FROM ops_private_messages"
                + where + " ORDER BY created_at DESC, kind, id DESC LIMIT :size OFFSET :offset"
            ), params).mappings()]
            audit(con, user or "review",
                  "review:queue [" + str(start) + ".." + str(end) + "," + kind
                  + ",p" + str(page) + "]")
        return result_page(page, size, total, items)

    @router.post("/paged/review")
    def review_page_audited(data: Review):
        """Paged scoped message review with a required, audited reason (new UI)."""
        why = reason_text(data.reason)
        if data.start > data.end or data.end == date.max or data.start.year < 1970:
            raise HTTPException(422, "日期范围无效")
        if (data.end - data.start).days > 366:
            raise HTTPException(422, "日期范围不能超过 367 天")
        if data.id == "" or not data.id.isprintable():
            raise HTTPException(422, "请填写完整账号")
        day_start = datetime.combine(data.start, datetime.min.time(), BEIJING)
        day_stop = datetime.combine(data.end + timedelta(days=1), datetime.min.time(), BEIJING)
        where = """
            WHERE created_at >= :day_start AND created_at < :day_stop
              AND (sender = :uid OR recipient = :uid)
              AND (:kind = 'all' OR kind = :kind)
        """
        params = dict(uid=data.id, kind=data.kind, day_start=day_start, day_stop=day_stop,
                      size=data.limit, offset=(data.page - 1) * data.limit)
        with database.begin() as con:
            known = con.execute(text(
                "SELECT id FROM account WHERE id = :id AND NOT is_admin"),
                {"id": data.id}).first()
            if not known:
                raise HTTPException(404, "普通账号不存在")
            total = con.execute(text("SELECT count(*) FROM ops_private_messages" + where),
                                params).scalar_one()
            items = [dict(r) for r in con.execute(text(
                "SELECT id, kind, sender, recipient, body, created_at FROM ops_private_messages"
                + where + " ORDER BY created_at DESC, kind, id DESC LIMIT :size OFFSET :offset"
            ), params).mappings()]
            audit(con, data.id, "review:" + why + " [" + str(data.start) + ".." + str(data.end)
                  + "," + data.kind + ",p" + str(data.page) + "]")
        return {**result_page(data.page, data.limit, total, items),
                "limit": data.limit, "has_more": data.page * data.limit < total}

    return router

api.include_router(build_router(db, auth))
api.include_router(admin)
app.include_router(api)
app.mount("/", StaticFiles(directory=Path(__file__).with_name("static"), html=True))


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["setup-code"]:
        print(issue_setup_code())
