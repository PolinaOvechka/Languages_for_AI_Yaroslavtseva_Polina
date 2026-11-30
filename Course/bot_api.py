import hmac
import os

from fastapi import FastAPI, Header, HTTPException

from bot import handle_update


app = FastAPI()


@app.post("/telegram")
def telegram(update: dict, x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(503, "Задайте секрет вебхука")
    supplied = x_telegram_bot_api_secret_token or ""
    if not hmac.compare_digest(supplied.encode(), secret.encode()):
        raise HTTPException(403, "Неверный секрет вебхука")
    return handle_update(update) or {}
