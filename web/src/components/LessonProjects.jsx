import { useEffect, useRef, useState } from "react";
import { FolderCode, Sparkles } from "lucide-react";
import { api } from "../lib/api";
import { Spinner, useToast } from "./ui";

export function ProjectActions({ project, userId, onChange }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);

  async function remove(detach) {
    if (!detach && !window.confirm(`Удалить проект «${project.title}» вместе с файлами, историей и прогрессом?`)) return;
    setBusy(true);
    try {
      await api(`/api/practice/${project.id}${detach ? "/lesson" : ""}`, { method: "DELETE" });
      if (!detach) {
        try { localStorage.removeItem(`anki:practice:${userId}:${project.id}`); } catch { /* local storage unavailable */ }
      }
      onChange(project.id, detach);
      toast(detach ? "Проект убран из темы и доступен в разделе «Проекты»" : "Проект удалён", "success");
    } catch (e) { toast(e.message, "error"); }
    finally { setBusy(false); }
  }

  return <div className="flex flex-wrap gap-3 text-xs">
    {project.lesson && <button className="text-zinc-400 hover:text-white" disabled={busy} onClick={() => remove(true)}>Убрать из темы</button>}
    <button className="text-rose-300 hover:text-rose-200" disabled={busy} onClick={() => remove(false)}>Удалить проект</button>
  </div>;
}

function GenerateButton({ book, lesson, onCreated, disabled, onBusy }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  async function generate() {
    setBusy(true); setError(""); onBusy?.(true);
    try {
      const project = await api("/api/practice/lesson", { method: "POST", body: { book, lesson } });
      if (mounted.current) onCreated(project);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); onBusy?.(false); }
  }

  return <div>
    <button className="btn-ghost" onClick={generate} disabled={disabled || busy || !lesson}>
      {busy ? <Spinner /> : <Sparkles className="h-4 w-4" />}{busy ? "Создаётся проект…" : "Сгенерировать проект"}
    </button>
    {error && <p role="alert" className="mt-2 text-sm text-rose-300">{error}</p>}
  </div>;
}

export function ProjectPicker({ onCreated }) {
  const [topics, setTopics] = useState([]);
  const [book, setBook] = useState("");
  const [lesson, setLesson] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    api("/api/practice/topics").then(setTopics).catch((e) => setError(e.message));
  }, []);
  const lessons = topics.find((t) => t.id === book)?.lessons || [];
  return <div className="glass space-y-3 p-4">
    <fieldset disabled={busy} className="grid gap-3 sm:grid-cols-2">
      <label><span className="label">Учебник</span><select className="input" value={book} onChange={(e) => { setBook(e.target.value); setLesson(""); }}>
        <option value="">Выберите учебник</option>
        {topics.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
      </select></label>
      <label><span className="label">Тема проекта</span><select className="input" disabled={!book} value={lesson} onChange={(e) => setLesson(e.target.value)}>
        <option value="">Выберите тему</option>
        {lessons.map((t) => <option key={t}>{t}</option>)}
      </select></label>
    </fieldset>
    {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
    <GenerateButton book={book} lesson={lesson} onCreated={onCreated} onBusy={setBusy} />
  </div>;
}

export default function LessonProjects({ book, lesson, userId, onOpen }) {
  const [projects, setProjects] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api("/api/practice/lesson?" + new URLSearchParams({ book, lesson }))
      .then(setProjects).catch((e) => setError(e.message));
  }, [book, lesson]);

  return <section className="glass space-y-3 p-5 sm:p-6">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h3 className="flex items-center gap-2 font-semibold"><FolderCode className="h-4 w-4 text-violet-300" /> Проекты по теме</h3>
      <GenerateButton book={book} lesson={lesson} disabled={!projects && !error}
        onCreated={(p) => setProjects((list) => [p, ...(list || [])])} />
    </div>
    {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
    {projects?.map((p) => <div key={p.id} className="space-y-2 border-t border-white/10 pt-3">
      <button className="text-left font-medium text-violet-300 hover:underline" onClick={() => onOpen(p)}>{p.title}</button>
      <p className="text-sm text-zinc-400">{p.description}</p>
      <ProjectActions project={p} userId={userId} onChange={(id) => setProjects((list) => list.filter((item) => item.id !== id))} />
    </div>)}
  </section>;
}
