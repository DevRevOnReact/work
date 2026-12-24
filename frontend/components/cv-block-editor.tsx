"use client";

import {Fragment, useEffect, useLayoutEffect, useRef, useState, type RefObject} from "react";
import {ArrowDown, ArrowUp, Check, ChevronRight, Download, FilePenLine, GripVertical, List, LoaderCircle,
  MousePointer2, Pencil, Plus, Sparkles, Trash2, Undo2, X} from "lucide-react";
import {locationLabel, type Suggestion} from "./cv-advice";
import type {Report} from "./vacancy-cv";
import "./cv-block-editor.css";

export type BlockEdit = {action: "move" | "delete" | "edit" | "rewrite" | "before" | "after" | "append"; indices: number[]; manual?: boolean};
type Change = {before: string; after: string; index?: number; topic?: string; employer?: string};
export type Proposal = Report & {chat: {message: string; changes: Change[]; suggestions?: Suggestion[]}};
type Props = {
  dialog: RefObject<HTMLDialogElement | null>; report: Report; pending?: Proposal; busy: boolean;
  telegram: boolean; status: string; clearStatus: () => void; undo?: () => void;
  jump?: Suggestion; advice?: Suggestion[]; review: (indices: number[], instruction: string) => Promise<void>;
  send: (instruction: string, edit: BlockEdit) => Promise<void>;
  onClose: () => void; restoreBlocks: () => void; download: () => void; apply: () => void; reject: () => void;
};

// Derive positions from the existing layout so saved CVs can also add new bullets.
function insertionPoints(blocks: NonNullable<Report["blocks"]>) {
  const points = new Map<number, number>();
  let section = "";
  let group = -1;
  blocks.forEach((b, i) => {
    if (b.kind === "heading") section = b.text;
    if (b.kind === "heading" || b.kind === "subheading") group = i;
    const next = blocks[i+1];
    if ((section === "Experience" || section === "Selected Projects") &&
        (!next || next.kind === "heading" || next.kind === "subheading") &&
        (b.kind !== "heading" || next?.kind !== "subheading")) points.set(i, group);
  });
  return points;
}

export function GenerationTime({label = "Генерирую"}: {label?: string}) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const start = Date.now();
    const timer = setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => clearInterval(timer);
  }, []);
  return <>{label}… {seconds} с</>;
}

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
      <span>{report.blocks?.find(b => b.kind === "role")?.text || report.vacancy.title} · {report.vacancy.company}</span>
      <button disabled={!undo || busy || !!pending} aria-label="Отменить последнюю правку" title="Отменить последнюю правку"
        onClick={undo}><Undo2 size={18}/></button>
      <button disabled={busy || !!pending} onClick={download} className="cv-export">
        <Download size={16}/>{telegram ? "В бот" : "PDF"}</button>
      <button onClick={() => dialog.current?.close()} aria-label="Закрыть"><X size={20}/></button>
    </div>
    <Workspace scroll={scroll} key={report.document_sha256} {...props}/>
  </dialog>;
}

