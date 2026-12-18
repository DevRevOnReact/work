"use client";

import {Fragment, useEffect, useLayoutEffect, useRef, useState, type RefObject} from "react";
import {ArrowDown, ArrowUp, Check, ChevronRight, Download, FilePenLine, List, LoaderCircle,
  MousePointer2, Pencil, Plus, Sparkles, Undo2, X} from "lucide-react";
import type {Report} from "./vacancy-cv";
import "./cv-block-editor.css";

export type BlockEdit = {action: "edit" | "rewrite" | "before" | "after"; indices: number[]};
type Change = {before: string; after: string; index?: number; topic?: string; employer?: string};
export type Proposal = Report & {chat: {message: string; changes: Change[]}};
type Props = {
  dialog: RefObject<HTMLDialogElement | null>; report: Report; pending?: Proposal; busy: boolean;
  telegram: boolean; status: string; clearStatus: () => void; undo?: () => void;
  send: (instruction: string, edit: BlockEdit) => Promise<void>;
  onClose: () => void; restoreBlocks: () => void; download: () => void; apply: () => void; reject: () => void;
};

function scrollToBlock(dialog: Props["dialog"], index: number) {
  dialog.current?.querySelector<HTMLElement>('[data-block="' + index + '"]')
    ?.scrollIntoView({block: "center", behavior: "instant"});
}

export function CVBlockEditor(props: Props) {
  const {dialog, report, pending, busy, telegram, download, undo} = props;
  const scroll = useRef(0);
  return <dialog onClose={props.onClose} className="cv-studio" ref={dialog} aria-label="Редактор резюме">
    <div className="cv-bar">
      <FilePenLine size={19}/><strong>Редактор CV</strong>
      <span>{report.vacancy.title} · {report.vacancy.company}</span>
      <button disabled={!undo || busy || !!pending} aria-label="Отменить последнюю правку" title="Отменить последнюю правку"
        onClick={undo}><Undo2 size={18}/></button>
      <button disabled={busy || !!pending} onClick={download} className="cv-export">
        <Download size={16}/>{telegram ? "В бот" : "PDF"}</button>
      <button onClick={() => dialog.current?.close()} aria-label="Закрыть"><X size={20}/></button>
    </div>
    <Workspace scroll={scroll} key={report.document_sha256} {...props}/>
  </dialog>;
}

