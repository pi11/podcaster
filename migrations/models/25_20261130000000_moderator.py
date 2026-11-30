from tortoise import BaseDBAsyncClient


RUN_IN_TRANSACTION = True


async def upgrade(db: BaseDBAsyncClient) -> str:
    return '''CREATE TABLE IF NOT EXISTS "moderator" (
        "user_id" BIGINT NOT NULL PRIMARY KEY,
        "tg_channel_id" INT NOT NULL REFERENCES "tgchannel" ("id") ON DELETE CASCADE
    );'''


async def downgrade(db: BaseDBAsyncClient) -> str:
    return 'DROP TABLE IF EXISTS "moderator";'


MODELS_STATE = (
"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"
    "Ixo3CdSvbmlNP0+Xw+wOC5C1zW/wOG8Km5"
)