function Workspace({dialog, report, pending, busy, status, clearStatus, send, apply, reject, restoreBlocks, scroll, jump, advice, review}:
  Props & {scroll: RefObject<number>}) {
  const sheet = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (sheet.current) sheet.current.scrollTop = scroll.current;
  }, [scroll]);
  const [activeTip, setActiveTip] = useState<Suggestion>();
  const drafts = useRef(new Map<string, {action: BlockEdit["action"]; writing: boolean; existing: string; addition: string; instruction: string}>());
  const [reviewing, setReviewing] = useState(false);
  const [drag, setDrag] = useState<{from: number; over?: number}>();
  const [chosen, setChosen] = useState<number[]>([]);
  const [action, setAction] = useState<BlockEdit["action"]>("rewrite");
  const [instruction, setInstruction] = useState("");
  const [writing, setWriting] = useState(false);
  const [existing, setExisting] = useState("");
  const [addition, setAddition] = useState("");
  const draft = writing ? addition : existing;
  const setDraft = writing ? setAddition : setExisting;
  const [submitting, setSubmitting] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const feedback = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (status) feedback.current?.scrollIntoView({block: "nearest"});
  }, [status]);
  const changes = pending?.chat.changes || [];
  const inline = changes.length > 0 && changes.every(c => c.index !== undefined);
  const blocks = pending?.blocks || report.blocks || [];
  const target = report.blocks?.[chosen[0]];
  const points = insertionPoints(report.blocks || []);
  const append = action === "append";
  const needsTopic = append && !report.blocks?.some(row => row.group === chosen[0] && row.generate);
  const selected = !!target && (append || target.group !== undefined);
  const manual = action === "edit" || writing;
  const insert = append || action === "after" || action === "before";
  const canInsert = target?.section === "Experience" || target?.section === "Selected Projects";
  const anchor = append ? Array.from(points).find(([, group]) => group === chosen[0])?.[0] ?? chosen[0] :
    action === "before" ? chosen[0] : chosen[chosen.length-1];
  const locked = busy || !!pending || manual;
  const scope = append ? target?.text : selected ? report.blocks?.[target.group!].text : "";
  const incomplete = manual ? !draft.trim() || (!insert && draft.trim() === target?.text) || draft.length > 700 :
    needsTopic && !instruction.trim();
  const placeholder = manual ? "Введите текст пункта без маркера списка" :
    activeTip ? "Добавьте детали проекта или пожелания к формулировке" :
    needsTopic ? "Опишите задачу или проект для первого кейса" : insert ? "Какой кейс добавить? Например, обработку повторных платежей" : "Что изменить? Например, подробнее раскрыть механизм";
  const hint = insert ? "Добавь новый практический кейс под вакансию в выбранном проекте." :
    "Улучши выделенное под вакансию, сохрани факты, механизм и результат.";
  useEffect(() => {
    if (manual) field.current?.focus({preventScroll: true});
  }, [manual]);
  useEffect(() => {
    if (inline && dialog.current?.open) scrollToBlock(dialog, changes[0].index!);
  }, [inline, changes, dialog]);

  useLayoutEffect(() => {
    if (!pending && selected && (insert || window.matchMedia("(max-width: 740px)").matches)) {
      scrollToBlock(dialog, anchor);
    }
  }, [anchor, selected, pending, dialog, action, insert]);
  function showTip(item: Suggestion) {
    const block = report.blocks?.[item.index];
    if (!block?.generate) return;
    if (activeTip) drafts.current.set(JSON.stringify(activeTip), {action, writing, existing, addition, instruction});
    const saved = drafts.current.get(JSON.stringify(item));
    clearStatus();
    setActiveTip(item);
    setChosen([item.index]);
    setAction(saved?.action ?? (item.action === "after" ? "after" : item.text ? "edit" : "rewrite"));
    setWriting(saved?.writing ?? (item.action === "after" && !!item.text));
    setAddition(saved?.addition ?? (item.action === "after" ? item.text : ""));
    setExisting(saved?.existing ?? (item.action === "edit" && item.text ? item.text : block.text));
    setInstruction(saved?.instruction ?? "");
    field.current?.closest(".cv-tools")?.scrollTo(0, 0);
    scrollToBlock(dialog, item.index);
  }
  useLayoutEffect(() => {
    if (jump && dialog.current?.open) showTip(jump);
  }, [jump]);
  function addPoint(group: number) {
    setActiveTip(undefined);
    clearStatus();
    setChosen([group]);
    setAction("append");
    setAddition("");
    setInstruction("");
    setWriting(false);
  }
  function choose(indices: number[]) {
    setActiveTip(undefined);
    setWriting(false);
    clearStatus();
    const first = blocks[indices[0]];
    setChosen(indices);
    setAction(!first ? "rewrite" : !first.generate ? "edit" :
      !append && insert && (first.section === "Experience" || first.section === "Selected Projects") ? action : "rewrite");
    setExisting(first?.text || "");
    setAddition("");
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
    if (!insert || next === "rewrite") setWriting(false);
  }
  async function submit() {
    if (busy || !selected || pending || incomplete) return;
    setSubmitting(true);
    const prompt = activeTip ? [hint, activeTip.reason, instruction.trim()].filter(Boolean).join("\n") : instruction.trim() || hint;
    try { await send(manual ? draft.trim() : prompt, {action, indices: chosen, manual: writing || undefined}); }
    finally { setSubmitting(false); }
  }
  const marker = <div className="cv-marker"><Plus size={14}/>{writing ? "Новый пункт" : "Новый кейс"}</div>;
  return <div className="cv-workspace">
    <div className="cv-scroll" ref={sheet} onScroll={e => {scroll.current = e.currentTarget.scrollTop;}}>
      <div className="cv-sheet">
        {!blocks.length && <div className="cv-legacy">{report.preview_text}</div>}
        {blocks.map((b, i) => {
          const movable = !locked && !insert && !instruction && b.group !== undefined &&
            (b.section === "Experience" || b.section === "Selected Projects") &&
            blocks.some((row, j) => j !== i && row.group === b.group);
          const accepts = movable && drag && drag.from !== i && blocks[drag.from].group === b.group;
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
                  draggable={movable}
                  title={movable ? "Перетащите пункт или нажмите Alt + ↑ / ↓" : undefined}
                  data-dragging={drag?.from === i || undefined}
                  data-drop={accepts && drag.over === i ? (drag.from < i ? "after" : "before") : undefined}
                  onDragStart={e => {
                    if (!movable) return e.preventDefault();
                    e.dataTransfer.effectAllowed = "move";
                    e.dataTransfer.setData("application/x-cv-index", String(i));
                    setDrag({from: i});
                  }}
                  onDragOver={e => {
                    if (!accepts) return;
                    e.preventDefault();
                    e.dataTransfer.dropEffect = "move";
                    if (drag.over !== i) setDrag({...drag, over: i});
                  }}
                  onDragLeave={e => {
                    if (drag?.over === i && !e.currentTarget.contains(e.relatedTarget as Node | null))
                      setDrag({from: drag.from});
                  }}
                  onDragEnd={() => setDrag(undefined)}
                  onDrop={e => {
                    if (!accepts) return;
                    e.preventDefault();
                    setDrag(undefined);
                    void send("Переместить пункт", {action: "move", indices: [drag.from, i]});
                  }}
                  onKeyDown={e => {
                    if (!movable || !e.altKey || !["ArrowUp", "ArrowDown"].includes(e.key)) return;
                    e.preventDefault();
                    const to = i + (e.key === "ArrowUp" ? -1 : 1);
                    if (blocks[to]?.group === b.group)
                      void send("Переместить пункт", {action: "move", indices: [i, to]});
                  }}
                  disabled={locked || (chosen.length >= 8 && !checked && b.group === target?.group)}
                  onClick={() => toggle(i)}>
                  <i aria-hidden>{(!pending && checked || diff) && <Check size={12} strokeWidth={3}/>}</i>
                  {movable && <GripVertical className="cv-grip" size={16} aria-hidden/>}
                  {b.text}
                </button>
              </> : group.length > 1 && group.length <= 8 ?
                <button className="cv-group" disabled={locked} aria-pressed={active} onClick={() => choose(active ? [] : group)}>
                  {b.text}<small>{active ? "Снять выделение" : "Выбрать все"}</small>
                </button> : b.text}
            </div>
            {!pending && insert && action !== "before" && anchor === i && marker}
            {!pending && points.has(i) && !(insert && anchor === i) &&
              <button className="cv-add-point" disabled={locked} onClick={() => addPoint(points.get(i)!)}>
                <Plus size={15}/>Добавить пункт
              </button>}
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
          changes.map((c,i) => <div className="cv-comparison" key={i}>
            {c.topic && <strong>{c.topic}</strong>}
            {c.before && <del>{c.before}</del>}{c.after || "Удалить повтор"}
          </div>)}
        <div className="cv-confirm">
          <button className="cv-primary" disabled={busy} onClick={apply}><Check size={16}/>Применить</button>
          <button disabled={busy} onClick={reject}>Отклонить</button>
        </div>
      </> : selected ? <>
        <div className="cv-scope">
          <div><small>{append ? "Новый пункт в конце блока" : target.section + " · Выбрано " + chosen.length}</small>
            {scope !== target.section && <strong>{scope}</strong>}</div>
          {canInsert && !insert && <button className="cv-delete" disabled={busy}
            onClick={() => void send(chosen.length === 1 ? "Удалить пункт" : "Удалить выбранные пункты",
              {action: "delete", indices: chosen})}>
            <Trash2 size={15}/>Удалить{chosen.length > 1 && " (" + chosen.length + ")"}
          </button>}
          <button aria-label="Снять выделение" disabled={busy} onClick={() => choose([])}><X size={17}/></button>
        </div>
        {activeTip && <div className="cv-advice-note">
          <strong><Sparkles size={14}/>Совет по вакансии</strong>
          <p>{activeTip.reason}</p>
          {activeTip.requirement && <details><summary>Из вакансии</summary><p>{activeTip.requirement}</p></details>}
          {advice && advice.length > 1 && <div className="cv-change-links">{advice.map((tip, index) =>
            <button key={tip.index} disabled={busy} aria-pressed={activeTip.index === tip.index}
              onClick={() => showTip(tip)}>Совет {index + 1}</button>)}</div>}
        </div>}
        {!manual && !insert && !activeTip && <button className="cv-tip-request" disabled={busy} onClick={async () => {
          setReviewing(true);
          try { await review(chosen, instruction.trim()); } finally { setReviewing(false); }
        }}><Sparkles size={15}/>{reviewing ? <GenerationTime label="Анализирую"/> : "Что улучшить здесь?"}</button>}
        {!manual && !append && <div className="cv-tabs">
          <button disabled={busy} aria-pressed={!insert} onClick={() => mode("rewrite")}><Sparkles size={15}/>Улучшить</button>
          {canInsert && <button disabled={busy} aria-pressed={insert} onClick={() => mode("after")}><Plus size={16}/>Новый кейс</button>}
        </div>}
        {insert && !append && <div className="cv-place">
          <button disabled={busy} aria-pressed={action === "before"} onClick={() => mode("before")}><ArrowUp size={14}/>До выделения</button>
          <button disabled={busy} aria-pressed={action === "after"} onClick={() => mode("after")}><ArrowDown size={14}/>После</button>
        </div>}
        {insert && <div className="cv-tabs">
          <button disabled={busy} aria-pressed={!writing} onClick={() => {clearStatus(); setWriting(false);}}>
            <Sparkles size={15}/>Сгенерировать</button>
          <button disabled={busy} aria-pressed={writing} onClick={() => {
            clearStatus();
            setWriting(true);
          }}><Pencil size={15}/>Вручную</button>
        </div>}
        <textarea ref={field} aria-label={manual ? "Текст пункта" : "Пожелания для Huihui"} rows={manual ? 7 : 4}
          placeholder={placeholder} value={manual ? draft : instruction} maxLength={manual ? 700 : 1200}
          disabled={busy} onChange={e => manual ? setDraft(e.target.value) : setInstruction(e.target.value)}
          onKeyDown={e => {
            if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !e.nativeEvent.isComposing) void submit();
          }}/>
        {!manual && !needsTopic && !instruction && <div className="cv-quick">
          {(insert ? ["Под требования вакансии", "Раскрыть результат"] : ["Сократить", "Уточнить реализацию"]).map(q =>
            <button key={q} disabled={busy} onClick={() => {setInstruction(q); field.current?.focus();}}>{q}</button>)}
        </div>}
        <div className="cv-confirm">
          <button className="cv-primary" disabled={busy || incomplete}
            onClick={submit}>{submitting ? <LoaderCircle className="cv-spin" size={16}/> : manual ? <Check size={16}/> : <Sparkles size={16}/>}
            {submitting ? (manual ? "Сохраняю…" : <GenerationTime/>) : manual ? (insert ? "Добавить в CV" : "Сохранить") : insert ? "Создать кейс" : "Предложить правку"}</button>
          {manual ? <button disabled={busy} onClick={() => choose(!append && target.generate ? chosen : [])}>Отмена</button> :
            !insert && chosen.length === 1 && <button disabled={busy} onClick={() => mode("edit")}><Pencil size={15}/>Вручную</button>}
        </div>
        <p>{manual ? draft.length + " / 700" : needsTopic ? "Укажите, над чем вы работали в этой компании." : "Можно оставить поле пустым. Huihui учтёт описание вакансии."}</p>
      </> : blocks.length ? <>
        {!!advice?.length && <div className="cv-advice-note">
          <strong><Sparkles size={14}/>Советы по вакансии</strong>
          {advice.map(item => <button key={item.index} onClick={() => showTip(item)} disabled={busy}>
            {locationLabel(blocks, item.index)}<ChevronRight size={14}/></button>)}
        </div>}
        <strong><List size={17}/>Разделы CV</strong>
        <nav aria-label="Разделы резюме">{blocks.map((b,i) => b.kind === "heading" &&
          <button key={i} onClick={() => scrollToBlock(dialog, i)}>{b.text}<ChevronRight size={14}/></button>)}</nav>
        <div className="cv-tip"><MousePointer2 size={17}/><p>Нажмите «Добавить пункт» под нужной компанией. Чтобы вставить кейс между пунктами, выберите один из них и нажмите «Новый кейс».</p></div>
      </> : <button className="cv-primary" disabled={busy} onClick={restoreBlocks}>
        <FilePenLine size={15}/>{busy ? "Открываю…" : "Включить редактор"}</button>}
      {status && <div role="status" ref={feedback}>{status}</div>}
    </div>
  </div>;
}
