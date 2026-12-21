import React, { useState } from "react";
import { Check, Copy, AlertTriangle } from "lucide-react";
import type { PasoItem } from "../../lib/types";

const SHELL_LANGS = new Set([
  "bash",
  "sh",
  "shell",
  "zsh",
  "powershell",
  "pwsh",
  "ps1",
  "cmd",
  "bat",
]);

interface Segment {
  kind: "text" | "code";
  lang?: string;
  content: string;
}

function splitMarkdown(raw: string): Segment[] {
  const parts: Segment[] = [];
  const regex = /```([a-zA-Z0-9_+-]*)\n?([\s\S]*?)```/g;
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(raw)) !== null) {
    if (match.index > lastIdx) {
      parts.push({ kind: "text", content: raw.slice(lastIdx, match.index) });
    }
    parts.push({
      kind: "code",
      lang: (match[1] || "").trim().toLowerCase(),
      content: match[2].replace(/\n$/, ""),
    });
    lastIdx = regex.lastIndex;
  }
  if (lastIdx < raw.length) {
    parts.push({ kind: "text", content: raw.slice(lastIdx) });
  }
  return parts;
}

function renderInline(text: string): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  const tokenRe = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|https?:\/\/[^\s)]+)/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let key = 0;
  while ((m = tokenRe.exec(text)) !== null) {
    if (m.index > last) {
      nodes.push(text.slice(last, m.index));
    }
    const tok = m[0];
    if (tok.startsWith("`") && tok.endsWith("`")) {
      nodes.push(
        <code
          key={key++}
          className="px-1.5 py-0.5 rounded-md bg-white/10 text-sky-200 font-mono text-[12px]"
        >
          {tok.slice(1, -1)}
        </code>
      );
    } else if (tok.startsWith("**") && tok.endsWith("**")) {
      nodes.push(
        <strong key={key++} className="font-semibold text-white">
          {tok.slice(2, -2)}
        </strong>
      );
    } else if (tok.startsWith("*") && tok.endsWith("*")) {
      nodes.push(
        <em key={key++} className="italic text-[#DCE7FB]">
          {tok.slice(1, -1)}
        </em>
      );
    } else if (tok.startsWith("http")) {
      nodes.push(
        <a
          key={key++}
          href={tok}
          target="_blank"
          rel="noreferrer"
          className="text-sky-300 underline decoration-sky-400/50 hover:text-sky-200 break-all"
        >
          {tok}
        </a>
      );
    }
    last = tokenRe.lastIndex;
  }
  if (last < text.length) {
    nodes.push(text.slice(last));
  }
  return nodes;
}

