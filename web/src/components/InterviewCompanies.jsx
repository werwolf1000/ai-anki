import { useCallback, useEffect, useState } from "react";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { api } from "../lib/api";
import { Spinner, useToast } from "./ui";

const joined = (items) => (items || []).join(", ");
const split = (text) => text.split(/[,\n]/).map((part) => part.trim()).filter(Boolean);
const blank = () => ({ name: "", stages: "", technologies: "", locations: "", notes: "", source_url: "", source_kind: "not_provided" });

export default function InterviewCompanies({ user }) {
  const [companies, setCompanies] = useState(null);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(blank);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const load = useCallback(() => api("/api/interview-training/companies").then((r) => setCompanies(r.companies)).catch((e) => setError(e.message)), []);
  useEffect(() => { load(); }, [load]);

  function open(company = null) {
    setEditing(company || { id: null });
    setForm(company ? { ...company, stages: joined(company.stages), technologies: joined(company.technologies), locations: joined(company.locations) } : blank());
  }

  async function save(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const body = { ...form, name: form.name.trim(), stages: split(form.stages),
      technologies: split(form.technologies), locations: split(form.locations) };
    delete body.id; delete body.created_at; delete body.updated_at; delete body.verified_at;
    try {
      if (editing.id) await api(`/api/interview-training/companies/${editing.id}`, { method: "PUT", body });
      else await api("/api/interview-training/companies", { method: "POST", body });
      setEditing(null); await load(); toast("Компания сохранена", "success");
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function remove(company) {
    if (!window.confirm(`Удалить компанию «${company.name}» из каталога?`)) return;
    try { await api(`/api/interview-training/companies/${company.id}`, { method: "DELETE" }); await load(); }
    catch (e) { setError(e.message); }
  }

  return <section className="space-y-5"><div className="flex flex-wrap items-center justify-between gap-3"><div>
    <h2 className="text-xl font-semibold">Компании</h2><p className="text-sm text-zinc-400">Профили найма дополняются только с указанием источника. Пустой профиль означает отсутствие подтверждённых данных.</p></div>
    {user?.is_admin && <button className="btn-primary flex items-center gap-2" onClick={() => open()}><Plus className="h-4 w-4" /> Добавить</button>}</div>
    {error && <p role="alert" className="rounded-xl bg-rose-500/10 p-3 text-sm text-rose-300">{error}</p>}
    {editing && <form onSubmit={save} className="space-y-3 rounded-xl border border-violet-400/20 bg-ink-900 p-5">
      <h3 className="font-semibold">{editing.id ? "Профиль компании" : "Новая компания"}</h3>
      {["name", "stages", "technologies", "locations", "source_url"].map((key) => <label key={key} className="block text-sm text-zinc-300">
        {{ name: "Название", stages: "Этапы найма (через запятую)", technologies: "Технологии", locations: "Регионы", source_url: "Ссылка на источник" }[key]}
        <input value={form[key]} required={key === "name"} onChange={(e) => setForm((current) => ({ ...current, [key]: e.target.value }))}
          className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white" /></label>)}
      <label className="block text-sm text-zinc-300">Характер источника<select value={form.source_kind} onChange={(e) => setForm((current) => ({ ...current, source_kind: e.target.value }))}
        className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white">
        <option value="not_provided">Не указан</option><option value="employer">Официальный материал работодателя</option>
        <option value="public">Открытый источник</option><option value="manual">Добавлено администратором</option></select></label>
      <label className="block text-sm text-zinc-300">Примечания<textarea rows={3} value={form.notes} onChange={(e) => setForm((current) => ({ ...current, notes: e.target.value }))}
        className="mt-1 block w-full rounded-lg border border-white/10 bg-ink-950 px-3 py-2 text-white" /></label>
      <div className="flex gap-2"><button className="btn-primary" disabled={busy}>Сохранить</button><button type="button" className="btn-ghost" onClick={() => setEditing(null)}>Отмена</button></div></form>}
    {!companies ? <Spinner className="h-6 w-6" /> : <div className="grid gap-3 md:grid-cols-2">{companies.map((company) => <article key={company.id} className="rounded-xl border border-white/10 bg-ink-900 p-5">
      <div className="flex justify-between gap-2"><h3 className="text-lg font-semibold">{company.name}</h3>{user?.is_admin && <div className="flex">
        <button className="btn-icon" aria-label={`Изменить ${company.name}`} onClick={() => open(company)}><Pencil className="h-4 w-4" /></button>
        {!company.builtin && <button className="btn-icon" aria-label={`Удалить ${company.name}`} onClick={() => remove(company)}><Trash2 className="h-4 w-4" /></button>}</div>}</div>
      {company.stages.length ? <p className="mt-3 text-sm text-zinc-300">Этапы: {joined(company.stages)}</p> : <p className="mt-3 text-sm text-zinc-500">Этапы найма пока не подтверждены.</p>}
      {company.technologies.length > 0 && <p className="mt-2 text-sm text-zinc-400">Технологии: {joined(company.technologies)}</p>}
      {company.locations.length > 0 && <p className="mt-2 text-sm text-zinc-400">Регионы: {joined(company.locations)}</p>}
      {company.notes && <p className="mt-2 text-sm text-zinc-400">{company.notes}</p>}
      {company.source_url?.startsWith("https://") && <a href={company.source_url} target="_blank" rel="noopener noreferrer" className="mt-3 inline-block text-sm text-violet-300">Источник профиля</a>}
    </article>)}</div>}
  </section>;
}
