// src/app/components/chat/ChatPane.tsx
'use client';

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react';
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import type { JSX } from 'react';
import { useIsGuest, usePostToBackend } from '@/lib/api';


/* ---------- Strong types ---------- */

type Sender = 'user' | 'assistant';

type Message = {
  id: string;
  sender: Sender;
  text: string;
  ts: number; // epoch ms
};

type ChatPaneProps = {
  /** If you already have a backend, pass a handler that returns the assistant reply. */
  onSend?: (userText: string) => Promise<string>;
  /** Optional initial messages (e.g., greeting) */
  initialMessages?: ReadonlyArray<Message>;
};

/* ---------- Helpers ---------- */

/** The last few question and answer pairs, within the backend's limits. */
function recentTurns(messages: Message[]): { user: string; assistant: string }[] {
  const turns: { user: string; assistant: string }[] = [];
  messages.forEach((m, i) => {
    const next = messages[i + 1];
    if (m.sender === 'user' && next?.sender === 'assistant') {
      turns.push({ user: m.text.slice(0, 2000), assistant: next.text.slice(0, 2000) });
    }
  });
  return turns.slice(-6);
}

function linkifyText(s: string): string {
  const urlRegex =
    /((?:https?:\/\/)?(?:[\w-]+\.)+[a-zA-Z]{2,}(?:\/[\w.,@?^=%&:/~+#-]*)?)/g;
  return s.replace(urlRegex, (m) => {
    const hasProtocol = m.startsWith('http://') || m.startsWith('https://');
    const href = hasProtocol ? m : `https://${m}`;
    return `[${m}](${href})`;
  });
}

 



// Typed markdown renderers (no `any`, no unused `node`)
const mdComponents: Components = {
  a: (p: React.ComponentPropsWithoutRef<'a'>) => (
    <a
      {...p}
      className="underline underline-offset-4 hover:text-ink-hi"
      target="_blank"
      rel="noopener noreferrer"
    />
  ),
  p: (p: React.ComponentPropsWithoutRef<'p'>) => (
    <p {...p} className="m-0 mb-1 leading-relaxed last:mb-0" />
  ),
  ul: (p: React.ComponentPropsWithoutRef<'ul'>) => (
    <ul {...p} className="mb-1 list-disc pl-5" />
  ),
  ol: (p: React.ComponentPropsWithoutRef<'ol'>) => (
    <ol {...p} className="mb-1 list-decimal pl-5" />
  ),
  code: ({
    inline,
    children,
    ...props
  }: (React.ComponentPropsWithoutRef<'code'> & { inline?: boolean }) & {
    children?: ReactNode;
  }) =>
    inline ? (
      <code
        {...props}
        className="rounded-ui bg-panel-2 px-1 py-0.5 font-mono text-[13px]"
      >
        {children}
      </code>
    ) : (
      <code {...props}>{children}</code>
    ),
  pre: (p: React.ComponentPropsWithoutRef<'pre'>) => (
    <pre
      {...p}
      className="mb-2 max-w-full overflow-x-auto rounded-ui border border-line bg-panel-2 p-3 font-mono text-[13px]"
    />
  ),
};

/* ---------- UI ---------- */

export default function ChatPane({

  initialMessages = [],
}: ChatPaneProps): JSX.Element {
  const [messages, setMessages] = useState<Message[]>(() => [...initialMessages]);
  const [input, setInput] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(false);

  const listRef = useRef<HTMLDivElement>(null);
  const postToBackend = usePostToBackend();
  const isGuest = useIsGuest();
  // simple id generator
  const nextId = useMemo(() => {
    let n = 0;
    return () => `m_${Date.now()}_${n++}`;
  }, []);

  // Keep the newest message in view. Scrolls the list only, never the page.
  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages, loading]);

  // const handleSend = async (): Promise<void> => {
  //   const text = input.trim();
  //   if (!text || loading) return;

  //   const userMsg: Message = { id: nextId(), sender: 'user', text, ts: Date.now() };
  //   setMessages((prev) => [...prev, userMsg]);
  //   setInput('');

  //   if (!onSend) {
  //     // Demo echo
  //     setLoading(true);
  //     setTimeout(() => {
  //       const reply: Message = {
  //         id: nextId(),
  //         sender: 'assistant',
  //         text: "I'm here and listening. (Wire your backend via the `onSend` prop!)",
  //         ts: Date.now(),
  //       };
  //       setMessages((prev) => [...prev, reply]);
  //       setLoading(false);
  //     }, 600);
  //     return;
  //   }

  //   try {
  //     setLoading(true);
  //     const replyText = await onSend(text);
  //     const reply: Message = {
  //       id: nextId(),
  //       sender: 'assistant',
  //       text: replyText,
  //       ts: Date.now(),
  //     };
  //     setMessages((prev) => [...prev, reply]);
  //   } catch {
  //     const err: Message = {
  //       id: nextId(),
  //       sender: 'assistant',
  //       text: 'Sorry, something went wrong. Please try again.',
  //       ts: Date.now(),
  //     };
  //     setMessages((prev) => [...prev, err]);
  //   } finally {
  //     setLoading(false);
  //   }
  // };

   // inside your Chat component
//   const handleSend = async (text: string): Promise<string> => {
//   try {
//     const res = await post("http://localhost:8000/respond", {
//       method: "POST",
//       headers: { "Content-Type": "application/json" },
//       body: JSON.stringify({
//         msg: text,
//         user_id: "user_123",
//       }),
//     });

//     const data = await res.json();
//     return data["final_response"] || "No response generated.";
//   } catch (err) {
//     console.error("Error calling /respond:", err);
//     return "Sorry, something went wrong.";
//   }
// };

const handleSend = async (text: string): Promise<void> => {
  const trimmed = text.trim();
  if (!trimmed || loading) return;

  // Add user message
  const userMsg: Message = { id: nextId(), sender: 'user', text: trimmed, ts: Date.now() };
  setMessages((prev) => [...prev, userMsg]);
  setInput('');
  setLoading(true);

  try {
    // Call backend
    const data = await postToBackend('/respond', {
      message: trimmed,
      // Guest chats aren't saved on the server, so send the recent conversation along.
      ...(isGuest ? { history: recentTurns(messages) } : {}),
    });

    const replyText: string = data.final_response || "No response generated.";

    // Add assistant reply
    const assistantMsg: Message = {
      id: nextId(),
      sender: 'assistant',
      text: replyText,
      ts: Date.now(),
    };
    setMessages((prev) => [...prev, assistantMsg]);
  } catch (err) {
    console.error("Error calling backend:", err);
    const errMsg: Message = {
      id: nextId(),
      sender: 'assistant',
      text: "Sorry, something went wrong.",
      ts: Date.now(),
    };
    setMessages((prev) => [...prev, errMsg]);
  } finally {
    setLoading(false);
  }
};




const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): void => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    void handleSend(input); // 👈 pass your current input state here
  }
};

 
  return (
    <div className="flex h-full flex-col">
      {/* Messages */}
      <div
        ref={listRef}
        className="min-h-0 flex-1 overflow-y-auto px-4 sm:px-6"
        role="log"
        aria-label="Chat messages"
      >
        {messages.length === 0 && !loading && (
          <p className="flex h-full items-center justify-center text-center text-muted">
            Start wherever you like. A few words is enough.
          </p>
        )}

        {messages.map((m) => (
          <MessageRow key={m.id} message={m} />
        ))}

        {loading && <p className="label py-4">Serenity is writing…</p>}
      </div>

      {/* Composer */}
      <div className="flex shrink-0 items-end gap-2 border-t border-line-2 bg-panel p-3">
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Type your message"
          aria-label="Type your message"
          className="field resize-none"
          rows={2}
        />
        <button
          type="button"
          onClick={() => void handleSend(input)}
          disabled={!input.trim() || loading}
          className="btn btn-primary"
        >
          Send
        </button>
      </div>
    </div>
  );
}

/* ---------- Message row (inline, type-safe) ---------- */

function MessageRow({ message }: { message: Message }): JSX.Element {
  const isUser = message.sender === 'user';
  return (
    <div className="grid gap-1 border-b border-line py-4 last:border-b-0 sm:grid-cols-[5.5rem_minmax(0,1fr)]">
      <span className={`font-mono text-xs leading-6 ${isUser ? 'text-muted' : 'text-signal-ink'}`}>
        {isUser ? 'You' : 'Serenity'}
      </span>
      <div className={`min-w-0 break-words ${isUser ? 'text-muted' : 'text-ink'}`}>
        <ReactMarkdown
          remarkPlugins={[remarkGfm, remarkMath]}
          rehypePlugins={[rehypeKatex]}
          components={mdComponents}
        >
          {linkifyText(message.text)}
        </ReactMarkdown>
      </div>
    </div>
  );
}
