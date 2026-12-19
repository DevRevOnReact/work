import { useState } from "react";
import { emptyFilters } from "@/lib/search-filters";
import type { Resume, SavedSearch, SearchInput } from "@/lib/types";
import { SearchFilters } from "./search-filters";

export function SearchEditor({initialResume, selected, resumes, pending, onSave, onCancel}: {
  initialResume: string; selected: SavedSearch | null; resumes: Resume[]; pending: boolean;
  onSave: (body: SearchInput) => Promise<void>; onCancel: () => void;
}) {
  const initial = resumes.find(r => r.id === (selected?.resume_id || initialResume))
    ?? resumes.find(r => r.active) ?? resumes[0];
  const preset = initial?.search_defaults;
  const [name, setName] = useState(selected?.name || preset?.name || "");
  const [resume, setResume] = useState(selected?.resume_id || initial?.id || "");
  const [enabled, setEnabled] = useState(selected?.enabled ?? true);
  const [filters, setFilters] = useState(() => {
    if (!selected) return {...emptyFilters, ...preset?.filters};
    const saved = {...emptyFilters, ...selected.filters};
    // Only prefill untouched, automatically created searches.
    const original = {...preset?.filters, title: "", skills: ""};
    if (preset && selected.name === preset.name &&
        Object.keys(emptyFilters).every(k => saved[k as keyof typeof saved] === original[k as keyof typeof original]))
      return {...preset.filters};
    return saved;
  });
  const defaults = resumes.find(r => r.id === resume)?.search_defaults;
  function choose(id: string) {
    const next = resumes.find(r => r.id === id)?.search_defaults;
    setResume(id);
    if (!name || name === defaults?.name) setName(next?.name || "");
    setFilters(previous => {
      const updated = {...previous};
      for (const key of ["direction", "title", "skills", "skills_mode"] as const) {
        if (previous[key] === (defaults?.filters[key] ?? emptyFilters[key]) || (!previous[key] && !!selected))
          updated[key] = next?.filters[key] ?? emptyFilters[key] ?? "";
      }
      return updated;
    });
  }
  return <form className="panel padded search-editor" onSubmit={e => {
    e.preventDefault(); void onSave({name, resume_id: resume, enabled, filters});
  }}><h2>{selected ? "Настройки поиска" : "Новый поиск"}</h2>
    <label>Направление<select value={filters.direction || ""} onChange={e => setFilters({...filters, direction: e.target.value})}>
      <option value="">По выбранному резюме</option><option value="frontend">Frontend</option><option value="fullstack">Full-stack</option>
      <option value="applied_ai">Applied AI</option><option value="backend">Python backend</option></select></label>
    <fieldset disabled={pending}>
      <div className="form-grid two">
        <label>Название поиска<input required maxLength={120} value={name} onChange={e => setName(e.target.value)} placeholder="Frontend · удалённо"/></label>
        <label>Резюме<select aria-label="Резюме" required value={resume} onChange={e => choose(e.target.value)}>
          <option value="">Выберите резюме</option>{resumes.map(r => <option key={r.id} value={r.id}>{r.filename}</option>)}</select></label>
      </div>
      {defaults && <div className="button-row">
        <small>{["Из резюме", defaults.headline, defaults.years ? "Стаж в годах — " + defaults.years : "", defaults.location].filter(Boolean).join(" · ")}</small>
        <button type="button" className="text-button" onClick={() => {
          const {direction, title, skills, skills_mode} = defaults.filters;
          setFilters({...filters, direction, title, skills, skills_mode});
        }}>Подставить направление, должности и навыки</button>
      </div>}
      <SearchFilters value={filters} onChange={setFilters}/>
      <label className="check-label"><input type="checkbox" checked={enabled} onChange={e => setEnabled(e.target.checked)}/>
        Обновлять каждые 3 часа · за выбранный период публикации</label>
      <div className="button-row"><button className="button primary" disabled={!resume || !name.trim()}>{pending ? "Сохраняем…" : "Сохранить настройки"}</button>
        <button className="button" type="button" onClick={onCancel}>Отмена</button></div>
      <p className="hint">После изменения фильтров запустите поиск, чтобы получить новые результаты. Общие условия профиля учитываются при оценке.</p>
    </fieldset>
  </form>;
}
