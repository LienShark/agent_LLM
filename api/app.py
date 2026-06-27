"""FastAPI application factory."""

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routers import companion, discussion, health, lodging, manual_attraction, pdf, planning, revision
from api_collaboration import router as collaboration_router
from api_flight_search import router as smart_flight_router
from persistence.user_travel_db import init_user_travel_db

load_dotenv()


# 建立 FastAPI app，集中掛載所有 router、startup hook 與 CORS 設定。
def create_app() -> FastAPI:
    app = FastAPI(title="AI 旅遊規劃 API")

    app.include_router(smart_flight_router)
    app.include_router(collaboration_router)
    app.include_router(health.router)
    app.include_router(planning.router)
    app.include_router(pdf.router)
    app.include_router(lodging.router)
    app.include_router(companion.router)
    app.include_router(discussion.router)
    app.include_router(manual_attraction.router)
    app.include_router(revision.router)

    @app.on_event("startup")
    # 啟動時初始化使用者旅遊記憶資料庫。
    async def _startup_user_db():
        init_user_travel_db()

    # CORS：開發階段先放寬，讓不同 Origin（localhost / 127.0.0.1 / 其他 port）都能呼叫
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app


app = create_app()
