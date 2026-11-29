"use client";
export const regions = ["EMEA", "EUROPE", "USA", "CANADA", "ASIA", "OTHER"] as const;
export function RegionTabs({value, counts, total, onChange}: {value: string; counts?: Record<string, number>;
  total?: number; onChange: (value: string) => void}) {
  return <div className="region-tabs" role="group" aria-label="Регион вакансий">
    {["", ...regions].map(region => <button key={region} type="button" className={`button ${value === region ? "primary" : ""}`}
      aria-pressed={value === region} onClick={() => onChange(region)}>{region || "Все регионы"}
      {(region ? counts?.[region] : total) !== undefined && <span className="region-count">{region ? counts?.[region] : total}</span>}</button>)}
  </div>;
}
