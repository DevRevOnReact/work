"""Run isolated drafts sequentially inside the app container. No PRs or execution of generated code."""
import asyncio
import difflib
import json

import httpx

from jobpilot import development_agent as agent
from jobpilot.config import settings

MODELS = ("qwen3.5:4b", "qwen2.5-coder:7b", agent.MODEL)
TASKS = (
    "В frontend/components/vacancy-cv.tsx замени подпись «Создать CV заново» на «Обновить CV». Больше ничего не меняй.",
    "Сделай так чтобы я мог добавлять по ссылке отдельную вакансию и на нее тоже можно было генерировать cv",
)


async def main() -> None:
    async with httpx.AsyncClient() as client:
        url = settings().assistant_model_url.rstrip("/")
        inventory = await client.get(url + "/api/tags", timeout=10)
        inventory.raise_for_status()
        installed = {item["name"]: item["digest"] for item in inventory.json()["models"]}
        revision = (await agent.github(client, "/commits/main"))["sha"]
    for model in MODELS:
        if model not in installed:
            print(json.dumps({"model": model, "error": "not installed"}), flush=True)
            continue
        for index, task in enumerate(TASKS):
            job = agent.Job(task, model=model, fallback=False, revision=revision)
            await agent.run("benchmark", job, None)
            files = (job.result or {}).get("files", [])
            diff = "".join(
                line for f in files for line in difflib.unified_diff(
                    f["original"].splitlines(True), f["text"].splitlines(True), f["path"], f["path"]
                )
            )
            verdict = "failed"
            if job.state == "ready" and files:
                if index == 0:
                    f = files[0]
                    if (len(files) == 1 and f["path"] == "frontend/components/vacancy-cv.tsx"
                            and "Создать CV заново" in f["original"]
                            and f["text"] == f["original"].replace("Создать CV заново", "Обновить CV")):
                        verdict = "passed"
                else:
                    verdict = "needs_functional_review"
            print(json.dumps({
                "model": model, "digest": installed[model], "revision": revision, "task": task,
                "seconds": round(job.ended - job.started, 2), "steps": job.step, "state": job.state,
                "verdict": verdict, "timeline": list(zip(job.times, job.steps, strict=True)),
                "summary": job.summary, "diff": diff,
            }, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
