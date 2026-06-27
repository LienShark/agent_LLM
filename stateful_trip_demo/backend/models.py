"""Pydantic models for the state-driven planner demo."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class DemoPlanRequest(BaseModel):
    query: str
    model: Optional[str] = None
    auto_repair: bool = True


class TraceItem(BaseModel):
    step: str
    summary: str = ""
    output: Dict[str, Any] = Field(default_factory=dict)


class DemoPlanningState(BaseModel):
    user_query: str
    trip_brief: Dict[str, Any] = Field(default_factory=dict)
    research_context: Dict[str, Any] = Field(default_factory=dict)
    draft_itinerary: Dict[str, Any] = Field(default_factory=dict)
    review: Dict[str, Any] = Field(default_factory=dict)
    final_itinerary: Dict[str, Any] = Field(default_factory=dict)
    trace: List[TraceItem] = Field(default_factory=list)


class DemoPlanResponse(BaseModel):
    status: str
    state: DemoPlanningState
    message: str = ""
