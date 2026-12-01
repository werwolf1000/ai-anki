import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { Spinner } from "./ui";

export default function InterviewStatistics({ onOpen }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api("/api/interview-training/statistics").then(setData).catch((e) => setError(e.message)); }, []);
  if (error) return <p role="alert" className="rounded-xl bg-rose-500/10 p-3 text-sm text-rose-300">{error}</p>;
  if (!data) return <Spinner className="h-6 w-6" />;
  const chart = data.sessions;
  const points = chart.map((item, index) => ({ x: chart.length === 1 ? 320 : 40 + index * 560 / (chart.length - 1),
    y: 170 - item.score * 1.4, item }));
  return <section className="space-y-5"><div><h2 className="text-xl font-semibold">Статистика прогресса</h2>
    <p className="text-sm text-zinc-400">Динамика тренировок и выполнения плана. {data.comparison_note}</p></div>
    <div className="grid gap-3 sm:grid-cols-3">{[
      ["Завершено тренировок", data.completed_count], ["Средний балл", data.average_score ?? "—"],
      ["Шагов плана", `${data.plan_tasks_done}/${data.plan_tasks_total}`],
    ].map(([label, value]) => <div key={label} className="rounded-xl border border-white/10 bg-ink-900 p-4"><p className="text-xs text-zinc-400">{label}</p>
      <p className="mt-2 text-2xl font-semibold">{value}</p></div>)}</div>
    {chart.length ? <><div className="rounded-2xl border border-white/10 bg-ink-900 p-5"><h3 className="font-semibold">Баллы по попыткам</h3>
      <svg viewBox="0 0 640 200" role="img" aria-label="График баллов тренировок по времени" className="mt-4 w-full">
        {[0, 50, 100].map((value) => <g key={value}><line x1="40" y1={170 - value * 1.4} x2="600" y2={170 - value * 1.4} stroke="#ffffff22" />
          <text x="6" y={174 - value * 1.4} fill="#a1a1aa" fontSize="11">{value}</text></g>)}
        {points.length > 1 && <polyline points={points.map((point) => `${point.x},${point.y}`).join(" ")} fill="none" stroke="#a78bfa" strokeWidth="3" />}
        {points.map((point) => <circle key={point.item.id} cx={point.x} cy={point.y} r="5" fill="#c4b5fd"><title>{point.item.profession_title}: {point.item.score}/100</title></circle>)}
      </svg></div>
      <div className="grid gap-3 md:grid-cols-2"><div className="rounded-2xl border border-white/10 bg-ink-900 p-5"><h3 className="font-semibold">Секции</h3>
        <div className="mt-3 space-y-2">{Object.entries(data.section_averages).map(([key, value]) => <div key={key} className="flex justify-between text-sm"><span>{key}</span><span>{value}/100</span></div>)}</div></div>
        <div className="rounded-2xl border border-white/10 bg-ink-900 p-5"><h3 className="font-semibold">Компетенции</h3>
          <div className="mt-3 max-h-60 space-y-2 overflow-y-auto">{[...data.competencies].sort((a, b) => a.average_score - b.average_score).map((item) => <div key={item.name} className="flex justify-between gap-3 text-sm"><span>{item.name}</span>
            <span className="whitespace-nowrap text-zinc-400">{item.average_score}/100 · {item.session_count}</span></div>)}</div></div></div>
      <div className="space-y-2"><h3 className="font-semibold">Попытки</h3>{[...chart].reverse().map((item) => <button key={item.id} onClick={() => onOpen(item.id)} className="flex w-full flex-wrap items-center justify-between gap-2 rounded-xl border border-white/10 bg-ink-900 p-4 text-left hover:border-violet-400/40">
        <span><b>{item.profession_title}</b> · {item.grade} · {new Date(item.started_at).toLocaleDateString("ru-RU")}</span>
        <span className="text-sm text-zinc-300">{item.score}/100 · {item.question_count} вопросов{item.comparison ? item.comparison.comparable ? ` · ${item.comparison.score_delta > 0 ? "+" : ""}${item.comparison.score_delta} к прошлой` : " · сценарии несопоставимы" : ""}</span></button>)}</div></>
      : <p className="rounded-xl border border-white/10 bg-ink-900 p-5 text-sm text-zinc-400">Завершите первую тренировку, чтобы увидеть статистику.</p>}
  </section>;
}
