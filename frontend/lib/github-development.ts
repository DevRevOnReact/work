export const repo = "DevRevOnReact/work";
export const github = "https://github.com/" + repo;
const api = "https://api.github.com/repos/" + repo;
export type Entry = {path: string; sha: string; mode: string; type: string; size: number};
export type FileDraft = Entry & {original: string; text: string; first: number; last: number};
export type Revision = {sha: string; tree: string; files: Entry[]};
export type Edit = {path: string; start: number; end: number; replacement: string};

async function git<T>(path: string, token = "", data?: object, signal?: AbortSignal): Promise<T> {
  const headers = new Headers({Accept: "application/vnd.github+json"});
  if (token) headers.set("Authorization", "Bearer " + token);
  if (data) headers.set("Content-Type", "application/json");
  const response = await fetch(api + path, {method: data ? "POST" : "GET", headers,
    body: data ? JSON.stringify(data) : undefined, cache: "no-store", redirect: "error",
    credentials: "omit", referrerPolicy: "no-referrer", signal: signal ?? AbortSignal.timeout(25000)});
  if (!response.ok) throw new Error("GitHub " + response.status + (response.status === 401 || response.status === 403
    ? ". Проверьте доступ к репозиторию и лимит запросов." : ". Проверьте состояние репозитория."));
  return response.json();
}

type Head = {sha: string; commit: {tree: {sha: string}}};
export async function revision(signal = AbortSignal.timeout(10000)): Promise<Revision> {
  const head = await git<Head>("/commits/main", "", undefined, signal);
  const tree = head.commit.tree.sha;
  const result = await git<{tree: Entry[]; truncated: boolean}>("/git/trees/" + tree + "?recursive=1", "", undefined, signal);
  if (result.truncated) throw new Error("GitHub вернул неполный список файлов.");
  return {sha: head.sha, tree, files: result.tree.filter(f => f.type === "blob" &&
    ["100644", "100755"].includes(f.mode) && f.size > 0 && f.size <= 500000 &&
    /^(backend|frontend|android|scripts|docs)\/[\w./[\]()-]+\.(py|tsx?|css|java|md)$/.test(f.path))};
}

export async function loadFile(entry: Entry, signal = AbortSignal.timeout(10000)): Promise<FileDraft> {
  const blob = await git<{content: string; encoding: string}>("/git/blobs/" + entry.sha, "", undefined, signal);
  if (blob.encoding !== "base64") throw new Error("Недоступный формат файла.");
  const text = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true})
    .decode(Uint8Array.from(atob(blob.content), c => c.charCodeAt(0)));
  return {...entry, original: text, text, first: 1, last: Math.min(100, text.split("\n").length)};
}

export function applyEdits(files: FileDraft[], edits: Edit[]): FileDraft[] {
  if (edits.some(e => !files.some(f => f.path === e.path))) throw new Error("Неизвестный файл.");
  return files.map(f => {
    const lines = f.text.split("\n");
    let limit = f.last;
    for (const e of edits.filter(e => e.path === f.path).sort((a,b) => b.start - a.start)) {
      if (e.start < f.first || e.end > limit || e.end < e.start || e.end > lines.length)
        throw new Error("Границы правки изменились.");
      lines.splice(e.start-1, e.end-e.start+1, ...(e.replacement ? e.replacement.split("\n") : []));
      limit = e.start - 1;
    }
    const text = lines.join("\n");
    if (!text.trim()) throw new Error("Нельзя удалить всё содержимое файла.");
    return {...f, text, first: Math.min(f.first, lines.length),
      last: Math.min(lines.length, Math.max(f.first, f.last + lines.length - f.text.split("\n").length))};
  });
}

export type DraftFile = Pick<FileDraft, "path" | "original" | "text" | "mode">;

export async function pullRequest(base: Pick<Revision, "sha" | "tree">, files: DraftFile[], title: string, token: string,
  created: (compare: string) => void) {
  const changed = files.filter(f => f.text !== f.original);
  if (!changed.length || !token || !title.trim()) throw new Error("Проверьте название, токен и изменения.");
  const head = await git<Head>("/commits/main", token);
  if (head.sha !== base.sha) throw new Error("Ветка main изменилась. Обновите страницу и повторите правку.");
  const branch = "huihui/" + crypto.randomUUID();
  const tree = await git<{sha:string}>("/git/trees", token, {base_tree: base.tree,
    tree: changed.map(f => ({path: f.path, type: "blob", mode: f.mode, content: f.text}))});
  const commit = await git<{sha:string}>("/git/commits", token,
    {message: title, tree: tree.sha, parents: [base.sha]});
  const compare = github + "/compare/main..." + branch;
  await git("/git/refs", token, {ref: "refs/heads/" + branch, sha: commit.sha});
  created(compare);
  const pr = await git<{number:number}>("/pulls", token, {title, base: "main", head: branch, draft: true,
    body: "Предложение из чата JobPilot. Проверьте изменения и результаты CI перед слиянием."});
  return github + "/pull/" + pr.number;
}
