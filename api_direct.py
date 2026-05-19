# Выгрузка статистики по определенным аккаунтам агентства и запись данных в локальную папку на компьютере
import os
import json
import uuid
from datetime import datetime, timedelta, date
from time import sleep

import requests
from requests.exceptions import ConnectionError, Timeout, RequestException
from dotenv import load_dotenv


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Не найдена переменная окружения {name}. Проверь .env")
    return value


# НАСТРОЙКИ
path = r"C:\Users\turkova.m\Desktop\Рабочая\stats"
os.makedirs(path, exist_ok=True)

REPORTS_URL = "https://api.direct.yandex.com/json/v5/reports"

# Дата начала / конца
dateS = datetime.strptime("2026-05-01", "%Y-%m-%d").date()
dateE = date.today() - timedelta(days=1)

# Имя итогового файла: WBB_PERF_YD + dateE
filepath = os.path.join(path, "WBB_RWD_PERF_YD_B2B.tsv")

# ENV
load_dotenv()
token = require_env("wbb_direct_token")

# client_login нужен не всегда. Если у тебя НЕ агентский доступ — можешь оставить пустым в .env.
client_login = (os.getenv("client_login") or "").strip()

# HEADERS
headers = {
    "Authorization": f"Bearer {token}",
    "Accept-Language": "en",
    "processingMode": "auto",
    "returnMoneyInMicros": "false",
    "skipReportHeader": "true",
    "skipColumnHeader": "false",
    "skipReportSummary": "true",
}
if client_login:
    headers["Client-Login"] = client_login

# Фиксируем RequestId один раз на весь цикл ожидания отчета.
# Иначе при каждом повторе API будет создавать новый отчет и он может "висеть" бесконечно.
request_id = str(uuid.uuid4())
headers["RequestId"] = request_id

# BODY (как dict)
payload = {
    "params": {
        "SelectionCriteria": {
            "DateFrom": dateS.strftime("%Y-%m-%d"),
            "DateTo": dateE.strftime("%Y-%m-%d"),
        },
        "FieldNames": [
            "Date",
            "ClientLogin",
            "CampaignName",
            "CampaignId",
            "CampaignType",
            "AdGroupId",
            "AdGroupName",
            "AdId",
            "CampaignUrlPath",
            "AdFormat",
            "AdNetworkType",
            "Slot",
            "CriterionType",
            "Gender",
            "Device",
            "Impressions",
            "Clicks",
            "Cost",
        ],
        "ReportName": f"WBB_PERF_YD_{dateS:%Y%m%d}_{uuid.uuid4().hex[:8]}",
        "Page": {"Limit": 10000000},  # 10_000_000 — лучше начать с 100k
        "ReportType": "CUSTOM_REPORT",
        "DateRangeType": "CUSTOM_DATE",
        "Format": "TSV",
        "IncludeVAT": "NO",
    }
}

session = requests.Session()

max_attempts = 120  # чтобы не уйти в бесконечность, если что-то ломается
attempt = 0
req = None

while attempt < max_attempts:
    attempt += 1
    try:
        req = session.post(
            REPORTS_URL,
            json=payload,
            headers=headers,
            timeout=(10, 120),  # connect=10s, read=120s
        )

        req.encoding = "utf-8"
        response_request_id = req.headers.get("RequestId")

        if req.status_code == 200:
            print(f"Отчет создан успешно. RequestId: {request_id}")
            break

        # 201/202 — отчет в очереди / формируется
        if req.status_code in (201, 202):
            retry_in = int(req.headers.get("retryIn", 60))
            state = "поставлен в очередь" if req.status_code == 201 else "формируется"
            print(
                f"Отчет {state}. Повтор через {retry_in} сек. RequestId: {request_id}"
            )
            sleep(retry_in)
            continue

        # ошибки — попробуем достать json, но аккуратно
        err_json = None
        try:
            err_json = req.json()
        except Exception:
            err_json = {"raw_text": req.text[:500]}

        # Неретраибельные ошибки (частые кейсы)
        if isinstance(err_json, dict) and "error" in err_json:
            code = err_json["error"].get("error_code")
            detail = err_json["error"].get("error_detail")
            print(f"Ошибка API. code={code}, detail={detail}, RequestId={request_id}")

            # 8800 — неверный Client-Login
            if code == "8800":
                raise RuntimeError(
                    "Client-Login неверный/несуществующий. Проверь login в .env или убери заголовок."
                )
            # 58 — нет подтвержденного доступа (если вдруг снова вылезет)
            if code == "58":
                raise RuntimeError(
                    "Нет подтвержденного доступа к API (Incomplete registration)."
                )

        # 500/502 и прочие
        print(f"HTTP {req.status_code}. RequestId: {request_id}")
        print("Ответ сервера:", err_json)
        break

    except (ConnectionError, Timeout) as e:
        print(
            f"Проблема сети/таймаут: {e}. Повтор через 30 сек (attempt {attempt}/{max_attempts})"
        )
        sleep(30)
        continue
    except RequestException as e:
        print(f"Ошибка requests: {e}")
        break

else:
    raise RuntimeError("Достигнут лимит попыток. Отчет так и не получен.")

if not req or req.status_code != 200:
    raise RuntimeError("Отчет не получен (status != 200). Файл не будет записан.")

# ====== Запись TSV в нужный файл ======
with open(filepath, "w", encoding="utf-8", newline="") as f:
    f.write(req.text)
print()
print(f"Результат записан в файл: {filepath}")
