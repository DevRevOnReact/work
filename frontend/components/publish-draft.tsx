"use client";
import {useRef, useState} from "react";
import {GitPullRequest} from "lucide-react";
import {pullRequest, type DraftFile, type Revision} from "@/lib/github-development";

function Patch({file}: {file: DraftFile}) {
  const before = file.original.split("\n"), after = file.text.split("\n");
  let start = 0, tail = 0;
  while (start < before.length && before[start] === after[start]) start++;
  while (tail < Math.min(before.length,after.length)-start &&
    before[before.length-tail-1] === after[after.length-tail-1]) tail++;
  return <pre className="dev-patch">Строка {start+1}
    <span className="dev-before">{before.slice(start,before.length-tail).map(l => "- "+l).join("\n")}</span>
    <span className="dev-after">{after.slice(start,after.length-tail).map(l => "+ "+l).join("\n")}</span>
  </pre>;
}

export function PublishDraft({base, files: changed, onPublished, manual = false, disabled = false}: {
  base: Pick<Revision, "sha" | "tree">; files: DraftFile[]; onPublished: (link: string) => void;
  manual?: boolean; disabled?: boolean;
}) {
  const token = useRef<HTMLInputElement>(null);
  const review = useRef<HTMLDialogElement>(null);
  const [title, setTitle] = useState("Update " + changed[0].path.split("/").pop());
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [compare, setCompare] = useState("");
  const [pr, setPr] = useState("");
  async function publish() {
    if (!token.current || busy || compare) return;
    const secret = token.current.value.trim();
    token.current.value = "";
    setBusy("Создаю ветку и Pull Request…"); setError("");
    try {
      const link = await pullRequest(base, changed, title.trim(), secret, url => {
        setCompare(url); onPublished(url);
      });
      setPr(link);
    } catch (e) { setError(e instanceof Error ? e.message : "Не удалось создать PR."); }
    finally { review.current?.close(); setBusy(""); }
  }
  return <>
    {error && <div role="alert">{error}</div>}
    {compare ? <a className="hui-dark" href={pr || compare} target="_blank" rel="noreferrer">
      {pr ? "Открыть Pull Request и проверки" : "Открыть созданную ветку и завершить PR"}</a> :
      <button disabled={disabled} className="hui-dark" onClick={() => review.current?.showModal()}>
        <GitPullRequest size={16}/>Проверить и создать PR</button>}
    <dialog className="hui-dev" ref={review} onCancel={e => {if (busy) e.preventDefault();}}
      onClose={() => {if (token.current) token.current.value = "";}}>
      <h2>Проверка перед публикацией</h2>
      {changed.map(f => <details key={f.path} open={manual}><summary>{f.path}</summary>
        <Patch file={f}/>
      </details>)}
      <label>Название PR<input value={title} maxLength={100} onChange={e => setTitle(e.target.value)}/></label>
      <p>Название и код станут публичными. Будет создана отдельная ветка huihui/… и черновик PR в main. Проверьте CI перед слиянием. После слияния и успешной проверки обновится VPS.</p>
      <a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noreferrer">Создать fine-grained токен GitHub ↗</a>
      <small>Только DevRevOnReact/work, Contents и Pull requests — Read and write. Токен отправляется напрямую в GitHub.</small>
      <label>Токен GitHub<input type="password" autoComplete="off" ref={token}/></label>
      <button disabled={!!busy} onClick={() => review.current?.close()}>Отмена</button>
      <button className="hui-dark" disabled={!!busy || !title.trim()} onClick={publish}>{busy || "Создать черновик PR"}</button>
    </dialog>
  </>;
}
