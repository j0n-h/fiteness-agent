"""本機資料庫：每次比較的設定、狀態、範圍與備註，以及 AI 的設定與報告。影片、骨架與比較結果仍是資料夾裡的檔案。

其他模組只透過 Store 存取，拿到的都是一般的 dict。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import JSON, ForeignKey, String, create_engine, delete, select, update
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

ACTIVE = ("queued", "running")
WHOLE_CLIP = {"reference": [None, None], "user": [None, None]}
RECORD = ("exercise", "sets", "load", "note")


class Base(DeclarativeBase):
    pass


class Comparison(Base):
    __tablename__ = "comparisons"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    # 時間都是 UTC 的 Unix 秒數，由瀏覽器換算成當地時間
    created_at: Mapped[float]
    queued_at: Mapped[float]
    started_at: Mapped[float | None]
    finished_at: Mapped[float | None]
    status: Mapped[str] = mapped_column(String(16), index=True)
    stage: Mapped[str]
    error: Mapped[str | None]
    request: Mapped[dict] = mapped_column(JSON)
    ranges: Mapped[dict] = mapped_column(JSON)
    timing: Mapped[dict] = mapped_column(JSON)
    # 使用者自己填的訓練紀錄
    exercise: Mapped[str] = mapped_column(String(60))
    sets: Mapped[str] = mapped_column(String(60))
    load: Mapped[str] = mapped_column(String(60))
    note: Mapped[str]


class Setting(Base):
    __tablename__ = "settings"

    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class Secret(Base):
    """只存加密後的內容，主金鑰在另一個資料夾，見 vault.py。"""
    __tablename__ = "secrets"

    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    token: Mapped[str]


class Report(Base):
    """AI 寫的報告。content 含當時的量測數字，之後改範圍也看得到當時的依據。"""
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    comparison_id: Mapped[str] = mapped_column(ForeignKey("comparisons.id"), index=True)
    created_at: Mapped[float]
    model: Mapped[str]
    basis: Mapped[str] = mapped_column(String(16))
    content: Mapped[dict] = mapped_column(JSON)
    usage: Mapped[dict] = mapped_column(JSON)


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(f"sqlite:///{path}", connect_args={"timeout": 30})
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
        with self.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

    def close(self) -> None:
        self.engine.dispose()

    def add(self, job_id: str, request: dict, **fields) -> None:
        now = time.time()
        values = {"created_at": now, "queued_at": now, "status": "queued", "stage": "排隊中", "ranges": WHOLE_CLIP,
                  "timing": {}, **dict.fromkeys(RECORD, "")}
        with Session(self.engine) as session, session.begin():
            session.add(Comparison(id=job_id, request=request, **(values | fields)))

    def get(self, job_id: str) -> dict | None:
        with Session(self.engine) as session:
            row = session.get(Comparison, job_id)
            return _plain(row) if row else None

    def all(self) -> list[dict]:
        """新的在前面。"""
        with Session(self.engine) as session:
            return [_plain(row) for row in session.scalars(select(Comparison).order_by(Comparison.created_at.desc()))]

    def update(self, job_id: str, **fields) -> None:
        with self.engine.begin() as connection:
            connection.execute(update(Comparison).where(Comparison.id == job_id).values(**fields))

    def delete(self, job_id: str) -> None:
        with Session(self.engine) as session, session.begin():
            session.execute(delete(Report).where(Report.comparison_id == job_id))
            session.delete(session.get(Comparison, job_id))

    # ---- 外部 AI ----

    def setting(self, name: str) -> dict:
        with Session(self.engine) as session:
            row = session.get(Setting, name)
            return dict(row.value) if row else {}

    def save_setting(self, name: str, value: dict) -> None:
        with Session(self.engine) as session, session.begin():
            session.merge(Setting(name=name, value=value))

    def secret(self, name: str) -> str | None:
        with Session(self.engine) as session:
            row = session.get(Secret, name)
            return row.token if row else None

    def save_secret(self, name: str, token: str) -> None:
        with Session(self.engine) as session, session.begin():
            session.merge(Secret(name=name, token=token))

    def delete_secret(self, name: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(delete(Secret).where(Secret.name == name))

    def add_report(self, job_id: str, **fields) -> None:
        """等待 AI 時比較可能已經刪除，這時不保存。"""
        with Session(self.engine) as session, session.begin():
            if session.get(Comparison, job_id):
                session.add(Report(comparison_id=job_id, created_at=time.time(), **fields))

    def reports(self, job_id: str) -> list[dict]:
        """新的在前面。"""
        with Session(self.engine) as session:
            return [_plain(row) for row in session.scalars(
                select(Report).where(Report.comparison_id == job_id).order_by(Report.id.desc()))]

    # ---- 佇列：排隊中的紀錄就是待辦清單，重新啟動後不會遺失 ----

    def requeue(self, job_id: str) -> None:
        self.update(job_id, status="queued", stage="排隊中", error=None, timing={}, queued_at=time.time(),
                    started_at=None, finished_at=None)

    def requeue_interrupted(self) -> None:
        """上次關閉時跑到一半的，保留原本的順序重新排隊。"""
        with self.engine.begin() as connection:
            connection.execute(update(Comparison).where(Comparison.status == "running")
                               .values(status="queued", stage="排隊中", timing={}, started_at=None))

    def claim_next(self) -> dict | None:
        with Session(self.engine) as session, session.begin():
            row = session.scalars(select(Comparison).where(Comparison.status == "queued")
                                  .order_by(Comparison.queued_at).limit(1)).first()
            if row is None:
                return None
            row.status, row.started_at = "running", time.time()
            session.flush()
            return _plain(row)

    def cancel_queued(self, job_id: str) -> bool:
        """還沒開始的直接取消。已經開始的回傳 False，由執行中的工作自己停下。"""
        with self.engine.begin() as connection:
            changed = connection.execute(
                update(Comparison).where(Comparison.id == job_id, Comparison.status == "queued")
                .values(status="cancelled", stage="已取消", finished_at=time.time()))
            return changed.rowcount == 1


def _plain(row: Base) -> dict:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


def import_phase0(store: Store, folder: Path, uploads: Path) -> None:
    """Phase 0 把設定存在 request.json。第一次啟動時搬進資料庫，之後不再寫這個檔案。"""
    for path in sorted(folder.glob("*/request.json")):
        job_id, request = path.parent.name, json.loads(path.read_text(encoding="utf-8"))
        if store.get(job_id) or not all((uploads / request[s]["stored"]).is_file() for s in WHOLE_CLIP):
            continue
        request.setdefault("detect_every", 4)
        when = path.stat().st_mtime
        result = path.with_name("comparison.json")
        if result.is_file():
            data = json.loads(result.read_text(encoding="utf-8"))
            store.add(job_id, request, created_at=when, queued_at=when, started_at=when, finished_at=when,
                      status="done", stage="完成", ranges={s: data[s]["selected_range_s"] for s in WHOLE_CLIP})
        else:
            store.add(job_id, request, created_at=when)
