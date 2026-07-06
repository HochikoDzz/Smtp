from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from typing import List
import smtplib
import socket
import ssl
import asyncio
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

app = FastAPI(title="SMTP Toolkit API")

# CORS - autorise tous les domaines
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

executor = ThreadPoolExecutor(max_workers=20)

# ==================== MODELES ====================

class SMTPCombo(BaseModel):
    host: str
    port: int
    username: str
    password: str

class CheckResult(BaseModel):
    host: str
    port: int
    username: str
    password: str
    status: str
    message: str
    tls: bool
    response_time_ms: float

class SendRequest(BaseModel):
    servers: List[SMTPCombo]
    from_name: str
    to_email: str
    subject: str
    body: str

# ==================== FONCTIONS ====================

def check_single_smtp(host: str, port: int, username: str, password: str, timeout: int = 10):
    start = datetime.now()
    result = {
        "host": host, "port": port, "username": username, "password": password,
        "status": "failed", "message": "", "tls": False,
        "response_time_ms": 0
    }

    try:
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.close()

        smtp = smtplib.SMTP(host, port, timeout=timeout)
        smtp.ehlo()

        tls = False
        try:
            context = ssl.create_default_context()
            smtp.starttls(context=context)
            smtp.ehlo()
            tls = True
        except:
            pass

        smtp.login(username, password)
        smtp.quit()

        result["status"] = "working"
        result["message"] = f"Auth OK ({'TLS' if tls else 'No TLS'})"
        result["tls"] = tls

    except smtplib.SMTPAuthenticationError as e:
        code = e.smtp_code if hasattr(e, 'smtp_code') else '?'
        result["message"] = f"Auth failed ({code})"
    except socket.timeout:
        result["message"] = "Timeout"
    except socket.gaierror:
        result["message"] = "DNS not found"
    except Exception as e:
        result["message"] = str(e)[:80]

    result["response_time_ms"] = round((datetime.now() - start).total_seconds() * 1000, 2)
    return result

def send_via_smtp(server: dict, from_name: str, to_email: str, subject: str, body: str):
    try:
        smtp = smtplib.SMTP(server["host"], server["port"], timeout=10)
        smtp.ehlo()
        try:
            context = ssl.create_default_context()
            smtp.starttls(context=context)
            smtp.ehlo()
        except:
            pass

        smtp.login(server["username"], server["password"])

        from_addr = f"{from_name} <{server['username']}>"
        msg = f"From: {from_addr}\nTo: {to_email}\nSubject: {subject}\n\n{body}"

        smtp.sendmail(server["username"], to_email, msg)
        smtp.quit()
        return {"status": "sent", "server": f"{server['host']}:{server['port']}", "error": None}
    except Exception as e:
        return {"status": "failed", "server": f"{server['host']}:{server['port']}", "error": str(e)}

# ==================== ENDPOINTS ====================

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    with open("index.html", "r") as f:
        return f.read()

@app.get("/healthz")
async def healthz():
    return {"status": "ok"}

@app.post("/check", response_model=List[CheckResult])
async def check_batch(file: UploadFile = File(...)):
    content = await file.read()
    lines = content.decode("utf-8", errors="ignore").split("\n")

    combos = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) == 4:
            try:
                combos.append((parts[0].strip(), int(parts[1].strip()), parts[2].strip(), parts[3].strip()))
            except:
                continue

    loop = asyncio.get_event_loop()
    futures = [loop.run_in_executor(executor, check_single_smtp, h, p, u, pw) for h, p, u, pw in combos]
    results = await asyncio.gather(*futures)

    return results

@app.post("/send")
async def send_emails(req: SendRequest):
    loop = asyncio.get_event_loop()
    servers = [s.dict() for s in req.servers]
    futures = [loop.run_in_executor(executor, send_via_smtp, srv, req.from_name, req.to_email, req.subject, req.body) for srv in servers]
    results = await asyncio.gather(*futures)
    return {"results": results}

if __name__ == "__main__":
    import uvicorn
    import os
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
