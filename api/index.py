import os
import sys

root = os.path.dirname(os.path.dirname(__file__))
backend = os.path.join(root, "backend")
if backend not in sys.path:
    sys.path.insert(0, backend)

if os.name == "nt":
    os.environ.setdefault("DEVPILOT_DATABASE_URL", "sqlite:///./devpilot.db")
else:
    os.environ.setdefault("DEVPILOT_DATABASE_URL", "sqlite:////tmp/devpilot.db")
os.environ.setdefault("DEVPILOT_ENVIRONMENT", "production")

from app.database import Base, engine
from app.main import app

Base.metadata.create_all(engine)
