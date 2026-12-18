from alembic import command
from alembic.config import Config


def upgrade(engine, *, down=False):
    cfg = Config("alembic.ini")
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        if down:
            command.downgrade(cfg, "base")
        else:
            command.upgrade(cfg, "head")
