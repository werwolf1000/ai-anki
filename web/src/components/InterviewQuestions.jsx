import { useCallback, useEffect, useState } from "react";
import { Pencil, Plus, Sparkles, Trash2, Upload } from "lucide-react";
import { api } from "../lib/api";
import { Spinner, useToast } from "./ui";

const GRADES = ["Intern", "Junior", "Junior+", "Middle", "Middle+", "Senior", "Lead"];
const SECTIONS = [["hr", "HR"], ["technical", "Технический"], ["practice", "Код"], ["algorithm", "Алгоритмы"],
  ["debug", "Отладка"], ["review", "Code Review"], ["design", "System Design"]];
const empty = (professionId) => ({ profession_id: professionId, company_name: "", grade: "", section: "technical", language: "",
  question: "", reference: "", source_kind: "manual", source_url: "", license: "", checks: "", shared: false });

export default function InterviewQuestions({ professions, user }) {
  const [questions, setQuestions] = useState(null);
  const [professionId, setProfessionId] = useState(professions[0]?.id || "");
  const [grade, setGrade] = useState("Junior");
  const [editing, setEditing] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(empty(professions[0]?.id || ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toast = useToast();
  const load = useCallback(() => api(`/api/interview-training/questions?profession_id=${encodeURIComponent(professionId)}`)
    .then((r) => setQuestions(r.questions)).catch((e) => setError(e.message)), [professionId]);
  useEffect(() => { load(); }, [load]);

  async function save(event) {
    event.preventDefault(); setBusy(true); setError("");
    try { await api(editingId ? `/api/interview-training/questions/${editingId}` : "/api/interview-training/questions",
      { method: editingId ? "PUT" : "POST", body: form });
      setEditing(false); setEditingId(null); await load(); toast(editingId ? "Вопрос обновлён" : "Вопрос добавлен", "success"); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function generate() {
    setBusy(true); setError("");
    try { await api("/api/interview-training/questions/generate", { method: "POST", body: { profession_id: professionId, grade } });
      await load(); toast("Вопросы сгенерированы и помечены как вопросы ИИ", "success"); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function importFile(file) {
    if (!file) return;
    setBusy(true); setError("");
    const formData = new FormData(); formData.append("profession_id", professionId); formData.append("file", file);
    try { const result = await api("/api/interview-training/questions/import", { method: "POST", form: formData });
      await load(); toast(`Импортировано: ${result.created}. Повторов: ${result.duplicates}. Ошибок: ${result.invalid}.`, "success"); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function remove(question) {
    if (!window.confirm("Удалить вопрос из базы?")) return;
    try { await api(`/api/interview-training/questions/${question.id}`, { method: "DELETE" }); await load(); }
    catch (e) { setError(e.message); }
  }

  return <section className="space-y-5"><div><h2 className="text-xl font-semibold">База вопросов</h2>
    <p className="text-sm text-zinc-400">Сохранённые вопросы участвуют в новых тренировках. Вопросы ИИ отмечены отдельно; для открытых источников нужны ссылка и лицензия.</p></div>
    <div className="flex flex-wrap items-end gap-3"><label className="text-sm text-zinc-300">Профессия<select value={professionId} onChange={(e) => { setProfessionId(e.target.value); setForm(empty(e.target.value)); }}
      className="mt-1 block rounded-lg border border-white/10 bg-ink-900 px-3 py-2 text-white">{professions.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}</select></label>
      <label className="text-sm text-zinc-300">Грейд для генерации<select value={grade} onChange={(e) => setGrade(e.target.value)}
        className="mt-1 block rounded-lg border border-white/10 bg-ink-900 px-3 py-2 text-white">{GRADES.map((item) => <option key={item}>{item}</option>)}</select></label>
      <button className="btn-ghost flex items-center gap-2" disabled={busy} onClick={generate}><Sparkles className="h-4 w-4" /> Сгенерировать</button>
      <label className={`btn-ghost flex cursor-pointer items-center gap-2 ${busy ? "opacity-50" : ""}`}><Upload className="h-4 w-4" /> Импортировать файл
        <input type="file" className="sr-only" accept=".txt,.md,.json,.csv,.pdf,.docx" disabled={busy}
          onChange={(e) => { importFile(e.target.files?.[0]); e.target.value = ""; }} /></label>
      <button className="btn-primary flex items-center gap-2" onClick={() => { setForm(empty(professionId)); setEditingId(null); setEditing(true); }}><Plus className="h-4 w-4" /> Добавить вопрос</button></div>
    {error && <p role="alert" className="rounded-xl bg-rose-500/10 p-3 text-sm text-rose-300">{error}</p>}
    {editing && <form onSubmit={save} className="space-y-3 rounded-xl border border-violet-400/20 bg-ink-900 p-5">
      <h3 className="font-semibold">{editingId ? "Редактировать вопрос" : "Новый вопрос"}</h3>
      <div className="grid gap-3 md:grid-cols-2"><label className="text-sm text-zinc-300">Раздел<select value={form.section} onChange={(e) => setForm((v) => ({ ...v, section: e.target.value, checks: e.target.value === "practice" ? v.checks : "" }))}
        className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white">{SECTIONS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}</select></label>
        <label className="text-sm text-zinc-300">Грейд<select value={form.grade} onChange={(e) => setForm((v) => ({ ...v, grade: e.target.value }))}
          className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white"><option value="">Все</option>{GRADES.map((item) => <option key={item}>{item}</option>)}</select></label>
        {[["company_name", "Компания (если вопрос относится к ней)"], ["language", "Язык кода (python/php)"], ["source_url", "URL источника"], ["license", "Лицензия источника"]].map(([key, label]) => <label key={key} className="text-sm text-zinc-300">{label}
          <input value={form[key]} onChange={(e) => setForm((v) => ({ ...v, [key]: e.target.value }))}
            className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white" /></label>)}</div>
      <label className="block text-sm text-zinc-300">Вопрос<textarea required minLength={10} rows={3} value={form.question} onChange={(e) => setForm((v) => ({ ...v, question: e.target.value }))}
        className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white" /></label>
      <label className="block text-sm text-zinc-300">Ожидаемые элементы ответа<textarea required minLength={10} rows={4} value={form.reference} onChange={(e) => setForm((v) => ({ ...v, reference: e.target.value }))}
        className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white" /></label>
      {form.section === "practice" && <label className="block text-sm text-zinc-300">Проверочный скрипт (необязательно)
        <textarea rows={6} value={form.checks || ""} onChange={(e) => setForm((v) => ({ ...v, checks: e.target.value }))}
          placeholder="Python: assert ... или PHP: <?php ..." className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 font-mono text-xs text-white" />
        <span className="mt-1 block text-xs text-zinc-500">Скрипт запускается в изолированном worker. Добавьте проверки решения; успешное завершение помечается автоматически. Для PHP начните с &lt;?php.</span></label>}
      <label className="block text-sm text-zinc-300">Происхождение<select value={form.source_kind} onChange={(e) => setForm((v) => ({ ...v, source_kind: e.target.value }))}
        className="mt-1 block rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white"><option value="manual">Добавлен вручную</option>
        <option value="public">Открытый источник</option></select></label>
      {user?.is_admin && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.shared} onChange={(e) => setForm((v) => ({ ...v, shared: e.target.checked }))} />Доступен всем пользователям</label>}
      <div className="flex gap-2"><button className="btn-primary" disabled={busy}>Сохранить</button><button type="button" className="btn-ghost" onClick={() => { setEditing(false); setEditingId(null); }}>Отмена</button></div></form>}
    {!questions ? <Spinner className="h-6 w-6" /> : questions.length ? <div className="space-y-3">{questions.map((q) => <article key={q.id} className="rounded-xl border border-white/10 bg-ink-900 p-4">
      <div className="flex justify-between gap-2"><div><div className="text-xs text-violet-300">{q.section} · {q.grade || "все уровни"} · {q.shared ? "общий" : "личный"} · {q.source_kind}</div>
        <h3 className="mt-2 font-semibold">{q.question}</h3></div>{(!q.shared || user?.is_admin) && <div className="flex gap-1">
          <button className="btn-icon" aria-label="Редактировать вопрос" onClick={() => { setForm({ ...empty(professionId), ...q,
            source_kind: q.source_kind === "ai" ? "manual" : q.source_kind }); setEditingId(q.id); setEditing(true); }}><Pencil className="h-4 w-4" /></button>
          <button className="btn-icon" aria-label="Удалить вопрос" onClick={() => remove(q)}><Trash2 className="h-4 w-4" /></button></div>}</div>
      <p className="mt-2 text-sm text-zinc-400">{q.reference ? `Ожидаемый ответ: ${q.reference}` : "Ожидаемый ответ откроется в отчёте после тренировки"}</p>{q.company_name && <p className="mt-2 text-xs text-zinc-500">Компания: {q.company_name}</p>}
      {q.source_url?.startsWith("https://") && <a href={q.source_url} target="_blank" rel="noopener noreferrer" className="mt-2 inline-block text-xs text-violet-300">Источник · {q.license || "условия не указаны"}</a>}
    </article>)}</div> : <p className="rounded-xl border border-white/10 bg-ink-900 p-5 text-sm text-zinc-400">Сохранённых вопросов для этой профессии пока нет.</p>}
  </section>;
}
