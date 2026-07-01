# -*- coding: utf-8 -*-
"""
擴展的 PlanningState，支援多 Agent 協作系統
包含 Checklist、進度追蹤、詳細行程等
"""
from pydantic import BaseModel, Field
from typing import List, Dict, Optional
from enum import Enum
from datetime import datetime


class Phase(str, Enum):
    """規劃階段"""
    REQUIREMENT_ANALYSIS = "requirement_analysis"
    PLANNING = "planning"
    SEARCH = "search"
    OPTIMIZATION = "optimization"
    ITINERARY_GENERATION = "itinerary_generation"
    REVIEW = "review"
    COMPLETED = "completed"


class TaskStatus(str, Enum):
    """任務狀態"""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class ChecklistItem(BaseModel):
    """Checklist 項目"""
    task_name: str
    phase: Phase
    status: TaskStatus = TaskStatus.PENDING
    agent_name: Optional[str] = None
    result: Optional[Dict] = None
    error: Optional[str] = None
    timestamp: Optional[datetime] = None


class TimeSlot(BaseModel):
    """時段活動"""
    start_time: str  # "09:00"
    end_time: str    # "11:00"
    activity: str    # "參觀淺草寺"
    location: str    # "淺草寺"
    notes: Optional[str] = None
    booking_link: Optional[str] = None


class DayItinerary(BaseModel):
    """每日行程"""
    day: int
    date: str  # "2025-12-01"
    theme: Optional[str] = None
    time_slots: List[TimeSlot] = []


class AgentExecution(BaseModel):
    """Agent 執行記錄"""
    agent_name: str
    phase: Phase
    input_params: Dict
    output_result: Optional[Dict] = None
    status: TaskStatus = TaskStatus.PENDING
    execution_time: Optional[float] = None
    error: Optional[str] = None
    timestamp: Optional[datetime] = None


class EnhancedPlanningState(BaseModel):
    """擴展的規劃狀態"""
    
    # 基本資訊
    user_query: str
    session_id: Optional[str] = None
    
    # 需求分析結果
    extracted_constraints: Dict = Field(default_factory=dict)
    
    # 階段規劃
    phases: List[Phase] = Field(default_factory=list)
    current_phase: Optional[Phase] = None
    
    # Checklist 進度追蹤
    checklist: List[ChecklistItem] = Field(default_factory=list)
    
    # Agent 執行歷史
    agent_execution_history: List[AgentExecution] = Field(default_factory=list)
    
    # 搜尋結果（按階段分類）
    search_results: Dict[str, List[Dict]] = Field(default_factory=dict)
    
    # 優化結果
    optimization_results: Dict = Field(default_factory=dict)
    selected_option: Optional[Dict] = None
    
    # 詳細行程（每天每時段）
    itinerary: List[DayItinerary] = Field(default_factory=list)
    
    # 訂票連結
    booking_links: Dict[str, str] = Field(default_factory=dict)  # {"flight": "url", "hotel": "url"}
    
    # 對話歷史（用於互動微調）
    dialogue_history: List[Dict] = Field(default_factory=list)
    
    # 最終結果
    final_itinerary: Dict = Field(default_factory=dict)
    
    # 評分（用於優化）
    global_score: Optional[float] = None
    
    def get_checklist_by_phase(self, phase: Phase) -> List[ChecklistItem]:
        """取得指定階段的所有 checklist 項目"""
        return [item for item in self.checklist if item.phase == phase]
    
    def get_progress_percentage(self) -> float:
        """計算整體進度百分比"""
        if not self.checklist:
            return 0.0
        completed = sum(1 for item in self.checklist if item.status == TaskStatus.COMPLETED)
        total = len(self.checklist)
        return (completed / total) * 100
    
    def add_checklist_item(self, task_name: str, phase: Phase, agent_name: Optional[str] = None):
        """新增 checklist 項目"""
        item = ChecklistItem(
            task_name=task_name,
            phase=phase,
            agent_name=agent_name,
            status=TaskStatus.PENDING
        )
        self.checklist.append(item)
        return item
    
    def update_checklist_status(self, task_name: str, status: TaskStatus, result: Optional[Dict] = None, error: Optional[str] = None):
        """更新 checklist 項目狀態"""
        for item in self.checklist:
            if item.task_name == task_name:
                item.status = status
                item.result = result
                item.error = error
                item.timestamp = datetime.now()
                break
    
    def add_agent_execution(self, agent_name: str, phase: Phase, input_params: Dict, 
                          output_result: Optional[Dict] = None, status: TaskStatus = TaskStatus.COMPLETED,
                          error: Optional[str] = None, execution_time: Optional[float] = None):
        """記錄 Agent 執行"""
        execution = AgentExecution(
            agent_name=agent_name,
            phase=phase,
            input_params=input_params,
            output_result=output_result,
            status=status,
            error=error,
            execution_time=execution_time,
            timestamp=datetime.now()
        )
        self.agent_execution_history.append(execution)
        return execution
    
    def add_dialogue(self, role: str, content: str, metadata: Optional[Dict] = None):
        """新增對話記錄"""
        dialogue_entry = {
            "role": role,  # "user" 或 "assistant"
            "content": content,
            "timestamp": datetime.now().isoformat(),
            "metadata": metadata or {}
        }
        self.dialogue_history.append(dialogue_entry)
    
    def get_current_status_summary(self) -> Dict:
        """取得當前狀態摘要"""
        return {
            "current_phase": self.current_phase,
            "progress_percentage": self.get_progress_percentage(),
            "checklist_summary": {
                "total": len(self.checklist),
                "completed": sum(1 for item in self.checklist if item.status == TaskStatus.COMPLETED),
                "in_progress": sum(1 for item in self.checklist if item.status == TaskStatus.IN_PROGRESS),
                "pending": sum(1 for item in self.checklist if item.status == TaskStatus.PENDING),
                "failed": sum(1 for item in self.checklist if item.status == TaskStatus.FAILED)
            },
            "agents_executed": len(self.agent_execution_history),
            "itinerary_days": len(self.itinerary),
            "booking_links_count": len(self.booking_links)
        }


if __name__ == "__main__":
    # 測試擴展的狀態模型
    state = EnhancedPlanningState(
        user_query="2026年三月我想去東京，幫我找最便宜的五天四夜行程，我對動漫和美食有興趣。"
    )
    
    # 新增一些 checklist 項目
    state.add_checklist_item("需求分析", Phase.REQUIREMENT_ANALYSIS, "RequirementAgent")
    state.add_checklist_item("階段規劃", Phase.PLANNING, "PlanningAgent")
    state.add_checklist_item("航班搜尋", Phase.SEARCH, "FlightAgent")
    state.add_checklist_item("飯店搜尋", Phase.SEARCH, "HotelAgent")
    
    # 更新狀態
    state.update_checklist_status("需求分析", TaskStatus.COMPLETED, {"destination": "東京", "month": "2026-03"})
    state.current_phase = Phase.SEARCH
    
    # 顯示狀態摘要
    print("狀態摘要：")
    print(state.get_current_status_summary())
    print(f"\n進度: {state.get_progress_percentage():.1f}%")
