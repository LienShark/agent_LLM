# 檔案： tools/find_best_window.py
import json
from datetime import datetime, timedelta
from langchain.tools import tool
from pydantic import BaseModel, Field

# 導入你現有的工具 (注意，是導入 .py 檔案中的函數本身)
from .search_flights import search_flights
from .search_hotel import search_hotels


class WindowSearchInput(BaseModel):
    destination: str = Field(description="目的地城市，例如 '東京'")
    month: str = Field(description="要搜尋的月份，格式 YYYY-MM")
    duration_nights: int = Field(description="行程晚數，例如 4 (代表五天四夜)")


def get_days_in_month(year, month):
    if month == 12:
        return 31
    return (datetime(year, month + 1, 1) - timedelta(days=1)).day


@tool(args_schema=WindowSearchInput)
def find_cheapest_trip_window(destination: str, month: str, duration_nights: int) -> str:
    """
    (超級工具) 搜尋指定月份中，指定期間 (例如 4 晚) 總成本最低的日期。
    這會執行滑動窗口搜尋，可能需要很長時間。
    """
    print(f"\n--- 執行超級工具： find_cheapest_trip_window ---")
    print(f"搜尋 {destination} 在 {month}，共 {duration_nights} 晚的最低價窗口")

    try:
        year, month_num = map(int, month.split('-'))
        days_in_month = get_days_in_month(year, month_num)

        # 總共要搜尋的起始日期 (例如 31 天 - 4 晚 = 27)
        search_days = days_in_month - duration_nights

    except ValueError:
        return json.dumps({"error": "月份格式錯誤，應為 YYYY-MM"})

    cheapest_option = None
    min_total_cost = float('inf')

    # --- 這就是你說的滑動窗口！ ---
    for i in range(search_days):
        start_day = i + 1
        checkin_date = datetime(year, month_num, start_day)
        checkout_date = checkin_date + timedelta(days=duration_nights)

        checkin_str = checkin_date.strftime("%Y-%m-%d")
        checkout_str = checkout_date.strftime("%Y-%m-%d")

        print(f"\n...正在檢查窗口: {checkin_str} 至 {checkout_str}...")

        try:
            # --- 在 Python 內部直接呼叫 (invoke) 其他工具 ---
            # 1. 搜尋航班 (五天四夜 = return_date 也是 checkout_str)
            flight_input = {"departure_city": "台北", "destination_city": destination, "departure_date": checkin_str,
                            "return_date": checkout_str}
            flight_result_str = search_flights.invoke(flight_input)
            flight_results = json.loads(flight_result_str)

            if "error" in flight_results or not flight_results:
                print(f"  [航班] 在 {checkin_str} 找不到資料，跳過")
                continue

            valid_prices = [f.get("price") for f in flight_results if f.get("price") is not None]
            if not valid_prices:
                print(f"  [航班] 在 {checkin_str} 找不到價格，跳過")
                continue

            cheapest_flight_price = min(valid_prices)
            cheapest_flight_data = next(f for f in flight_results if f.get("price") == cheapest_flight_price)

            # 2. 搜尋飯店
            hotel_input = {"destination": destination, "checkin_date": checkin_str, "checkout_date": checkout_str,
                           "sort_by": "price"}
            hotel_result_str = search_hotels.invoke(hotel_input)
            hotel_results = json.loads(hotel_result_str)

            if "error" in hotel_results or not hotel_results:
                print(f"  [飯店] 在 {checkin_str} 找不到資料，跳過")
                continue

            valid_hotel_prices = [h.get("price") for h in hotel_results if isinstance(h.get("price"), (int, float))]
            if not valid_hotel_prices:
                print(f"  [飯店] 在 {checkin_str} 找不到價格，跳過")
                continue

            cheapest_hotel_price = min(valid_hotel_prices)
            cheapest_hotel_data = next(h for h in hotel_results if h.get("price") == cheapest_hotel_price)

            # 3. 計算總成本
            total_hotel_cost = cheapest_hotel_price * duration_nights
            total_cost = cheapest_flight_price + total_hotel_cost
            print(
                f"  [成本] {checkin_str}: 總價 TWD {total_cost} (航班 {cheapest_flight_price} + 飯店 {total_hotel_cost})")

            # 4. 更新最低價
            if total_cost < min_total_cost:
                min_total_cost = total_cost
                cheapest_option = {
                    "date_range": f"{checkin_str} 至 {checkout_str}",
                    "flight": cheapest_flight_data,
                    "hotel": cheapest_hotel_data,
                    "total_cost": total_cost,
                    "cost_breakdown": f"航班 TWD {cheapest_flight_price} + 飯店 TWD {cheapest_hotel_price} x {duration_nights}晚"
                }

        except Exception as e:
            print(f"  [錯誤] 處理 {checkin_str} 時失敗: {e}")

    if cheapest_option:
        print(f"--- 滑動窗口搜尋完畢！ ---")
        return json.dumps(cheapest_option)
    else:
        print(f"--- 滑動窗口搜尋完畢，但找不到任何有效組合 ---")
        return json.dumps({"error": f"在 {month} 找不到任何有效的 {duration_nights} 晚行程"})