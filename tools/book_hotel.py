import json
from langchain_core.tools import tool
from pydantic import BaseModel, Field
import logging
import random

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class HotelBookingInput(BaseModel):
    hotel_name: str = Field(description="要預訂的飯店名稱")
    checkin_date: str = Field(description="入住日期，YYYY-MM-DD")
    checkout_date: str = Field(description="退房日期，YYYY-MM-DD")
    guest_name: str = Field(description="住客姓名", default="Demo User")


@tool(args_schema=HotelBookingInput)
def book_hotel(hotel_name: str, checkin_date: str, checkout_date: str, guest_name: str) -> str:
    """
    (虛擬工具) 預訂指定的飯店。
    這是一個 Demo 工具，它會假裝預訂成功，並回傳一個假的預訂 ID。
    """
    logger.info(f"--- 執行 [虛擬預訂飯店] 工具 ---")
    logger.info(f"飯店: {hotel_name}, 日期: {checkin_date} 到 {checkout_date}, 住客: {guest_name}")

    booking_id = f"HOTEL-BOOKING-{random.randint(10000, 99999)}"

    result = {
        "status": "confirmed",
        "booking_id": booking_id,
        "hotel_name": hotel_name,
        "checkin": checkin_date,
        "checkout": checkout_date,
        "guest": guest_name,
        "message": "飯店預訂成功！"
    }

    logger.info(f"--- 預訂結果: {result} ---")
    return json.dumps(result, ensure_ascii=False)