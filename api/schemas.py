"""Pydantic request/response models for the FastAPI server."""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class PlanRequest(BaseModel):
    query: str
    trip_scope: str = "international"  # domestic | international
    need_hotel: bool = True
    force_skip_flight: bool = False  # 國外也可強制不查機票（少用）
    transport_pref: str = "public"  # public | drive | mixed
    pace: str = "normal"  # relaxed | normal | packed
    dietary_notes: str = ""
    travel_with_kids: bool = False
    travel_with_seniors: bool = False
    #下面這幾行看起來目前還沒有從前端送東西去改他們的值
    wake_style: str = "normal"  # normal | late_start | sleep_in | early_bird
    usable_start: Optional[str] = None
    usable_end: Optional[str] = None
    # 跨次偏好：穩定使用者 ID（前端可存 localStorage）；用於寫入 DB 與相似檢索時排除自己
    client_user_id: Optional[str] = None
    # 是否從 SQLite 檢索相似過往查詢並寫入 peer_traveler_hints（需已累積成功規劃紀錄）
    use_peer_memory: bool = False


class DayItinerary(BaseModel):
    day: int
    title: str
    content: str
    leg_distances: Optional[str] = None  # 相鄰景點間距離摘要（OSRM／直線估算）


class PlanResponse(BaseModel):
    status: str # 呼叫是否成功
    progress: int # 當前進度，主要給前端使用
    itinerary: List[DayItinerary]
    timetables: Optional[List[Dict[str, Any]]] = None
    slot_filling_warnings: Optional[List[Any]] = None # lot filling 時的警告，例如候選景點不足、時間衝突、fallback
    stateful_seed_alignment: Optional[Dict[str, Any]] = None
    flight: Optional[Dict[str, Any]] = None
    outbound_flight: Optional[Dict[str, Any]] = None
    return_flight: Optional[Dict[str, Any]] = None
    flight_options: Optional[List[Dict[str, Any]]] = None  # [{label, flight}, ...] 最便宜/時間最好/航程最短
    return_flight_options: Optional[List[Dict[str, Any]]] = None
    selected_transport: Optional[Dict[str, Any]] = None
    selection_trace: Optional[List[Any]] = None
    hotel: Optional[Dict[str, Any]] = None
    hotel_options: Optional[List[Dict[str, Any]]] = None   # [{label, hotel}, ...] 最便宜/評價最好/CP值最高
    # 向下相容：保留 hotel/hotel_options；新增可擴充到多住宿段的資料模型
    lodging_mode: Optional[str] = None  # single_hotel | multi_hotel | no_hotel
    hotel_segments: Optional[List[Dict[str, Any]]] = None  # [{segment_id, nights, hotel, hotel_options, ...}]
    lodging_summary: Optional[str] = None
    total_cost: Optional[float] = None
    date_range: Optional[str] = None
    cost_breakdown: Optional[str] = None
    message: Optional[str] = None # 給使用者看的訊息，例如「行程規劃完成」或錯誤原因。前端失敗時會顯示 data.message
    trip_scope: str = "international"
    skip_flight: bool = False
    skip_hotel: bool = False


class GuidelinePdfRequest(BaseModel):
    query: str = ""
    plan: Dict[str, Any]


class DiscussRequest(BaseModel):
    day: int
    day_title: str
    day_content: str
    user_message: str
    query: Optional[str] = None
    # 全域行程與偏好（有傳時後端會做多日合併、空天自動補排，並回傳完整 itinerary）
    full_itinerary: Optional[List[DayItinerary]] = None
    trip_scope: str = "international"
    need_hotel: bool = True
    force_skip_flight: bool = False
    transport_pref: str = "public"
    pace: str = "normal"
    dietary_notes: str = ""
    travel_with_kids: bool = False
    travel_with_seniors: bool = False


class UpdatedDay(BaseModel):
    """討論後 LLM 回傳的單日更新內容，用於自動改右側行程"""

    day: int
    title: str
    content: str


class DiscussCandidate(BaseModel):
    """多種排法之一，供使用者勾選後再合併最佳化"""

    id: str
    title: str
    lines: List[str] = Field(default_factory=list)


class DiscussResponse(BaseModel):
    reply: str
    updated_day: Optional[UpdatedDay] = None
    updated_days: Optional[List[UpdatedDay]] = None
    itinerary: Optional[List[DayItinerary]] = None
    rebalance_note: Optional[str] = None
    candidates: Optional[List[DiscussCandidate]] = None


