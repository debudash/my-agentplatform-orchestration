import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, getUser, Schemas } from "../api/client";

// Channel status, every conversation, and the simulator (which posts through the same inbox as Telegram).
export default function ChannelsPage() {
  const [status, setStatus] = useState<Schemas["ChannelStatus"]>();
  const [convs, setConvs] = useState<Schemas["ConversationOut"][]>([]);
  const [selected, setSelected] = useState<string>();
  const [messages, setMessages] = useState<Schemas["ChannelMessageOut"][]>([]);
  const [simChat, setSimChat] = useState(getUser());
  const [draft, setDraft] = useState("");
  const [note, setNote] = useState("");

  const loadConvs = () => api.GET("/channels/conversations").then(({ data }) => setConvs(data ?? []));
  const loadMessages = (key: string) =>
    api.GET("/channels/conversations/{chat_key}/messages", { params: { path: { chat_key: key } } })
      .then(({ data }) => setMessages(data ?? []));

  useEffect(() => {
    api.GET("/channels/status").then(({ data }) => setStatus(data));
    loadConvs();
    const t = setInterval(loadConvs, 3000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (!selected) return;
    loadMessages(selected);
    const t = setInterval(() => loadMessages(selected), 1500);
    return () => clearInterval(t);
  }, [selected]);

  async function send() {
    if (!draft.trim()) return;
    const { data, error } = await api.POST("/channels/simulator/messages", { body: { chat_key: simChat, text: draft } });
    if (error) { setNote(JSON.stringify(error)); return; }
    setNote(data!.accepted ? "" : `not stored: ${data!.reason}`);
    setDraft("");
    setSelected(data!.chat_key);
    loadConvs();
  }

  const tg = status?.telegram;
  return (
    <section>
      <h2>Channels</h2>
      <table className="channel-status">
        <thead><tr><th>Channel</th><th>Agent</th><th>Configured</th><th>Webhook</th><th>Allowlist</th></tr></thead>
        <tbody>
          <tr>
            <td><span className="badge">telegram</span></td><td>{tg?.agent ?? "—"}</td>
            <td>{tg ? (tg.configured ? "yes" : "no (set TELEGRAM_BOT_TOKEN and TELEGRAM_WEBHOOK_SECRET)") : "…"}</td>
            <td>{tg?.webhook_registered ? `registered (${tg.webhook_host})` : "not registered (make tunnel)"}</td>
            <td>{tg?.allowlist_size ?? 0} chats</td>
          </tr>
          <tr>
            <td><span className="badge">simulator</span></td><td>{status?.simulator_agent ?? "—"}</td>
            <td>always</td><td>same inbox as Telegram</td><td>operators only</td>
          </tr>
        </tbody>
      </table>

      <div className="channels">
        <aside>
          <h3>Conversations</h3>
          {convs.length === 0 && <p className="meta">No messages yet. Try the simulator.</p>}
          <ul className="conv-list">{convs.map((c) => (
            <li key={c.chat_key} className={c.chat_key === selected ? "active" : ""} onClick={() => setSelected(c.chat_key)}>
              <strong>{c.chat_key}</strong> <span className="meta">({c.message_count})</span>
              <div className="meta">{c.last_text}</div>
            </li>))}
          </ul>
        </aside>

        <div className="conversation">
          <h3>{selected ?? "Select a conversation"}</h3>
          <div className="bubbles">{messages.map((m) => (
            <div key={m.id} className={`bubble ${m.direction}`}>
              <div>{m.text}</div>
              <div className="meta">
                {new Date(m.created_at).toLocaleTimeString()}
                {m.agent && m.direction === "out" ? ` · ${m.agent}` : ""}
                {m.run_id ? <> · <Link to={`/runs/${m.run_id}`}>run {m.run_id.slice(0, 8)}</Link></> : null}
                {m.direction === "out" && !m.delivered_at
                  ? ` · not delivered yet (attempts ${m.delivery_attempts ?? 0}${m.delivery_error ? `: ${m.delivery_error}` : ""})` : ""}
              </div>
            </div>))}
          </div>

          <div className="simulator">
            <h3>Simulator</h3>
            <label>chat <input value={simChat} onChange={(e) => setSimChat(e.target.value)} size={12} /></label>
            <input className="draft" value={draft} placeholder="Ask about providers, /triage <question>, or /remember <fact>"
              onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") send(); }} />
            <button onClick={send}>Send</button>
            {note && <span className="meta"> {note}</span>}
          </div>
        </div>
      </div>
    </section>
  );
}
