from pymongo import AsyncMongoClient
from beanie import init_beanie
from urllib.parse import quote_plus

from src.database.models import __all_models__
from src.config import secrets


if secrets.MONGODB_URI:
    # Full connection string (supports mongodb:// and mongodb+srv://).
    # Port must not be passed together with a URI.
    uri = secrets.MONGODB_URI
    port = None

elif secrets.MONGODB_USERNAME and secrets.MONGODB_PASS:
    uri = "mongodb://%s:%s@%s" % (
        quote_plus(secrets.MONGODB_USERNAME),
        quote_plus(secrets.MONGODB_PASS),
        quote_plus(secrets.MONGODB_HOST),
    )
    port = secrets.MONGODB_PORT

else:
    uri = "mongodb://%s" % quote_plus(secrets.MONGODB_HOST)
    port = secrets.MONGODB_PORT


async def init():
    client = AsyncMongoClient(host=uri, port=port)
    db = client.tikit

    await init_beanie(db, document_models=__all_models__)
