"use client";
import {useEffect, useRef, useState} from "react";
import {ArrowUp, Github, GitPullRequest, X} from "lucide-react";
import {applyEdits, github, loadFile, pullRequest, repo, revision, type Edit, type FileDraft, type Revision} from "@/lib/github-development";
import {useAssistantRequest} from "./cv-client";

type Plan = {message: string; edits: Edit[]};
const lines = (f: FileDraft) => f.text.split("\n");
const fragment = (f: FileDraft) => lines(f).slice(f.first-1, f.last).join("\n");
const fail = (e: unknown) => e instanceof TypeError ? "Проверьте подключение к GitHub и приложению." :
  e instanceof Error ? e.message : "Не удалось выполнить запрос.";

function Patch({file}: {file: FileDraft}) {
  const before = file.original.split("\n"), after = lines(file);
  let start = 0, tail = 0;
  while (start < before.length && before[start] === after[start]) start++;
  while (tail < Math.min(before.length,after.length)-start &&
    before[before.length-tail-1] === after[after.length-tail-1]) tail++;
  return <pre className="dev-patch">Строка {start+1}
    <span className="dev-before">{before.slice(start,before.length-tail).map(l => "- "+l).join("\n")}</span>
    <span className="dev-after">{after.slice(start,after.length-tail).map(l => "+ "+l).join("\n")}</span>
  </pre>;
}