class DiscussGlobalRequest(BaseModel):
    """不依賴「某日」討論區：針對整份行程做大方向修改；可指定若干活動行必須保留，其餘由模型重排。"""

    user_message: str
    full_itinerary: List[DayItinerary]
    keep_titles: List[str] = Field(default_factory=list)
    query: Optional[str] = None
    trip_scope: str = "international"
    need_hotel: bool = True
    force_skip_flight: bool = False
    transport_pref: str = "public"
    pace: str = "normal"
    dietary_notes: str = ""
    travel_with_kids: bool = False
    travel_with_seniors: bool = False


class PlanLodgingRequest(BaseModel):
    """行程定稿後再規劃住宿（先行程、後訂房）。"""

    query: str
    itinerary: List[DayItinerary]
    trip_scope: str = "international"
    need_hotel: bool = True
    force_skip_flight: bool = False
    transport_pref: str = "public"
    pace: str = "normal"
    dietary_notes: str = ""
    travel_with_kids: bool = False
    travel_with_seniors: bool = False
    flight: Optional[Dict[str, Any]] = None


class PlanLodgingResponse(BaseModel):
    status: str
    hotel: Optional[Dict[str, Any]] = None
    hotel_options: Optional[List[Dict[str, Any]]] = None
    hotel_segments: Optional[List[Dict[str, Any]]] = None
    lodging_mode: Optional[str] = None
    lodging_summary: Optional[str] = None
    total_cost: Optional[float] = None
    cost_breakdown: Optional[str] = None
    message: Optional[str] = None


class ChatCompanionTurn(BaseModel):
    role: str
    text: str


class ChatCompanionRequest(BaseModel):
    message: str
    query: Optional[str] = None
    itinerary: Optional[List[DayItinerary]] = None
    history: List[ChatCompanionTurn] = Field(default_factory=list)


class ChatCompanionResponse(BaseModel):
    reply: str


class RegenerateFollowingRequest(BaseModel):
    """修改第 from_day 天（含）以前之定稿內容後，將後續天數依記憶與子 Agent 重排"""

    user_query: str
    from_day: int
    itinerary: List[DayItinerary]
    trip_scope: str = "international"
    need_hotel: bool = True
    force_skip_flight: bool = False
    transport_pref: str = "public"
    pace: str = "normal"
    dietary_notes: str = ""
    travel_with_kids: bool = False
    travel_with_seniors: bool = False


class RegenerateFollowingResponse(BaseModel):
    status: str
    updated_days: List[DayItinerary] = []
    message: Optional[str] = None


class TripAdjustRequest(BaseModel):
    """使用者在已有行程後，用自然語言提出後續調整時的請求格式。"""

    message: str
    query: str = ""
    current_plan: Dict[str, Any]
    preferences: Dict[str, Any] = Field(default_factory=dict)
    history: List[Dict[str, Any]] = Field(default_factory=list)
    scope: str = "global"  # global | day
    day: Optional[int] = None


class DayPatch(BaseModel):
    """某一天的 before/after 修訂差異，供前端顯示並讓使用者確認。"""

    day: int
    before: Dict[str, Any]
    after: Dict[str, Any]
    reason: str = ""


class TripAdjustResponse(BaseModel):
    """AI 產生的修訂提案；前端確認後才會套用到正式行程。"""

    reply: str
    intent: str = "general"
    comparison: Optional[Dict[str, Any]] = None
    change_summary: List[str] = Field(default_factory=list)
    affected_days: List[int] = Field(default_factory=list)
    day_patches: List[DayPatch] = Field(default_factory=list)
    proposed_plan: Optional[Dict[str, Any]] = None
    requires_confirmation: bool = True


class ManualAttractionRequest(BaseModel):
    """AI修改：暫存區手動新增小眾景點，後端用 Google Maps 搜尋補基本 POI metadata。"""

    name: str
    destination: str = ""
    query: str = ""
    category: str = "attraction"
    note: str = ""


class ManualAttractionResponse(BaseModel):
    status: str = "ok"
    found: bool = False
    message: str = ""
    activity: Dict[str, Any]
    candidates: List[Dict[str, Any]] = Field(default_factory=list)
