import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams } from "react-router-dom";

import { ApiError, api, streamChat } from "../api/client";
import type { Conversation, ConversationDetail, Message, Page, Source } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { CitationViewer } from "../components/CitationViewer";
import { VesselData } from "../components/VesselData";
import { Button, ErrorText, Input, Spinner } from "../components/ui";
import { mixed, renderAnswer } from "../lib/answer";
import { formatDate, locationLabel, toDigitStyle } from "../lib/format";

type Phase = { kind: "idle" } | { kind: "queued"; position: number } | { kind: "thinking"; stage?: string };

/** After this time the user sees what the system is doing, not only that it is busy. */
export const PROGRESS_AFTER_MS = 3000;

export function Progress({ stage }: { stage?: string }) {
  const { t } = useTranslation();
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const start = Date.now();
    const id = window.setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 500);
    return () => window.clearInterval(id);
  }, []);
  const late = seconds * 1000 >= PROGRESS_AFTER_MS;
  const label = late && stage ? t(`chat.stage.${stage}`) : t("chat.thinking");
  return <Spinner label={late ? `${label} (${t("chat.latency", { s: seconds })})` : label} />;
}

/** Direction of a message: from its detected language, else let the browser decide. */
function dirOf(m: Pick<Message, "language">): "rtl" | "ltr" | "auto" {
  return m.language === "ar" ? "rtl" : m.language === "en" ? "ltr" : "auto";
}

/** The understanding line and choices come with the answer only: keep them after a reload. */
function keepExtras(old: ConversationDetail | null, next: ConversationDetail): ConversationDetail {
  const extras = new Map((old?.messages ?? []).map((m) => [m.id, m]));
  return {
    ...next,
    messages: next.messages.map((m) => {
      const o = extras.get(m.id);
      return o ? { ...m, understood: o.understood, choices: o.choices } : m;
    }),
  };
}

