"""One configurable local model; thinking is disabled for concise application drafts."""
from .config import settings


def model_options(model: str | None = None) -> dict:
    model = model or settings().assistant_model_name
    return {"model": model, **({"think": False} if model.split("/")[-1].startswith("qwen3") else {})}
