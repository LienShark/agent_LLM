import json
from langchain_core.tools import tool
from pydantic import BaseModel, Field
import logging
import random

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class FlightBookingInput(BaseModel):
    flight_number: str = Field(description="要預訂的航班號碼，例如 'BR198'")
    date: str = Field(description="航班日期，格式 YYYY-MM-DD")
    passenger_name: str = Field(description="乘客姓名", default="Demo User")


@tool(args_schema=FlightBookingInput)
def book_flight(flight_number: str, date: str, passenger_name: str) -> str:
    """
    (虛擬工具) 預訂指定的航班。
    這是一個 Demo 工具，它會假裝預訂成功，並回傳一個假的訂位代碼。
    """
    logger.info(f"--- 執行 [虛擬預訂航班] 工具 ---")
    logger.info(f"航班: {flight_number}, 日期: {date}, 乘客: {passenger_name}")

    # 模擬 API 延遲
    # import time
    # time.sleep(1)

    # 產生一個假的訂位代碼
    confirmation_code = f"FAKE-{random.randint(1000, 9999)}"

    result = {
        "status": "confirmed",
        "confirmation_code": confirmation_code,
        "flight_number": flight_number,
        "date": date,
        "passenger": passenger_name,
        "message": "航班預訂成功！"
    }

    logger.info(f"--- 預訂結果: {result} ---")
    return json.dumps(result, ensure_ascii=False)