const CodeCard: React.FC<{
  lang: string;
  code: string;
  unexecutedShell: boolean;
}> = ({ lang, code, unexecutedShell }) => {
  const [copied, setCopied] = useState(false);
  const isDiff =
    lang === "diff" ||
    code.split("\n").some((l) => l.startsWith("@@ ") || l.startsWith("+++ "));

  const handleCopy = () => {
    navigator.clipboard.writeText(code).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div className="my-2.5 rounded-xl border border-white/12 bg-[#060A16]/85 overflow-hidden">
      <div className="flex items-center justify-between px-3 py-1.5 bg-white/[0.04] border-b border-white/10 text-[11px]">
        <div className="flex items-center gap-2">
          <span className="font-mono uppercase tracking-wider text-[#9FB0CE]">
            {lang || "código"}
          </span>
          {unexecutedShell && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-400/15 text-amber-300 border border-amber-400/30 font-medium">
              <AlertTriangle className="w-3 h-3" />
              No ejecutado
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md hover:bg-white/10 text-[#B9C6E0] cursor-pointer transition"
        >
          {copied ? (
            <>
              <Check className="w-3 h-3 text-emerald-400" />
              <span className="text-emerald-300">Copiado</span>
            </>
          ) : (
            <>
              <Copy className="w-3 h-3" />
              <span>Copiar código</span>
            </>
          )}
        </button>
      </div>
      <pre className="p-3 overflow-x-auto text-[12.5px] leading-relaxed font-mono select-text">
        {isDiff
          ? code.split("\n").map((line, i) => {
              let cls = "text-[#D4DEF2]";
              if (line.startsWith("+") && !line.startsWith("+++"))
                cls = "text-emerald-300 bg-emerald-500/10 block -mx-3 px-3";
              else if (line.startsWith("-") && !line.startsWith("---"))
                cls = "text-rose-300 bg-rose-500/10 block -mx-3 px-3";
              else if (line.startsWith("@@"))
                cls = "text-sky-300 bg-sky-500/10 block -mx-3 px-3";
              return (
                <span key={i} className={cls}>
                  {line}
                  {"\n"}
                </span>
              );
            })
          : code}
      </pre>
    </div>
  );
};

export const MarkdownBlock: React.FC<{
  text: string;
  isAssistant?: boolean;
  pasos?: PasoItem[];
}> = ({ text, isAssistant = false, pasos }) => {
  const segments = splitMarkdown(text || "");
  const hasTerminalExecution = Boolean(
    pasos?.some((p) => {
      const cat = String(p.categoria || p.texto || "").toLowerCase();
      return (
        cat.includes("terminal") ||
        cat.includes("comando") ||
        cat.includes("powershell") ||
        cat.includes("shell")
      );
    })
  );

  return (
    <div className="space-y-2 text-[0.94rem] leading-relaxed text-[#F1F5FD] select-text break-words">
      {segments.map((seg, idx) => {
        if (seg.kind === "code") {
          const lang = seg.lang || "";
          const unexecuted =
            isAssistant && SHELL_LANGS.has(lang) && !hasTerminalExecution;
          return (
            <CodeCard
              key={idx}
              lang={lang}
              code={seg.content}
              unexecutedShell={unexecuted}
            />
          );
        }

        const lines = seg.content.split("\n");
        return (
          <div key={idx} className="space-y-1.5">
            {lines.map((line, li) => {
              const trimmed = line.trim();
              if (!trimmed) return <div key={li} className="h-1" />;
              if (trimmed.startsWith("### ")) {
                return (
                  <h4 key={li} className="text-sm font-semibold text-white pt-1">
                    {renderInline(trimmed.slice(4))}
                  </h4>
                );
              }
              if (trimmed.startsWith("## ")) {
                return (
                  <h3 key={li} className="text-[15px] font-semibold text-white pt-1.5">
                    {renderInline(trimmed.slice(3))}
                  </h3>
                );
              }
              if (trimmed.startsWith("# ")) {
                return (
                  <h2 key={li} className="text-base font-bold text-white pt-1.5">
                    {renderInline(trimmed.slice(2))}
                  </h2>
                );
              }
              if (trimmed.startsWith("> ")) {
                return (
                  <blockquote
                    key={li}
                    className="pl-3 py-1 rounded-r-lg bg-white/[0.04] border-l-2 border-sky-400/60 text-[#C8D5EC] italic"
                  >
                    {renderInline(trimmed.slice(2))}
                  </blockquote>
                );
              }
              if (/^[-*•]\s+/.test(trimmed)) {
                return (
                  <div key={li} className="flex items-start gap-2 pl-1">
                    <span className="text-sky-400 mt-1 text-[10px]">●</span>
                    <span className="flex-1">
                      {renderInline(trimmed.replace(/^[-*•]\s+/, ""))}
                    </span>
                  </div>
                );
              }
              if (/^\d+\.\s+/.test(trimmed)) {
                const num = trimmed.match(/^(\d+\.)/)?.[1] || "1.";
                return (
                  <div key={li} className="flex items-start gap-2 pl-1">
                    <span className="text-sky-300 font-mono text-xs mt-0.5 shrink-0">
                      {num}
                    </span>
                    <span className="flex-1">
                      {renderInline(trimmed.replace(/^\d+\.\s+/, ""))}
                    </span>
                  </div>
                );
              }
              return <p key={li}>{renderInline(line)}</p>;
            })}
          </div>
        );
      })}
    </div>
  );
};