export function MessageView({
  m,
  onCite,
  onFeedback,
  onChoose,
  readOnly = false,
}: {
  m: Message;
  onCite: (s: Source) => void;
  onFeedback?: (rating: number, comment: string) => void;
  /** Ask one of the offered clarifications. */
  onChoose?: (question: string) => void;
  readOnly?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const { config } = useAuth();
  const [comment, setComment] = useState(m.feedback?.comment ?? "");
  const [showComment, setShowComment] = useState(false);
  if (m.role === "user") {
    return (
      <div className="flex justify-end">
        <div dir="auto" className="max-w-[85%] whitespace-pre-wrap rounded-2xl bg-teal-700 px-4 py-2 text-white">
          {mixed(m.content, "q")}
        </div>
      </div>
    );
  }
  const bySource = new Map(m.sources.map((s) => [s.n, s]));
  const valid = new Set(m.sources.map((s) => s.n));
  const cited = m.sources.filter((s) => s.cited);
  const fmt = (x: string) => toDigitStyle(x, config.digit_style, m.language ?? i18n.language);
  return (
    <div className="flex justify-start">
      <div className="w-full max-w-[92%] rounded-2xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
        {m.understood ? (
          <p dir={dirOf(m)} className="mb-1 text-xs text-slate-500">
            {t("chat.understood", { lng: m.language ?? i18n.language })} <bdi>{mixed(m.understood, "u", fmt)}</bdi>
          </p>
        ) : null}
        {m.error && !m.content ? (
          <p className="text-sm text-red-700">{t("chat.answer_failed")}</p>
        ) : (
          <div dir={dirOf(m)} className={`text-[15px] leading-relaxed ${m.not_found ? "text-slate-600" : ""}`}>
            {renderAnswer(m.content, (n) => {
              const s = bySource.get(n);
              if (s) onCite(s);
            }, valid, fmt)}
          </div>
        )}
        {m.sources.map((s) => (s.data && s.cited ? <VesselData key={s.n} data={s.data} /> : null))}
        {onChoose && m.choices?.length ? (
          <ul dir={dirOf(m)} className="mt-2 flex flex-col items-start gap-1.5" aria-label={t("chat.choices")}>
            {m.choices.map((c) => (
              <li key={c}>
                <button
                  type="button"
                  dir="auto"
                  onClick={() => onChoose(c)}
                  className="rounded-lg border border-teal-300 bg-teal-50 px-3 py-1.5 text-start text-sm text-teal-900 hover:bg-teal-100"
                >
                  {mixed(c, "c")}
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        {cited.length ? (
          <div className="mt-3 border-t border-slate-100 pt-2">
            <p className="mb-1 text-xs font-medium text-slate-500">{t("chat.sources")}</p>
            <ul className="flex flex-wrap gap-1.5">
              {cited.map((s) => (
                <li key={s.n}>
                  <button
                    type="button"
                    onClick={() => onCite(s)}
                    className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-start text-xs text-slate-700 hover:border-teal-400 hover:bg-teal-50"
                  >
                    <span className="font-semibold text-teal-800">[{s.n}]</span>{" "}
                    <span dir="auto">{s.file_name}</span>
                    {locationLabel(s, t) ? <span className="text-slate-500"> · {locationLabel(s, t)}</span> : null}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {!readOnly && onFeedback && !m.error ? (
          <div className="mt-2 flex flex-wrap items-center gap-1 text-xs text-slate-500">
            <Button
              variant="ghost"
              className={`px-2 py-1 ${m.feedback?.rating === 1 ? "bg-emerald-50 text-emerald-700" : ""}`}
              aria-label={t("chat.helpful")}
              aria-pressed={m.feedback?.rating === 1}
              onClick={() => onFeedback(1, comment)}
            >
              👍
            </Button>
            <Button
              variant="ghost"
              className={`px-2 py-1 ${m.feedback?.rating === -1 ? "bg-red-50 text-red-700" : ""}`}
              aria-label={t("chat.not_helpful")}
              aria-pressed={m.feedback?.rating === -1}
              onClick={() => {
                setShowComment(true);
                onFeedback(-1, comment);
              }}
            >
              👎
            </Button>
            <button type="button" className="underline-offset-2 hover:underline" onClick={() => setShowComment((v) => !v)}>
              {t("chat.add_comment")}
            </button>
            {m.latency_ms ? <span className="ms-auto">{t("chat.latency", { s: (m.latency_ms / 1000).toFixed(1) })}</span> : null}
            {showComment ? (
              <form
                className="mt-1 flex w-full gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  onFeedback(m.feedback?.rating ?? -1, comment);
                  setShowComment(false);
                }}
              >
                <Input dir="auto" value={comment} onChange={(e) => setComment(e.target.value)} placeholder={t("chat.comment_placeholder")} />
                <Button type="submit" variant="secondary">
                  {t("common.send")}
                </Button>
              </form>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}

export function Chat() {
  const { t, i18n } = useTranslation();
  const { can } = useAuth();
  const { id } = useParams();
  const navigate = useNavigate();
  const [list, setList] = useState<Conversation[]>([]);
  const [search, setSearch] = useState("");
  const [current, setCurrent] = useState<ConversationDetail | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [parts, setParts] = useState<{ question: string; text: string }[]>([]);
  const [question, setQuestion] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [viewer, setViewer] = useState<Source | null>(null);
  const [sidebar, setSidebar] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const abort = useRef<AbortController | null>(null);
  const canChat = can("chat");
  const canHistory = can("view_own_history");

  const loadList = useCallback(async () => {
    if (!canHistory) return;
    const q = search ? `?q=${encodeURIComponent(search)}` : "";
    setList((await api<Page<Conversation>>(`/conversations${q}`)).items);
  }, [search, canHistory]);

  useEffect(() => {
    void loadList().catch(setError);
  }, [loadList]);

  useEffect(() => {
    if (!id) {
      setCurrent(null);
      return;
    }
    if (current?.id === id) return;
    void api<ConversationDetail>(`/conversations/${id}`)
      .then(setCurrent)
      .catch((e: unknown) => {
        setError(e);
        navigate("/chat", { replace: true });
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [current?.messages.length, pending, phase.kind]);

  useEffect(() => () => abort.current?.abort(), []);

  async function ask(e?: FormEvent, chosen?: string) {
    e?.preventDefault();
    const q = (chosen ?? question).trim();
    if (!q || phase.kind !== "idle") return;
    if (chosen === undefined) setQuestion("");
    setError(null);
    setPending(q);
    setParts([]);
    setPhase({ kind: "thinking" });
    abort.current = new AbortController();
    let convId = current?.id;
    try {
      await streamChat(
        { question: q, conversation_id: current?.id },
        (ev) => {
          if (ev.event === "conversation") {
            const cid = String(ev.data.id);
            if (!convId) {
              convId = cid;
              const now = new Date().toISOString();
              setCurrent({ id: cid, title: String(ev.data.title), language: null, created_at: now, updated_at: now, deleted: false, user_id: null, username: null, messages_count: 0, messages: [] });
              navigate(`/chat/${cid}`, { replace: true });
            }
          } else if (ev.event === "queued") setPhase({ kind: "queued", position: Number(ev.data.position) });
          else if (ev.event === "started") setPhase({ kind: "thinking" });
          else if (ev.event === "progress") {
            const { stage, text, question: asked } = ev.data as { stage: string; text?: string; question?: string };
            if (stage === "part") setParts((p) => [...p, { question: String(asked), text: String(text) }]);
            else setPhase({ kind: "thinking", stage });
          } else if (ev.event === "answer") {
            const answer = ev.data as unknown as Message;
            const userMsg: Message = { id: `u-${answer.id}`, role: "user", content: q, language: answer.language, route: null, not_found: false, sources: [], error: null, created_at: answer.created_at, latency_ms: null, feedback: null };
            setCurrent((c) => (c ? { ...c, messages: [...c.messages, userMsg, answer] } : c));
            setPending(null);
          } else if (ev.event === "error") {
            setError(new ApiError(503, String(ev.data.detail ?? "answer_failed")));
          }
        },
        abort.current.signal,
      );
    } catch (err) {
      if (!(err instanceof DOMException && err.name === "AbortError")) setError(err);
    } finally {
      setPhase({ kind: "idle" });
      setPending(null);
      if (convId) void loadList().catch(() => undefined);
      if (convId) {
        // the stored user message has the real id: reload to keep feedback and history exact
        void api<ConversationDetail>(`/conversations/${convId}`)
          .then((next) => setCurrent((old) => keepExtras(old, next)))
          .catch(() => undefined);
      }
    }
  }

  async function feedback(m: Message, rating: number, comment: string) {
    try {
      const fb = await api<{ rating: number; comment: string }>(`/messages/${m.id}/feedback`, {
        method: "PUT",
        json: { rating, comment },
      });
      setCurrent((c) => (c ? { ...c, messages: c.messages.map((x) => (x.id === m.id ? { ...x, feedback: fb } : x)) } : c));
    } catch (err) {
      setError(err);
    }
  }

  async function remove(c: Conversation) {
    if (!window.confirm(t("chat.confirm_delete"))) return;
    await api(`/conversations/${c.id}`, { method: "DELETE" }).catch(setError);
    if (current?.id === c.id) navigate("/chat");
    void loadList();
  }

  async function rename(c: Conversation) {
    const title = window.prompt(t("chat.rename"), c.title);
    if (!title?.trim()) return;
    await api(`/conversations/${c.id}`, { method: "PATCH", json: { title: title.trim() } }).catch(setError);
    if (current?.id === c.id) setCurrent({ ...current, title: title.trim() });
    void loadList();
  }

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void ask();
    }
  };

  const messages = useMemo(() => current?.messages ?? [], [current]);

  const sidebarContent = (
    <div className="flex h-full flex-col gap-2">
      {canChat ? (
        <Button
          onClick={() => {
            setSidebar(false);
            navigate("/chat");
          }}
        >
          + {t("chat.new")}
        </Button>
      ) : null}
      <Input type="search" placeholder={t("chat.search")} value={search} onChange={(e) => setSearch(e.target.value)} />
      <ul className="flex-1 space-y-1 overflow-y-auto">
        {list.map((c) => (
          <li key={c.id} className={`group flex items-center gap-1 rounded-lg ${c.id === current?.id ? "bg-teal-50" : "hover:bg-slate-100"}`}>
            <button
              type="button"
              className="min-w-0 flex-1 truncate px-2 py-2 text-start text-sm"
              dir="auto"
              onClick={() => {
                setSidebar(false);
                navigate(`/chat/${c.id}`);
              }}
              title={formatDate(c.updated_at, i18n.language)}
            >
              {c.title || t("chat.untitled")}
            </button>
            <button type="button" className="px-1 text-xs text-slate-400 hover:text-slate-700" onClick={() => void rename(c)} aria-label={t("chat.rename")}>
              ✎
            </button>
            {can("delete_own_history") ? (
              <button type="button" className="px-1 text-xs text-slate-400 hover:text-red-600" onClick={() => void remove(c)} aria-label={t("common.delete")}>
                🗑
              </button>
            ) : null}
          </li>
        ))}
        {!list.length ? <li className="px-2 text-xs text-slate-500">{t("chat.no_conversations")}</li> : null}
      </ul>
    </div>
  );

  return (
    <div className="flex h-[calc(100dvh-7rem)] gap-4">
      {canHistory ? <aside className="hidden w-64 shrink-0 lg:block">{sidebarContent}</aside> : null}
      {sidebar ? (
        <div className="fixed inset-0 z-30 bg-slate-900/40 lg:hidden" onClick={() => setSidebar(false)}>
          <aside className="h-full w-72 max-w-[85%] bg-white p-3 shadow-xl" onClick={(e) => e.stopPropagation()}>
            {sidebarContent}
          </aside>
        </div>
      ) : null}
      <section className="flex min-w-0 flex-1 flex-col">
        <div className="mb-2 flex items-center gap-2">
          {canHistory ? (
            <Button variant="secondary" className="lg:hidden" onClick={() => setSidebar(true)}>
              {t("chat.conversations")}
            </Button>
          ) : null}
          <h1 className="truncate text-base font-semibold" dir="auto">
            {current?.title ?? t("chat.new")}
          </h1>
        </div>
        <div className="flex-1 space-y-4 overflow-y-auto rounded-xl bg-slate-100/60 p-3">
          {!messages.length && !pending ? <p className="mt-10 text-center text-sm text-slate-500">{t("chat.empty")}</p> : null}
          {messages.map((m) => (
            <MessageView key={m.id} m={m} onCite={setViewer} onFeedback={(r, c) => void feedback(m, r, c)} onChoose={canChat ? (q) => void ask(undefined, q) : undefined} />
          ))}
          {pending ? (
            <>
              <MessageView m={{ id: "pending", role: "user", content: pending, language: null, route: null, not_found: false, sources: [], error: null, created_at: "", latency_ms: null, feedback: null }} onCite={setViewer} readOnly />
              {parts.map((p) => (
                <div key={p.question} dir="auto" className="max-w-[92%] whitespace-pre-wrap rounded-2xl border border-slate-200 bg-white px-4 py-3 text-[15px]">
                  <p className="mb-1 text-xs text-slate-500">{mixed(p.question, "pq")}</p>
                  {mixed(p.text.replace(/\s*\[\d+\]/g, ""), "pt")}
                </div>
              ))}
              <div className="flex justify-start">
                <div className="rounded-2xl border border-slate-200 bg-white px-4 py-3">
                  {phase.kind === "queued" ? <Spinner label={t("chat.queued", { position: phase.position })} /> : <Progress stage={phase.kind === "thinking" ? phase.stage : undefined} />}
                </div>
              </div>
            </>
          ) : null}
          <div ref={bottom} />
        </div>
        <ErrorText error={error} />
        {canChat ? (
          <form onSubmit={(e) => void ask(e)} className="mt-2 flex items-end gap-2">
            <textarea
              dir="auto"
              rows={2}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={onKey}
              placeholder={t("chat.placeholder")}
              maxLength={4000}
              className="min-h-[3rem] flex-1 resize-y rounded-xl border border-slate-300 bg-white px-3 py-2 text-[15px] focus:border-teal-600 focus:outline-none"
              aria-label={t("chat.placeholder")}
            />
            <Button type="submit" disabled={!question.trim() || phase.kind !== "idle"} className="h-12">
              {t("common.send")}
            </Button>
          </form>
        ) : null}
      </section>
      <CitationViewer source={viewer} onClose={() => setViewer(null)} />
    </div>
  );
}
