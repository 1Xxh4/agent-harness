from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def now():
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Task(Base):
    __tablename__ = "harness_tasks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    created: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, index=True
    )
    status: Mapped[str] = mapped_column(String(16), default="queued")
    events: Mapped[list] = mapped_column(JSON, default=list)
    result: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(String(64))


class Store:
    def __init__(self, url):
        self.engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
        self.sessions = sessionmaker(self.engine, expire_on_commit=False)

    def create(self, task_id):
        with self.sessions.begin() as db:
            db.add(Task(id=task_id))

    def get(self, task_id):
        with self.sessions() as db:
            return db.get(Task, task_id)

    def recent(self):
        with self.sessions() as db:
            return db.scalars(
                select(Task).order_by(Task.created.desc()).limit(20)
            ).all()

    def change(self, task_id, *, event=None, status=None, result=None, error=None):
        with self.sessions.begin() as db:
            task = db.get_one(Task, task_id, with_for_update=True)
            if status:
                allowed = {"queued": {"running"}, "running": {"succeeded", "failed"}}
                if status not in allowed.get(task.status, set()):
                    raise ValueError("invalid_transition")
                task.status, task.result, task.error = status, result, error
            if event:
                if task.status != "running":
                    raise ValueError("inactive_task")
                task.events = [*task.events, {**event, "at": now().isoformat()}]