function Workspace({dialog, report, pending, busy, status, clearStatus, send, apply, reject, restoreBlocks, scroll}:
  Props & {scroll: RefObject<number>}) {
  const sheet = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (sheet.current) sheet.current.scrollTop = scroll.current;
  }, [scroll]);
  const [chosen, setChosen] = useState<number[]>([]);
  const [action, setAction] = useState<BlockEdit["action"]>("rewrite");
  const [instruction, setInstruction] = useState("");
  const [draft, setDraft] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const changes = pending?.chat.changes || [];
  const inline = changes.length > 0 && changes.every(c => c.index !== undefined);
  const blocks = (inline ? pending?.blocks : report.blocks) || [];
  const target = report.blocks?.[chosen[0]];
  const selected = target?.group !== undefined;
  const manual = action === "edit";
  const insert = action === "after" || action === "before";
  const canInsert = target?.section === "Experience" || target?.section === "Selected Projects";
  const anchor = action === "before" ? chosen[0] : chosen[chosen.length-1];
  const locked = busy || !!pending || manual;
  const scope = selected ? report.blocks?.[target.group!].text : "";
  const placeholder = insert ? "Какой кейс добавить? Например, обработку повторных платежей" : "Что изменить? Например, подробнее раскрыть механизм";
  const hint = insert ? "Добавь новый практический кейс под вакансию в выбранном проекте." :
    "Улучши выделенное под вакансию, сохрани факты, механизм и результат.";
  useEffect(() => {
    if (manual) field.current?.focus({preventScroll: true});
  }, [manual]);
  useEffect(() => {
    if (inline && dialog.current?.open) scrollToBlock(dialog, changes[0].index!);
  }, [inline, changes, dialog]);

  useLayoutEffect(() => {
    if (!pending && selected && window.matchMedia("(max-width: 740px)").matches) {
      scrollToBlock(dialog, anchor);
    }
  }, [anchor, selected, pending, dialog, action]);
  function choose(indices: number[]) {
    clearStatus();
    const first = blocks[indices[0]];
    setChosen(indices);
    setAction(!first ? "rewrite" : !first.generate ? "edit" :
      insert && (first.section === "Experience" || first.section === "Selected Projects") ? action : "rewrite");
    setDraft(first?.text || "");
    if (first?.group !== target?.group) setInstruction("");
  }
  function toggle(i: number) {
    const next = chosen.includes(i) ? chosen.filter(j => j !== i) :
      blocks[i].generate && target?.group === blocks[i].group ? [...chosen, i].sort((a,b) => a-b) : [i];
    choose(next);
  }
  function mode(next: BlockEdit["action"]) {
    clearStatus();
    setAction(next);
  }
  async function submit() {
    if (busy || !selected || pending) return;
    setSubmitting(true);
    try { await send(manual ? draft.trim() : instruction.trim() || hint, {action, indices: chosen}); }
    finally { setSubmitting(false); }
  }
  const marker = <div className="cv-marker"><Plus size={14}/>Новый кейс</div>;
  return <div className="cv-workspace">
    <div className="cv-scroll" ref={sheet} onScroll={e => {scroll.current = e.currentTarget.scrollTop;}}>
      <div className="cv-sheet">
        {!blocks.length && <div className="cv-legacy">{report.preview_text}</div>}
        {blocks.map((b, i) => {
          const checked = chosen.includes(i);
          const diff = inline && changes.find(c => c.index === i);
          const group = b.kind === "subheading" ? blocks.flatMap((row, j) => row.group === i && row.generate ? [j] : []) : [];
          const active = group.length > 0 && group.every(j => chosen.includes(j));
          return <Fragment key={i}>
            {!pending && insert && action === "before" && anchor === i && marker}
            <div data-block={i} className={"cv-line cv-" + b.kind} data-selected={!pending && checked || undefined}
              data-change={diff ? true : undefined}>
              {b.group !== undefined ? <>
                {diff && diff.before && <del>{diff.before}</del>}
                <button className="cv-paragraph" aria-pressed={!pending && checked}
                  disabled={locked || (chosen.length >= 8 && !checked && b.group === target?.group)}
                  onClick={() => toggle(i)}>
                  <i aria-hidden>{(!pending && checked || diff) && <Check size={12} strokeWidth={3}/>}</i>
                  {b.text}
                </button>
              </> : group.length > 1 && group.length <= 8 ?
                <button className="cv-group" disabled={locked} aria-pressed={active} onClick={() => choose(active ? [] : group)}>
                  {b.text}<small>{active ? "Снять выделение" : "Выбрать все"}</small>
                </button> : b.text}
            </div>
            {!pending && insert && action === "after" && anchor === i && marker}
          </Fragment>;
        })}
      </div>
    </div>
    <div className="cv-tools" data-mode={pending ? "review" : selected ? "edit" : "outline"}>
      {pending ? <>
        <strong><Sparkles size={17}/>Проверка правок</strong>
        <p>{pending.chat.message}</p>
        {inline ? <div className="cv-change-links">{changes.map((change, i) =>
          <button key={i} onClick={() => scrollToBlock(dialog, change.index!)}>
            {change.before ? "Правка " : "Новый кейс "}{i+1}<ChevronRight size={14}/></button>)}</div> :
          changes.map((c,i) => <div className="cv-comparison" key={i}><del>{c.before}</del>{c.after}</div>)}
        <div className="cv-confirm">
          <button className="cv-primary" disabled={busy} onClick={apply}><Check size={16}/>Применить</button>
          <button disabled={busy} onClick={reject}>Отклонить</button>
        </div>
      </> : selected ? <>
        <div className="cv-scope">
          <div><small>{target.section} · Выбрано {chosen.length}</small>
            {scope !== target.section && <strong>{scope}</strong>}</div>
          <button aria-label="Снять выделение" disabled={busy} onClick={() => choose([])}><X size={17}/></button>
        </div>
        {!manual && <div className="cv-tabs">
          <button disabled={busy} aria-pressed={!insert} onClick={() => mode("rewrite")}><Sparkles size={15}/>Улучшить</button>
          {canInsert && <button disabled={busy} aria-pressed={insert} onClick={() => mode("after")}><Plus size={16}/>Новый кейс</button>}
        </div>}
        {insert && <div className="cv-place">
          <button disabled={busy} aria-pressed={action === "before"} onClick={() => mode("before")}><ArrowUp size={14}/>До выделения</button>
          <button disabled={busy} aria-pressed={action === "after"} onClick={() => mode("after")}><ArrowDown size={14}/>После</button>
        </div>}
        <textarea ref={field} aria-label={manual ? "Текст пункта" : "Пожелания для Huihui"} rows={manual ? 9 : 4}
          placeholder={placeholder} value={manual ? draft : instruction} maxLength={manual ? 700 : 1200}
          disabled={busy} onChange={e => manual ? setDraft(e.target.value) : setInstruction(e.target.value)}
          onKeyDown={e => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !e.nativeEvent.isComposing) void submit();
          }}/>
        {!manual && !instruction && <div className="cv-quick">
          {(insert ? ["Под требования вакансии", "Раскрыть результат"] : ["Сократить", "Уточнить реализацию"]).map(q =>
            <button key={q} disabled={busy} onClick={() => {setInstruction(q); field.current?.focus();}}>{q}</button>)}
        </div>}
        <div className="cv-confirm">
          <button className="cv-primary" disabled={busy || (manual && (!draft.trim() || draft.trim() === target.text || draft.length > 700))}
            onClick={submit}>{submitting ? <LoaderCircle className="cv-spin" size={16}/> : manual ? <Check size={16}/> : <Sparkles size={16}/>}
            {submitting ? (manual ? "Сохраняю…" : "Генерирую…") : manual ? "Сохранить" : insert ? "Создать кейс" : "Предложить правку"}</button>
          {manual ? <button disabled={busy} onClick={() => choose(target.generate ? chosen : [])}>Отмена</button> :
            !insert && chosen.length === 1 && <button disabled={busy} onClick={() => mode("edit")}><Pencil size={15}/>Вручную</button>}
        </div>
        <p>{manual ? draft.length + " / 700" : "Можно оставить поле пустым. Huihui учтёт описание вакансии."}</p>
      </> : blocks.length ? <>
        <strong><List size={17}/>Разделы CV</strong>
        <nav aria-label="Разделы резюме">{blocks.map((b,i) => b.kind === "heading" &&
          <button key={i} onClick={() => scrollToBlock(dialog, i)}>{b.text}<ChevronRight size={14}/></button>)}</nav>
        <div className="cv-tip"><MousePointer2 size={17}/><p>Выберите пункт в резюме, чтобы переписать его или добавить кейс рядом. Можно выделить до 8 пунктов одной компании.</p></div>
      </> : <button className="cv-primary" disabled={busy} onClick={restoreBlocks}>
        <FilePenLine size={15}/>{busy ? "Открываю…" : "Включить редактор"}</button>}
      {status && <div role="status">{status}</div>}
    </div>
  </div>;
}