export function DeveloperChat() {
  const request = useAssistantRequest(false);
  const [base, setBase] = useState<Revision>();
  const [files, setFiles] = useState<FileDraft[]>([]);
  const [turns, setTurns] = useState<{question:string; answer:string}[]>([]);
  const [proposed, setProposed] = useState<Edit[]>([]);
  const [undo, setUndo] = useState<FileDraft[][]>([]);
  const [filter, setFilter] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [compare, setCompare] = useState("");
  const [pr, setPr] = useState("");
  const [title, setTitle] = useState("");
  const token = useRef<HTMLInputElement>(null);
  const review = useRef<HTMLDialogElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const changed = files.filter(f => f.text !== f.original);
  const locked = !!busy || !!compare || !!proposed.length;
  const size = files.reduce((sum, f) => sum + fragment(f).length, 0);

  useEffect(() => { revision().then(setBase).catch(e => setError(fail(e))); }, []);
  useEffect(() => {
    if (turns.length && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [turns, proposed]);
  useEffect(() => {
    if (!changed.length || compare) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = true; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [changed.length, compare]);

  async function add(path: string) {
    const entry = base?.files.find(f => f.path === path);
    if (!entry || files.some(f => f.path === path)) return;
    setBusy("Загружаю файл…"); setError("");
    try { setFiles([...files, await loadFile(entry)]); setFilter(""); setUndo([]); }
    catch (e) { setError(fail(e)); }
    finally { setBusy(""); }
  }

  async function ask() {
    const instruction = text.trim();
    if (locked || !instruction || !files.length) return;
    if (size > 16000 || files.some(f => f.first > f.last || !fragment(f).length)) {
      setError("Выберите непустые диапазоны общей длиной до 16 000 символов."); return;
    }
    setBusy("Huihui изучает код…"); setError("");
    try {
      const response = await request("/develop", {instruction, previous: turns.at(-1)?.answer || "",
        files: files.map(f => ({path: f.path, first: f.first, text: fragment(f)}))});
      const plan: Plan = await response.json();
      applyEdits(files, plan.edits);
      setTurns([...turns, {question: instruction, answer: plan.message}]);
      setProposed(plan.edits); setText("");
    } catch (e) { setError(fail(e)); }
    finally { setBusy(""); }
  }

  async function publish() {
    if (!base || !token.current || busy || compare) return;
    const secret = token.current.value.trim();
    token.current.value = "";
    setBusy("Создаю ветку и Pull Request…"); setError("");
    try { setPr(await pullRequest(base, files, title.trim(), secret, setCompare)); }
    catch (e) { setError(fail(e)); }
    finally { review.current?.close(); setBusy(""); }
  }

  return <>
    <div className="hui-links">
      <a href={github} target="_blank" rel="noreferrer"><Github size={16}/>{repo}</a>
      <a href={github+"/tree/main"} target="_blank" rel="noreferrer">main · {base?.sha.slice(0,7) || "…"}</a>
      <a href={github+"/pulls"} target="_blank" rel="noreferrer">Pull Requests</a>
      <a href={github+"/actions"} target="_blank" rel="noreferrer">CI и деплой</a>
    </div>
    <div className="hui-scroll" ref={scroll}>
      <div className="hui-flow hui-dev">
        <h2>Разработка JobPilot</h2>
        <p>Выберите файлы и строки. Спросите, как работает код, или опишите доработку. Черновик хранится до ухода со страницы.</p>
        {base && files.length < 4 && <div className="dev-picker">
          <input aria-label="Поиск файла" placeholder="Фильтр по пути" disabled={locked} value={filter} onChange={e => setFilter(e.target.value)}/>
          <select aria-label="Добавить файл" value="" disabled={locked} onChange={e => void add(e.target.value)}>
            <option value="">Добавить файл · {files.length}/4</option>
            {base.files.filter(f => f.path.toLowerCase().includes(filter.toLowerCase()) &&
              !files.some(item => item.path === f.path)).map(f => <option key={f.path}>{f.path}</option>)}
          </select>
        </div>}
        {files.map(f => <section key={f.path}>
          <strong>{f.path}</strong>
          <button disabled={locked || f.original !== f.text} aria-label={"Убрать " + f.path}
            onClick={() => {setFiles(files.filter(item => item !== f)); setUndo([]);}}><X size={15}/></button>
          <div>Строки {(["first","last"] as const).map(k => <label key={k}>{k === "first" ? "с " : " по "}
            <input type="number" min={1} max={lines(f).length} disabled={locked} value={f[k]}
              onChange={e => setFiles(files.map(item => item !== f ? item :
                {...f, [k]: Math.min(lines(f).length, Math.max(1, Math.trunc(Number(e.target.value))))}))}/>
          </label>)} из {lines(f).length}</div>
          <details><summary>Показать код</summary><pre>{lines(f).slice(f.first-1,f.last).map((l,i) => (i+f.first)+"  "+l).join("\n")}</pre></details>
        </section>)}
        {turns.map((t,i) => <div key={i}><div className="hui-question">{t.question}</div><div className="hui-answer">{t.answer}</div></div>)}
        {proposed.map(e => <div key={e.path+":"+e.start}>
          <strong>{e.path} · {e.start}–{e.end}</strong>
          <pre className="dev-before">{lines(files.find(f => f.path === e.path)!).slice(e.start-1,e.end).join("\n")}</pre>
          <pre className="dev-after">{e.replacement || "Удалить строки"}</pre>
        </div>)}
        {compare && <a className="hui-dark" href={pr || compare} target="_blank" rel="noreferrer">
          {pr ? "Открыть Pull Request и проверки" : "Открыть созданную ветку и завершить PR"}</a>}
      </div>
    </div>
    <div className="hui-bottom">
      {error && <div role="alert">{error}</div>}
      {busy && <div role="status">{busy}</div>}
      {!!proposed.length ? <div className="hui-actions">
        <button className="hui-dark" onClick={() => {
          setUndo([...undo, files]); setFiles(applyEdits(files, proposed)); setProposed([]);
          if (!title) setTitle("Update " + proposed[0].path.split("/").pop());
        }}>Принять в черновик</button>
        <button onClick={() => setProposed([])}>Отклонить</button>
      </div> : !compare && <>
        {!!undo.length && <button disabled={locked} onClick={() => {
          setFiles(undo[undo.length-1]); setUndo(undo.slice(0,-1));
        }}>Отменить правку</button>}
        {!!changed.length && <button disabled={locked} onClick={() => review.current?.showModal()}>
          <GitPullRequest size={16}/>Проверить и создать PR</button>}
        <div className="hui-compose">
          <textarea aria-label="Задача по коду" placeholder="Что изменить в приложении?" disabled={locked}
            rows={1} maxLength={2000} value={text} onChange={e => setText(e.target.value)}
            onKeyDown={e => {if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {e.preventDefault(); void ask();}}}/>
          <button className="hui-dark" aria-label="Отправить задачу" disabled={locked || !text.trim() || !files.length} onClick={ask}><ArrowUp size={22}/></button>
        </div>
        <small>Код для Huihui · {size} / 16 000 символов. Не вставляйте секреты.</small>
      </>}
    </div>
    <dialog className="hui-dev" ref={review} onCancel={e => {if (busy) e.preventDefault();}}
      onClose={() => {if (token.current) token.current.value = "";}}>
      <h2>Проверка перед публикацией</h2>
      {changed.map(f => <details key={f.path} open><summary>{f.path}</summary>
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
