import { useEffect, useRef, useState } from "react";
import { Headphones, Mic, MicOff, Send, Square } from "lucide-react";
import { apiRequest, ApiError, responseJson } from "./api";

type Message = { role: "user" | "assistant"; content: string };
type VoiceState = "idle" | "listening" | "processing" | "speaking" | "error";
type SpeechRecognitionResult = { isFinal: boolean; 0: { transcript: string } };
type SpeechRecognitionEvent = { resultIndex: number; results: ArrayLike<SpeechRecognitionResult> };
type Recognition = {
  lang: string; continuous: boolean; interimResults: boolean;
  onresult: ((event: SpeechRecognitionEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null; start: () => void; stop: () => void; abort: () => void;
};
type RecognitionWindow = Window & { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };

const stateCopy: Record<VoiceState, string> = {
  idle: "Ready when you are", listening: "Listening…", processing: "Thinking…",
  speaking: "Speaking…", error: "Needs attention",
};

export default function VoiceAssistantView({ csrfToken, onUnauthorized }: { csrfToken: string; onUnauthorized: () => void }) {
  const [active, setActive] = useState(false);
  const [state, setState] = useState<VoiceState>("idle");
  const [error, setError] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [recognitionAvailable, setRecognitionAvailable] = useState(false);
  const recognitionRef = useRef<Recognition | null>(null);
  const tracksRef = useRef<MediaStream | null>(null);
  const activeRef = useRef(false);
  const busyRef = useRef(false);
  const speakingRef = useRef(false);
  const generationRef = useRef(0);
  const messagesRef = useRef<Message[]>([]);

  useEffect(() => {
    const w = window as RecognitionWindow;
    setRecognitionAvailable(Boolean(w.SpeechRecognition || w.webkitSpeechRecognition));
    return () => stopResources();
  }, []);

  function stopResources() {
    generationRef.current += 1;
    activeRef.current = false;
    recognitionRef.current?.abort();
    recognitionRef.current = null;
    tracksRef.current?.getTracks().forEach((track) => track.stop());
    tracksRef.current = null;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    speakingRef.current = false;
    busyRef.current = false;
  }

  function endConversation() {
    stopResources();
    setActive(false);
    setState("idle");
  }

  async function speak(text: string) {
    if (!("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.onstart = () => { speakingRef.current = true; setState("speaking"); };
    utterance.onend = utterance.onerror = () => {
      speakingRef.current = false;
      if (!busyRef.current) {
        if (activeRef.current) { setState("listening"); startRecognition(); }
        else setState("idle");
      }
    };
    window.speechSynthesis.speak(utterance);
  }

  function startRecognition() {
    const w = window as RecognitionWindow;
    const Constructor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!activeRef.current || busyRef.current || speakingRef.current || !Constructor) return;
    const recognition = new Constructor();
    recognition.lang = "en-IN";
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.onresult = (event) => {
      const transcript = event.results[event.resultIndex]?.[0]?.transcript?.trim();
      if (transcript) void sendMessage(transcript);
    };
    recognition.onerror = (event) => {
      if (["not-allowed", "service-not-allowed"].includes(event.error)) {
        setError("Microphone access was denied. Allow microphone access in your browser, or use the text box below.");
        setState("error");
        endConversation();
      } else if (event.error !== "aborted" && activeRef.current) {
        setError("Speech recognition stopped. You can try the microphone again or use text input.");
        setState("error");
      }
    };
    recognition.onend = () => {
      if (recognitionRef.current === recognition) recognitionRef.current = null;
      if (activeRef.current && !busyRef.current && !speakingRef.current) {
        window.setTimeout(startRecognition, 250);
      }
    };
    recognitionRef.current = recognition;
    try { recognition.start(); } catch { /* another recognition instance is still shutting down */ }
  }

  async function startConversation() {
    setError("");
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("Microphone access is unavailable in this browser.");
      tracksRef.current = await navigator.mediaDevices.getUserMedia({ audio: true });
      const w = window as RecognitionWindow;
      if (!(w.SpeechRecognition || w.webkitSpeechRecognition)) {
        tracksRef.current.getTracks().forEach((track) => track.stop());
        tracksRef.current = null;
        throw new Error("Speech recognition is not supported in this browser. Use the text box below.");
      }
      activeRef.current = true;
      setActive(true);
      setState("listening");
      startRecognition();
    } catch (cause) {
      const message = cause instanceof DOMException && cause.name === "NotAllowedError"
        ? "Microphone access was denied. Allow microphone access in your browser, or use the text box below."
        : cause instanceof Error ? cause.message : "Unable to access the microphone.";
      setError(message);
      setState("error");
    }
  }

  async function sendMessage(content: string) {
    const trimmed = content.trim();
    if (!trimmed || busyRef.current) return;
    const generation = generationRef.current;
    busyRef.current = true;
    recognitionRef.current?.stop();
    setError("");
    const next = [...messagesRef.current, { role: "user" as const, content: trimmed }];
    messagesRef.current = next;
    setMessages(next);
    setDraft("");
    setState("processing");
    try {
      const response = await apiRequest("/api/v1/voice-assistant/chat", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: next.slice(-20) }),
      }, { csrfToken, onUnauthorized });
      if (!response.ok) {
        let detail: { category?: string; message?: string } | undefined;
        try {
          const payload = await response.json() as { detail?: unknown };
          if (payload.detail && typeof payload.detail === "object") {
            detail = payload.detail as { category?: string; message?: string };
          }
        } catch { /* fall back to a safe category based on HTTP status */ }
        const categoryMessage: Record<string, string> = {
          authentication: "AI provider authentication failed. Check the backend API key configuration.",
          quota: "The AI provider quota is exhausted. Check the provider account's billing and usage limits.",
          rate_limit: "The AI provider is rate limiting requests. Wait a moment and try again.",
          provider_error: "The AI provider returned an error. Please try again later.",
        };
        if (response.status === 503) {
          throw new ApiError(503, "AI replies are not configured yet. Add GEMINI_API_KEY to the backend environment.");
        }
        if (detail?.category && categoryMessage[detail.category]) {
          throw new ApiError(response.status, categoryMessage[detail.category]);
        }
        throw new ApiError(response.status, "The AI service could not respond. Please try again.");
      }
      const result = await responseJson<{ reply: string }>(response);
      const updated = [...messagesRef.current, { role: "assistant" as const, content: result.reply }];
      messagesRef.current = updated;
      setMessages(updated);
      busyRef.current = false;
      if (generation !== generationRef.current) return;
      await speak(result.reply);
    } catch (cause) {
      busyRef.current = false;
      const message = cause instanceof Error && cause.message ? cause.message : "The AI service could not respond. Try again.";
      setError(message);
      setState("error");
      if (activeRef.current) startRecognition();
    }
  }

  function submitText(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void sendMessage(draft);
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div><p className="text-sm font-medium text-brand">Voice workspace</p><h2 className="mt-1 text-2xl font-semibold">Talk to SwarVox</h2>
          <p className="mt-2 max-w-2xl text-sm text-slate-600">Meet your SwarVox AI Demo Assistant. Ask about voice automation, lead follow-ups, workflows, and more.</p></div>
        <span className="rounded-full border border-teal-200 bg-teal-50 px-3 py-1.5 text-xs font-semibold text-teal-800">Browser-based voice demo · No telephone call</span>
      </header>
      <section className="grid min-h-[560px] overflow-hidden rounded-2xl border border-line bg-white shadow-sm md:grid-cols-[1fr_280px]">
        <div className="flex min-h-[560px] flex-col">
          <div className="flex items-center justify-between border-b border-line px-5 py-4"><div className="flex items-center gap-3"><div className="grid h-10 w-10 place-items-center rounded-xl bg-teal-50 text-brand"><Headphones size={20}/></div><div><p className="font-semibold">SwarVox AI Demo Assistant</p><p className="text-xs text-slate-500">{stateCopy[state]}</p></div></div><span className={`h-2.5 w-2.5 rounded-full ${state === "error" ? "bg-red-500" : state === "listening" ? "animate-pulse bg-emerald-500" : state === "processing" || state === "speaking" ? "animate-pulse bg-amber-500" : "bg-slate-300"}`} aria-label={stateCopy[state]} />
          </div>
          <div className="flex-1 space-y-4 overflow-y-auto bg-slate-50/70 p-5" aria-live="polite">
            {!messages.length && <div className="mx-auto mt-12 max-w-sm text-center"><div className="mx-auto grid h-16 w-16 place-items-center rounded-full bg-teal-50 text-brand"><Headphones size={28}/></div><p className="mt-4 font-medium">Your next conversation starts here</p><p className="mt-2 text-sm text-slate-500">Start speaking or type a question. Your messages stay in this browser session.</p></div>}
            {messages.map((message, index) => <div key={`${index}-${message.role}`} className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}><div className={`max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-relaxed ${message.role === "user" ? "rounded-br-sm bg-brand text-white" : "rounded-bl-sm border border-line bg-white text-ink"}`}><p className={`mb-1 text-[11px] font-semibold ${message.role === "user" ? "text-teal-100" : "text-brand"}`}>{message.role === "user" ? "You" : "SwarVox AI"}</p>{message.content}</div></div>)}
            {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>}
          </div>
          <form onSubmit={submitText} className="flex gap-2 border-t border-line p-4"><label className="sr-only" htmlFor="voice-message">Type a message</label><input id="voice-message" value={draft} onChange={(event) => setDraft(event.target.value)} maxLength={4000} placeholder="Type your message…" className="min-w-0 flex-1 rounded-lg border border-line px-3 py-2 text-sm focus:border-brand focus:outline-none focus:ring-2 focus:ring-teal-100"/><button disabled={!draft.trim() || state === "processing"} className="grid h-10 w-10 place-items-center rounded-lg bg-brand text-white hover:bg-teal-800 disabled:opacity-50" aria-label="Send message"><Send size={17}/></button></form>
        </div>
        <aside className="flex flex-col items-center justify-center gap-5 border-t border-line bg-white p-6 md:border-l md:border-t-0">
          <div className={`grid h-36 w-36 place-items-center rounded-full border-[10px] transition ${state === "listening" ? "animate-pulse border-teal-100 bg-teal-50 text-brand" : state === "speaking" ? "border-indigo-100 bg-indigo-50 text-indigo-600" : "border-slate-100 bg-slate-50 text-slate-400"}`}><Mic size={44}/></div>
          <div className="text-center"><p className="font-semibold">{stateCopy[state]}</p><p className="mt-1 text-xs text-slate-500">{recognitionAvailable ? "English · Telugu-English" : "Use text input in this browser"}</p></div>
          {!active ? <button type="button" onClick={() => void startConversation()} className="w-full rounded-lg bg-brand px-4 py-3 text-sm font-semibold text-white hover:bg-teal-800"><Mic className="mr-2 inline" size={17}/>Start Conversation</button> : <button type="button" onClick={endConversation} className="w-full rounded-lg border border-red-200 px-4 py-3 text-sm font-semibold text-red-700 hover:bg-red-50"><Square className="mr-2 inline" size={15}/>Stop Conversation</button>}
          {active && <button type="button" onClick={() => recognitionRef.current ? recognitionRef.current.stop() : startRecognition()} className="flex items-center gap-2 text-xs font-medium text-slate-600">{state === "listening" ? <MicOff size={15}/> : <Mic size={15}/>} {state === "listening" ? "Pause microphone" : "Resume listening"}</button>}
          <p className="text-center text-xs leading-relaxed text-slate-500">Your browser may ask for microphone permission. Speech recognition availability depends on your browser.</p>
        </aside>
      </section>
    </div>
  );
}
