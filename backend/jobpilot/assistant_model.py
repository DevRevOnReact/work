"""One configurable local model; thinking is disabled for concise application drafts."""
from .config import settings


def model_options() -> dict:
    model = settings().assistant_model_name
    return {"model": model, **({"think": False} if model.split("/")[-1].startswith("qwen3") else {})}
