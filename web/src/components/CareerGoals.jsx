import { useCallback, useEffect, useState } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { Spinner, useToast } from "./ui";

const GRADES = ["Intern", "Junior", "Junior+", "Middle", "Middle+", "Senior", "Lead"];
const empty = (professionId = "") => ({ profession_id: professionId, position: "", grade: "Junior",
  desired_salary: "", currency: "RUR", salary_gross: null, region: "", work_format: "", experience: "", tech_stack: "",
  english_level: "", target_company: "", vacancy_id: "", resume_text: "", projects: "", portfolio_url: "" });

export default function CareerGoals({ professions, onStart }) {
  const [goals, setGoals] = useState(null);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(empty());
  const [busy, setBusy] = useState(false);
  const [resumeBusy, setResumeBusy] = useState("");
  const [error, setError] = useState("");
  const toast = useToast();
  const load = useCallback(() => api("/api/interview-training/goals").then((r) => setGoals(r.goals)).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  function open(goal = null) {
    setEditing(goal || { id: null });
    setForm(goal ? { ...goal, desired_salary: goal.desired_salary ?? "", tech_stack: (goal.tech_stack || []).join(", ") } : empty());
    setError("");
  }

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = { ...form, desired_salary: form.desired_salary === "" ? null : Number(form.desired_salary),
      tech_stack: form.tech_stack.split(",").map((s) => s.trim()).filter(Boolean) };
    delete body.id; delete body.created_at; delete body.updated_at;
    delete body.profession_title; delete body.profession_mismatch;
    try {
      if (editing.id) await api(`/api/interview-training/goals/${editing.id}`, { method: "PUT", body });
      else await api("/api/interview-training/goals", { method: "POST", body });
      setEditing(null);
      await load();
      toast("Карьерная цель сохранена", "success");
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function remove(goal) {
    if (!window.confirm("Удалить карьерную цель и связанные с ней материалы?")) return;
    try { await api(`/api/interview-training/goals/${goal.id}`, { method: "DELETE" }); await load(); toast("Цель удалена", "success"); }
    catch (e) { setError(e.message); }
  }

  async function uploadResume(goal, file) {
    if (!file) return;
    setResumeBusy(goal.id); setError("");
    const form = new FormData(); form.append("file", file);
    try { await api(`/api/interview-training/goals/${goal.id}/resume`, { method: "POST", form });
      await load(); toast("Текст резюме извлечён", "success"); }
    catch (e) { setError(e.message); }
    finally { setResumeBusy(""); }
  }

  async function analyzeResume(goal) {
    setResumeBusy(goal.id); setError("");
    try { await api(`/api/interview-training/goals/${goal.id}/resume/analyze`, { method: "POST" });
      await load(); toast("Анализ резюме готов", "success"); }
    catch (e) { setError(e.message); }
    finally { setResumeBusy(""); }
  }

  async function deleteResume(goal) {
    if (!window.confirm("Удалить текст и анализ резюме из карьерной цели?")) return;
    try { await api(`/api/interview-training/goals/${goal.id}/resume`, { method: "DELETE" }); await load(); }
    catch (e) { setError(e.message); }
  }

  const field = (key, label, type = "text", options = {}) => <label key={key} className="block text-sm text-zinc-300">{label}
    <input type={type} value={form[key] ?? ""} required={options.required} min={options.min}
      onChange={(e) => setForm((current) => ({ ...current, [key]: e.target.value }))}
      className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white outline-none focus:border-violet-400" /></label>;

  return <div className="space-y-5">
    <div className="flex items-center justify-between gap-3"><div><h2 className="text-xl font-semibold">Карьерные цели</h2>
      <p className="text-sm text-zinc-400">Укажите позицию и ожидания для тренировок. Резюме можно оставить пустым.</p></div>
      <button className="btn-primary flex items-center gap-2" onClick={() => open()}><Plus className="h-4 w-4" /> Добавить цель</button></div>
    {error && <p role="alert" className="rounded-xl bg-rose-500/10 p-3 text-sm text-rose-200">{error}</p>}
    {editing && <form onSubmit={save} className="space-y-4 rounded-2xl border border-violet-400/25 bg-ink-900 p-5">
      <h3 className="text-lg font-semibold">{editing.id ? "Изменить цель" : "Новая цель"}</h3>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="block text-sm text-zinc-300">Профессия<select value={form.profession_id} required
          onChange={(e) => setForm((current) => ({ ...current, profession_id: e.target.value }))}
          className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white">
          <option value="" disabled>Выберите профессию для вопросов</option>
          {professions.map((profession) => <option key={profession.id} value={profession.id}>{profession.title}</option>)}</select></label>
        {field("position", "Желаемая должность")}
        <label className="block text-sm text-zinc-300">Грейд<select value={form.grade}
          onChange={(e) => setForm((current) => ({ ...current, grade: e.target.value }))}
          className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white">
          {GRADES.map((grade) => <option key={grade}>{grade}</option>)}</select></label>
        {field("desired_salary", "Желаемая зарплата", "number", { min: 0 })}
        {field("currency", "Валюта (например, RUR)")}
        <label className="block text-sm text-zinc-300">Зарплата до или после налога<select value={form.salary_gross == null ? "unknown" : form.salary_gross ? "gross" : "net"}
          onChange={(e) => setForm((current) => ({ ...current, salary_gross: e.target.value === "unknown" ? null : e.target.value === "gross" }))}
          className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white">
          <option value="unknown">Не указано</option><option value="gross">До вычета налога</option><option value="net">После вычета налога</option></select></label>
        {field("region", "Регион")}
        {field("work_format", "Формат работы")}
        {field("experience", "Опыт работы")}
        {field("tech_stack", "Технологии (через запятую)")}
        {field("english_level", "Английский язык")}
        {field("target_company", "Целевая компания")}
        {field("vacancy_id", "ID вакансии HeadHunter")}
        {field("portfolio_url", "Портфолио или GitHub", "url")}
      </div>
      <label className="block text-sm text-zinc-300">Проекты<textarea rows={3} value={form.projects} onChange={(e) => setForm((current) => ({ ...current, projects: e.target.value }))}
        className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white" /></label>
      <label className="block text-sm text-zinc-300">Резюме (текст)<textarea rows={5} value={form.resume_text} onChange={(e) => setForm((current) => ({ ...current, resume_text: e.target.value }))}
        className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white" /></label>
      <div className="flex gap-2"><button className="btn-primary" disabled={busy}>{busy ? "Сохраняем…" : "Сохранить"}</button>
        <button className="btn-ghost" type="button" onClick={() => setEditing(null)}>Отмена</button></div>
    </form>}
    {!goals ? <Spinner className="h-6 w-6" /> : goals.length ? <div className="grid gap-3 md:grid-cols-2">{goals.map((goal) => <article key={goal.id} className="rounded-2xl border border-white/10 bg-ink-900 p-5">
      <div className="flex justify-between gap-2"><div><h3 className="text-lg font-semibold">{goal.position || professions.find((p) => p.id === goal.profession_id)?.title || "Профессия"}</h3>
        <p className="mt-1 text-sm text-violet-300">Вопросы по профессии: {goal.profession_title || "не найдена"}</p>
        <p className="mt-1 text-sm text-zinc-400">{goal.grade}{goal.region ? ` · ${goal.region}` : ""}{goal.target_company ? ` · ${goal.target_company}` : ""}</p></div>
        <div className="flex"><button className="btn-icon" onClick={() => open(goal)} title="Изменить" aria-label="Изменить цель"><Pencil className="h-4 w-4" /></button>
          <button className="btn-icon" onClick={() => remove(goal)} title="Удалить" aria-label="Удалить цель"><Trash2 className="h-4 w-4" /></button></div></div>
      {goal.desired_salary != null && <p className="mt-3 text-sm text-zinc-300">Ожидание: {goal.desired_salary.toLocaleString("ru-RU")} {goal.currency}</p>}
      {goal.profession_mismatch && <p role="alert" className="mt-3 rounded-lg bg-amber-400/10 p-3 text-sm text-amber-200">Должность и профессия для вопросов не совпадают. Нажмите «Изменить цель» и выберите нужную профессию.</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-zinc-400">
        <label className="btn-ghost cursor-pointer">{resumeBusy === goal.id ? "Обрабатываем…" : "Загрузить PDF, DOCX или TXT"}
          <input type="file" accept=".pdf,.docx,.txt" className="sr-only" disabled={resumeBusy === goal.id} onChange={(e) => uploadResume(goal, e.target.files?.[0])} /></label>
        {goal.resume_text && <><span>{goal.resume_filename || "Текст резюме"}</span>
          <button className="btn-ghost" disabled={resumeBusy === goal.id} onClick={() => analyzeResume(goal)}>Анализировать с ИИ</button>
          <button className="btn-ghost" onClick={() => deleteResume(goal)}>Удалить резюме</button></>}
      </div>
      {goal.resume_analysis && <div className="mt-3 rounded-xl border border-violet-400/20 bg-violet-400/5 p-3 text-sm">
        <p className="text-xs text-violet-300">Анализ ИИ по тексту резюме</p><p className="mt-1 text-zinc-300">{goal.resume_analysis.summary}</p>
        {goal.resume_analysis.skills?.length > 0 && <p className="mt-2 text-zinc-400">Заявленные навыки: {goal.resume_analysis.skills.join(", ")}</p>}
        {goal.resume_analysis.questions_to_verify?.length > 0 && <p className="mt-2 text-zinc-400">Проверить на интервью: {goal.resume_analysis.questions_to_verify.join("; ")}</p>}</div>}
      {onStart && <button className="btn-primary mt-4" disabled={goal.profession_mismatch} onClick={() => onStart(goal)}>Начать тренировку</button>}
    </article>)}</div> : <p className="rounded-xl border border-white/10 bg-ink-900 p-5 text-sm text-zinc-400">Целей пока нет. Добавьте первую для настройки тренировки.</p>}
  </div>;
}
