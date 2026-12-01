import { useCallback, useEffect, useState } from "react";
import { BookOpenText, BriefcaseBusiness, Pencil, Plus, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { Spinner, useToast } from "../components/ui";

const list = (value) => value.split(/[,\n]/).map((part) => part.trim()).filter(Boolean);
const joined = (value) => (value || []).join(", ");

function professionForm(profession) {
  return {
    title: profession?.title || "", alternate_titles: joined(profession?.alternate_titles),
    search_queries: joined(profession?.search_queries), excluded_words: joined(profession?.excluded_words),
    specializations: joined(profession?.specializations), region: profession?.region || "",
    grades: joined(profession?.grades), book_id: profession?.book_id || "",
    decks: joined(profession?.decks), sources: joined(profession?.sources || ["hh"]),
  };
}

export default function InterviewTraining({ navigate }) {
  const [professions, setProfessions] = useState(null);
  const [tab, setTab] = useState("overview");
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(professionForm(null));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toast = useToast();

  const load = useCallback(async () => {
    try { setProfessions((await api("/api/interview-training/professions")).professions); setError(""); }
    catch (e) { setError(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);

  function openForm(profession = null) {
    setEditing(profession || { id: null, custom: true });
    setForm(professionForm(profession));
    setError("");
  }

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = {
      title: form.title.trim(), alternate_titles: list(form.alternate_titles),
      search_queries: list(form.search_queries), excluded_words: list(form.excluded_words),
      specializations: list(form.specializations), region: form.region.trim(),
      grades: list(form.grades), book_id: form.book_id.trim(), decks: list(form.decks),
      sources: list(form.sources),
    };
    try {
      if (editing.id) await api(`/api/interview-training/professions/${editing.id}`, { method: "PUT", body });
      else await api("/api/interview-training/professions", { method: "POST", body });
      setEditing(null);
      await load();
      toast("Профессия сохранена", "success");
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function remove(profession) {
    if (!window.confirm(`Удалить профессию «${profession.title}»?`)) return;
    try {
      await api(`/api/interview-training/professions/${profession.id}`, { method: "DELETE" });
      await load();
      toast("Профессия удалена", "success");
    } catch (e) { setError(e.message); }
  }

  return <div className="space-y-6">
    <header><h1 className="text-3xl font-extrabold tracking-tight">Собеседования</h1>
      <p className="mt-2 max-w-3xl text-sm text-zinc-400">Подготовка к трудоустройству по профессиям и требованиям работодателей.</p></header>
    <nav className="flex flex-wrap gap-2 border-b border-white/10 pb-3" aria-label="Разделы собеседований">
      {[{ id: "overview", label: "Обзор" }, { id: "professions", label: "Профессии" }].map((item) =>
        <button key={item.id} className={tab === item.id ? "btn-primary" : "btn-ghost"} aria-current={tab === item.id ? "page" : undefined}
          onClick={() => { setTab(item.id); setEditing(null); setError(""); }}>{item.label}</button>)}
    </nav>
    {error && <p role="alert" className="rounded-xl border border-rose-500/20 bg-rose-500/10 p-3 text-sm text-rose-200">{error}</p>}
    {!professions ? <Spinner className="h-6 w-6" /> : tab === "overview" ? <div className="grid gap-4 md:grid-cols-2">
      <section className="rounded-2xl border border-white/10 bg-ink-900 p-6"><BriefcaseBusiness className="h-6 w-6 text-violet-300" />
        <h2 className="mt-4 text-xl font-semibold">Профессии</h2>
        <p className="mt-2 text-sm text-zinc-400">{professions.filter((p) => !p.custom).length} профессий из учебных треков · {professions.filter((p) => p.custom).length} личных</p>
        <button className="btn-primary mt-5" onClick={() => setTab("professions")}>Настроить профессии</button></section>
      <section className="rounded-2xl border border-white/10 bg-ink-900 p-6"><BookOpenText className="h-6 w-6 text-violet-300" />
        <h2 className="mt-4 text-xl font-semibold">Связь с обучением</h2>
        <p className="mt-2 text-sm text-zinc-400">Встроенные профессии связаны с учебниками и колодами AI Anki.</p>
        <button className="btn-ghost mt-5" onClick={() => navigate({ view: "tracks" })}>Открыть учебные треки</button></section>
    </div> : <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="text-xl font-semibold">Профессии для поиска</h2>
        <p className="text-sm text-zinc-400">Изменения встроенных профессий сохраняются только для вашего аккаунта.</p></div>
        <button className="btn-primary flex items-center gap-2" onClick={() => openForm()}><Plus className="h-4 w-4" /> Своя профессия</button></div>
      {editing && <form onSubmit={save} className="space-y-4 rounded-2xl border border-violet-400/25 bg-ink-900 p-5">
        <h3 className="text-lg font-semibold">{editing.id ? "Параметры профессии" : "Новая профессия"}</h3>
        <div className="grid gap-3 md:grid-cols-2">
          {[
            ["title", "Название", "text"], ["alternate_titles", "Другие названия (через запятую)", "text"],
            ["search_queries", "Поисковые запросы", "text"], ["excluded_words", "Исключающие слова", "text"],
            ["specializations", "Специализации", "text"], ["region", "Регион", "text"],
            ["grades", "Уровни", "text"], ["sources", "Источники", "text"],
            ["book_id", "ID учебника", "text"], ["decks", "Колоды", "text"],
          ].map(([key, label, type]) => <label key={key} className="block text-sm text-zinc-300">{label}
            <input type={type} value={form[key]} required={key === "title"} disabled={!editing.custom && ["title", "book_id", "decks"].includes(key)}
              onChange={(event) => setForm((current) => ({ ...current, [key]: event.target.value }))}
              className="mt-1 w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white outline-none focus:border-violet-400 disabled:opacity-50" /></label>)}
        </div>
        <div className="flex gap-2"><button className="btn-primary" disabled={busy}>{busy ? "Сохраняем…" : "Сохранить"}</button>
          <button type="button" className="btn-ghost" onClick={() => setEditing(null)}>Отмена</button></div>
      </form>}
      <div className="grid gap-3 lg:grid-cols-2">{professions.map((profession) => <article key={profession.id} className="rounded-2xl border border-white/10 bg-ink-900 p-5">
        <div className="flex items-start justify-between gap-2"><div><h3 className="text-lg font-semibold">{profession.title}</h3>
          <p className="mt-1 text-xs text-zinc-500">{profession.custom ? "Личная профессия" : "Учебный трек AI Anki"}</p></div>
          <div className="flex gap-1"><button className="btn-icon" title="Изменить" aria-label={`Изменить ${profession.title}`} onClick={() => openForm(profession)}><Pencil className="h-4 w-4" /></button>
            {profession.custom && <button className="btn-icon" title="Удалить" aria-label={`Удалить ${profession.title}`} onClick={() => remove(profession)}><Trash2 className="h-4 w-4" /></button>}</div></div>
        <p className="mt-3 text-sm text-zinc-400">Поиск: {joined(profession.search_queries) || "не задан"}</p>
        {profession.region && <p className="mt-1 text-xs text-zinc-500">Регион: {profession.region}</p>}
        {profession.book_id && <button className="mt-4 flex items-center gap-2 text-sm text-violet-300 hover:text-white" onClick={() => navigate({ view: "textbook", book: profession.book_id })}><BookOpenText className="h-4 w-4" /> Открыть учебник</button>}
      </article>)}</div>
    </div>}
  </div>;
}
